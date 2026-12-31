import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch
from app.nasdaq_temp_probe import run

SLOT = datetime(2026, 12, 30, 20, 45, tzinfo=timezone.utc)


class TempProbeTests(unittest.TestCase):
    def test_success_rolls_back(self):
        engine = MagicMock()
        engine.dialect.name = "postgresql"
        conn = engine.connect.return_value.__enter__.return_value
        conn.execute.return_value.scalar_one.return_value = 2
        with patch("app.nasdaq_temp_probe.fetch", return_value={
            (s, SLOT): dict(o=10,h=12,l=9,c=11,v=100) for s in ["AAPL","MSFT"]
        }):
            self.assertEqual(run(engine, None, ["AAPL","MSFT"], SLOT), 2)
        conn.begin.return_value.rollback.assert_called_once()

    def test_missing_never_connects(self):
        engine = MagicMock()
        with patch("app.nasdaq_temp_probe.fetch", return_value={}):
            with self.assertRaises(ValueError):
                run(engine, None, ["AAPL"], SLOT)
        engine.connect.assert_not_called()

    def test_insert_error_rolls_back(self):
        engine = MagicMock()
        engine.dialect.name = "postgresql"
        conn = engine.connect.return_value.__enter__.return_value
        conn.execute.side_effect = RuntimeError("failure")
        with patch("app.nasdaq_temp_probe.fetch", return_value={
            ("AAPL", SLOT): dict(o=10,h=12,l=9,c=11,v=100)
        }):
            with self.assertRaises(RuntimeError):
                run(engine, None, ["AAPL"], SLOT)
        conn.begin.return_value.rollback.assert_called_once()
