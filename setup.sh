#!/usr/bin/env bash
# Dealmate dev environment bootstrap — one command setup.
set -euo pipefail

python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q

echo ""
echo "Dealmate env ready. Try:"
echo "  . .venv/bin/activate"
echo "  python ingestion/fetch_feed.py slickdeals_frontpage"
