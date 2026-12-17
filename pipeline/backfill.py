"""Research-only historical ingestion. No production target or scheduler."""
import argparse
import hashlib
import json
import os
import time
from datetime import date,datetime,timedelta,timezone
from decimal import Decimal
from pathlib import Path
import pandas as pd
from sqlalchemy import create_engine,text
from market_pipeline import CAL,load_universe,validate
from safety import guard

SOURCE="yahoo_history_research"

def window(now):
    if now.tzinfo is None:
        raise ValueError("Timezone required")
    today=now.astimezone(CAL.tz).date()
    schedule=CAL.schedule(start_date=today-timedelta(days=10),end_date=today)
    eligible=schedule[schedule.market_close+pd.Timedelta(minutes=20)<=now]
    if eligible.empty:
        raise ValueError("No completed session")
    end=eligible.index[-1].date()
    start=(pd.Timestamp(end)-pd.DateOffset(years=2)).date()
    return start,end

def expected_sessions(start,end):
    if start>end:
        raise ValueError("Reversed range")
    schedule=CAL.schedule(start_date=start,end_date=end)
    if schedule.empty:
        raise ValueError("No trading sessions")
    return {i.date():r.market_close.to_pydatetime() for i,r in schedule.iterrows()}

def fetch_yahoo(symbol,start,end):
    import yfinance as yf
    return yf.Ticker(symbol).history(start=start.isoformat(),
        end=(end+timedelta(days=1)).isoformat(),interval="1d",
        auto_adjust=False,actions=True,prepost=False,repair=False,
        timeout=30,raise_errors=True)

def number(value,positive=False):
    d=Decimal(str(value))
    if not d.is_finite() or d<0 or (positive and d==0) or d>=Decimal("1e16"):
        raise ValueError("Invalid adjusted price or corporate action")
    return d

def normalize(symbol,frame,sessions,now):
    required={"Open","High","Low","Close","Volume","Adj Close","Dividends","Stock Splits"}
    if frame.empty or not isinstance(frame.index,pd.DatetimeIndex) or frame.index.tz is None or not required.issubset(frame.columns):
        raise ValueError("Missing historical data, timestamps or required fields")
    days=frame.index.tz_convert(CAL.tz).date
    if len(set(days))!=len(days) or set(days)!=set(sessions):
        raise ValueError("Missing, duplicate or unexpected trading sessions; no implicit fill")
    rows=[]
    for day,(_,r) in zip(days,frame.iterrows()):
        o,h,l,c,v=validate(symbol,[r[k] for k in ("Open","High","Low","Close","Volume")],"close")
        if max(o,h,l,c)>=Decimal("1e16") or v>=2**63:
            raise ValueError("OHLCV exceeds storage bounds")
        observed=sessions[day]
        if observed+timedelta(minutes=20)>now:
            raise ValueError("Unfinished session")
        rows.append(dict(ticker=symbol,day=day,o=o,h=h,l=l,c=c,v=v,
            adjusted=number(r["Adj Close"],True),dividends=number(r["Dividends"]),
            splits=number(r["Stock Splits"]),gains=number(r.get("Capital Gains",0)),
            observed=observed,fetched=now))
    return rows

def run_key(symbols,start,end,manifest_hash,source):
    payload=json.dumps([sorted(symbols),str(start),str(end),manifest_hash,source],separators=(",",":"))
    return hashlib.sha256(payload.encode()).hexdigest()

UPSERT=text("""INSERT INTO daily_prices
(ticker,session_date,open,high,low,close,volume,observed_at,fetched_at,source,
 adjusted_close,dividends,stock_splits,capital_gains)
VALUES (:ticker,:day,:o,:h,:l,:c,:v,:observed,:fetched,:source,:adjusted,:dividends,:splits,:gains)
ON CONFLICT (ticker,session_date,source) DO UPDATE SET
 open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,
 volume=EXCLUDED.volume,observed_at=EXCLUDED.observed_at,fetched_at=EXCLUDED.fetched_at,
 adjusted_close=EXCLUDED.adjusted_close,dividends=EXCLUDED.dividends,
 stock_splits=EXCLUDED.stock_splits,capital_gains=EXCLUDED.capital_gains
WHERE daily_prices.fetched_at <= EXCLUDED.fetched_at""")

