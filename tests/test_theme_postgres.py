"""Run only against the disposable PostgreSQL CI service."""
import os
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend' if (ROOT/'backend').is_dir() else ROOT))
import unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import Session
from app.database import Base
from app.models import Stock,ThemeSnapshot
from app.theme_ingest import persist
from app.theme_screen import SOURCE,KEYS,theme_response


@unittest.skipUnless(os.environ.get('QS_TEST_POSTGRES_URL'),'disposable CI PostgreSQL not configured')
class ThemePostgresTests(unittest.TestCase):
    def test_actual_json_timestamp_and_append_semantics(self):
        engine=create_engine(os.environ['QS_TEST_POSTGRES_URL'])
        if engine.url.host!='127.0.0.1' or engine.url.database!='qs_theme_ci' or engine.url.username!='qs_ci':
            self.fail('Refusing non-disposable database')
        Base.metadata.create_all(engine)
        now=datetime.now(timezone.utc)
        with Session(engine) as db:
            db.add(Stock(ticker='CI',name='Synthetic boundary test',market='NYSE'));db.commit()
            record={'source':SOURCE,'fetchedAt':now.isoformat(),'metrics':{
                'price':100,'marketCap':1e10,'equity':1e9,'per':10,'roe':20,'operatingMargin':40}}
            record['history']=[dict(date=(now.date()-timedelta(days=300-i)).isoformat(),
                open=100.,high=101.,low=99.,close=100.,volume=1000) for i in range(300)]
            record['sessionDate']=record['history'][-1]['date']
            record['marketData']={'indices':[],'exchangeRates':[],'lastUpdated':now.isoformat(),'source':'synthetic-ci-only'}
            self.assertTrue(persist(db,{'CI':record},now))
            self.assertFalse(persist(db,{'CI':record},now))
            self.assertEqual(db.scalar(select(func.count()).select_from(ThemeSnapshot)),9)
            for key in ('high_roe','bugatti'):
                result=theme_response(db,key,now,SOURCE)
                self.assertEqual(result['totalCount'],1)
                self.assertEqual(result['missingCount'],0)
                self.assertEqual(result['dataStatus'],'historical')
            self.assertEqual(theme_response(db,'growth_momentum',now,SOURCE)['missingCount'],1)
            from app.stock_data import load
            with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':SOURCE}):
                _,payload,_=load(db,'CI',now)
                self.assertEqual(len(payload['history']),300)
                self.assertEqual(payload['history'][-1]['close'],100.)
                from app.market_data import published_market
                self.assertEqual(published_market(db,now)['source'],'synthetic-ci-only')
            rows=db.scalars(select(ThemeSnapshot)).all()
            self.assertEqual(sum('history' in row.payload for row in rows),1)
        engine.dispose()


@unittest.skipUnless(os.environ.get('QS_TEST_POSTGRES_URL'), 'disposable CI PostgreSQL not configured')
class IntradayPostgresTests(unittest.TestCase):
    def test_intraday_upsert_and_reader(self):
        from app.intraday.store import metadata, engine_for, bars
        from app.intraday.reader import latest
        from app.intraday.market import due, STEP
        from app.intraday.worker import run
        from test_intraday import Feed, NOW, SYMS
        engine = engine_for(os.environ['QS_TEST_POSTGRES_URL'])
        self.assertEqual((engine.url.host, engine.url.database, engine.url.username),
                         ('127.0.0.1','qs_theme_ci','qs_ci'))
        metadata.create_all(engine)
        metadata.create_all(engine)
        with engine.connect() as conn:
            api = Feed()
            self.assertGreater(run(conn, api, SYMS, NOW), 0)
            self.assertEqual(run(conn, api, SYMS, NOW), 0)
            self.assertEqual(run(conn, api, SYMS, NOW+STEP), 6)
            self.assertEqual(conn.scalar(select(func.count()).select_from(bars)),
                             len(SYMS)*sum(map(len, due(NOW+STEP))))
        self.assertEqual(latest(engine,15,NOW+STEP)['status'],'available')
        self.assertEqual(len(latest(engine,60,NOW+STEP)['rows']),3)
        engine.dispose()


if __name__=='__main__':unittest.main()
