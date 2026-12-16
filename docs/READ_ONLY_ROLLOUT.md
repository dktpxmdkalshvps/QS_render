# Read-only public runtime

Public HTTP methods other than GET/HEAD/OPTIONS return 405 before routing,
validation or DB dependencies. Legacy POST handler code is retained for a future
separate authenticated administrative interface, but cannot be reached through
this app. No environment toggle or token bypass re-enables writes.

Web startup no longer runs `alembic upgrade head`. The build script only installs
packages and the start script invokes the web server. This security patch has no
migration or seed step. Future schema upgrades require a separately reviewed
command, identified DB, and verified backup/restore evidence. Do not restore the
startup migration to make an unrelated deployment pass.

Tests cover all legacy administrative paths, four mutation verbs, redirects/path
encoding, origin/header bypass attempts, DB-dependency non-invocation and startup
with an alembic trap. These are isolated tests, not writes to production.

The patch is NOT production containment until its approved commit is deployed
and observed. Do not call the public service secured based on a green PR. Verify
platform build/start overrides, actual deployment SHA and perimeter controls
before rollout. To test live denial without changing data, first ensure a
read-only gateway/runtime is installed; do not submit a valid write to the old
unsafe service as a diagnostic. GET health only establishes DB read connectivity.
