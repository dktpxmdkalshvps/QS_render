import unittest
from datetime import datetime,timezone
from market_pipeline import session_for,validate

def utc(s): return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)
class PipelineTests(unittest.TestCase):
    def test_dst(self):
        self.assertIsNotNone(session_for(utc("2026-07-06T13:50"),"open"))
        self.assertIsNotNone(session_for(utc("2026-12-14T14:50"),"open"))
        self.assertIsNone(session_for(utc("2026-12-14T13:50"),"open"))
    def test_holidays(self):
        self.assertIsNone(session_for(utc("2026-12-25T21:20"),"close"))
        self.assertIsNone(session_for(utc("2026-12-13T21:20"),"close"))
    def test_early_close(self):
        self.assertIsNotNone(session_for(utc("2026-11-27T18:20"),"early_close"))
        self.assertIsNone(session_for(utc("2026-11-27T18:19"),"early_close"))
        self.assertIsNone(session_for(utc("2026-11-27T21:20"),"close"))
        self.assertIsNone(session_for(utc("2026-12-14T18:20"),"early_close"))
    def test_open_delay(self):
        self.assertIsNone(session_for(utc("2026-12-14T21:20"),"open"))
    def test_ohlcv(self):
        self.assertEqual(validate("NVDA",[10,12,9,11,100],"close")[-1],100)
        for bad in ([10,8,9,11,100],[10,12,9,11,float("nan")],[10,12,9,11,0],[10,12,9,11,1.5]):
            with self.assertRaises(ValueError): validate("NVDA",bad,"close")
if __name__=="__main__": unittest.main()

