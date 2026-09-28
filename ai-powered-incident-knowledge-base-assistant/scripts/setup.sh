#!/usr/bin/env bash
# One-time setup on Linux / macOS / WSL / Git Bash:  bash scripts/setup.sh
# Creates the virtualenv, installs dependencies, prepares .env files, runs the data pipeline, builds indexes, trains models.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
command -v "$PY" >/dev/null 2>&1 || PY=python
echo "==> Python: $($PY --version)"

if [ ! -d .venv ]; then
  echo "==> Creating virtualenv .venv"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; else source .venv/Scripts/activate; fi

echo "==> Installing Python dependencies"
python -m pip install --upgrade pip -q
python -m pip install -r requirements.txt -q

[ -f .env ] || { cp .env.example .env; echo "==> Created .env (add OPENROUTER_API_KEY for LLM answers)"; }
[ -f web/.env.local ] || { cp web/.env.local.example web/.env.local; echo "==> Created web/.env.local"; }

if [ -f data/raw/external/ITSM_data.csv ]; then
  echo "==> Data engineering: cleaning the raw ServiceNow export"
  python -m pipelines.itsm_etl || echo "   (quality gates reported issues - see reports/data_quality_itsm.md)"
fi
echo "==> Building search indexes (downloads embedding/reranker models on first run)"
python scripts/build_index.py
echo "==> Training triage / prediction models"
python scripts/train_models.py > /dev/null

if command -v npm >/dev/null 2>&1; then
  echo "==> Installing web dependencies"
  (cd web && npm install --silent)
else
  echo "!! npm not found - install Node.js 20+ to run the web UI"
fi
echo "==> Setup complete. Start everything with: bash scripts/start.sh"
