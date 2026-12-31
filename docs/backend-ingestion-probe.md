# Backend ingestion probe

The probe runs inside the backend process environment and uses its Alpaca configuration and SQLAlchemy engine. It fetches raw SIP daily bars for AAPL, MSFT and NVDA for the last five completed sessions, validates OHLCV and checks for missing or duplicate bars. It inserts into a PostgreSQL temporary table, checks counts and rolls back.

## Run

With the backend environment configured, run `python -m app.backend_ingestion_probe`. The optional `QS_RUN_BACKEND_PROBE=1` startup flag runs it in the background on boot. Clear the flag after collecting logs to avoid repeat runs. Enabling the flag or deploying changes to production requires an operator decision.

Search Render app logs for `backend_probe`. The Alpaca stage reports HTTP status counts through metrics. A 401 indicates authentication failure; 403 indicates entitlement or access restrictions; 429 indicates rate limiting. The PostgreSQL stage reports per-symbol counts after rollback. Credentials and connection strings are never printed by the probe.

The probe uses the configured backend database identity and needs TEMP permission. It does not change privileges or validate least privilege. Review the connection's TLS settings and account grants separately. No persistent tables are modified.

## Limits

This tests three symbols and daily SIP data. It does not validate the full NASDAQ-100 roster, production table schema, scheduled collector or UI. Verify those separately after the sample succeeds. The existing collector still targets S&P 500.
