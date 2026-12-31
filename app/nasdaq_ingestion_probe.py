"""Opt-in NASDAQ-100 current-roster SIP read probe. No database writes."""
import json
from datetime import datetime, timezone
from pathlib import Path
from app.alpaca_data import AlpacaData
from app.intraday.market import due, fetch


def main():
    roster = json.loads((Path(__file__).resolve().parents[1] / "data/nasdaq100-roster.json").read_text())
    symbols = [member["ticker"] for member in roster["members"]]
    if not symbols or len(symbols) != len(set(symbols)):
        raise ValueError("Invalid NASDAQ roster")
    slots = [due(datetime.now(timezone.utc))[-1][-1]]
    api = AlpacaData()
    try:
        rows = fetch(api, symbols, slots)
        missing = [symbol for symbol in symbols if (symbol, slots[0]) not in rows]
        print(json.dumps(dict(event="nasdaq_probe", expected=len(symbols),
                              valid=len(symbols)-len(missing), missing=missing,
                              slot=slots[0].isoformat(), source=roster["source"],
                              observedAt=roster["observedAt"], metrics=api.metrics())), flush=True)
        return 1 if missing else 0
    except Exception as exc:
        print(json.dumps(dict(event="nasdaq_probe", outcome="failed",
                              failure=type(exc).__name__, metrics=api.metrics())), flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
