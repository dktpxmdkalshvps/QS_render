# Theme collection and publication

The API previously returned an unconditional empty list for all nine keys.
`app.theme_ingest` now fetches actual Yahoo equity data, supplements long earnings
history from SEC companyfacts, and stores an atomic
append-only batch in the existing `theme_snapshots` table. It never uses seed rows.
There are no schema changes, startup writes or public HTTP write routes.

## Explicit one-time operational bootstrap

PR merge alone does not run the collector or enable publication. For this user's
authorized deployment recovery, an opt-in build switch can run collection using
the service's existing DB credential, without exposing it or adding an HTTP writer:

- Save `QS_PUBLIC_THEME_SOURCE=yahoo_theme_v1`, `QS_RUN_THEME_INGEST=1`, and
  `QS_THEME_EXPECT_DATABASE=<confirmed database name>` for the intended deploy.
- The build installs collector requirements and runs the offline CLI with a DB
  name preflight check. All records are collected before the append-only commit.
- Monitor the deploy AND DB batch/HTTP results. A triggered build is not success.
- After completion, save `QS_RUN_THEME_INGEST=0` without deploying. It must not
  remain enabled for unrelated future deploys. Keep the source selection enabled.

No migrations, table clearing, new resources or public write routes are introduced.
Normal builds remain unchanged. A collector/network error fails the build before
traffic switches; the previous service version stays live. Database writes already
committed during a build are not undone by a later deploy failure.

## Explicit collection

From the backend repository/root on the intended machine:

```sh
pip install -r requirements-collector.txt
python -m app.theme_ingest --symbols AAPL,MSFT,NVDA,KO
python -m app.theme_ingest --symbols AAPL,MSFT,NVDA,KO --write
```

The first command reports coverage without writing. The second appends results;
each requested equity must already be registered as a supported US stock. It uses
the whole registered US stock set if `--symbols` is omitted; KRX rows are preserved
and excluded from this US screening job. It uses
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
- PEG uses provider trailingPegRatio when present and falls back to its pegRatio
  field. It is not invented from another growth series. A missing PEG stays unknown.
- Five consecutive earnings increases require six annual observations; three
  positive, accelerating YoY quarterly operating-profit growth rates require
  seven consecutive quarters and positive comparable profit bases.
- When Yahoo lacks those observations, issuer CIK is obtained from its SEC filing
  links and verified against official SEC submissions tickers. SEC US-GAAP USD
  NetIncomeLoss / OperatingIncomeLoss histories supplement missing growth flags.
  Only published, non-future observations are used. Same-day conflicting values,
  currency mismatches and period gaps remain unknown. Q4 is explicitly derived
  from same-concept FY minus matching 9-month YTD, with nearby filing dates,
  when no direct standalone Q4 exists; provenance records both the method and
  selected periods. Current latest-filed comparisons are not a PIT replay.
  Official API documentation: https://www.sec.gov/search-filings/edgar-application-programming-interfaces
  Requests are sequential with a 0.25-second pause. `QS_SEC_USER_AGENT` can override
  the project URL identity. No API key, subscription or paid resource is needed.
  If runtime SEC requests return HTTP errors (as observed on Render), set
  `QS_SEC_GROWTH_CACHE=data/sec-growth-2026-12-19.json.gz` to use the checked-in
  public SEC extract collected from those official APIs outside the runtime.
  It includes issuer/ticker checks, original response URL/hashes, extract hashes
  and reported observations. Growth flags are recomputed, not hand-entered.
  Snapshots expire after 72h and must be recollected before later ingestion;
  expired/mismatched snapshots leave missing fields unknown.
- Stable cash flow means three completed annual FCF values >0. Deep value net
  cash means reported cash minus debt >0.
- Breakout requires an actual latest-session upward crossing of adjusted 200MA
  and adjusted 50MA >200MA, not merely being above 200MA. The last 201 sessions
  must match the exchange calendar. Early closes use the exchange close time.
- The product's existing ten-year dividend-growth rule remains a custom screen;
  it does not claim official Dividend Aristocrats membership. Only complete
  calendar years count; ten increases need eleven annual totals.
- User approved relabeling the former top-tier theme as 고마진, requiring operating
  margin >30% plus the common guard. API key `bugatti` remains compatible. Market
  leadership or a rank of expected investment returns is not claimed.
- Yahoo is limited to four annual/five quarterly observations. SEC supplements
  those histories where matching standard taxonomy facts exist. Where both
  sources are insufficient or unavailable, the relevant condition remains
  unknown unless a known mandatory failure already settles rejection. No custom
  company taxonomy is guessed and no tab is filled with fabricated history.
- Current revised history is not PIT and is unsuitable as-is for historical
  strategy validation. The collection is for the current dashboard only.

## Verification

Rule boundaries, missing/non-finite inputs, all nine HTTP routes, opt-in source,
seed exclusion, idempotent replay, existing-row preservation, stale/future batches
and no resurrection of stale passes are tested in `tests/test_theme_data.py`.
SEC boundaries, period gaps, future filings, currency mismatch, ambiguity and Q4
derivation are covered in `tests/test_sec_history.py`. Coverage is reported per
equity and theme; it is not a guarantee of complete data for every issuer.
