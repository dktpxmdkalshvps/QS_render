"""Read-only delayed SIP diagnostics. No web endpoint, DB, or price logging."""
import json
import time
from datetime import datetime, timezone

from app.alpaca_data import AlpacaData
from app.intraday.market import due, fetch
from app.sp500_collect import ROSTER


def coverage(expected, valid):
    return dict(expected=expected, valid=valid,
                coveragePct=None if valid is None else round(100*valid/expected, 3))


def probe(symbols, now, factory=AlpacaData):
    slot = due(now)[-1][-1]
    if not symbols or len(set(symbols)) != len(symbols):
        raise ValueError('Invalid roster')
    for phase, batch in [('sample', ['AAPL', 'MSFT', 'NVDA']), ('universe', symbols)]:
        api = factory()
        start = time.perf_counter()
        result = dict(event='sip_probe', phase=phase, timeframe='15Min',
                      barStart=slot.isoformat(), feed='sip', **coverage(len(batch), None))
        try:
            rows = fetch(api, batch, [slot])
            missing = [ticker for ticker in batch if (ticker, slot) not in rows]
            result.update(coverage(len(batch), len(batch)-len(missing)))
            result['missing'] = missing
            result['outcome'] = 'ok' if not missing else 'partial'
        except Exception as exc:
            result.update(outcome='failed', failure=type(exc).__name__)
        result.update(api.metrics(), elapsedMs=round((time.perf_counter()-start)*1000, 2))
        print(json.dumps(result), flush=True)
        if result['outcome'] == 'failed':
            return False
    return len(missing)*100 <= len(symbols)*2


if __name__ == '__main__':
    members = json.loads(ROSTER.read_text())['members']
    if not probe([m['ticker'] for m in members], datetime.now(timezone.utc)):
        raise SystemExit(1)
