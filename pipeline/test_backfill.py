import unittest
from datetime import datetime,date,timezone
import pandas as pd
from backfill import window,expected_sessions,normalize,run_key

NOW=datetime(2026,12,14,21,20,tzinfo=timezone.utc)

def fixture(start,end):
    days=list(expected_sessions(start,end))
    return pd.DataFrame({"Open":10,"High":12,"Low":9,"Close":11,"Volume":100,
        "Adj Close":10.5,"Dividends":0.1,"Stock Splits":2,"Capital Gains":0},
        index=pd.DatetimeIndex(days,tz="America/New_York"))

class BackfillTests(unittest.TestCase):
    def test_window(self):
        start,end=window(NOW)
        self.assertEqual((start,end),(date(2024,12,14),date(2026,12,14)))
        self.assertEqual(window(datetime(2026,12,14,21,19,tzinfo=timezone.utc))[1],date(2026,12,11))
    def test_two_years(self):
        start,end=window(NOW)
        sessions=expected_sessions(start,end)
        self.assertTrue(480<len(sessions)<520)
        rows=normalize("QQQ",fixture(start,end),sessions,NOW)
        self.assertEqual(len(rows),len(sessions))
        self.assertEqual(float(rows[0]["adjusted"]),10.5)
        self.assertEqual(float(rows[0]["splits"]),2)
    def test_invalid(self):
        start,end=date(2026,12,10),date(2026,12,14)
        s=expected_sessions(start,end)
        f=fixture(start,end)
        for bad in (f.iloc[:-1],pd.concat([f,f.iloc[:1]]),f.drop(columns=["Adj Close"]),f.assign(Dividends=-1),f.assign(**{"Adj Close":float("nan")})):
            with self.assertRaises(ValueError): normalize("QQQ",bad,s,NOW)
    def test_key(self):
        a,b=window(NOW)
        self.assertEqual(run_key(["QQQ","NVDA"],a,b,"h","s"),run_key(["NVDA","QQQ"],a,b,"h","s"))
        self.assertNotEqual(run_key(["QQQ"],a,b,"h","s"),run_key(["QQQ"],a,b,"other","s"))

