#!/usr/bin/env bash
set -euo pipefail
# Web startup must not change the schema. Run reviewed migrations separately,
# after identifying the target and verifying backup/restore evidence.
python --version
exec gunicorn app.main:app -k uvicorn.workers.UvicornWorker --bind "0.0.0.0:${PORT:-10000}" --workers "${WEB_CONCURRENCY:-2}" --timeout 120
