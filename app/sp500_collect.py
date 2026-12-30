"""Private, read-only market-data collector. Publish an atomic local SQLite snapshot."""
import argparse
from functools import lru_cache
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from statistics import fmean, pstdev
from zoneinfo import ZoneInfo

from app.alpaca_data import AlpacaData, DataError

ROOT = Path(__file__).resolve().parents[1]
ROSTER = ROOT / 'data/sp500-roster.json'
SNAPSHOT = Path(os.environ.get('QS_SP500_SNAPSHOT', '/tmp/qs-sp500/scanner.sqlite3'))
NY = ZoneInfo('America/New_York')


SIP_DELAY = timedelta(minutes=16)
SESSION_SETTLE = timedelta(minutes=20)


@lru_cache(maxsize=8)
def session_closes(local_day, lookback_days):
    import pandas_market_calendars as calendars
    from datetime import date
    day = date.fromisoformat(local_day)
    schedule = calendars.get_calendar('NYSE').schedule(
        start_date=day - timedelta(days=lookback_days), end_date=day)
    return tuple((d.date().isoformat(), close.to_pydatetime())
                 for d, close in schedule.market_close.items())


def sessions_at(now, lookback_days=760):
    if now.tzinfo is None:
        raise ValueError('Timezone-aware clock required')
    closes = session_closes(now.astimezone(NY).date().isoformat(), lookback_days)
    return [day for day, close in closes if close <= now - SESSION_SETTLE][-460:]


def safe_query_end(last_session, now):
    if now.tzinfo is None:
        raise ValueError('Timezone-aware clock required')
    midnight = datetime.fromisoformat(last_session).replace(tzinfo=NY) + timedelta(days=1, seconds=-1)
    end = min(midnight, now - SIP_DELAY)
    if end <= datetime.fromisoformat(last_session).replace(tzinfo=NY):
        raise DataError('Latest session is not yet available')
    return end


def parse_bar(bar):
    stamp = datetime.fromisoformat(bar['t'].replace('Z', '+00:00')).astimezone(NY).date().isoformat()
    o, h, l, c, v = (float(bar[k]) for k in ('o', 'h', 'l', 'c', 'v'))
    if not all(math.isfinite(x) for x in (o,h,l,c,v)) or min(o,h,l,c) <= 0 or v <= 0 or not l <= min(o,c) <= max(o,c) <= h:
        raise DataError('Invalid OHLCV')
    return stamp, o,h,l,c,v


