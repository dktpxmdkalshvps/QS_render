# Private S&P 500 scanner

The scanner uses Alpaca historical SIP bars, never the paper trading endpoint. It does not submit orders or access accounts. The provider key pair is read only from `ALPACA_API_KEY` and `ALPACA_SECRET_KEY`. The fixed data host is `https://data.alpaca.markets`.

## Configuration

Set a separate, randomly generated `QS_SP500_PRIVATE_TOKEN` of at least 32 characters in Render. Keep it in the same secret environment settings as the Alpaca keys. Enter it in the web page to access the scanner; the browser holds it in memory until refresh or lock. Never commit or send any of these values in chat. Without the token the collector and private endpoint are disabled.

Alpaca restricts redistribution of its market data. This route requires a bearer token and sends no-store responses. Keep access personal and review the applicable data agreement before sharing the dashboard or its output. See https://alpaca.markets/support/redistribute-alpaca-api and https://alpaca.markets/disclosures.

## Collection

At service start a single background loop checks every 30 minutes. It collects after the latest NYSE session has closed for 20 minutes. It follows every page for batches of 20 symbols, requests raw and fully adjusted bars separately and keeps up to 460 sessions. Volume Z uses split-adjusted volume, price thresholds use raw close, and dollar volume uses raw close times raw volume. A failed run leaves the previous snapshot intact. More than 2% missing latest bars aborts publication; smaller gaps are labeled partial. Data is stored in an atomic, local SQLite snapshot, outside the application tree. Render's filesystem is ephemeral, so a restart may require a full recollection. Free services may sleep and cannot guarantee an exact schedule.

The roster is the current public Wikipedia constituent list, observed at the date in `data/sp500-roster.json`. Review and update it as constituents change. It is not an official point-in-time history and historical statistics retain survivorship bias. Ticker changes or unavailable bars can require roster/provider review. No delisting return is fabricated.

The read-only `GET /scanner/sp500` endpoint requires `Authorization: Bearer <private token>`. It reports source, coverage, observation time, last completed session and missing symbols. Five-session returns use next-session adjusted open to fifth-session adjusted close. The equal-weight current-roster benchmark requires 95% outcome coverage. The strategy's round-trip cost is twice the one-way input; benchmark costs are zero.

## Verification

Run `python -m unittest discover -s tests -p 'test_*.py' -v`. Tests use synthetic bars and do not access credentials. After merging and deployment, check Render logs for `sp500_snapshot_complete` and verify the private page's collected/expected counts. A 401 indicates an invalid private token, 503 may mean missing configuration or an unavailable snapshot. Provider 401/403 errors appear only as status codes in collector logs. Do not treat CI success as proof of live Alpaca entitlement.
