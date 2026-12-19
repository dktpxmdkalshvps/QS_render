"""Versioned theme rules. Missing evidence is unknown, never a pass."""
import math
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from app.models import Stock, ThemeSnapshot

SOURCE = 'yahoo_theme_v1'
KEYS = ('undervalued_growth', 'growth_momentum', 'safe_growth', 'deep_value',
        'high_roe', 'breakout', 'bugatti', 'dividend', 'dividend_aristocrat')


def number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def evaluate(key, metrics):
    """Return pass/fail/unknown plus missing fields. All required data must exist.

    Basic risk guard: price >=5 USD, capitalization >=300m USD, positive equity.
    It is a liquidity/solvency proxy, not bankruptcy probability or a guarantee.
    """
    rules = {
        'undervalued_growth': [('peg', lambda x: 0 < x < 1), ('revenueGrowth', lambda x: x > 15)],
        'growth_momentum': [('profitGrowthAccelerating', lambda x: x == 1)],
        'safe_growth': [('fiveYearProfitGrowth', lambda x: x == 1), ('debtToEquity', lambda x: 0 <= x < 50)],
        'deep_value': [('pbr', lambda x: 0 < x < 1), ('netCash', lambda x: x > 0)],
        'high_roe': [('roe', lambda x: x > 15), ('per', lambda x: 0 < x < 15)],
        'breakout': [('crossedMa200', lambda x: x == 1), ('ma50', lambda x: x > 0),
                     ('ma200', lambda x: x > 0)],
        # No numerical proxy silently substitutes for market dominance.
        'bugatti': [('operatingMargin', lambda x: x > 30), ('verifiedMarketLeadership', lambda x: x == 1)],
        'dividend': [('dividendYield', lambda x: x > 4), ('stableFcf', lambda x: x == 1)],
        # Preserve existing product's 10-year rule; UI explicitly calls this custom.
        'dividend_aristocrat': [('dividendIncreaseYears', lambda x: x >= 10)],
    }
    conditions = [('price', lambda x: x >= 5), ('marketCap', lambda x: x >= 300_000_000),
                  ('equity', lambda x: x > 0)] + rules[key]
    missing, failed = [], []
    for name, predicate in conditions:
        value = number(metrics.get(name))
        if value is None:
            missing.append(name)
        elif not predicate(value):
            failed.append(name)
    if key == 'breakout' and not any(k in missing for k in ('ma50', 'ma200')):
        if metrics['ma50'] <= metrics['ma200']:
            failed.append('maAlignment')
    # A known failed mandatory condition settles rejection even if another is absent.
    return {'status': 'fail' if failed else 'unknown' if missing else 'pass',
            'missing': missing, 'failed': failed}


def theme_response(db, key, now, source):
    empty = dict(theme=key, stocks=[], totalCount=0, filteredCount=0, lastUpdated=None,
                 dataStatus='unavailable', message='테마 실데이터 수집이 아직 완료되지 않았습니다.',
                 evaluatedCount=0, missingCount=0)
    if source != SOURCE:
        return empty
    # One atomic batch, never mix snapshots across fetches or revive old successes.
    latest = db.scalar(select(ThemeSnapshot).where(ThemeSnapshot.source == source,
        ThemeSnapshot.theme_key == key).order_by(ThemeSnapshot.created_at.desc(), ThemeSnapshot.id.desc()).limit(1))
    if latest is None:
        return empty
    stamp = latest.created_at.replace(tzinfo=timezone.utc) if latest.created_at.tzinfo is None else latest.created_at
    if not now-timedelta(hours=72) <= stamp <= now:
        return {**empty, 'message': '테마 수집 결과가 만료되었거나 시점이 올바르지 않습니다.'}
    batch = (latest.payload or {}).get('batch')
    if not batch:
        return empty
    rows = db.execute(select(ThemeSnapshot, Stock).join(Stock, ThemeSnapshot.ticker == Stock.ticker).where(
        ThemeSnapshot.source == source, ThemeSnapshot.theme_key == key,
        ThemeSnapshot.created_at == latest.created_at)).all()
    stocks, missing, evaluated = [], 0, 0
    for row, stock in rows:
        payload = row.payload or {}
        if payload.get('batch') != batch or payload.get('version') != 1:
            continue
        result = evaluate(key, payload.get('metrics', {}))
        if result['status'] == 'unknown':
            missing += 1
        else:
            evaluated += 1
        if result['status'] != 'pass':
            continue
        m = payload['metrics']
        stocks.append(dict(ticker=stock.ticker, name=stock.name, sector=stock.sector,
            industry=payload.get('industry'), source=source, lastUpdated=stamp.isoformat(),
            **{k: m.get(k) for k in ('price','marketCap','volume','per','peg','pbr','roe',
                'revenueGrowth','operatingMargin','debtToEquity','dividendYield','ma50','ma200')},
            change=None, changePercent=None, riskScore=None, themeScore=None))
    if not evaluated and not missing:
        return empty
    status = 'partial' if missing and evaluated else 'unavailable' if missing else 'historical'
    message = f'{evaluated}개 판정 완료 · {missing}개 자료 부족 · {len(stocks)}개 조건 충족. 실시간 시세가 아닙니다.'
    return dict(theme=key, stocks=sorted(stocks, key=lambda s:s['ticker']), totalCount=len(stocks),
                filteredCount=evaluated+missing, lastUpdated=stamp.isoformat(), dataStatus=status,
                evaluatedCount=evaluated, missingCount=missing, message=message)
