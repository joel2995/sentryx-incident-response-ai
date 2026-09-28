# One-time setup on Windows PowerShell:  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# Creates .venv, installs dependencies, prepares .env files, runs the data pipeline, builds indexes, trains models.
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

Write-Host "==> Python: $(python --version)"
if (-not (Test-Path .venv)) { Write-Host "==> Creating virtualenv .venv"; python -m venv .venv }
$py = ".\.venv\Scripts\python.exe"

Write-Host "==> Installing Python dependencies"
& $py -m pip install --upgrade pip -q
& $py -m pip install -r requirements.txt -q

if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "==> Created .env (add OPENROUTER_API_KEY for LLM answers)" }
if (-not (Test-Path web\.env.local)) { Copy-Item web\.env.local.example web\.env.local; Write-Host "==> Created web\.env.local" }

if (Test-Path data\raw\external\ITSM_data.csv) {
  Write-Host "==> Data engineering: cleaning the raw ServiceNow export"
  & $py -m pipelines.itsm_etl
}
Write-Host "==> Building search indexes (downloads embedding/reranker models on first run)"
& $py scripts\build_index.py
Write-Host "==> Training triage / prediction models"
& $py scripts\train_models.py | Out-Null

if (Get-Command npm -ErrorAction SilentlyContinue) {
  Write-Host "==> Installing web dependencies"
  Push-Location web; npm install --silent; Pop-Location
} else { Write-Host "!! npm not found - install Node.js 20+ to run the web UI" }
Write-Host "==> Setup complete. Start everything with: powershell -ExecutionPolicy Bypass -File scripts\start.ps1"
