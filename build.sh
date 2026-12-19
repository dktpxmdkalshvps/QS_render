#!/usr/bin/env bash
set -o errexit
python --version
pip install --upgrade pip
pip install -r requirements.txt

# Explicit, temporary recovery switch. Normal builds and web startup never write.
# Set only for a reviewed ingestion deploy, then clear without redeploying.
if [ "${QS_RUN_THEME_INGEST:-0}" = "1" ]; then
  : "${QS_THEME_EXPECT_DATABASE:?Expected database name is required for ingestion}"
  pip install -r requirements-collector.txt
  python -m app.theme_ingest --write --expect-database "$QS_THEME_EXPECT_DATABASE"
fi

