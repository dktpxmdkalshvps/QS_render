# QS_render pipeline port — preparation only

## Purpose and scope

Port the reviewed QuantScreen session collection and historical ingestion code into the actual backend deployment repository. Upstream source: QuantScreen main tree at preparation time (see PR). Add the original additive revisions 202612130001 and 202612130002 after 202605150001. Corporate actions are stored as daily_prices columns, not a separate corporate_actions table.

No production database, environment variables, scheduled resource, deployment, paid plan, or public source is changed. Production backup and isolated restoration remain unverified and deferred until the owner's local PC is available. The test registry contains 15 synthetic legacy rows; it is not an operational backup.

## Safety and compatibility

All session and historical writers require PostgreSQL at 127.0.0.1:5432, user qs_ci, database qs_ci_source, with no URL query overrides. There is no production-write override. Pipeline requirements are separate from web requirements and build.sh/start.sh are unchanged. Public writes remain blocked before routing. API publication defaults remain disabled; research and fixture source names are not activated.

The web startup check expects exact Alembic head plus required legacy and pipeline columns. It never migrates or stamps. This branch cannot start against the existing operational revision. Likewise, the existing live code rejects the newer revision on restart. Do not merge or deploy this PR independently of a reviewed coordinated schema/application release. Do not use Alembic stamp or copy migration files to conceal mismatch. No production release is authorized by these tests.

## Verification

Local Python 3.12 isolated virtual environment: 18 API/runtime/schema tests and 14 pipeline tests passed. PostgreSQL 16/18 CI results must be checked for the exact PR head; do not interpret SQLite tests as PostgreSQL execution.

Pipeline CI creates a fresh disposable PostgreSQL DB, upgrades to the legacy revision, inserts 15 synthetic stocks, snapshots every stock field, upgrades twice to the new head, and verifies byte-for-byte row preservation. It verifies physical pipeline-column drift rejection, atomic rollback on invalid batches, repeat UPSERT without duplicate price rows, 101-security fixture collection, provider failure preservation, two-year history, split/dividend/adjusted-close fields, per-symbol checkpoint resume and explicit refresh. The API stage freezes the test clock and compares persisted fixture close/date/source against the real API serializer; it also verifies unavailable defaults and rejection of fixture publication. This is API/storage contract testing, not a browser UI comparison or actual provider acquisition.

Commands from repository root:

```bash
python -m pip install -r pipeline/requirements.txt httpx==0.28.1
python -m unittest discover -s tests -p 'test_*.py' -v
python -m unittest discover -s pipeline -p 'test_*.py' -v
# Only with the CI service DB and disposable credentials from pipeline-ci.yml:
python tests/pipeline_postgres.py prepare
python pipeline/integration.py
python pipeline/ingestion_integration.py
python pipeline/backfill_integration.py
python tests/pipeline_postgres.py api
```

## Small real-data pilot, not yet executed

After confirming personal-research provider access, validate QQQ/AAPL/MSFT/NVDA over a short completed-session range. Default execution performs collection/normalization only and writes no DB or raw file:

```bash
python pipeline/pilot.py --symbols QQQ,AAPL,MSFT,NVDA --start 2026-12-07 --end 2026-12-11 --allow-personal-research
```

Add --persist-test-db only for the named disposable CI target. The same window resumes completed symbols; --refresh explicitly re-fetches. Any partial failure exits nonzero. No guessed fundamentals, index values or predictions are produced. QQQ is a benchmark, not a constituent; no registry insertion is automatic, so a future operational registry change needs review before QQQ can be served by the stock-detail API. Public display rights require a separate decision; personal research consent is not redistribution permission.

## Schedule preparation

pipeline/session-schedule.yml.example is intentionally inactive. scheduled.py recognizes 09:50 ET opening validation, 16:20 ET daily validation or 13:20 ET early close, checks exchange holidays/weekends and rejects the other season's UTC tick. It skips runs delayed 30 minutes or more; this template is not an execution-time SLA or a catch-up system. It validates collection only, without DB persistence. No GitHub schedule or Render cron resource was enabled. A dated authorized NASDAQ-100 manifest must be provisioned; no constituent list is fabricated. Current membership is not historical membership.

## Later release gates

1. Obtain owner-held production pg_dump and restore it to an isolated DB; verify all legacy rows/schema/sequences and retain hashes.
2. Run this code/migrations and a small authorized provider pilot on the restored copy; compare source observations, stored rows, API and browser chart.
3. Review registry mapping, data display rights, idempotent operational ingestion credentials, scheduler recovery/monitoring and release/rollback ownership. Production writer remains deliberately absent in this preparation PR.
4. Plan a controlled application/schema cutover with pinned revisions and a maintenance window if required. Database migration is separate from application startup; dropping new tables is not an automatic application rollback.
5. Only after separate approval, migrate/deploy and check exact live SHA, health, public-write denial, original stock preservation and data freshness. Expand to the authorized full universe and enable scheduling afterward.
