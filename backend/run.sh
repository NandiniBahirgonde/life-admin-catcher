#!/usr/bin/env bash
# Start the Life Admin Catcher backend on http://127.0.0.1:8765
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -d .venv ]; then
  python3 -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8765 "$@"
