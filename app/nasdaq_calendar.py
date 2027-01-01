"""NASDAQ completed-session calendar shared by collection and API freshness checks."""
from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

NY = ZoneInfo("America/New_York")
SESSION_SETTLE = timedelta(minutes=20)


@lru_cache(maxsize=8)
def session_closes(local_day):
    from datetime import date
    day = date.fromisoformat(local_day)
    schedule = mcal.get_calendar("NASDAQ").schedule(
        start_date=day - timedelta(days=1500), end_date=day
    )
    return tuple((day.date().isoformat(), close.to_pydatetime())
                 for day, close in schedule.market_close.items())


def completed_sessions(now):
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    closes = session_closes(now.astimezone(NY).date().isoformat())
    return [day for day, close in closes if close <= now - SESSION_SETTLE]
