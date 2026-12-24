"""Standalone collector. Cron runs once, --loop polls once per minute."""
import argparse
import hashlib
import json
import os
import time
from datetime import datetime, timedelta

from sqlalchemy import select, text
from app.alpaca_data import AlpacaData, DataError
from app.alpaca_probe import coverage
from app.sp500_collect import ROSTER, NY
from .market import (STEP, UTC, aggregate, due, fetch, prior_groups, schedule,
                     summarize, window)
from .store import bars, engine_for, get_state, metadata, put_state, scans, upsert


def read_bars(conn, stamps):
    times = {t.isoformat(): t for t in stamps}
    result = conn.execute(select(bars).where(bars.c.stamp.in_(list(times))))
    return {(r.ticker, times[r.stamp]): {k: r._mapping[k] for k in 'ohlcv'} for r in result}


def collect_day(conn, api, symbols, slots, roster, refresh):
    key = 'day:' + slots[0].date().isoformat()
    progress = get_state(conn, key) or {}
    last = progress.get('last') if progress.get('roster') == roster else None
    if not refresh and last == slots[-1].isoformat():
        return 0
    # Request one overlap for late revisions. Missing bars never become zeroes.
    first = next((i for i,t in enumerate(slots) if t.isoformat() == last), 0)
    requested = slots[0 if refresh else first:]
    data = fetch(api, symbols, requested)
    for stamp in requested:
        count = sum((s, stamp) in data for s in symbols)
        if (len(symbols)-count)*100 > len(symbols)*2:
            print(json.dumps(dict(event='intraday_rejected', barStart=stamp.isoformat(),
                                  **coverage(len(symbols), count))), flush=True)
            raise DataError(f'Insufficient coverage {stamp.isoformat()} {count}/{len(symbols)}')
    # Replace each requested slice atomically, including withdrawn records.
    conn.execute(bars.delete().where(bars.c.stamp.in_([t.isoformat() for t in requested])))
    upsert(conn, bars, [dict(ticker=s, stamp=t.isoformat(), **b) for (s,t),b in data.items()])
    put_state(conn, key, dict(last=slots[-1].isoformat(), roster=roster))
    return len(data)


def publish(conn, sessions, symbols, roster, refresh):
    report = None
    for minutes in (15, 60):
        slots, history = window(sessions, minutes)
        key = f'latest:{minutes}'
        current = get_state(conn, key) or {}
        if not refresh and current.get('start') == slots[0].isoformat() and current.get('roster') == roster:
            continue
        groups = prior_groups(slots, history)
        data = read_bars(conn, [t for group in groups+[slots] for t in group])
        payload = summarize(symbols, slots, history, data)
        payload.update(collectedAt=datetime.now(UTC).isoformat(), roster=roster)
        upsert(conn, scans, [dict(minutes=minutes, start=payload['start'], payload=payload)])
        put_state(conn, key, dict(start=payload['start'], roster=roster))
        if minutes == 15:
            valid = len(symbols) - len(payload['missing'])
            report = dict(event='intraday_published', barStart=payload['start'],
                          scored=len(payload['rows']), **coverage(len(symbols), valid))
    return report


def reconcile(conn, api, symbols, slots, roster, refresh):
    day = slots[0].date().isoformat()
    previous = get_state(conn, 'daily') or {}
    if not refresh and previous.get('date') == day and previous.get('roster') == roster:
        return
    daily = fetch(api, symbols, slots, daily=True)
    data = read_bars(conn, slots)
    missing, differences = [], []
    for s in symbols:
        try:
            official = daily[s, slots[0]]
            regular = aggregate([data[s,t] for t in slots])
        except KeyError:
            missing.append(s)
            continue
        if regular != official:
            differences.append(dict(ticker=s, regular=regular, official=official))
    if len(missing) == len(symbols):
        raise DataError('Daily comparison unavailable')
    report = dict(date=day, roster=roster, missing=missing, differences=differences,
                  compared=len(symbols)-len(missing), checkedAt=datetime.now(UTC).isoformat())
    put_state(conn, 'daily:'+day, report)
    put_state(conn, 'daily', {**report, 'differences':len(differences)})


def run(conn, api, symbols, now, refresh=False):
    if not symbols or len(symbols) != len(set(symbols)):
        raise DataError('Invalid roster')
    sessions = due(now)
    roster = hashlib.sha256(','.join(sorted(symbols)).encode()).hexdigest()
    written = 0
    # Each historical day is a recovery point. Publish only after catch-up.
    for slots in sessions:
        with conn.begin():
            written += collect_day(conn, api, symbols, slots, roster, refresh)
    with conn.begin():
        report = publish(conn, sessions, symbols, roster, refresh or written > 0)
    if report:
        print(json.dumps(report), flush=True)
    complete = [day for day in schedule(now.astimezone(NY).date())
                if day[-1] + STEP + timedelta(minutes=30) <= now]
    with conn.begin():
        reconcile(conn, api, symbols, complete[-1], roster, refresh)
    return written


def tick(engine, refresh):
    symbols = [m['ticker'] for m in json.loads(ROSTER.read_text())['members']]
    with engine.connect() as conn:
        if engine.dialect.name == 'postgresql':
            if not conn.scalar(text('SELECT pg_try_advisory_lock(7520241501)')):
                raise DataError('Collector already active')
            conn.commit()
        try:
            started = time.monotonic()
            api = AlpacaData()
            now = datetime.now(UTC)
            summary = dict(event='intraday_failed')
            try:
                count = run(conn, api, symbols, now, refresh)
                summary.update(event='intraday_complete', barsWritten=count)
            finally:
                if api.http_ms:
                    summary.update(api.metrics(), elapsedMs=round((time.monotonic()-started)*1000, 2))
                    print(json.dumps(summary), flush=True)
        finally:
            if engine.dialect.name == 'postgresql':
                conn.execute(text('SELECT pg_advisory_unlock(7520241501)'))
                conn.commit()


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--init', action='store_true')
    mode.add_argument('--loop', action='store_true')
    mode.add_argument('--refresh', action='store_true')
    args = parser.parse_args()
    engine = engine_for(os.environ['QS_INTRADAY_WRITER_URL'])
    if args.init:
        metadata.create_all(engine)
        return
    while True:
        try:
            tick(engine, args.refresh)
        except Exception as exc:
            # Never log connection URLs, headers or provider response bodies.
            print('intraday_failed', str(exc) if isinstance(exc, DataError)
                  else type(exc).__name__, flush=True)
            if not args.loop:
                raise SystemExit(1) from None
        if not args.loop:
            return
        time.sleep(60 - time.time() % 60)


if __name__ == '__main__':
    main()
