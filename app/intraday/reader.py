import os
from datetime import datetime
from functools import lru_cache

from sqlalchemy import select
from app.research_screen import DISCLAIMER
from .market import UTC, due, window
from .store import engine_for, get_state, scans


@lru_cache(maxsize=1)
def reader():
    return engine_for(os.environ['QS_INTRADAY_READER_URL'])


def latest(engine, minutes, now=None):
    now = now or datetime.now(UTC)
    expected = window(due(now), minutes)[0][0].isoformat()
    with engine.connect() as conn:
        payload = conn.scalar(select(scans.c.payload).where(scans.c.minutes == minutes)
                              .order_by(scans.c.start.desc()).limit(1))
        daily = get_state(conn, 'daily')
    if not payload:
        return None
    status = ('stale' if payload['start'] != expected else
              'partial' if payload['missing'] or payload['unscored'] else 'available')
    return dict(**payload, disclaimer=DISCLAIMER, minutes=minutes, expectedStart=expected,
                source='Alpaca SIP · raw', status=status, daily=daily,
                delayMinutes=round((now-datetime.fromisoformat(payload['end'])).total_seconds()/60,1))
