"""Synthetic boundary tests are never published as market data."""
import os
os.environ.setdefault('DATABASE_URL','sqlite://')
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'backend' if (ROOT/'backend').is_dir() else ROOT))
import unittest
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import Session
from app.database import Base
from app.models import Stock, ThemeSnapshot
from app.theme_screen import SOURCE, KEYS, evaluate, theme_response
from app.theme_ingest import persist, provider_peg
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.main import app
from app.database import get_db


def metrics():
    return dict(price=100, marketCap=1e10, equity=1e9, peg=.5, revenueGrowth=20,
        profitGrowthAccelerating=1, fiveYearProfitGrowth=1, debtToEquity=20,
        pbr=.8, netCash=1e8, roe=20, per=10, crossedMa200=1, ma50=110, ma200=100,
        operatingMargin=40, verifiedMarketLeadership=1, dividendYield=5,
        stableFcf=1, dividendIncreaseYears=10, volume=10000)


class RuleTests(unittest.TestCase):
    def test_provider_peg_field_fallback_without_inventing_growth(self):
        self.assertEqual(provider_peg({'trailingPegRatio':None,'pegRatio':.15}),.15)
        self.assertEqual(provider_peg({'trailingPegRatio':.8,'pegRatio':.15}),.8)
        self.assertEqual(provider_peg({'trailingPegRatio':-1,'pegRatio':.15}),-1)
        self.assertIsNone(provider_peg({}))
    def test_all_nine_have_positive_and_missing_controls(self):
        for key in KEYS:
            with self.subTest(key=key):
                self.assertEqual(evaluate(key, metrics())['status'],'pass')
                self.assertEqual(evaluate(key, {})['status'],'unknown')

    def test_boundaries_and_nonpositive_ratios(self):
        for key,field,value in [('high_roe','per',-1),('high_roe','roe',15),
            ('deep_value','pbr',0),('undervalued_growth','peg',0),
            ('dividend','dividendYield',4),('safe_growth','debtToEquity',50),
            ('breakout','ma50',99),('dividend_aristocrat','dividendIncreaseYears',9)]:
            m=metrics();m[field]=value
            self.assertEqual(evaluate(key,m)['status'],'fail')

    def test_high_margin_rule_needs_no_market_leadership_claim(self):
        m=metrics();del m['verifiedMarketLeadership']
        self.assertEqual(evaluate('bugatti',m)['status'],'pass')
        m['operatingMargin']=30
        self.assertEqual(evaluate('bugatti',m)['status'],'fail')

    def test_nan_and_boolean_are_not_valid_metrics(self):
        for bad in (float('nan'),float('inf'),True,'20'):
            m=metrics();m['roe']=bad
            self.assertEqual(evaluate('high_roe',m)['status'],'unknown')


class StoredThemeTests(unittest.TestCase):
    def setUp(self):
        self.now=datetime.now(timezone.utc).replace(microsecond=0)
        self.engine=create_engine('sqlite://')
        Base.metadata.create_all(self.engine)
        self.db=Session(self.engine)
        self.db.add(Stock(ticker='AAPL', name='Apple', market='NASDAQ', sector='Technology'))
        self.db.add(ThemeSnapshot(theme_key='high_roe', theme_name='seed', ticker='AAPL', source='portfolio_seed', payload={'fake':True}))
        self.db.commit()
        self.record={'metrics':metrics(),'source':SOURCE,'fetchedAt':self.now.isoformat(),'sessionDate':self.now.date().isoformat()}

    def tearDown(self):
        self.db.close();self.engine.dispose()

    def test_seed_is_never_promoted_and_source_is_opt_in(self):
        self.assertEqual(theme_response(self.db,'high_roe',self.now,SOURCE)['stocks'],[])
        persist(self.db,{'AAPL':self.record},self.now)
        self.assertEqual(theme_response(self.db,'high_roe',self.now,'')['stocks'],[])

    def test_ingest_all_nine_preserves_existing_and_replay_deduplicates(self):
        self.assertTrue(persist(self.db,{'AAPL':self.record},self.now))
        self.assertFalse(persist(self.db,{'AAPL':self.record},self.now))
        self.assertEqual(self.db.scalar(select(func.count()).select_from(ThemeSnapshot)),10)
        for key in KEYS:
            data=theme_response(self.db,key,self.now,SOURCE)
            self.assertEqual([s['ticker'] for s in data['stocks']],['AAPL'])
            self.assertEqual(data['dataStatus'],'historical')
            self.assertIsNone(data['stocks'][0]['riskScore'])

    def test_new_unknown_does_not_resurrect_old_pass(self):
        persist(self.db,{'AAPL':self.record},self.now)
        later=self.now+timedelta(seconds=10)
        self.record['metrics']={};self.record['fetchedAt']=later.isoformat()
        persist(self.db,{'AAPL':self.record},later)
        result=theme_response(self.db,'high_roe',later,SOURCE)
        self.assertEqual(result['stocks'],[])
        self.assertEqual(result['missingCount'],1)
        self.assertEqual(result['dataStatus'],'unavailable')

    def test_zero_pass_is_successful_evaluation_not_missing(self):
        self.record['metrics']['per']=100
        persist(self.db,{'AAPL':self.record},self.now)
        result=theme_response(self.db,'high_roe',self.now,SOURCE)
        self.assertEqual(result['stocks'],[])
        self.assertEqual(result['evaluatedCount'],1)
        self.assertEqual(result['missingCount'],0)
        self.assertEqual(result['dataStatus'],'historical')

    def test_expired_future_or_wrong_version_never_served(self):
        persist(self.db,{'AAPL':self.record},self.now)
        for instant in (self.now-timedelta(seconds=1),self.now+timedelta(hours=73)):
            self.assertEqual(theme_response(self.db,'high_roe',instant,SOURCE)['stocks'],[])
        for row in self.db.scalars(select(ThemeSnapshot).where(ThemeSnapshot.source==SOURCE)):
            row.payload={**row.payload,'version':999}
        self.db.commit()
        self.assertEqual(theme_response(self.db,'high_roe',self.now,SOURCE)['stocks'],[])

    def test_unregistered_ticker_and_future_collection_rejected(self):
        with self.assertRaises(ValueError):persist(self.db,{'BAD':self.record},self.now)
        self.record['fetchedAt']=(self.now+timedelta(minutes=1)).isoformat()
        with self.assertRaises(ValueError):persist(self.db,{'AAPL':self.record},self.now)

    def test_all_nine_http_routes_serve_stored_real_source_contract(self):
        from sqlalchemy.pool import StaticPool
        engine=create_engine('sqlite://',poolclass=StaticPool,connect_args={'check_same_thread':False})
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            db.add(Stock(ticker='AAPL',name='Apple',market='NASDAQ'));db.commit()
            persist(db,{'AAPL':self.record},self.now)
        def override():
            with Session(engine) as db:yield db
        app.dependency_overrides[get_db]=override
        try:
            with patch.dict(os.environ,{'QS_PUBLIC_THEME_SOURCE':SOURCE}):
                client=TestClient(app)
                for key in KEYS:
                    response=client.get('/theme/'+key)
                    self.assertEqual(response.status_code,200)
                    self.assertEqual(response.json()['data']['totalCount'],1)
                self.assertEqual(client.post('/theme/high_roe').status_code,405)
        finally:
            app.dependency_overrides.clear();engine.dispose()


if __name__=='__main__':unittest.main()
