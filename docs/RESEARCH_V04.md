# v0.4 initial integration

This change provides E1–E4 calculations, R0/R1 trace records, explicit config and public readiness metadata. It does not implement M0–M5 end to end or start a formal experiment. Existing /theme, /stocks, /analysis endpoints and DB schema are unchanged.

GET /api/v1/research/readiness returns metadata only, the mandatory disclaimer, null asof/data_source, empty candidate_rows and formal_run_enabled=false. There is no private research data route. The browser's initial page shows this same unconnected M0 state; it is not an automatic execution monitor. Never display these empty placeholders as a successful run.

The pure screen function accepts already aligned 61-session records, distinct rawClose and adjustedClose, volume, explicit point-in-time membership and halt status. This is a calculation helper, not a trusted ingestion boundary: a caller must validate dates, source, membership knowledge times, full roster coverage and corporate actions before any formal execution. Missing halt/membership evidence abstains. Missing volume or rolling feature inputs abstain even when the broad R0 missing limit permits two absent sessions. No filling. dd60 currently uses the maximum adjusted close, not intraday high; settle this convention before registration.

E2 ranking and candidate selection occur on the R0 cohort before R1 removes risk. Ties break by ticker, input ordering has no effect. Degenerate cross-sections abstain. E0 is a declared benchmark, not an implemented return series here. No calibrated price scenarios, labels, portfolio accounting, PIT backtest or audit chain are claimed.

config/research.json keeps undefined registration/promotion values null. require_registration rejects them. No scheduler or execution API exists, so no path bypasses that gate. Universe mode is a proposed forward-current-membership setting, pending confirmation; historical PIT remains unverified. R2–R5, LLM, Telegram, intraday and operational promotion remain off.

Deployment is held pending personal-access choice. A static browser-bundled bearer is not private access. Existing public legacy routes remain public and must not be described as a private deployment. No production database edits or resource changes in this integration.

Validation: pure screen tests (math, ordering, eligibility, no fills, volume window, registration); frontend build and existing price analysis tests. Real SIP/universe/PIT collection and 10-day unattended execution remain outstanding.
