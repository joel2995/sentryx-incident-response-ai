# Start the API (8000) and web UI (3100) in two new PowerShell windows.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start.ps1
Set-Location (Join-Path $PSScriptRoot "..")
$root = (Get-Location).Path
$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root'; & '$py' -m uvicorn app.main:app --port 8000"
Write-Host "==> API starting on http://localhost:8000 (models load in ~30 s)"
for ($i = 0; $i -lt 90; $i++) {
  try { Invoke-RestMethod http://localhost:8000/health -TimeoutSec 2 | Out-Null; Write-Host "==> API ready"; break } catch { Start-Sleep 2 }
}
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$root\web'; npm run dev"
Write-Host ""
Write-Host "  Web UI    http://localhost:3100"
Write-Host "  API docs  http://localhost:8000/docs"
Write-Host "  Smoke test (Git Bash): bash scripts/smoke_test.sh"
