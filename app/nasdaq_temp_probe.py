"""Opt-in NASDAQ SIP to PostgreSQL temporary ingestion check."""
import json
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import text
from app.alpaca_data import AlpacaData
from app.database import engine
from app.intraday.market import due, fetch


def run(db_engine, api, symbols, slot):
    if not symbols or len(symbols) != len(set(symbols)):
        raise ValueError("Invalid roster")
    data = fetch(api, symbols, [slot])
    missing = [s for s in symbols if (s, slot) not in data]
    if missing:
        raise ValueError("Missing bars")
    if db_engine.dialect.name != "postgresql":
        raise ValueError("PostgreSQL required")
    rows = [dict(symbol=s, ts=slot, **data[s, slot]) for s in symbols]
    with db_engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.execute(text("CREATE TEMP TABLE qs_ndx_probe (symbol text, ts timestamptz, o double precision, h double precision, l double precision, c double precision, v bigint, PRIMARY KEY(symbol,ts)) ON COMMIT DROP"))
            conn.execute(text("INSERT INTO qs_ndx_probe VALUES (:symbol,:ts,:o,:h,:l,:c,:v)"), rows)
            count = conn.execute(text("SELECT count(*) FROM qs_ndx_probe")).scalar_one()
            if count != len(symbols):
                raise ValueError("Count mismatch")
        finally:
            tx.rollback()
    return count


def main():
    stage = "setup"
    api = None
    try:
        roster = json.loads((Path(__file__).resolve().parents[1] / "data/nasdaq100-roster.json").read_text())
        symbols = [m["ticker"] for m in roster["members"]]
        slot = due(datetime.now(timezone.utc))[-1][-1]
        api = AlpacaData()
        stage = "fetch_and_temp"
        count = run(engine, api, symbols, slot)
        print(json.dumps(dict(event="nasdaq_temp_probe", outcome="ok", count=count,
                              expected=len(symbols), rolledBack=True, slot=slot.isoformat(),
                              metrics=api.metrics())), flush=True)
        return 0
    except Exception as exc:
        print(json.dumps(dict(event="nasdaq_temp_probe", outcome="failed", stage=stage,
                              failure=type(exc).__name__, metrics=api.metrics() if api else None)), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
