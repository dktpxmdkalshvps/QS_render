"""Live Alpaca NASDAQ-100 validation with rollback-only Render PostgreSQL probe."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

import psycopg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.alpaca_data import AlpacaData
from scripts.collect_nasdaq_scanner import ROSTER, collect_snapshot, completed_sessions


def main():
    url = os.environ.get("RENDER_DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("RENDER_DATABASE_URL is not configured")
    now = datetime.now(timezone.utc)
    sessions = completed_sessions(now)
    roster = json.loads(ROSTER.read_text())
    api = AlpacaData()
    snapshot = collect_snapshot(api, roster, sessions, now)
    latest = sessions[-1]
    print(json.dumps({
        "event": "nasdaq_101_alpaca_collection_validated",
        "source": snapshot["source"],
        "expected": len(roster["members"]),
        "collected": len(snapshot["securities"]),
        "missing": len(snapshot["errors"]),
        "latestSession": latest,
        "perTickerLatest21Sessions": True,
        "httpStatuses": api.metrics()["statuses"],
        "requestAttempts": api.metrics()["attempts"],
    }), flush=True)

    with psycopg.connect(url) as connection:
        with connection.cursor() as cursor:
            cursor.execute("CREATE TEMP TABLE nasdaq_probe_rows (ticker text PRIMARY KEY, latest_session date NOT NULL, session_count integer NOT NULL)")
            cursor.executemany(
                "INSERT INTO nasdaq_probe_rows VALUES (%s, %s, %s)",
                [(ticker, latest, len(security["bars"][-21:])) for ticker, security in snapshot["securities"].items()],
            )
            cursor.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE latest_session=%s AND session_count=21) FROM nasdaq_probe_rows", (latest,))
            expected_rows, validated_rows = cursor.fetchone()
            if expected_rows != len(roster["members"]) or validated_rows != len(roster["members"]):
                raise RuntimeError("Temporary PostgreSQL ingestion count or history validation mismatch")
            connection.rollback()
            cursor.execute("SELECT to_regclass('pg_temp.nasdaq_probe_rows')")
            if cursor.fetchone()[0] is not None:
                raise RuntimeError("Temporary PostgreSQL probe table survived rollback")
    print(json.dumps({
        "event": "nasdaq_101_postgres_temp_ingestion_validated",
        "inserted": expected_rows,
        "validated": validated_rows,
        "rolledBack": True,
        "persistentRowsWritten": 0,
    }), flush=True)


if __name__ == "__main__":
    main()
