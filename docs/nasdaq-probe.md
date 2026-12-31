# NASDAQ coverage probe

Run `python -m app.nasdaq_ingestion_probe` inside the backend environment, or set `QS_RUN_NASDAQ_PROBE=1` for an opt-in startup check. Clear the flag after checking logs.

The probe reads the existing data/nasdaq100-roster.json and requests the latest closed delayed SIP 15-minute bar for each symbol. It reports missing symbols, HTTP metrics, source and roster observation date. It uses the existing batch fetcher. No database writes occur.

The roster is a secondary-source snapshot observed 2026-12-22. Confirm current membership against Nasdaq before treating coverage as official. A successful probe does not establish historical coverage, point-in-time membership or database ingestion. Existing S&P 500 collection remains unchanged.
