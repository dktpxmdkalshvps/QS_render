# NASDAQ-100 Alpaca scanner

The NASDAQ-100 scanner reads daily historical stock bars from Alpaca's market-data API. It uses the read-only data endpoint at `https://data.alpaca.markets` and never submits orders. API credentials are read from `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`.

## Collection path

The collector requests symbols in batches of 20 and follows Alpaca pagination. It fetches raw and fully adjusted SIP bars separately, uses raw close and raw volume for liquidity calculations, and uses adjusted OHLC for price history. It waits until the last completed NASDAQ session is settled and requires every accepted ticker to contain that session plus the preceding 20 consecutive sessions. Below 95% ticker coverage it does not publish a replacement.

The Render start script launches one collector loop only when `QS_NASDAQ_SOURCE=alpaca_sip_adjusted_current_ndx_v1`, a 32-character `QS_NASDAQ_PRIVATE_TOKEN`, and both Alpaca credentials are configured. Yahoo theme configuration remains independent. Collection writes one compressed, checksummed snapshot to the PostgreSQL `nasdaq_scanner_snapshots` table in a transaction. Failed collection or DB commit leaves the previous published snapshot intact. The `QS_NASDAQ_SOURCE` and `QS_NASDAQ_PRIVATE_TOKEN` settings are independent of `QS_PUBLIC_THEME_SOURCE`.

## Verification

Run the backend test suite with `python -m unittest discover -s tests -p 'test_*.py' -v`. Unit tests mock Alpaca responses and do not need credentials. Live provider access still depends on the configured Alpaca feed entitlement. The scanner response reports the roster size, collected count, missing symbols, fetch time, provider, and latest completed session.

The NASDAQ endpoint requires `QS_NASDAQ_SOURCE=alpaca_sip_adjusted_current_ndx_v1` plus `Authorization: Bearer <QS_NASDAQ_PRIVATE_TOKEN>` and sets `Cache-Control: private, no-store`. Its source setting and private token are separate from Yahoo theme settings. The Alembic migration creates a single-row snapshot table. The Blueprint declares a separate NASDAQ source identifier and prompts the operator to provide the private token. Applying this migration to the production database and setting the secret require a separately reviewed operational step. This PR does not execute migrations in production, deploy, or merge.
