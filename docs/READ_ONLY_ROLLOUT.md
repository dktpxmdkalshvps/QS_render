# Public read-only runtime and manual schema releases

All HTTP methods except GET/HEAD/OPTIONS return `405 PUBLIC_WRITES_DISABLED`
BEFORE routing, validation and DB dependencies. This is not CORS or token auth.
There is no token/environment bypass and no new key rotation requirement.
**Every existing public administrative POST stops working.** POST handlers remain
in source only; no replacement administrative HTTP interface exists yet. A future
admin service requires its own authenticated/authorized private design. Reviewed
maintenance jobs use a separate DB role/process, never a public bypass toggle.

## Schema ownership and release gate

The release operator (currently repository owner dktpxmdkalshvps, or an explicitly
assigned maintainer) owns migrations. The web process never upgrades/stamps/seeds.
At FastAPI lifespan startup, each worker checks Alembic heads against the DB
revision and checks required mapped tables/columns with zero-row SELECTs. Missing
revision, older/newer/unknown revisions or missing columns refuse startup with
`SCHEMA_MISMATCH`; unavailable/incompatible DB gives `SCHEMA_CHECK_FAILED`.
This is a minimum compatibility contract, not proof that every constraint/index
or column type exactly matches. A failed check must not trigger automatic repair.

For each schema release, record the release SHA, operator, UTC time, environment,
DB identity, current/target revision and reviewed migration diff. On a separate
maintenance runner with that exact checkout and securely injected DATABASE_URL:

```bash
alembic current
alembic heads
alembic history
# Before the following mutating command: verify a fresh backup, checksum,
# and successful isolated restore; identify outage/backward-compatibility needs.
# Obtain the project owner's explicit authorization for this DB change.
alembic upgrade TARGET_REVIEWED_REVISION
alembic current
```

Do not use an unpinned `head` from another checkout. Keep logs free of secrets.
Check restored schema/data and acceptance criteria before production migration.
If migration fails, stop rollout, preserve evidence and choose a reviewed forward
repair or restore; do not blindly downgrade. Deploy only a compatible app release,
verify startup/read health and actual deployed SHA, then record evidence.
No migration is needed by this patch (expected revision `202605150001`).
No production migration or backup/restore operation was run during this review.

## Rollout and evidence lifecycle

1. Review/merge QS_render #2 first: it is the actual deployment repository.
   Render auto-deploys main commits, so merging is also a deployment trigger.
   On 2026-12-16 the platform reported `bash build.sh`/`bash start.sh`, autoDeploy=yes.
   Recheck settings at release time; absence of a pre-deploy override was not proved.
2. Verify actual deployed SHA and successful startup contract, then denial through
   the public URL/perimeter. Use invalid/empty bodies and assert the middleware's
   exact 405 code; never send a valid write to an old unsafe deployment to test it.
   Inspect DB counts before/after. CI alone is not live containment.
3. Mirror the tested runtime into QuantScreen #12; monorepo merge deploys nothing.
4. Update handoff #11 before publishing it: record merge SHAs, deployment SHA,
   checks/timestamps and remaining risks. Preserve prior observations as dated
   history. If any gate fails, status remains pending/uncontained.

Read-only PostgreSQL observation 2026-12-16 03:02:23 UTC (12:02:23 KST):
`quantdb_g7xo`, revision `202605150001`, stocks=15, refresh_runs=0,
theme_snapshots=0, market_calendar=0. No unknown rows currently exist in those
three empty tables. This cannot exclude past writes/deletes or authenticate the
15 stock rows. There is no per-request actor/audit trail in these schemas.
No production POST or data mutation was attempted. Preserve access logs and
backups for retrospective investigation; present row counts do not prove history.
