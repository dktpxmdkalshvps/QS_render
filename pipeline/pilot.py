"""Small personal-research pilot; no production writer or public-source activation."""
import argparse
import hashlib
import json
import os
from datetime import date, datetime, timezone
from sqlalchemy import create_engine
from backfill import expected_sessions, fetch_yahoo, guard, normalize, run
from market_pipeline import SYMBOL


def pilot_symbols(value):
    symbols = value.split(',')
    if not 1 <= len(symbols) <= 5 or len(set(symbols)) != len(symbols):
        raise ValueError('Choose 1 to 5 unique symbols')
    if 'QQQ' not in symbols or any(not SYMBOL.fullmatch(s) for s in symbols):
        raise ValueError('Valid uppercase symbols including benchmark QQQ required')
    return symbols


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--symbols', default='QQQ,AAPL,MSFT,NVDA')
    p.add_argument('--start', required=True, type=date.fromisoformat)
    p.add_argument('--end', required=True, type=date.fromisoformat)
    p.add_argument('--allow-personal-research', action='store_true')
    p.add_argument('--persist-test-db', action='store_true')
    p.add_argument('--refresh', action='store_true')
    args = p.parse_args()
    if not args.allow_personal_research:
        p.error('Confirm provider rights for personal research')
    try:
        symbols = pilot_symbols(args.symbols)
    except ValueError as exc:
        p.error(str(exc))
    now = datetime.now(timezone.utc)
    # Validate completion before any provider request.
    sessions = expected_sessions(args.start, args.end)
    from datetime import timedelta
    if max(sessions.values()) + timedelta(minutes=20) > now:
        p.error('Range includes unfinished session')
    if args.persist_test_db:
        engine = create_engine(os.environ['DATABASE_URL'].replace('postgresql://', 'postgresql+psycopg://', 1))
        try:
            guard(engine)  # before any request
            identity = hashlib.sha256(json.dumps(symbols).encode()).hexdigest()
            result = run(engine, symbols, args.start, args.end, identity, now, refresh=args.refresh)
        finally:
            engine.dispose()
        print(json.dumps(result))
        if result['failures']:
            raise SystemExit(1)
    else:
        counts = {s: len(normalize(s, fetch_yahoo(s, args.start, args.end), sessions, now)) for s in symbols}
        print(json.dumps({'persisted': False, 'source': 'yahoo_history_research', 'validated': counts}))


if __name__ == '__main__':
    main()
