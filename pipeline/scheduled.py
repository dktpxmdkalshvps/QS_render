"""Inactive schedule entry point, collection validation only; no persistence."""
import argparse
from datetime import datetime, timedelta, timezone
from market_pipeline import collect_batch, load_universe, session_for


def due(now):
    for slot in ('open', 'early_close', 'close'):
        session = session_for(now, slot)
        if session is None:
            continue
        day, start, end = session
        target = (start if slot == 'open' else end) + timedelta(minutes=20)
        # Reject the other season's tick and runs delayed more than 30 minutes.
        if now < target + timedelta(minutes=30):
            return slot, session
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--universe', required=True)
    p.add_argument('--allow-personal-research', action='store_true')
    args = p.parse_args()
    if not args.allow_personal_research:
        p.error('Confirm personal-research data rights')
    now = datetime.now(timezone.utc)
    selected = due(now)
    if selected is None:
        print('Skipped: holiday, weekend, wrong seasonal tick or delayed execution')
        return
    slot, (day, start, end) = selected
    symbols = load_universe(args.universe, day) + ['QQQ']
    if len(set(symbols)) != len(symbols):
        p.error('Benchmark QQQ must not appear in constituents')
    bars = collect_batch(symbols, day, start, end, 'open' if slot == 'open' else 'close', now)
    print(f'Validated {len(bars)} bars for {day}/{slot}; persisted=false')


if __name__ == '__main__':
    main()
