import unittest
from unittest.mock import MagicMock

from app.backend_ingestion_probe import collect, verify_temp, SYMBOLS
from app.alpaca_data import DataError
from datetime import datetime, timezone


class ProbeTests(unittest.TestCase):
    def test_missing_bars_fail(self):
        api = MagicMock()
        api.bars.return_value = iter([{}])
        with self.assertRaisesRegex(DataError, "Missing"):
            collect(api, datetime.now(timezone.utc), ["2026-12-28"])

    def test_duplicate_bars_fail(self):
        bar = dict(t="2026-12-28T05:00:00Z", o=10, h=12, l=9, c=11, v=100)
        api = MagicMock()
        api.bars.return_value = iter([{"AAPL": [bar, bar]}])
        with self.assertRaisesRegex(DataError, "Duplicate"):
            collect(api, datetime.now(timezone.utc), ["2026-12-28"])

    def test_rollback_on_insert_failure(self):
        engine = MagicMock()
        engine.dialect.name = "postgresql"
        conn = engine.connect.return_value.__enter__.return_value
        tx = conn.begin.return_value
        conn.execute.side_effect = RuntimeError("insert failure")
        with self.assertRaises(RuntimeError):
            verify_temp(engine, [{}])
        tx.rollback.assert_called_once()
        tx.commit.assert_not_called()
