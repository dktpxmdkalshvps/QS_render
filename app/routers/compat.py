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
from app.market_data import get_market_db

router = APIRouter(tags=['frontend-compat'])
MESSAGE = '검증된 데이터가 아직 없습니다. 샘플 데이터는 표시하지 않습니다.'
THEME_KEYS = {'undervalued_growth', 'growth_momentum', 'safe_growth', 'deep_value',
              'high_roe', 'breakout', 'bugatti', 'dividend', 'dividend_aristocrat'}


def _api_response(payload):
    return ApiResponse(data=payload, timestamp=datetime.now(timezone.utc).isoformat()).model_dump()


def _unavailable():
    raise HTTPException(503, detail={'code': 'DATA_UNAVAILABLE', 'message': MESSAGE})


@router.get('/market/banner')
def market_banner(db: Session = Depends(get_market_db)):
    from app.market_data import published_market
    return _api_response(published_market(db,datetime.now(timezone.utc)))


@router.get('/market/calendar')
def market_calendar(days: int = Query(default=10, ge=1, le=60)):
    from app.theme_screen import SOURCE
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip()!=SOURCE:return _api_response([])
    from app.market_data import calendar_events
    return _api_response(calendar_events(datetime.now(ZoneInfo('America/New_York')).date(),days))


@router.get('/theme/{theme_key}')
def theme(theme_key: str, db: Session = Depends(get_db)):
    if theme_key not in THEME_KEYS:
        raise HTTPException(404, detail='Unknown theme')
    from app.theme_screen import theme_response
    return _api_response(theme_response(db, theme_key, datetime.now(timezone.utc),
                         os.environ.get('QS_PUBLIC_THEME_SOURCE', '').strip()))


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
    # Current reviewed snapshots include a complete adjusted history. Preserve
    # the prior licensed-price path if no theme source has been selected.
    if os.environ.get('QS_PUBLIC_THEME_SOURCE','').strip():
        from app.stock_data import load,period_rows
        from app.price_analysis import indicators
        stock,payload,stamp=load(db,symbol,now)
        all_points=indicators(payload['history'])
        chart=period_rows(all_points,period)
        last,previous=all_points[-1],all_points[-2]
        m=payload['metrics']
        return _api_response(dict(ticker=symbol,name=stock.name,sector=stock.sector,
            industry=payload.get('industry'),currency='USD',price=last['close'],
            change=last['close']-previous['close'],changePercent=(last['close']/previous['close']-1)*100,
            marketCap=m.get('marketCap'),volume=last['volume'],riskScore=None,themeScore=None,
            **{k:m.get(k) for k in ('per','peg','pbr','roe','revenueGrowth','operatingMargin','debtToEquity','dividendYield')},
            chartData=chart,financials=payload.get('financials',dict(revenue=[],operatingIncome=[],netIncome=[],eps=[])),
            source='Yahoo Finance current revised daily history',lastUpdated=stamp.isoformat(),
            sessionDate=last['date'],priceType=payload.get('priceType'),dataStatus='historical',
            message='수집된 일봉 기준입니다. 수정주가는 최근 종가에 맞춰 환산했으며 실시간 시세가 아닙니다.',
            description='이동평균·기술지표·예측은 같은 저장 가격 이력에서 계산합니다.'))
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
def technical_analysis(ticker: str, period: Literal['1mo','3mo','6mo','1y','2y'] = '1y', db: Session = Depends(get_db)):
    from app.stock_data import load,period_rows
    from app.price_analysis import indicators,trading_signal
    stock,payload,stamp=load(db,ticker,datetime.now(timezone.utc))
    points=indicators(payload['history'])
    return _api_response(dict(ticker=stock.ticker,period=period,data=period_rows(points,period),
        signal=trading_signal(points[-1]),lastUpdated=stamp.isoformat(),
        source='stored Yahoo adjusted daily history',priceType=payload.get('priceType'),
        message='가격 기반 규칙 신호입니다. 매매 수익성 검증이나 매수·매도 권고가 아닙니다.'))


@router.get('/analysis/{ticker}/forecast')
def forecast_analysis(ticker: str, model: Literal['both','arima','drift'] = 'both', days: int = Query(default=7, ge=1, le=30), db: Session = Depends(get_db)):
    from app.stock_data import load,unavailable
    from app.price_analysis import forecast
    stock,payload,stamp=load(db,ticker,datetime.now(timezone.utc))
    try:
        result=forecast(stock.ticker,payload['history'],days,model)
    except (ValueError,OverflowError):
        unavailable('해당 가격 이력으로 안정적인 예측을 계산할 수 없습니다.')
    return _api_response({**result,'lastUpdated':stamp.isoformat(),'source':'stored Yahoo adjusted daily history'})

