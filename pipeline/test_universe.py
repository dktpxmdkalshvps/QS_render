import unittest,tempfile,json
from datetime import date
from pathlib import Path
from universe import build_manifest
from market_pipeline import load_universe

class UniverseTests(unittest.TestCase):
    def test_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"source.csv"
            p.write_text("Symbol\n"+"\n".join(f"T{i}" for i in range(101)))
            m=build_manifest(p,"2026-12-14","fixture")
            q=Path(d)/"manifest.json"
            q.write_text(json.dumps(m))
            self.assertEqual(len(load_universe(q,date(2026,12,14))),101)
            self.assertEqual(len(m["input_sha256"]),64)
            with self.assertRaises(ValueError): load_universe(q,date(2026,12,15))
            p.write_text("Symbol\n"+"\n".join(["DUP"]*101))
            with self.assertRaises(ValueError): build_manifest(p,"2026-12-14","fixture")

