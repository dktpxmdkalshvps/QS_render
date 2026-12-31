#!/usr/bin/env bash
set -euo pipefail
# One collector per service process, never one per gunicorn worker.
# A private token is required before accessing licensed market data.
QS_SP500_PRIVATE_TOKEN="${QS_SP500_PRIVATE_TOKEN:-}"
if [[ -n "${ALPACA_API_KEY:-}" && -n "${ALPACA_SECRET_KEY:-}" && ${#QS_SP500_PRIVATE_TOKEN} -ge 32 ]] 2>/dev/null; then
  (
    # Measure a single closed interval once per boot, even without a worker DB.
    python -m app.alpaca_probe || echo 'SIP probe incomplete' >&2
    while true; do
      python -m app.sp500_collect --if-due || echo 'sp500 collector failed; retrying later' >&2
      sleep 1800
    done
  ) &
fi
# NASDAQ access uses its own Alpaca source identifier and private token.
QS_NASDAQ_PRIVATE_TOKEN="${QS_NASDAQ_PRIVATE_TOKEN:-}"
if [[ "${QS_NASDAQ_SOURCE:-}" == "alpaca_sip_adjusted_current_ndx_v1" && ${#QS_NASDAQ_PRIVATE_TOKEN} -ge 32 && -n "${ALPACA_API_KEY:-}" && -n "${ALPACA_SECRET_KEY:-}" ]] 2>/dev/null; then
  (
    while true; do
      python -m scripts.collect_nasdaq_scanner --if-due || echo 'NASDAQ-100 Alpaca collection failed; retaining previous snapshot' >&2
      sleep 1800
    done
  ) &
fi
# Explicit one-shot diagnostic. Disabled during normal startup.
if [[ "${QS_RUN_BACKEND_PROBE:-0}" == "1" ]]; then
  (python -m app.backend_ingestion_probe || echo 'backend ingestion probe failed' >&2) &
fi
if [[ "${QS_RUN_NASDAQ_PROBE:-0}" == "1" ]]; then
  (python -m app.nasdaq_ingestion_probe || echo 'NASDAQ probe failed' >&2) &
fi
python --version
exec gunicorn app.main:app -k uvicorn.workers.UvicornWorker --bind "0.0.0.0:${PORT:-10000}" --workers "${WEB_CONCURRENCY:-2}" --timeout 120
