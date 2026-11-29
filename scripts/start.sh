#!/usr/bin/env bash
# Start the API (port 8000) and the web UI (port 3100) in the background; logs in storage/logs/.
# Usage: bash scripts/start.sh        Stop with: bash scripts/stop.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p storage/logs
# shellcheck disable=SC1091
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; elif [ -f .venv/Scripts/activate ]; then source .venv/Scripts/activate; fi

API_PORT=${API_PORT:-8000}
WEB_PORT=${WEB_PORT:-3100}

echo "==> Starting API on :$API_PORT"
nohup python -m uvicorn app.main:app --host 0.0.0.0 --port "$API_PORT" > storage/logs/api.log 2>&1 &
echo $! > storage/logs/api.pid

echo -n "==> Waiting for the API to load models"
for _ in $(seq 1 90); do
  if curl -fs "http://localhost:$API_PORT/health" >/dev/null 2>&1; then echo " ready"; break; fi
  echo -n "."; sleep 2
done

echo "==> Starting web UI on :$WEB_PORT"
(cd web && nohup npx next dev -p "$WEB_PORT" > ../storage/logs/web.log 2>&1 & echo $! > ../storage/logs/web.pid)

echo
echo "  Web UI    http://localhost:$WEB_PORT"
echo "  API docs  http://localhost:$API_PORT/docs"
echo "  Logs      tail -f storage/logs/api.log storage/logs/web.log"
echo "  Check     bash scripts/smoke_test.sh"
