"""Run only against the disposable CI DB. Exercises legacy -> new schema and API."""
import os
import sys
from pathlib import Path
from datetime import datetime, timezone
from unittest.mock import patch
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'pipeline'))
from safety import guard
from app.schema_check import assert_runtime_schema

engine = create_engine(os.environ['DATABASE_URL'].replace('postgresql://', 'postgresql+psycopg://', 1))
guard(engine)
cfg = Config(str(ROOT / 'alembic.ini'))
cfg.set_main_option('script_location', str(ROOT / 'alembic'))


def stocks():
    with engine.connect() as conn:
        return conn.execute(text('SELECT to_jsonb(s)::text FROM stocks s ORDER BY id')).scalars().all()


if sys.argv[1] == 'prepare':
    assert inspect(engine).get_table_names() == [], 'Refuse a nonempty test DB'
    command.upgrade(cfg, '202605150001')
    # Recreate legacy registry shape without invoking the production seed script.
    symbols = ['AAPL', 'MSFT', 'NVDA'] + [f'LEGACY{i}' for i in range(12)]
    with engine.begin() as conn:
        for symbol in symbols:
            conn.execute(text("INSERT INTO stocks(ticker,name,market,sector) VALUES (:ticker,:name,'NASDAQ','original')"),
                         {'ticker': symbol, 'name': 'Original ' + symbol})
    original = stocks()
    assert len(original) == 15
    command.upgrade(cfg, 'head')
    command.upgrade(cfg, 'head')
    assert stocks() == original, 'Migration changed legacy rows'
    assert_runtime_schema(engine)
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE daily_prices RENAME COLUMN adjusted_close TO missing_adjusted'))
    try:
        assert_runtime_schema(engine)
    except RuntimeError as exc:
        assert 'SCHEMA_MISMATCH' in str(exc)
    else:
        raise AssertionError('Pipeline storage drift was accepted')
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE daily_prices RENAME COLUMN missing_adjusted TO adjusted_close'))
    print('PASS: 15 legacy stock rows preserved byte-for-byte through repeated upgrade; physical drift rejected')
elif sys.argv[1] == 'api':
    from app.main import app
    from app.database import get_db
    from sqlalchemy.orm import Session
    def db():
        with Session(engine) as session:
            yield session
    app.dependency_overrides[get_db] = db
    # Frozen fixture instant; source override exists only in this test process.
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 14, 22, tzinfo=timezone.utc)
    try:
        with patch('app.main.engine', engine), patch('app.routers.compat.datetime', Clock):
            with TestClient(app) as client:
                for method in ('post', 'put', 'patch', 'delete'):
                    assert client.request(method.upper(), '/api/stocks', json={}).status_code == 405
                with patch.dict(os.environ, {'QS_PUBLIC_PRICE_SOURCE': ''}):
                    assert client.get('/stocks/NVDA').status_code == 503
                # Explicit test-only fixture allowlist to verify response/storage mapping.
                with patch.dict(os.environ, {'QS_PUBLIC_PRICE_SOURCE': 'fixture_history'}):
                    assert client.get('/stocks/NVDA').status_code == 503
                with engine.begin() as conn:
                    conn.execute(text("UPDATE daily_prices SET source='ci_verified' WHERE source='fixture_history' AND ticker='NVDA'"))
                try:
                    with patch.dict(os.environ, {'QS_PUBLIC_PRICE_SOURCE': 'ci_verified'}):
                        response = client.get('/stocks/NVDA?period=2y')
                        assert response.status_code == 200, response.text
                        data = response.json()['data']
                        assert data['price'] == 11 and data['source'] == 'ci_verified'
                        assert data['sessionDate'] == '2026-12-14'
                        assert data['priceType'] == 'unadjusted_daily_close'
                        assert len(data['chartData']) > 480
                        assert data['changePercent'] is None
                finally:
                    with engine.begin() as conn:
                        conn.execute(text("UPDATE daily_prices SET source='fixture_history' WHERE source='ci_verified'"))
    finally:
        app.dependency_overrides.clear()
    assert len(stocks()) == 15
    print('PASS: API matches stored fixture price/date/source, public writes denied, no source defaults')
else:
    raise ValueError('Unknown stage')
engine.dispose()
