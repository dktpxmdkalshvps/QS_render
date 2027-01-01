# NASDAQ-100 Alpaca scanner

The NASDAQ-100 scanner reads daily historical stock bars from Alpaca's market-data API. It uses the read-only data endpoint at `https://data.alpaca.markets` and never submits orders. API credentials are read from `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`.

## Collection path

The collector requests symbols in batches of 20 and follows Alpaca pagination. It fetches raw and fully adjusted SIP bars separately, uses raw close and raw volume for liquidity calculations, and uses adjusted OHLC for price history. It waits until the last completed NASDAQ session is settled and requires every accepted ticker to contain that session plus the preceding 20 consecutive sessions. Below 95% ticker coverage it does not publish a replacement.

The Render start script launches one collector loop only when `QS_NASDAQ_SOURCE=alpaca_sip_adjusted_current_ndx_v1`, a 32-character `QS_NASDAQ_PRIVATE_TOKEN`, and both Alpaca credentials are configured. Yahoo theme configuration remains independent. Collection writes one compressed, checksummed snapshot to the PostgreSQL `nasdaq_scanner_snapshots` table in a transaction. Failed collection or DB commit leaves the previous published snapshot intact. The `QS_NASDAQ_SOURCE` and `QS_NASDAQ_PRIVATE_TOKEN` settings are independent of `QS_PUBLIC_THEME_SOURCE`.

## Verification

Run the backend test suite with `python -m unittest discover -s tests -p 'test_*.py' -v`. Unit tests mock Alpaca responses and do not need credentials. Live provider access still depends on the configured Alpaca feed entitlement. The scanner response reports the roster size, collected count, missing symbols, fetch time, provider, and latest completed session.

The NASDAQ endpoint requires `QS_NASDAQ_SOURCE=alpaca_sip_adjusted_current_ndx_v1` plus `Authorization: Bearer <QS_NASDAQ_PRIVATE_TOKEN>` and sets `Cache-Control: private, no-store`. Its source setting and private token are separate from Yahoo theme settings. The Alembic migration creates a single-row snapshot table. The Blueprint declares a separate NASDAQ source identifier and prompts the operator to provide the private token. Applying this migration to the production database and setting the secret require a separately reviewed operational step. This PR does not execute migrations in production, deploy, or merge.

## Deployment order

The new release accepts only the immediately previous revision `202605150001` as an
additive rollout bridge to `202612310002`. All existing tables and columns are
still checked. The NASDAQ endpoint returns 503 until its table and snapshot exist.

1. Verify the disposable PostgreSQL 16/18 migration contract and obtain a verified
   production backup and rollback plan. Review the production target and revision.
2. Deploy the bridge release with NASDAQ collection disabled. Confirm the existing
   API is healthy and old instances have drained. Do not apply the migration while
   old instances with strict revision checks may restart.
3. With separate approval, run `alembic upgrade 202612310002` once against the
   verified target. Confirm the revision, new table and existing data. Never use
   `stamp` to bypass the migration.
4. Configure the NASDAQ source and private token, then enable collection in a
   separately reviewed deployment. Confirm the snapshot, API source, expected
   latest session and counts before enabling the frontend. Roll back the app only
   after checking its schema compatibility. Keep the additive table and backup
   until recovery has been verified.

Production migration, configuration, deployment and merge are not performed by CI.
