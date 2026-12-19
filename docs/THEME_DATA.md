# Theme collection and publication

The API previously returned an unconditional empty list for all nine keys.
`app.theme_ingest` now fetches actual Yahoo equity data and stores an atomic
append-only batch in the existing `theme_snapshots` table. It never uses seed rows.
There are no schema changes, startup writes or public HTTP write routes.

## Explicit collection

From the backend repository/root on the intended machine:

```sh
pip install -r requirements-collector.txt
python -m app.theme_ingest --symbols AAPL,MSFT,NVDA,KO
python -m app.theme_ingest --symbols AAPL,MSFT,NVDA,KO --write
```

The first command reports coverage without writing. The second appends results;
each requested equity must already be registered as a supported US stock. It uses
the existing DATABASE_URL, so confirm that target before executing. This task's
user explicitly waived backup; nothing truncates, deletes, seeds or migrates it.
Collection failure aborts the batch. No tickers are automatically added/replaced.
The current web runtime is read-only. Run this command separately with the intended
writer credential, never through a new public endpoint or web startup hook.

After a real batch is reviewed, configure `QS_PUBLIC_THEME_SOURCE=yahoo_theme_v1`
on the web service. Empty or other sources keep the theme API unavailable.
Only the latest batch for each theme is read, up to 72 hours old. Failure or
unknown in a new batch cannot resurrect a prior passing stock. Schedule this
same offline collector daily in an existing authorized job runner; no paid cron
resource is created by this patch.

## API contract additions

Existing fields are preserved. `dataStatus` can additionally be `partial`;
`evaluatedCount` and `missingCount` explain coverage. A successful scan with no
passing stocks is `historical`, not `unavailable`. Missing required data never
passes. No risk/theme scores are synthesized. Price is the last completed daily
close with source timestamp, not real-time. Unknown values remain null.

## Exact v1 assumptions and limits

- Risk guard: price >=5 USD, market cap >=300m USD, positive book equity. This is
  a basic eligibility proxy, not a calibrated bankruptcy or investment risk score.
- Percentages: ROE, revenue growth, margin and dividend yield use percentage
  points. Yahoo debtToEquity is already in percentage points. Dividend yield is
  trailing annual dividend rate / last daily close, avoiding provider unit drift.
- Five consecutive earnings increases require six annual observations; three
  positive, accelerating YoY quarterly operating-profit growth rates require
  seven consecutive quarters and positive comparable profit bases.
- Stable cash flow means three completed annual FCF values >0. Deep value net
  cash means reported cash minus debt >0.
- Breakout requires an actual latest-session upward crossing of adjusted 200MA
  and adjusted 50MA >200MA, not merely being above 200MA. The last 201 sessions
  must match the exchange calendar. Early closes use the exchange close time.
- The product's existing ten-year dividend-growth rule remains a custom screen;
  it does not claim official Dividend Aristocrats membership. Only complete
  calendar years count; ten increases need eleven annual totals.
- Market leadership has no verified feed/quantitative definition. The top-tier
  theme cannot pass on operating margin alone. Its missing leadership evidence
  is returned as unknown. No manual/proxy assertion is made by the collector.
- Yahoo can return fewer than six annual/seven quarterly observations. Safe
  growth and earnings momentum then remain unknown unless a known failing
  mandatory condition already settles rejection. Filling tabs with invented
  history is not part of this fix. Complete coverage needs an additional verified
  long-history source and a reviewed market-leadership rule.
- Current revised history is not PIT and is unsuitable as-is for historical
  strategy validation. The collection is for the current dashboard only.

## Verification

Rule boundaries, missing/non-finite inputs, all nine HTTP routes, opt-in source,
seed exclusion, idempotent replay, existing-row preservation, stale/future batches
and no resurrection of stale passes are tested in `tests/test_theme_data.py`.
Do not merge this patch claiming all nine strategies have complete data coverage.
