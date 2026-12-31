"""Collect current NASDAQ-100 daily bars from Alpaca in symbol batches.

Read-only market-data endpoint. Uses SIP adjusted bars and publishes an atomic,
local snapshot. A failed collection keeps the previous snapshot intact.
"""
import argparse
from datetime import datetime, timedelta, timezone
import json
import gzip
from pathlib import Path
import sys
import hashlib
import math
from zoneinfo import ZoneInfo

import pandas_market_calendars as mcal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.alpaca_data import AlpacaData, DataError
from app.database import SessionLocal
from app.models import NasdaqScannerSnapshot
from app.nasdaq_scanner import read_snapshot_payload
from app.ohlcv import validate_bar

ROOT = Path(__file__).resolve().parents[1]
ROSTER = ROOT / "data/nasdaq100-roster.json"
NY = ZoneInfo("America/New_York")
BATCH_SIZE = 20
SESSION_SETTLE = timedelta(minutes=20)
SIP_DELAY = timedelta(minutes=16)


def completed_sessions(now):
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    local_day = now.astimezone(NY).date()
    schedule = mcal.get_calendar("NASDAQ").schedule(
        start_date=local_day - timedelta(days=1500), end_date=local_day
    )
    cutoff = now - SESSION_SETTLE
    return [
        day.date().isoformat()
        for day, close in schedule.market_close.items()
        if close.to_pydatetime() <= cutoff
    ]


def query_end(last_session, now):
    if now.tzinfo is None:
        raise ValueError("Timezone-aware clock required")
    session_end = datetime.fromisoformat(last_session).replace(tzinfo=NY) + timedelta(days=1, seconds=-1)
    end = min(session_end, now - SIP_DELAY)
    if end.date().isoformat() < last_session:
        raise DataError("Latest session is not yet available")
    return end.isoformat()


def parse_bar(raw):
    stamp = datetime.fromisoformat(raw["t"].replace("Z", "+00:00")).astimezone(NY).date().isoformat()
    values = {key: float(raw[field]) for key, field in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"))}
    volume = int(raw["v"])
    return stamp, values, volume


def collect_snapshot(api, roster, sessions, now=None):
    now = now or datetime.now(timezone.utc)
    members = roster["members"]
    symbols = [m["ticker"] for m in members]
    if not symbols:
        raise DataError("Empty NASDAQ roster")
    if len(symbols) != len(set(symbols)):
        raise DataError("Duplicate roster symbol")
    if len(sessions) < 21:
        raise DataError("Insufficient completed sessions")
    allowed = set(sessions)
    start, end = sessions[0], query_end(sessions[-1], now)
    good, errors = {}, {}

    for offset in range(0, len(members), BATCH_SIZE):
        batch_members = members[offset:offset + BATCH_SIZE]
        batch = [m["ticker"] for m in batch_members]
        raw_bars = {}
        adjusted_bars = {}
        for page in api.bars(batch, start, end, "raw"):
            for ticker, values in page.items():
                if ticker not in batch:
                    raise DataError("Unexpected symbol in raw response")
                for item in values:
                    day, fields, volume = parse_bar(item)
                    if day in allowed:
                        if day in raw_bars.setdefault(ticker, {}):
                            raise DataError("Duplicate raw bar")
                        raw_bars[ticker][day] = (fields["close"], volume)
        for page in api.bars(batch, start, end, "all"):
            for ticker, values in page.items():
                if ticker not in batch:
                    raise DataError("Unexpected symbol in adjusted response")
                for item in values:
                    day, fields, volume = parse_bar(item)
                    if day in allowed:
                        if day in adjusted_bars.setdefault(ticker, {}):
                            raise DataError("Duplicate adjusted bar")
                        adjusted_bars[ticker][day] = (fields, volume)

        for member in batch_members:
            ticker = member["ticker"]
            bars = []
            for day in sessions:
                adjusted = adjusted_bars.get(ticker, {}).get(day)
                if adjusted is None:
                    continue
                raw = raw_bars.get(ticker, {}).get(day)
                if raw is None:
                    raise DataError("Adjusted bar without matching raw bar")
                fields, volume = adjusted
                bar = {"date": day, **fields, "rawClose": raw[0], "volume": raw[1]}
                validate_bar(bar)
                bars.append(bar)
            if len(bars) < 21 or [bar["date"] for bar in bars[-21:]] != sessions[-21:]:
                errors[ticker] = "INSUFFICIENT_21_SESSION_HISTORY"
                continue
            good[ticker] = {**member, "bars": bars}

    minimum_coverage = math.ceil(len(members) * 0.95)
    if len(good) < minimum_coverage:
        raise DataError("Insufficient 21-session coverage; previous PostgreSQL snapshot unchanged")
    snapshot = {
        "version": 1,
        "source": "alpaca_sip_adjusted_current_ndx_v1",
        "fetchedAt": now.isoformat(),
        "sessions": sessions,
        "roster": roster,
        "securities": good,
        "errors": errors,
    }
    return snapshot


def encode_snapshot(snapshot):
    payload = gzip.compress(json.dumps(snapshot, separators=(",", ":"), allow_nan=False).encode(), mtime=0)
    return payload, hashlib.sha256(payload).hexdigest()


def persist_snapshot(session, snapshot):
    payload, checksum = encode_snapshot(snapshot)
    row = session.get(NasdaqScannerSnapshot, 1)
    if row is None:
        row = NasdaqScannerSnapshot(
            id=1,
            source=snapshot["source"],
            fetched_at=datetime.fromisoformat(snapshot["fetchedAt"]),
            expected_count=len(snapshot["roster"]["members"]),
            collected_count=len(snapshot["securities"]),
            content_sha256=checksum,
            payload=payload,
        )
        session.add(row)
    else:
        row.source = snapshot["source"]
        row.fetched_at = datetime.fromisoformat(snapshot["fetchedAt"])
        row.expected_count = len(snapshot["roster"]["members"])
        row.collected_count = len(snapshot["securities"])
        row.content_sha256 = checksum
        row.payload = payload
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--if-due", action="store_true")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    sessions = completed_sessions(now)
    if not sessions:
        raise DataError("No completed NASDAQ sessions available")
    roster = json.loads(ROSTER.read_text())
    if args.if_due:
        with SessionLocal() as session:
            row = session.get(NasdaqScannerSnapshot, 1)
            if row is not None and row.source == "alpaca_sip_adjusted_current_ndx_v1":
                fetched = row.fetched_at
                if fetched.tzinfo is None:
                    fetched = fetched.replace(tzinfo=timezone.utc)
                if row.expected_count == len(roster["members"]) and row.collected_count >= math.ceil(row.expected_count * .95) and fetched.date() <= now.date() and now - fetched < timedelta(hours=6):
                    try:
                        old, _ = read_snapshot_payload(row.payload, row.content_sha256)
                        if old["sessions"][-1] == sessions[-1] and old["roster"] == roster and not old.get("errors"):
                            return
                    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
                        pass
    api = AlpacaData()
    snapshot = collect_snapshot(api, roster, sessions, now)
    with SessionLocal() as session:
        persist_snapshot(session, snapshot)
    metrics = api.metrics()
    print(json.dumps({
        "event": "nasdaq_alpaca_snapshot_complete",
        "latestSession": sessions[-1],
        "collected": len(snapshot["securities"]),
        "expected": len(snapshot["roster"]["members"]),
        "missing": len(snapshot["errors"]),
        "requestAttempts": metrics["attempts"],
        "httpStatuses": metrics["statuses"],
        "retryWaitSeconds": metrics["retryWaitSeconds"],
    }), flush=True)


if __name__ == "__main__":
    main()
