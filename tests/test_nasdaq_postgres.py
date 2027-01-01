"""Run only against the disposable database provided by the NASDAQ migration CI job."""
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.models import NasdaqScannerSnapshot
from app.nasdaq_scanner import read_snapshot_payload
from app.schema_check import assert_runtime_schema
from scripts.collect_nasdaq_scanner import persist_snapshot

URL = os.environ.get("QS_TEST_NASDAQ_POSTGRES_URL", "")


@unittest.skipUnless(URL, "disposable NASDAQ PostgreSQL not configured")
class NasdaqMigrationTests(unittest.TestCase):
    def test_previous_revision_upgrade_and_snapshot_round_trip(self):
        url = make_url(URL)
        if url.get_backend_name() != "postgresql" or url.host not in ("127.0.0.1", "localhost") or url.database != "qs_nasdaq_ci":
            self.fail("Refusing to migrate a non-local or non-CI database")
        engine = create_engine(URL)
        self.addCleanup(engine.dispose)
        root = Path(__file__).resolve().parents[1]
        cfg = Config(str(root / "alembic.ini"))
        cfg.set_main_option("script_location", str(root / "alembic"))
        with patch("app.config.get_settings") as settings:
            settings.return_value.database_url = URL
            command.upgrade(cfg, "202605150001")
            # New release must start on the previous schema; NASDAQ remains unavailable.
            assert_runtime_schema(engine)
            from sqlalchemy import inspect
            self.assertFalse(inspect(engine).has_table('nasdaq_scanner_snapshots'))
            with engine.begin() as conn:
                conn.execute(text("CREATE TABLE ci_preservation_marker (value text NOT NULL)"))
                conn.execute(text("INSERT INTO ci_preservation_marker VALUES ('preserved')"))
            command.upgrade(cfg, "head")
        assert_runtime_schema(engine)
        with engine.connect() as conn:
            self.assertEqual(conn.execute(text("SELECT value FROM ci_preservation_marker")).scalar_one(), "preserved")
        sessions = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(21)]
        member = {"ticker": "TEST", "name": "Test"}
        bars = [{"date": day, "open": 100, "high": 103, "low": 99, "close": 101,
                 "rawClose": 101, "volume": 1000 + i * 10} for i, day in enumerate(sessions)]
        snapshot = {"version": 1, "source": "alpaca_sip_adjusted_current_ndx_v1",
                    "fetchedAt": datetime.now(timezone.utc).isoformat(), "sessions": sessions,
                    "roster": {"members": [member], "source": "test", "observedAt": "test"},
                    "securities": {"TEST": {**member, "bars": bars}}, "errors": {}}
        Session = sessionmaker(bind=engine)
        with Session() as db:
            persist_snapshot(db, snapshot)
        with Session() as db:
            row = db.get(NasdaqScannerSnapshot, 1)
            loaded, prepared = read_snapshot_payload(row.payload, row.content_sha256)
            self.assertEqual(loaded, snapshot)
            self.assertEqual(len(prepared[sessions[-1]]), 1)


if __name__ == "__main__":
    unittest.main()
