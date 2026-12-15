"""Public endpoints never synthesize market data.

Publication is opt-in per source. Pipeline research/fixture rows are not public
unless the operator configures a licensed publication source explicitly.
"""
import math
import os
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Stock
from app.schemas import ApiResponse

router = APIRouter(tags=['frontend-compat'])
MESSAGE = '검증된 데이터가 아직 없습니다. 샘플 데이터는 표시하지 않습니다.'
THEME_KEYS = {'undervalued_growth', 'growth_momentum', 'safe_growth', 'deep_value',
              'high_roe', 'breakout', 'bugatti', 'dividend', 'dividend_aristocrat'}


def _api_response(payload):
    return ApiResponse(data=payload, timestamp=datetime.now(timezone.utc).isoformat()).model_dump()


def _unavailable():
    raise HTTPException(503, detail={'code': 'DATA_UNAVAILABLE', 'message': MESSAGE})


@router.get('/market/banner')
def market_banner():
    # No authoritative index/FX storage exists yet.
    return _api_response(dict(indices=[], exchangeRates=[], lastUpdated=None,
                              dataStatus='unavailable', message=MESSAGE))


@router.get('/market/calendar')
def market_calendar(days: int = Query(default=10, ge=1, le=60)):
    # Legacy calendar rows have no source provenance. Never publish seeded
    # events or invent earnings/FOMC dates to pad a sidebar.
    return _api_response([])


@router.get('/theme/{theme_key}')
def theme(theme_key: str):
    if theme_key not in THEME_KEYS:
        raise HTTPException(404, detail='Unknown theme')
    # Existing theme snapshots are portfolio seeds; the ingestion pipeline only
    # supplies prices, not verified fundamentals or screening eligibility.
    return _api_response(dict(theme=theme_key, stocks=[], totalCount=0,
                              filteredCount=0, lastUpdated=None,
                              dataStatus='unavailable', message=MESSAGE))


def _instant(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if value.tzinfo is None:
        # SQLite discards timezone information; PostgreSQL preserves it.
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _history(db, ticker, days, now):
    source = os.environ.get('QS_PUBLIC_PRICE_SOURCE', '').strip()
    if not source or source.startswith(('fixture', 'portfolio', 'sample')):
        _unavailable()
    bind = db.connection()
    if not inspect(bind).has_table('daily_prices'):
        _unavailable()
    prices = Table('daily_prices', MetaData(), autoload_with=bind)
    rows = db.execute(select(prices).where(
        prices.c.ticker == ticker, prices.c.source == source,
        prices.c.session_date >= now.date() - timedelta(days=days),
        prices.c.session_date <= now.date(),
        prices.c.observed_at <= now, prices.c.fetched_at <= now,
    ).order_by(prices.c.session_date)).mappings().all()
    result = []
    for row in rows:
        values = [float(row[k]) for k in ('open', 'high', 'low', 'close', 'volume')]
        o, h, l, c, v = values
        observed, fetched = _instant(row['observed_at']), _instant(row['fetched_at'])
        session = row['session_date']
        if isinstance(session, str):
            session = date.fromisoformat(session)
        if (not all(math.isfinite(x) for x in values) or min(o,h,l,c) <= 0
            or not l <= min(o,c) <= max(o,c) <= h or v <= 0 or v != int(v)
            or observed > fetched or observed > now or fetched > now
            or observed.astimezone(ZoneInfo('America/New_York')).date() != session):
            _unavailable()
        result.append(dict(date=session.isoformat(), open=o, high=h, low=l,
                           close=c, volume=int(v), observedAt=observed.isoformat(),
                           fetchedAt=fetched.isoformat(), source=source))
    if not result:
        _unavailable()
    return result


@router.get('/stocks/{ticker}')
def stock_detail(ticker: str,
                 period: Literal['1mo','3mo','6mo','1y','2y'] = '1y',
                 db: Session = Depends(get_db)):
    symbol = ticker.strip().upper()
    stock = db.scalar(select(Stock).where(Stock.ticker == symbol))
    if stock is None or stock.market not in {'NASDAQ', 'NYSE', 'AMEX'}:
        raise HTTPException(404, detail='Unknown supported US stock')
    now = datetime.now(timezone.utc)
    days = {'1mo':31, '3mo':93, '6mo':186, '1y':366, '2y':732}[period]
    chart = _history(db, symbol, days, now)
    last = chart[-1]
    # Raw close changes across a split/dividend can be misleading. Do not infer
    # percent changes or indicators until corporate-action handling is wired.
    return _api_response(dict(ticker=symbol, name=stock.name, sector=stock.sector,
        industry=None, currency='USD', price=last['close'], change=None,
        changePercent=None, marketCap=None, volume=last['volume'], riskScore=None,
        themeScore=None, chartData=chart,
        financials=dict(revenue=[], operatingIncome=[], netIncome=[], eps=[]),
        source=last['source'], lastUpdated=last['observedAt'],
        sessionDate=last['date'], priceType='unadjusted_daily_close',
        dataStatus='historical', message='수집된 일봉 종가입니다. 실시간 시세가 아닙니다.',
        description='재무지표·투자점수·예측은 검증된 데이터가 없어 제공하지 않습니다.'))


@router.get('/analysis/{ticker}/technical')
def technical_analysis(ticker: str, period: str = '1y'):
    _unavailable()


@router.get('/analysis/{ticker}/forecast')
def forecast_analysis(ticker: str, model: str = 'both', days: int = Query(default=7, ge=1, le=30)):
    _unavailable()
