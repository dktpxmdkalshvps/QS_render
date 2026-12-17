import unittest
from datetime import datetime, timezone
from scheduled import due


def instant(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)


class ScheduledTests(unittest.TestCase):
    def test_seasonal_and_late_ticks(self):
        self.assertEqual(due(instant('2026-07-06T13:50'))[0], 'open')
        self.assertIsNone(due(instant('2026-07-06T14:50')))
        self.assertIsNone(due(instant('2026-12-14T13:50')))
        self.assertEqual(due(instant('2026-12-14T14:50'))[0], 'open')
        self.assertEqual(due(instant('2026-12-14T21:20'))[0], 'close')
        self.assertIsNone(due(instant('2026-12-14T21:50')))

    def test_holiday_and_early_close(self):
        self.assertIsNone(due(instant('2026-12-25T21:20')))
        self.assertIsNone(due(instant('2026-12-13T21:20')))
        self.assertEqual(due(instant('2026-11-27T18:20'))[0], 'early_close')
        self.assertIsNone(due(instant('2026-11-27T21:20')))
