# Public market-data integrity

## Observed production behavior (2026-12-15)
Vercel uses QS_front and Render uses QS_render, not the QuantScreen monorepo.
API connectivity and DB health succeed, but compatibility routes generate prices,
financials, indices, FX, event dates, signals and forecasts. These are not current
market observations. Phase 1–3 ingestion remains limited to disposable PostgreSQL;
merging those PRs did not activate operational ingestion or deploy API changes.

## This change
- Remove fabricated values, seed themes, and untraceable calendar events from public compatibility routes.
- Empty market/theme/calendar responses are explicit; remove frontend placeholder values and live/update-time claims.
- Stock detail reads stored daily_prices only for the exact QS_PUBLIC_PRICE_SOURCE.
  The default is disabled; fixture/portfolio/sample sources are always excluded.
- Show source, observed timestamp, session date, and unadjusted daily-close label.
  Currency is USD and only known US-market stocks are eligible.
- Missing/unmigrated/invalid/future data returns DATA_UNAVAILABLE (503).
- No assumed market caps, risk scores, theme scores or fundamental ratios.
- No unvalidated percent change across corporate actions, synthetic charts, buy
  signals, or fake Prophet/ARIMA forecasts.
- No new DB schema, migrations, production writes, active schedule, paid resource,
  or merge/deploy action. Legacy CRUD administration routes are unchanged.

## Limits and completion criteria
This is a publication correctness fix, not completed live-data activation. Theme
screens remain unavailable until a verified fundamental/scoring feed is connected.
Index/FX and economic/earnings calendar feeds also remain unconnected. Stock detail
can serve historical observations when authorized ingestion and source configuration
are present; lack of a new observation is not hidden by a fresh response timestamp.
The current daily-price pipeline requires operator confirmation of provider usage
rights and a dated NASDAQ-100 manifest; its disposable-DB restriction is preserved.
Do not configure research-only rows for public redistribution without authorization.
No live Yahoo acquisition or production backfill was performed in this change.

Before activation: obtain/verify source and constituent manifest; verify actual
provider responses in research mode; secure a verified production backup; review a
separate production ingestion change; load/check completed-session observations;
configure the approved publication source; then compare UI/API/provider values.
The current universe is not historical index membership. Quotes are daily closes,
not real-time. Stale dates remain visible. Corporate actions must be incorporated
before publishing percent changes, technical signals or valuation metrics.

## Validation
Ten isolated SQLite/FastAPI tests cover seed exclusion, source configuration,
missing schema/data, invalid/future OHLCV, original timestamps, supported US market,
period validation, and unavailable analysis. Frontend TypeScript and production
build are checked locally. PG16/18 integration assertions now reject public seed
values; CI execution is reported separately. Split-repository PRs carry the same
fix so monorepo-only merging cannot be mistaken for a deployed repair.
