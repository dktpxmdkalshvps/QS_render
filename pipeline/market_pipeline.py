"""Regular-session pipeline. This phase permits writes only to disposable CI."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import math
import re
import json
from pathlib import Path
import pandas_market_calendars as mcal
from sqlalchemy import text
from safety import guard

CAL = mcal.get_calendar("NASDAQ")
SYMBOL = re.compile(r"[A-Z][A-Z0-9.-]{0,15}")

def session_for(now, slot):
    if now.tzinfo is None or slot not in ("open","early_close","close"):
        raise ValueError("Timezone-aware instant and explicit slot required")
    day = now.astimezone(CAL.tz).date()
    schedule = CAL.schedule(start_date=day,end_date=day)
    if schedule.empty:
        return None
    row = schedule.iloc[0]
    start,end = row.market_open.to_pydatetime(),row.market_close.to_pydatetime()
    early = end.astimezone(CAL.tz).hour < 16
    if (slot == "early_close" and not early) or (slot == "close" and early):
        return None
    target = (start if slot == "open" else end) + timedelta(minutes=20)
    deadline = end if slot == "open" else end + timedelta(hours=6)
    return (day,start,end) if target <= now < deadline else None

def validate(symbol, values, phase):
    if not SYMBOL.fullmatch(symbol) or len(values) != 5 or any(not math.isfinite(float(x)) for x in values):
        raise ValueError("Invalid ticker or OHLCV")
    o,h,l,c,v = (Decimal(str(x)) for x in values)
    if min(o,h,l,c) <= 0 or not l <= min(o,c) <= max(o,c) <= h or v < 0 or v != int(v):
        raise ValueError("Invalid OHLCV")
    if phase == "close" and v == 0:
        raise ValueError("Zero daily volume")
    return o,h,l,c,int(v)

def load_universe(path, day):
    obj = json.loads(Path(path).read_text(encoding="utf-8"))
    symbols = obj["symbols"]
    if obj["effective_date"] != day.isoformat() or not obj.get("source") or not isinstance(symbols,list):
        raise ValueError("Dated constituent manifest required")
    if not 100 <= len(symbols) <= 110 or not all(isinstance(s,str) and SYMBOL.fullmatch(s) for s in symbols) or len(set(symbols)) != len(symbols):
        raise ValueError("Invalid NASDAQ-100 security universe")
    return symbols

def collect_yahoo(symbol, day, start, end, phase, now):
    import yfinance as yf
    frame = yf.Ticker(symbol).history(start=day.isoformat(),end=(day+timedelta(days=1)).isoformat(),
        interval="5m" if phase=="open" else "1d",auto_adjust=False,actions=False,
        prepost=False,timeout=20,raise_errors=True)
    if frame.empty or frame.index.tz is None or frame.index.has_duplicates:
        raise ValueError("Missing or ambiguous timestamps")
    if phase=="open":
        frame = frame[frame.index==start]
        observed = start+timedelta(minutes=5)
    else:
        frame = frame[frame.index.tz_convert(CAL.tz).date==day]
        observed=end
    if len(frame)!=1 or observed>now:
        raise ValueError("Missing or unfinished session bar")
    row=frame.iloc[0]
    return validate(symbol,[row[k] for k in ("Open","High","Low","Close","Volume")],phase),observed

def write_batch(engine, symbols, day, phase, bars, now, source):
    guard(engine)
    if phase not in ("open","close") or not symbols or len(set(symbols))!=len(symbols) or set(bars)!=set(symbols):
        raise ValueError("Incomplete batch")
    table="opening_bars" if phase=="open" else "daily_prices"
    with engine.begin() as conn:
        for symbol in symbols:
            raw,observed=bars[symbol]
            o,h,l,c,v=validate(symbol,raw,phase)
            if observed.tzinfo is None or observed>now or observed.astimezone(CAL.tz).date()!=day:
                raise ValueError("Invalid observation timestamp")
            conn.execute(text(f"""INSERT INTO {table}
                (ticker,session_date,open,high,low,close,volume,observed_at,fetched_at,source)
                VALUES (:ticker,:day,:o,:h,:l,:c,:v,:observed,:now,:source)
                ON CONFLICT (ticker,session_date,source) DO UPDATE SET
                open=EXCLUDED.open,high=EXCLUDED.high,low=EXCLUDED.low,close=EXCLUDED.close,
                volume=EXCLUDED.volume,observed_at=EXCLUDED.observed_at,fetched_at=EXCLUDED.fetched_at
                WHERE {table}.fetched_at <= EXCLUDED.fetched_at"""),
                dict(ticker=symbol,day=day,o=o,h=h,l=l,c=c,v=v,observed=observed,now=now,source=source))
        conn.execute(text("""INSERT INTO refresh_runs(job_name,status,message,started_at,finished_at)
            VALUES (:job,'success',:message,:now,:finished)"""),
            dict(job="nasdaq_"+phase,message=f"{source}: {len(symbols)} bars; {day}",now=now,finished=datetime.now(timezone.utc)))

def collect_batch(symbols, day, start, end, phase, now, provider=collect_yahoo, sleep=None):
    import time
    sleep=sleep or time.sleep
    bars={}
    for symbol in symbols:
        for attempt in range(3):
            try:
                bars[symbol]=provider(symbol,day,start,end,phase,now)
                break
            except Exception:
                if attempt==2:
                    raise RuntimeError(f"Provider failed for {symbol}; no batch published") from None
                sleep(2**attempt)
        sleep(.25)
    return bars

def ingest(engine, symbols, day, start, end, phase, now, provider=collect_yahoo, sleep=None):
    guard(engine)
    bars=collect_batch(symbols,day,start,end,phase,now,provider,sleep)
    expected=start+timedelta(minutes=5) if phase=="open" else end
    if any(observed!=expected for _,observed in bars.values()):
        raise ValueError("Unexpected session observation time")
    write_batch(engine,symbols,day,phase,bars,now,"yahoo_research" if provider is collect_yahoo else "fixture_ingestion")
    return len(bars)

def main():
    import argparse
    import os
    from sqlalchemy import create_engine
    p=argparse.ArgumentParser()
    p.add_argument("--slot",required=True,choices=["open","early_close","close"])
    p.add_argument("--universe",required=True)
    p.add_argument("--allow-personal-research",action="store_true")
    p.add_argument("--persist-test-db",action="store_true")
    args=p.parse_args()
    if not args.allow_personal_research:
        p.error("Confirm provider rights before personal research")
    now=datetime.now(timezone.utc)
    session=session_for(now,args.slot)
    if session is None:
        print("Skipped: outside eligible session slot")
        return
    day,start,end=session
    symbols=load_universe(args.universe,day)
    phase="open" if args.slot=="open" else "close"
    if args.persist_test_db:
        engine=create_engine(os.environ["DATABASE_URL"].replace("postgresql://","postgresql+psycopg://",1))
        try:
            count=ingest(engine,symbols,day,start,end,phase,now)
        finally:
            engine.dispose()
    else:
        count=len(collect_batch(symbols,day,start,end,phase,now))
    print(json.dumps({"session":str(day),"phase":phase,"validated":count,"persisted":args.persist_test_db}))

if __name__=="__main__":
    main()

