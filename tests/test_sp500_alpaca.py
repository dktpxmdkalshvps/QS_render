import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException
from app.alpaca_data import AlpacaData, DataError
from app.sp500_collect import build_snapshot, sessions_at, safe_query_end
from app.sp500_scanner import read_scan
from app.routers.sp500 import authorize


class FakeData:
    def bars(self, symbols, start, end, adjustment):
        days = []
        day = datetime(2025,1,1,tzinfo=timezone.utc)
        while len(days)<280:
            if day.weekday()<5: days.append(day)
            day += timedelta(days=1)
        yield {s:[dict(t=d.strftime('%Y-%m-%dT14:30:00Z'),o=100+i,h=102+i,l=99+i,c=101+i,
                        v=1000000+i*1000+(i%3)*500) for i,d in enumerate(days)] for s in symbols}


class AlpacaTests(unittest.TestCase):
    def test_sip_delay_and_exchange_calendar(self):
        # NYSE early close, Thanksgiving Friday, 13:00 ET = 18:00 UTC.
        before = datetime(2025,11,28,18,19,tzinfo=timezone.utc)
        ready = datetime(2025,11,28,18,20,tzinfo=timezone.utc)
        self.assertEqual(sessions_at(before)[-1], '2025-11-26')
        self.assertEqual(sessions_at(ready)[-1], '2025-11-28')
        self.assertLessEqual(safe_query_end('2025-11-28',ready), ready-timedelta(minutes=15))
        self.assertEqual(sessions_at(datetime(2025,11,29,22,tzinfo=timezone.utc))[-1], '2025-11-28')
        historical = safe_query_end('2025-11-26',ready)
        self.assertEqual(historical.isoformat(),'2025-11-26T23:59:59-05:00')
        with self.assertRaises(ValueError): sessions_at(datetime(2025,11,28))

    def test_fresh_timestamp_cannot_hide_missing_latest_session(self):
        import sqlite3
        day=datetime(2025,1,1,tzinfo=timezone.utc); days=[]
        while len(days)<280:
            if day.weekday()<5: days.append(day.date().isoformat())
            day+=timedelta(days=1)
        roster={'source':'test','observedAt':'test','members':[{'ticker':s,'name':s} for s in ['A','B']]}
        now=datetime.now(timezone.utc)
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'scan.sqlite3'
            build_snapshot(FakeData(),roster,days,path)
            now=datetime.now(timezone.utc)
            with patch('app.sp500_scanner.sessions_at',return_value=[days[-1]]):
                self.assertEqual(read_scan(path,now=now)['dataStatus'],'available')
                with sqlite3.connect(path) as db:
                    db.execute('DELETE FROM bars WHERE day=?',(days[-1],))
                result=read_scan(path,now=now)
                self.assertEqual(result['dataStatus'],'stale')
                self.assertEqual(result['freshnessReason'],'missing_latest_session')
                self.assertEqual(result['latestSession'],days[-2])
            with patch('app.sp500_scanner.sessions_at',return_value=['2099-01-01']):
                self.assertEqual(read_scan(path,now=now)['freshnessReason'],'missing_latest_session')

    def test_auth_fails_closed(self):
        with patch.dict(os.environ, {'QS_SP500_PRIVATE_TOKEN':''}):
            with self.assertRaises(HTTPException) as ctx: authorize('Bearer anything')
            self.assertEqual(ctx.exception.status_code,503)
        with patch.dict(os.environ, {'QS_SP500_PRIVATE_TOKEN':'a'*32}):
            with self.assertRaises(HTTPException): authorize('Bearer wrong')
            authorize('Bearer '+'a'*32)

    def test_private_http_route(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.routers.sp500 import router
        app=FastAPI(); app.include_router(router)
        with patch.dict(os.environ, {'QS_SP500_PRIVATE_TOKEN':'a'*32}), \
             patch('app.routers.sp500.read_scan',return_value={'universe':'S&P 500'}):
            client=TestClient(app)
            self.assertEqual(client.get('/scanner/sp500').status_code,401)
            response=client.get('/scanner/sp500',headers={'Authorization':'Bearer '+'a'*32})
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.headers['cache-control'],'private, no-store')

    def test_pagination_and_repeat_guard(self):
        with patch.dict(os.environ, {'ALPACA_API_KEY':'test','ALPACA_SECRET_KEY':'test'}):
            api=AlpacaData()
            with patch.object(api,'page',side_effect=[{'bars':{'A':[]},'next_page_token':'p'},
                                                       {'bars':{'B':[]},'next_page_token':None}]) as page:
                self.assertEqual(len(list(api.bars(['A','B'],'a','b','raw'))),2)
                self.assertEqual(page.call_args.args[0]['page_token'],'p')
            with patch.object(api,'page',return_value={'bars':{},'next_page_token':'p'}):
                with self.assertRaises(DataError): list(api.bars(['A'],'a','b','raw'))

    def test_matrix_hit_rate_uses_only_matured_net_returns(self):
        import sqlite3
        day=datetime(2025,1,1,tzinfo=timezone.utc); days=[]
        while len(days)<280:
            if day.weekday()<5: days.append(day.date().isoformat())
            day+=timedelta(days=1)
        roster={'source':'test','observedAt':'test','members':[{'ticker':s,'name':s} for s in ['A','B']]}
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'scan.sqlite3'
            build_snapshot(FakeData(),roster,days,path)
            with sqlite3.connect(path) as db:
                db.execute('UPDATE features SET ret=NULL')
                db.execute('UPDATE features SET z=.5,adv=30000000,ret=CASE ticker WHEN "A" THEN .02 ELSE -.01 END WHERE day=?',(days[-10],))
                db.execute('UPDATE benchmark SET ret=0,n=2 WHERE day=?',(days[-10],))
            result=read_scan(path,z_min=0,adv_min=0,cost_bps=10)
            self.assertEqual(result['stats']['hitRatePct'],50)
            cell=result['matrix'][5]
            self.assertEqual(cell['matured'],2)
            self.assertEqual(cell['hitRatePct'],50)
            self.assertTrue(any(c['matured']==0 and c['hitRatePct'] is None for c in result['matrix']))

    def test_snapshot_scan_and_atomic_failure(self):
        day=datetime(2025,1,1,tzinfo=timezone.utc); days=[]
        while len(days)<280:
            if day.weekday()<5: days.append(day.date().isoformat())
            day+=timedelta(days=1)
        roster={'source':'test','observedAt':'test','members':[{'ticker':s,'name':s} for s in ['A','B']]}
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'scan.sqlite3'
            build_snapshot(FakeData(),roster,days,path)
            result=read_scan(path,z_min=-5,adv_min=0)
            self.assertEqual(result['expectedCount'],2)
            self.assertEqual(result['evaluatedCount'],2)
            self.assertEqual(len(result['rows']),2)
            self.assertIsNone(result['rows'][0]['excess5NetPct'])
            self.assertGreater(result['stats']['matured'],0)
            original=path.read_bytes()
            with patch.object(FakeData,'bars',side_effect=DataError('failed')):
                with self.assertRaises(DataError): build_snapshot(FakeData(),roster,days,path)
            self.assertEqual(path.read_bytes(),original)

if __name__=='__main__': unittest.main()
