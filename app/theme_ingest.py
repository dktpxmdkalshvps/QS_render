"""Explicit offline collector. No startup writes or network inside HTTP requests.

Run from backend: python -m app.theme_ingest --symbols AAPL,MSFT,NVDA,KO --write
Without --write, reports coverage only. Writes append an atomic, complete batch.
"""
import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
import re
from sqlalchemy import select, text
from app.theme_screen import SOURCE, KEYS, evaluate, number


def provider_peg(info):
    trailing=number(info.get('trailingPegRatio'))
    return trailing if trailing is not None else number(info.get('pegRatio'))


def price_history(frame, completed):
    tail=frame.iloc[-1000:]
    if len(tail)<300 or list(tail.index.date)!=[d.date() for d in completed.index[-len(tail):]]:
        raise ValueError('300 complete consecutive exchange sessions required')
    if 'Adj Close' not in tail or tail['Adj Close'].isna().any():
        raise ValueError('Adjusted close missing; no synthetic repair')
    rebase=float(tail.iloc[-1].Close/tail.iloc[-1]['Adj Close'])
    output=[]
    for stamp,row in tail.iterrows():
        factor=float(row['Adj Close']/row.Close)*rebase
        values={k.lower():number(float(row[k])*factor) for k in ('Open','High','Low','Close')}
        volume=number(float(row.Volume))
        if any(v is None or v<=0 for v in values.values()) or volume is None or volume<0 or volume!=int(volume):
            raise ValueError('Invalid adjusted OHLCV')
        output.append({'date':stamp.date().isoformat(),**values,'volume':int(volume)})
    return output


def financial_series(frame, field):
    if field not in frame.index:return []
    values=frame.loc[field].sort_index().dropna()
    return [{'period':stamp.date().isoformat(),'value':float(value)} for stamp,value in values.items()
            if stamp.date()<=datetime.now(timezone.utc).date() and number(float(value)) is not None]


def sequence(frame, field, count, consecutive_days):
    if field not in frame.index:
        return None
    values = frame.loc[field].sort_index().dropna()
    today = datetime.now(timezone.utc).date()
    values = values[[stamp.date() <= today for stamp in values.index]]
    if len(values) < count:
        return None
    values = values.iloc[-count:]
    gaps = values.index.to_series().diff().dropna().dt.days
    lo, hi = consecutive_days
    # Annual financials older than 18 months / quarterly older than 7 months
    # cannot be silently treated as a current screen.
    if (today-values.index[-1].date()).days > (550 if hi>200 else 210):
        return None
    if not gaps.between(lo, hi).all():
        return None
    result = [number(float(x)) for x in values]
    return result if all(x is not None for x in result) else None