def run(engine,symbols,start,end,manifest_hash,now,provider=fetch_yahoo,refresh=False,sleep=time.sleep):
    guard(engine)
    if not symbols or len(set(symbols))!=len(symbols) or "QQQ" not in symbols:
        raise ValueError("Unique universe plus QQQ required")
    sessions=expected_sessions(start,end)
    if max(sessions.values())+timedelta(minutes=20)>now:
        raise ValueError("Range includes unfinished session")
    source=SOURCE if provider is fetch_yahoo else "fixture_history"
    key=run_key(symbols,start,end,manifest_hash,source)
    done=skipped=0
    failures=[]
    for symbol in symbols:
        with engine.connect() as conn:
            checkpoint=conn.execute(text("""SELECT row_count FROM backfill_checkpoints
                WHERE run_key=:key AND ticker=:ticker"""),dict(key=key,ticker=symbol)).scalar()
            stored=set(conn.execute(text("""SELECT session_date FROM daily_prices
                WHERE ticker=:ticker AND source=:source AND session_date BETWEEN :start AND :end
                AND adjusted_close IS NOT NULL AND dividends IS NOT NULL AND stock_splits IS NOT NULL
                AND capital_gains IS NOT NULL"""),dict(ticker=symbol,source=source,start=start,end=end)).scalars())
        if not refresh and checkpoint==len(sessions) and stored==set(sessions):
            skipped+=1
            continue
        try:
            for attempt in range(3):
                try:
                    frame=provider(symbol,start,end)
                    break
                except Exception:
                    if attempt==2:
                        raise RuntimeError("Provider unavailable") from None
                    sleep(2**attempt)
            rows=normalize(symbol,frame,sessions,now)
            for row in rows: row["source"]=source
            with engine.begin() as conn:
                conn.execute(UPSERT,rows)
                conn.execute(text("""INSERT INTO backfill_checkpoints
                    (run_key,ticker,start_date,end_date,source,row_count,completed_at)
                    VALUES (:key,:ticker,:start,:end,:source,:count,:now)
                    ON CONFLICT (run_key,ticker) DO UPDATE SET row_count=EXCLUDED.row_count,
                    completed_at=EXCLUDED.completed_at
                    WHERE backfill_checkpoints.completed_at <= EXCLUDED.completed_at"""),
                    dict(key=key,ticker=symbol,start=start,end=end,source=source,count=len(rows),now=now))
            done+=1
        except Exception as exc:
            failures.append({"ticker":symbol,"reason":type(exc).__name__})
        sleep(.25)
    result={"run_key":key,"completed":done,"skipped":skipped,"failures":failures,
            "expected_sessions":len(sessions)}
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO refresh_runs(job_name,status,message,started_at,finished_at)
            VALUES ('nasdaq_backfill',:status,:message,:now,:finish)"""),
            dict(status="partial" if failures else "success",message=json.dumps(result),
                 now=now,finish=datetime.now(timezone.utc)))
    return result

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--universe",required=True)
    p.add_argument("--allow-personal-research",action="store_true")
    p.add_argument("--refresh",action="store_true")
    a=p.parse_args()
    if not a.allow_personal_research:
        p.error("Provider rights must be confirmed")
    now=datetime.now(timezone.utc)
    start,end=window(now)
    raw=Path(a.universe).read_bytes()
    symbols=load_universe(a.universe,end)
    if "QQQ" in symbols:
        p.error("QQQ is benchmark, not a constituent")
    engine=create_engine(os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg://",1))
    try:
        result=run(engine,symbols+["QQQ"],start,end,hashlib.sha256(raw).hexdigest(),now,refresh=a.refresh)
        print(json.dumps(result))
        if result["failures"]:
            raise SystemExit(1)
    finally:
        engine.dispose()
if __name__=="__main__": main()