def build_snapshot(api, roster, sessions, path, now=None):
    if len(sessions) < 252:
        raise DataError('Insufficient exchange calendar')
    members = roster['members']
    symbols = [m['ticker'] for m in members]
    if len(set(symbols)) != len(symbols):
        raise DataError('Duplicate roster symbol')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.building')
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(tmp)
    try:
        db.executescript("""
        CREATE TABLE bars(ticker TEXT, day TEXT, o REAL,h REAL,l REAL,c REAL,raw REAL,v REAL,rawv REAL, PRIMARY KEY(ticker,day));
        CREATE INDEX bars_day ON bars(day);
        CREATE TABLE features(ticker TEXT, day TEXT, price REAL,z REAL,ratio REAL,adv REAL,change REAL,ma INTEGER,ret REAL,PRIMARY KEY(ticker,day));
        CREATE INDEX features_day ON features(day);
        CREATE TABLE outcomes(ticker TEXT, day TEXT, ret REAL,PRIMARY KEY(ticker,day));
        CREATE INDEX outcomes_day ON outcomes(day);
        CREATE TABLE benchmark(day TEXT PRIMARY KEY,ret REAL,n INTEGER);
        CREATE TABLE metadata(key TEXT PRIMARY KEY,value TEXT);
        """)
        allowed = set(sessions)
        start = sessions[0]
        # Free SIP requires end to be at least 15 minutes old, even for daily bars.
        end = safe_query_end(sessions[-1], now or datetime.now(timezone.utc)).isoformat()
        errors = {}
        for offset in range(0,len(symbols),20):
            batch = symbols[offset:offset+20]
            raw = {}
            for page in api.bars(batch,start,end,'raw'):
                for ticker, bars in page.items():
                    if ticker not in batch: raise DataError('Unexpected symbol')
                    for b in bars:
                        day,_,_,_,close,_ = parse_bar(b)
                        if day in allowed:
                            if (ticker,day) in raw: raise DataError('Duplicate raw bar')
                            raw[ticker,day] = (close,float(b['v']))
            for page in api.bars(batch,start,end,'all'):
                for ticker, bars in page.items():
                    if ticker not in batch: raise DataError('Unexpected symbol')
                    for bar in bars:
                        day,o,h,l,c,v = parse_bar(bar)
                        if day not in allowed: continue
                        if (ticker,day) not in raw: raise DataError('Adjusted bar without raw close')
                        db.execute('INSERT INTO bars VALUES (?,?,?,?,?,?,?,?,?)',
                                   (ticker,day,o,h,l,c,raw[ticker,day][0],v,raw[ticker,day][1]))
            for ticker in batch:
                records = db.execute('SELECT day,o,h,l,c,raw,v,rawv FROM bars WHERE ticker=? ORDER BY day',(ticker,)).fetchall()
                by_day = {r[0]:r for r in records}
                if sessions[-1] not in by_day:
                    errors[ticker] = 'LATEST_BAR_MISSING'
                for i,day in enumerate(sessions):
                    if day not in by_day: continue
                    ret = None
                    if i+5 < len(sessions) and all(d in by_day for d in sessions[i+1:i+6]):
                        ret = by_day[sessions[i+5]][4] / by_day[sessions[i+1]][1] - 1
                        db.execute('INSERT INTO outcomes VALUES (?,?,?)',(ticker,day,ret))
                    if i < 20 or day not in sessions[-252:]: continue
                    window = [by_day.get(d) for d in sessions[i-20:i+1]]
                    if any(r is None for r in window): continue
                    volumes = [r[6] for r in window[:-1]]
                    sd = pstdev(volumes)
                    if sd == 0: continue
                    current = window[-1]
                    adv = fmean(r[5]*r[7] for r in window[-20:])
                    trend = [by_day.get(d) for d in sessions[max(0,i-199):i+1]]
                    ma = int(current[4] > fmean(r[4] for r in trend)) if len(trend)==200 and all(r is not None for r in trend) else None
                    db.execute('INSERT INTO features VALUES (?,?,?,?,?,?,?,?,?)',
                        (ticker,day,current[5],(current[6]-fmean(volumes))/sd,current[6]/fmean(volumes),
                         adv,100*(current[4]/window[-2][4]-1),ma,ret))
            db.commit()
        if len(errors) > len(symbols)*.02:
            raise DataError('More than 2% of latest bars are missing; snapshot not published')
        db.execute('INSERT INTO benchmark SELECT day,AVG(ret),COUNT(*) FROM outcomes GROUP BY day')
        meta = {'version':1,'source':'alpaca_sip_adjusted','fetchedAt':datetime.now(timezone.utc).isoformat(),
                'sessions':sessions[-252:],'roster':roster,'errors':errors}
        db.execute('INSERT INTO metadata VALUES (?,?)',('snapshot',json.dumps(meta)))
        db.commit()
    except BaseException:
        db.close()
        tmp.unlink(missing_ok=True)
        raise
    db.close()
    tmp.replace(path)
    return meta


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--if-due', action='store_true')
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    sessions = sessions_at(now)
    if args.if_due and SNAPSHOT.exists():
        try:
            with sqlite3.connect(f'file:{SNAPSHOT}?mode=ro', uri=True) as db:
                meta = json.loads(db.execute("SELECT value FROM metadata WHERE key='snapshot'").fetchone()[0])
                db_latest = db.execute("SELECT MAX(day) FROM bars").fetchone()[0]
            if db_latest == sessions[-1] and meta['sessions'][-1] == sessions[-1]:
                age = now - datetime.fromisoformat(meta['fetchedAt'])
                if not meta['errors'] or age < timedelta(hours=6): return
        except (sqlite3.Error, ValueError, KeyError, TypeError):
            pass
    roster = json.loads(ROSTER.read_text())
    api = AlpacaData()
    started = time.perf_counter()
    expected = len(roster['members'])
    report = dict(event='sp500_snapshot_failed', session=sessions[-1], expected=expected,
                  valid=None, coveragePct=None, missing=None)
    try:
        meta = build_snapshot(api, roster, sessions, SNAPSHOT, now)
        missing = len(meta['errors'])
        report.update(event='sp500_snapshot_complete', missing=missing, valid=expected-missing,
                      coveragePct=round(100*(expected-missing)/expected, 3))
    finally:
        report.update(api.metrics(), elapsedMs=round((time.perf_counter()-started)*1000, 2))
        print(json.dumps(report), flush=True)


if __name__ == '__main__':
    main()