def collect(symbol, now):
    import yfinance as yf
    import pandas_market_calendars as mcal
    ticker = yf.Ticker(symbol)
    info = ticker.get_info()
    if info.get('symbol') != symbol or info.get('quoteType') != 'EQUITY' or info.get('currency') != 'USD':
        raise ValueError('Unsupported/mismatched equity or currency')
    history = ticker.history(start=f'{now.year-11}-01-01', auto_adjust=False,
                             actions=True, timeout=20, raise_errors=True)
    if history.empty or history.index.has_duplicates or history.index.tz is None:
        raise ValueError('Missing/ambiguous daily history')
    schedule = mcal.get_calendar('NASDAQ').schedule(start_date=f'{now.year-11}-01-01', end_date=now.date())
    completed = schedule[schedule.market_close <= now]
    history = history[history.index.date <= completed.index[-1].date()]
    if history.empty:
        raise ValueError('No completed prior daily bars')
    last = history.iloc[-1]
    price = number(float(last.Close))
    if price is None or price <= 0 or history.index[-1].date() != completed.index[-1].date():
        raise ValueError('Invalid or stale last price')
    metrics = {'price': price, 'volume': number(float(last.Volume)), 'marketCap': number(info.get('marketCap')),
        'per': number(info.get('trailingPE')), 'peg': provider_peg(info),
        'pbr': number(info.get('priceToBook'))}
    for out, raw in [('roe','returnOnEquity'),('revenueGrowth','revenueGrowth'),('operatingMargin','operatingMargins')]:
        value = number(info.get(raw)); metrics[out] = value*100 if value is not None else None
    metrics['debtToEquity'] = number(info.get('debtToEquity'))  # Yahoo percentage points
    cash, debt = number(info.get('totalCash')), number(info.get('totalDebt'))
    metrics['netCash'] = cash-debt if cash is not None and debt is not None else None
    annual = ticker.get_income_stmt(freq='yearly')
    quarterly = ticker.get_income_stmt(freq='quarterly')
    balance = ticker.get_balance_sheet(freq='yearly')
    equity = sequence(balance, 'StockholdersEquity', 1, (330,400))
    metrics['equity'] = equity[-1] if equity else None
    profits = sequence(annual, 'NetIncome', 6, (330,400))
    metrics['fiveYearProfitGrowth'] = int(all(b>a>0 for a,b in zip(profits,profits[1:]))) if profits else None
    op = sequence(quarterly, 'OperatingIncome', 7, (65,115))
    if op and all(v>0 for v in op):
        growth = [op[i+4]/op[i]-1 for i in range(3)]
        metrics['profitGrowthAccelerating'] = int(0 < growth[0] < growth[1] < growth[2])
    fcf = sequence(ticker.get_cash_flow(freq='yearly'), 'FreeCashFlow', 3, (330,400))
    metrics['stableFcf'] = int(all(v>0 for v in fcf)) if fcf else None
    sec_evidence = None
    sec_error = None
    if any(metrics.get(k) is None for k in ('fiveYearProfitGrowth','profitGrowthAccelerating')) or not financial_series(quarterly,'DilutedEPS'):
        from app.sec_history import supplement, snapshot_supplement
        try:
            cache = os.environ.get('QS_SEC_GROWTH_CACHE','').strip()
            extra, sec_evidence = (snapshot_supplement(cache,symbol,now) if cache
                                   else supplement(ticker, symbol, now))
            for key, value in extra.items():
                if metrics.get(key) is None:
                    metrics[key] = value
        except Exception as exc:
            # A secondary outage must not destroy valid primary data or create
            # fake history. The failed coverage remains visible in the record.
            sec_error = type(exc).__name__ + (':'+str(exc.code) if hasattr(exc,'code') else '')
    dividend_rate = number(info.get('trailingAnnualDividendRate'))
    metrics['dividendYield'] = dividend_rate/price*100 if dividend_rate is not None else None
    # Complete calendar years only; do not invent missing years or use partial current year.
    if 'Dividends' in history:
        totals = history.Dividends.groupby(history.index.year).sum()
        years = [number(float(totals.get(y, float('nan')))) for y in range(now.year-11, now.year)]
        if all(v is not None for v in years):
            streak = 0
            for i in range(len(years)-1, 0, -1):
                if years[i] > years[i-1] > 0:
                    streak += 1
                else:
                    break
            metrics['dividendIncreaseYears'] = streak
    adjusted = history.get('Adj Close')
    complete_tail = [d.date() for d in completed.index[-201:]] == list(history.index[-201:].date)
    if adjusted is not None and len(adjusted)>=201 and complete_tail and not adjusted.iloc[-201:].isna().any():
        ma200 = float(adjusted.iloc[-200:].mean())
        metrics.update(ma200=ma200, ma50=float(adjusted.iloc[-50:].mean()),
            crossedMa200=int(adjusted.iloc[-2] <= adjusted.iloc[-201:-1].mean() and adjusted.iloc[-1] > ma200))
    financials={'revenue':financial_series(quarterly,'TotalRevenue') or financial_series(quarterly,'OperatingRevenue'),
        'operatingIncome':financial_series(quarterly,'OperatingIncome'),
        'netIncome':financial_series(quarterly,'NetIncome'),'eps':financial_series(quarterly,'DilutedEPS')}
    for key,values in (sec_evidence or {}).get('financials',{}).items():
        if not financials.get(key):financials[key]=values
    return {'metrics':metrics, 'industry':info.get('industry'), 'sessionDate':history.index[-1].date().isoformat(),
            'fetchedAt':datetime.now(timezone.utc).isoformat(), 'source':SOURCE,
            'secEvidence':sec_evidence, 'secError':sec_error,
            'history':price_history(history,completed),
            'financials':financials,
            'priceType':'provider_adjusted_rebased_to_last_close',
            'limitations':['current revised provider data, not PIT',
                           'history coverage may be insufficient for 5y/quarterly rules']}


