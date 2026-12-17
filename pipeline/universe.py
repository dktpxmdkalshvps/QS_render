"""Build a dated universe from an authorized constituent CSV, not ETF holdings."""
import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
from market_pipeline import load_universe, SYMBOL

def build_manifest(path, effective_date, source):
    date.fromisoformat(effective_date)
    if not source.strip():
        raise ValueError("Source required")
    raw=Path(path).read_bytes()
    import io
    reader=csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if not reader.fieldnames or "Symbol" not in reader.fieldnames:
        raise ValueError("CSV requires Symbol column")
    symbols=[row["Symbol"].strip().upper() for row in reader]
    if not 100<=len(symbols)<=110 or len(set(symbols))!=len(symbols) or not all(SYMBOL.fullmatch(s) for s in symbols):
        raise ValueError("Invalid NASDAQ-100 constituents")
    return {"effective_date":effective_date,"source":source,"symbols":sorted(symbols),
            "input_sha256":hashlib.sha256(raw).hexdigest()}

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--csv",required=True)
    p.add_argument("--effective-date",required=True)
    p.add_argument("--source",required=True)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    manifest=build_manifest(a.csv,a.effective_date,a.source)
    with Path(a.output).open("x",encoding="utf-8") as f:
        json.dump(manifest,f,indent=2)
    print(f"Validated {len(manifest['symbols'])} constituents")
if __name__=="__main__": main()

