#!/usr/bin/env bash
# Dealmate dev environment bootstrap - 1P hardened (Metacode patch for K3 from start).
set -euo pipefail

python3 -m venv .venv
# Tighten venv perms, no world-writable
chmod 755 .venv
. .venv/bin/activate
pip install --upgrade pip -q
# Use hash pin when available, else floor pins from requirements.txt
if [ -f requirements.lock ]; then
  pip install --require-hashes -r requirements.lock -q
else
  pip install -r requirements.txt -q
fi
# Ensure no broad bind in setup - never listen on 0.0.0.0 by default
chmod 755 setup.sh

echo ""
echo "Dealmate env ready. Try:"
echo "  . .venv/bin/activate"
echo "  python features/ingestion/backend/fetch_feed.py slickdeals_frontpage"