def persist(db, records, now):
    from app.models import Stock, ThemeSnapshot, RefreshRun
    symbols = sorted(records)
    if db.get_bind().dialect.name == 'postgresql':
        # Serialize overlapping collector commits without a schema migration.
        db.execute(text('SELECT pg_advisory_xact_lock(734090019)'))
    stored = set(db.scalars(select(Stock.ticker).where(Stock.ticker.in_(symbols), Stock.market.in_(['NASDAQ','NYSE','AMEX']))))
    if not symbols or stored != set(symbols):
        raise ValueError('All requested tickers must already exist as supported US stocks')
    batch = hashlib.sha256(json.dumps(records, sort_keys=True, allow_nan=False).encode()).hexdigest()
    # Same normalized collection can be replayed without duplicating rows.
    existing = db.scalar(select(ThemeSnapshot.id).where(ThemeSnapshot.source==SOURCE,
        ThemeSnapshot.payload['batch'].as_string()==batch).limit(1))
    if existing is not None:
        return False
    for symbol, record in records.items():
        if record.get('source') != SOURCE:
            raise ValueError('Unrecognized collection source')
        fetched = datetime.fromisoformat(record['fetchedAt'])
        if fetched.tzinfo is None or fetched > now or (now-fetched).total_seconds()>3600:
            raise ValueError('Invalid collection timestamp')
        for key in KEYS:
            result = evaluate(key, record['metrics'])
            # Keep the sizeable price/financial history once per equity/batch.
            stored_record = record if key=='bugatti' else {k:v for k,v in record.items() if k not in ('history','financials','marketData')}
            db.add(ThemeSnapshot(theme_key=key, theme_name=key, ticker=symbol, source=SOURCE,
                created_at=now, reason=result['status'], payload={**stored_record, 'batch':batch, 'version':1,
                                                              'evaluation':result}))
    db.add(RefreshRun(job_name='theme_screen', status='success', message=f'{SOURCE}: {len(symbols)} equities, batch {batch}',
                      started_at=now, finished_at=now))
    db.commit()
    return True


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--symbols', help='Comma-separated tickers; default: all registered US stocks')
    parser.add_argument('--write', action='store_true')
    parser.add_argument('--expect-database', help='Fail before collection if the configured database name differs')
    args=parser.parse_args()
    from app.database import SessionLocal
    from app.database import engine
    from app.models import Stock
    if args.expect_database and engine.url.database != args.expect_database:
        parser.error('Configured database differs from the explicitly expected target')
    with SessionLocal() as db:
        registered=set(db.scalars(select(Stock.ticker).where(Stock.market.in_(['NASDAQ','NYSE','AMEX']))))
    symbols=args.symbols.split(',') if args.symbols else sorted(registered)
    if not symbols or len(symbols)>110 or len(set(symbols))!=len(symbols) or not all(re.fullmatch(r'[A-Z][A-Z0-9.-]{0,15}',s) for s in symbols):
        parser.error('1–110 unique supported tickers required')
    if not set(symbols)<=registered:
        parser.error('Requested tickers must already be registered as supported US stocks')
    records={s:collect(s,datetime.now(timezone.utc)) for s in symbols}
    from app.market_data import collect_market
    records[symbols[0]]['marketData']=collect_market(datetime.now(timezone.utc))
    counts={k:{state:sum(evaluate(k,r['metrics'])['status']==state for r in records.values())
               for state in ('pass','fail','unknown')} for k in KEYS}
    if args.write:
        with SessionLocal() as db:
            persist(db, records, datetime.now(timezone.utc))
    print(json.dumps({'source':SOURCE,'symbols':symbols,'coverage':counts,'written':args.write}))


if __name__=='__main__':
    main()
