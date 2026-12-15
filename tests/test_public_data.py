"""Public API must not promote fixture/seed values to market data."""
import os
os.environ['DATABASE_URL'] = 'sqlite://'
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.database import Base, get_db
from app.main import app
from app.models import Stock


class PublicDataTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread':False})
        Base.metadata.create_all(self.engine)
        with self.engine.begin() as conn:
            conn.execute(text('''CREATE TABLE daily_prices(ticker TEXT,session_date DATE,
                open NUMERIC,high NUMERIC,low NUMERIC,close NUMERIC,volume BIGINT,
                observed_at DATETIME,fetched_at DATETIME,source TEXT)'''))
        with Session(self.engine) as db:
            db.add_all([Stock(ticker='AAPL', name='Apple',market='NASDAQ'),
                        Stock(ticker='005930',name='Samsung',market='KRX')])
            db.commit()
        def db_override():
            with Session(self.engine) as db:
                yield db
        app.dependency_overrides[get_db] = db_override
        self.client = TestClient(app)
        self.env = patch.dict(os.environ, {'QS_PUBLIC_PRICE_SOURCE':'licensed_test_feed'})
        self.env.start()

    def tearDown(self):
        app.dependency_overrides.clear()
        self.env.stop()
        self.engine.dispose()

    def insert(self, source='licensed_test_feed', future=False, invalid=False):
        observed = datetime.now(timezone.utc) - timedelta(days=5)
        observed = observed.replace(hour=21,minute=0,second=0,microsecond=0)
        if future:
            observed += timedelta(days=20)
        with self.engine.begin() as conn:
            conn.execute(text('''INSERT INTO daily_prices VALUES
              ('AAPL',:day,100,110,90,:close,1234,:observed,:fetched,:source)'''),
              dict(day=observed.date(),close=120 if invalid else 105,
                   observed=observed,fetched=observed+timedelta(minutes=20),source=source))
        return observed

    def test_no_fake_banner_or_calendar(self):
        banner = self.client.get('/market/banner').json()['data']
        self.assertEqual(banner['indices'], [])
        self.assertEqual(banner['exchangeRates'], [])
        self.assertIsNone(banner['lastUpdated'])
        self.assertEqual(self.client.get('/market/calendar').json()['data'], [])

    def test_no_fake_theme_or_score(self):
        data = self.client.get('/theme/growth_momentum').json()['data']
        self.assertEqual(data['stocks'], [])
        self.assertEqual(data['dataStatus'], 'unavailable')
        self.assertIsNone(data['lastUpdated'])
        self.assertEqual(self.client.get('/theme/momentum').status_code,404)

    def test_missing_prices_returns_unavailable(self):
        self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)

    def test_no_source_configured(self):
        self.insert()
        with patch.dict(os.environ,{'QS_PUBLIC_PRICE_SOURCE':''}):
            self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)

    def test_seed_fixture_and_other_sources_excluded(self):
        for source in ('portfolio_seed','fixture_history','yahoo_history_research'):
            self.insert(source)
        self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)
        with patch.dict(os.environ,{'QS_PUBLIC_PRICE_SOURCE':'fixture_history'}):
            self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)

    def test_real_stored_price_and_original_timestamp(self):
        observed = self.insert()
        r = self.client.get('/stocks/aapl?period=1mo')
        self.assertEqual(r.status_code,200,r.text)
        data = r.json()['data']
        self.assertEqual(data['price'],105)
        self.assertEqual(data['source'],'licensed_test_feed')
        self.assertEqual(datetime.fromisoformat(data['lastUpdated']),observed)
        self.assertEqual(data['sessionDate'],observed.date().isoformat())
        for name in ('changePercent','marketCap','themeScore','riskScore'):
            self.assertIsNone(data[name])
        self.assertEqual(data['financials']['revenue'],[])
        self.assertEqual(len(data['chartData']),1)

    def test_future_and_invalid_prices_not_served(self):
        self.insert(future=True)
        self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)
        self.insert(invalid=True)
        self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)

    def test_unsupported_market_and_period(self):
        self.assertEqual(self.client.get('/stocks/005930').status_code,404)
        self.assertEqual(self.client.get('/stocks/AAPL?period=invalid').status_code,422)

    def test_no_fake_forecast_or_technical_signal(self):
        for path in ('/analysis/AAPL/technical','/analysis/AAPL/forecast'):
            self.assertEqual(self.client.get(path).status_code,503)
        self.assertEqual(self.client.get('/analysis/AAPL/forecast?days=0').status_code,422)

    def test_old_schema_fails_explicitly(self):
        with self.engine.begin() as conn:
            conn.execute(text('DROP TABLE daily_prices'))
        self.assertEqual(self.client.get('/stocks/AAPL').status_code,503)

if __name__=='__main__': unittest.main()
