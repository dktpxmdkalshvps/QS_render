# NASDAQ-100 Alpaca scanner

The NASDAQ-100 scanner reads daily historical stock bars from Alpaca's market-data API. It uses the read-only data endpoint at `https://data.alpaca.markets` and never submits orders. API credentials are read from `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`.

## Collection path

The collector requests symbols in batches of 20 and follows Alpaca pagination. It fetches raw and fully adjusted SIP bars separately, uses raw close and raw volume for liquidity calculations, and uses adjusted OHLC for price history. It waits until the last completed NASDAQ session is settled, validates every OHLCV bar, and atomically replaces the prior compressed snapshot only after successful collection.

The Render start script launches one collector loop when both Alpaca credentials are configured and the existing scanner source gate is enabled. It retries every 30 minutes. The snapshot defaults to `/tmp/qs-nasdaq/nasdaq100-scanner.json.gz`, which is ephemeral on Render. After service restart, collection runs again before the endpoint can serve the snapshot. This is a service-local cache, not durable database storage.

## Verification

Run the backend test suite with `python -m unittest discover -s tests -p 'test_*.py' -v`. Unit tests mock Alpaca responses and do not need credentials. Live provider access still depends on the configured Alpaca feed entitlement. The scanner response reports the roster size, collected count, missing symbols, fetch time, provider, and latest completed session.

The NASDAQ route remains subject to the existing `QS_PUBLIC_THEME_SOURCE` source gate. This PR does not change Render environment variables, the database, user permissions, deployment, or merge state.
