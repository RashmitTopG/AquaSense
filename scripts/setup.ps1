# One-step AquaSense setup for Windows (PowerShell).
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1          # install everything and run the tests
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Run     # same, then start the app
param([switch]$Run)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

function Check($what) { if ($LASTEXITCODE -ne 0) { Write-Error "$what failed (exit code $LASTEXITCODE)"; exit 1 } }

# scikit-learn 1.6.1 (needed to load the oxygen model) has wheels for Python 3.10-3.13
$py = $null
foreach ($v in "3.13", "3.12", "3.11", "3.10") {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = "-$v"; break } } catch {}
}
if (-not $py) {
    Write-Error "Need Python 3.10 to 3.13. Install it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH' and the 'py launcher'), then run this again."
    exit 1
}
Write-Host "==> Using Python $($py.TrimStart('-'))"

if (-not (Test-Path .venv)) { & py $py -m venv .venv; Check "Creating .venv" }

Write-Host "==> Installing packages (FastAPI, uvicorn, scikit-learn 1.6.1, pandas, joblib)"
& .venv\Scripts\python.exe -m pip install --upgrade --quiet pip; Check "Upgrading pip"
& .venv\Scripts\python.exe -m pip install --quiet -r requirements.txt; Check "Installing packages"

Write-Host "==> Running the tests"
& .venv\Scripts\python.exe -m unittest discover -s tests; Check "Tests"

Write-Host "==> Checking the oxygen model"
& .venv\Scripts\python.exe -c "from aquasense import oxygen; i = oxygen.info(); print('Oxygen model:', 'loaded' if i['available'] else 'NOT loaded: ' + str(i['reason']))"

Write-Host ""
Write-Host "Setup done. Start the app with:  .venv\Scripts\uvicorn aquasense.api.app:app --reload"
Write-Host "Then open http://127.0.0.1:8000"

if ($Run) { & .venv\Scripts\uvicorn.exe aquasense.api.app:app --host 127.0.0.1 --port 8000 }
