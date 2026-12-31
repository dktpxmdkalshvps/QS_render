"""One-shot, opt-in backend Alpaca-to-Postgres temporary ingestion probe."""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from app.alpaca_data import AlpacaData, DataError
from app.database import engine
from app.ohlcv import validate_bar

SYMBOLS = ("AAPL", "MSFT", "NVDA")
NY = ZoneInfo("America/New_York")


def expected_days(end):
    import pandas_market_calendars as calendars
    schedule = calendars.get_calendar("NYSE").schedule(
        start_date=(end-timedelta(days=20)).astimezone(NY).date(),
        end_date=end.astimezone(NY).date())
    return [d.date().isoformat() for d, close in schedule.market_close.items()
            if close.to_pydatetime() <= end][-5:]


def collect(api, end, days):
    rows = {}
    # The start is a New York calendar date. Daily bars are timestamped at midnight NY.
    for page in api.bars(list(SYMBOLS), days[0], end.isoformat(), "raw"):
        for symbol, bars in page.items():
            if symbol not in SYMBOLS:
                raise DataError("Unexpected ticker")
            for bar in bars:
                stamp = datetime.fromisoformat(bar["t"].replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    raise DataError("Timezone missing")
                day = stamp.astimezone(NY).date().isoformat()
                if day not in days:
                    continue
                validate_bar(dict(open=bar["o"], high=bar["h"], low=bar["l"],
                                  close=bar["c"], rawClose=bar["c"], volume=bar["v"]))
                key = (symbol, day)
                if key in rows:
                    raise DataError("Duplicate bar")
                rows[key] = dict(symbol=symbol, day=day, o=bar["o"], h=bar["h"],
                                 l=bar["l"], c=bar["c"], v=bar["v"])
    missing = [(s, d) for s in SYMBOLS for d in days if (s, d) not in rows]
    if missing:
        raise DataError(f"Missing {len(missing)} expected daily bars")
    return list(rows.values())


def verify_temp(db_engine, rows):
    if db_engine.dialect.name != "postgresql":
        raise RuntimeError("PostgreSQL required")
    with db_engine.connect() as conn:
        transaction = conn.begin()
        try:
            conn.execute(text("CREATE TEMP TABLE qs_backend_probe (symbol text, day date, o double precision, h double precision, l double precision, c double precision, v bigint, PRIMARY KEY(symbol, day)) ON COMMIT DROP"))
            conn.execute(text("INSERT INTO qs_backend_probe VALUES (:symbol, :day, :o, :h, :l, :c, :v)"), rows)
            counts = dict(conn.execute(text("SELECT symbol, count(*) FROM qs_backend_probe GROUP BY symbol")).all())
            if sum(counts.values()) != len(rows) or set(counts) != set(SYMBOLS):
                raise RuntimeError("Row count mismatch")
            return counts
        finally:
            transaction.rollback()


def main():
    stage = "calendar"
    api = None
    try:
        # Historical SIP requires a delay. A one-day cutoff avoids current partial bars.
        end = datetime.now(timezone.utc) - timedelta(days=1)
        days = expected_days(end)
        if len(days) < 5:
            raise RuntimeError("Insufficient calendar")
        stage = "alpaca"
        api = AlpacaData()
        rows = collect(api, end, days)
        print(json.dumps(dict(event="backend_probe", stage=stage, outcome="ok",
                              rows=len(rows), metrics=api.metrics())), flush=True)
        stage = "postgres_temp"
        counts = verify_temp(engine, rows)
        print(json.dumps(dict(event="backend_probe", stage=stage, outcome="ok",
                              counts=counts, rolledBack=True)), flush=True)
        return 0
    except Exception as exc:
        # Do not print driver exception messages, connection URLs or credentials.
        print(json.dumps(dict(event="backend_probe", stage=stage, outcome="failed",
                              failure=type(exc).__name__,
                              metrics=api.metrics() if api else None)), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
