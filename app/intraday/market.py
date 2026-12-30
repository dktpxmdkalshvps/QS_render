"""Delayed regular-session SIP bars. All storage keys are UTC bar starts."""
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from statistics import fmean, pstdev

from app.alpaca_data import DataError
from app.ohlcv import validate_bar
from app.sp500_collect import NY, SIP_DELAY

STEP = timedelta(minutes=15)
UTC = timezone.utc


@lru_cache(maxsize=4)
def schedule(day):
    import pandas_market_calendars as calendars
    frame = calendars.get_calendar('NYSE').schedule(
        start_date=day - timedelta(days=65), end_date=day)
    result = []
    for start, end in zip(frame.market_open, frame.market_close):
        result.append(tuple(start.to_pydatetime() + i * STEP
                            for i in range((end - start) // STEP)))
    return tuple(result)


def due(now):
    if now.tzinfo is None:
        raise ValueError('Timezone required')
    cutoff = now.astimezone(UTC) - SIP_DELAY
    sessions = schedule(now.astimezone(NY).date())
    ready = [tuple(t for t in day if t + STEP <= cutoff) for day in sessions]
    return [day for day in ready if day][-24:]


def window(sessions, minutes):
    width = minutes // 15
    for i in range(len(sessions)-1, -1, -1):
        day = sessions[i]
        stop = len(day) // width * width
        if stop:
            return day[stop-width:stop], sessions[:i]
    raise DataError('No closed window')


def ohlcv(bar):
    validate_bar(dict(open=bar['o'], high=bar['h'], low=bar['l'],
                      close=bar['c'], rawClose=bar['c'], volume=bar['v']))
    return {k: bar[k] for k in 'ohlcv'}


def fetch(api, symbols, slots, daily=False):
    day = slots[0].astimezone(NY).date()
    start = datetime.combine(day, datetime.min.time(), NY) if daily else slots[0]
    # Inclusive end. Avoid the following interval even on a historical replay.
    end = slots[-1] + STEP - timedelta(seconds=1)
    allowed = set(slots)
    rows = {}
    for offset in range(0, len(symbols), 100):
        batch = symbols[offset:offset+100]
        for page in api.bars(batch, start.isoformat(), end.isoformat(), 'raw',
                             timeframe='1Day' if daily else '15Min'):
            for symbol, bars in page.items():
                if symbol not in batch:
                    raise DataError('Unexpected ticker')
                for bar in bars:
                    t = datetime.fromisoformat(bar['t'].replace('Z', '+00:00'))
                    if t.tzinfo is None or t.astimezone(NY).date() != day:
                        raise DataError('Invalid bar date')
                    if not daily and t not in allowed:
                        raise DataError('Unexpected interval')
                    key = (symbol, slots[0] if daily else t.astimezone(UTC))
                    if key in rows:
                        raise DataError('Duplicate bar')
                    rows[key] = ohlcv(bar)
    return rows


def aggregate(bars):
    return dict(o=bars[0]['o'], h=max(b['h'] for b in bars),
                l=min(b['l'] for b in bars), c=bars[-1]['c'],
                v=sum(b['v'] for b in bars))


def prior_groups(slots, history):
    # The previous 20 exchange days, same New York clock time even across DST.
    local = slots[0].astimezone(NY)
    offset = (local.hour * 60 + local.minute - (9*60 + 30)) // 15
    return [day[offset:offset+len(slots)] for day in history
            if len(day) >= offset+len(slots)][-20:]


def summarize(symbols, slots, history, data):
    prior = prior_groups(slots, history)
    rows, missing, unscored = [], [], []
    for symbol in symbols:
        try:
            bar = aggregate([data[symbol, t] for t in slots])
        except KeyError:
            missing.append(symbol)
            continue
        try:
            volumes = [sum(data[symbol, t]['v'] for t in group)
                       for group in prior if len(group) == len(slots)]
        except KeyError:
            volumes = []
        sd = pstdev(volumes) if len(volumes) == 20 else 0
        if not sd:
            unscored.append(symbol)
            continue
        rows.append(dict(ticker=symbol, **bar, z=(bar['v']-fmean(volumes))/sd,
                         ratio=bar['v']/fmean(volumes), change=100*(bar['c']/bar['o']-1)))
    rows.sort(key=lambda row: (-row['z'], row['ticker']))
    return dict(start=slots[0].isoformat(), end=(slots[-1]+STEP).isoformat(),
                expected=len(symbols), missing=missing, unscored=unscored, rows=rows)
