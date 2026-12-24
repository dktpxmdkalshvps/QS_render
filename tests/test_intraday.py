import os
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from sqlalchemy import func, select

from app.alpaca_data import AlpacaData, DataError
from app.intraday.market import STEP, UTC, due, fetch, window, prior_groups
from app.intraday.reader import latest
from app.intraday.store import bars, engine_for, metadata, scans
from app.intraday.worker import run
from app.routers.sp500 import router

NOW = datetime(2026, 12, 23, 16, 16, tzinfo=UTC)
SYMS = ['AAPL', 'MSFT', 'NVDA']


class Feed:
    def __init__(self):
        self.calls = []
        self.drop = None
        self.invalid = False

    def bars(self, batch, start, end, adjustment, *, timeframe):
        self.calls.append((start, end, timeframe))
        first, last = map(datetime.fromisoformat, (start, end))
        stamps = [first] if timeframe == '1Day' else [
            first+i*STEP for i in range(1+(last-first)//STEP)]
        yield {s: [dict(t=t.isoformat(), o=100, h=90 if self.invalid else 105,
                        l=99, c=102, v=1000+t.toordinal()%37+t.minute)
                   for t in stamps if (s,t) != self.drop] for s in batch}


class IntradayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.engine = engine_for('sqlite:///'+folder.name+'/test.db')
        self.addCleanup(self.engine.dispose)
        metadata.create_all(self.engine)
        self.api = Feed()

    def ingest(self, now=NOW, symbols=SYMS, refresh=False):
        with self.engine.connect() as conn:
            return run(conn, self.api, symbols, now, refresh)

    def test_calendar_and_partial_hours(self):
        early = datetime(2025,11,28,18,16,tzinfo=UTC)
        self.assertEqual(len(due(early)[-1]),14)
        self.assertEqual(due(early-timedelta(seconds=1))[-1][-1].minute,30)
        self.assertEqual(window(due(early),60)[0][-1].hour,17)
        self.assertEqual(due(early+timedelta(days=1)),due(early))
        opening = datetime(2025,3,10,14,1,tzinfo=UTC)
        slots, history = window(due(opening),15)
        self.assertEqual(slots[0].hour,13)
        self.assertEqual(prior_groups(slots,history)[-1][0].hour,14)
        self.assertEqual(window(due(opening),60)[0][0].day,7)
        self.assertEqual(due(opening-timedelta(seconds=1))[-1][-1].day,7)

    def test_pagination_and_sip_bound(self):
        with patch.dict(os.environ, ALPACA_API_KEY='fake', ALPACA_SECRET_KEY='fake'):
            api = AlpacaData()
        with patch.object(api,'page',side_effect=[dict(bars={},next_page_token='p'),dict(bars={})]) as page:
            fetch(api,SYMS,due(NOW)[-1])
            params = page.call_args.args[0]
            self.assertEqual((params['timeframe'],params['feed'],params['page_token']),('15Min','sip','p'))
            self.assertLessEqual(datetime.fromisoformat(params['end']),NOW-timedelta(minutes=16))

    def test_restart_increment_and_failure(self):
        self.ingest()
        self.api.calls.clear()
        self.assertEqual(self.ingest(),0)
        self.assertFalse(self.api.calls)
        first = latest(self.engine,15,NOW)
        self.assertEqual(first['status'],'available')
        self.assertEqual(first['daily']['compared'],3)
        self.assertEqual(first['daily']['differences'],3)
        hour = latest(self.engine,60,NOW)
        self.assertEqual(len(hour['rows']),3)
        self.assertEqual(hour['rows'][0]['v'],4*(1000+NOW.toordinal()%37)+90)
        later = NOW+STEP
        self.api.drop = (SYMS[0],due(later)[-1][-1])
        with self.assertRaises(DataError): self.ingest(later)
        stale = latest(self.engine,15,later)
        self.assertEqual(stale['status'],'stale')
        self.assertEqual(first['rows'],stale['rows'])
        self.api.drop = None
        self.assertEqual(self.ingest(later),6)
        self.assertEqual(latest(self.engine,15,later)['status'],'available')
        with self.engine.connect() as conn:
            self.assertEqual(conn.scalar(select(func.count()).select_from(bars)),3*sum(map(len,due(later))))
            self.assertEqual(conn.scalar(select(func.count()).select_from(scans)),3)

    def test_two_percent_and_duplicate(self):
        symbols = [f'X{i}' for i in range(50)]
        self.api.drop = (symbols[0],due(NOW)[-1][-1])
        self.ingest(symbols=symbols)
        result = latest(self.engine,15,NOW)
        self.assertEqual(result['status'],'partial')
        self.assertEqual(result['missing'],['X0'])
        class Duplicate(Feed):
            def bars(self,*args,**kwargs):
                yield from super().bars(*args,**kwargs)
                yield from super().bars(*args,**kwargs)
        with self.assertRaises(DataError): fetch(Duplicate(),SYMS,due(NOW)[-1])

    def test_same_slot_reference_excludes_current_and_zero_sd(self):
        from app.intraday.market import summarize
        from statistics import mean, pstdev
        slots, history = window(due(NOW),15)
        groups = prior_groups(slots,history)
        self.assertEqual(len(groups),20)
        rows = {}
        for symbol in SYMS:
            for i, group in enumerate(groups+[slots],1):
                rows[symbol,group[0]] = dict(o=10,h=12,l=9,c=11,v=i if symbol!='MSFT' else 11)
        del rows['NVDA',groups[0][0]]
        result = summarize(SYMS,slots,history,rows)
        self.assertEqual(result['unscored'],['MSFT','NVDA'])
        self.assertAlmostEqual(result['rows'][0]['z'],(21-mean(range(1,21)))/pstdev(range(1,21)))

    def test_close_reconciliation_can_run_without_a_new_bar(self):
        close = NOW.replace(hour=21,minute=16)
        self.ingest(close)
        self.assertNotEqual(latest(self.engine,15,close)['daily']['date'],'2026-12-23')
        self.api.calls.clear()
        check = close+timedelta(minutes=14)
        self.assertEqual(self.ingest(check),0)
        self.assertEqual([c[2] for c in self.api.calls],['1Day'])
        self.assertEqual(latest(self.engine,15,check)['daily']['date'],'2026-12-23')

    def test_invalid_prices(self):
        self.api.invalid = True
        with self.assertRaises(ValueError): self.ingest()
        self.assertIsNone(latest(self.engine,15,NOW))

    def test_private_route(self):
        from fastapi.testclient import TestClient
        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        path = '/scanner/sp500/intraday'
        headers = {'Authorization':'Bearer '+'a'*32}
        with patch.dict(os.environ,QS_SP500_PRIVATE_TOKEN='a'*32), patch(
                'app.intraday.reader.reader',return_value=self.engine):
            self.assertEqual(client.get(path).status_code,401)
            self.assertEqual(client.get(path+'?minutes=1',headers=headers).status_code,422)
            self.assertEqual(client.get(path,headers=headers).status_code,503)
            self.ingest()
            response = client.get(path,headers=headers)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'private, no-store')
            self.assertEqual(len(response.json()['rows']),3)
