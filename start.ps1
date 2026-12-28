# Starts both the FastAPI HTTP backend and Angular HTTP frontend
# in separate persistent PowerShell windows so localhost stays running.

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"

$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating Python virtual environment and installing backend packages..." -ForegroundColor Cyan
    Push-Location $BackendDir
    python -m venv .venv
    & $VenvPython -m pip install -r requirements.txt
    Pop-Location
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "Installing Angular frontend dependencies..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    npm install
    Pop-Location
}

$BackendCmd = "Set-Location '$BackendDir'; & '$VenvPython' -m uvicorn main:app --reload --host 127.0.0.1 --port 8000"
$FrontendCmd = "Set-Location '$FrontendDir'; npm start"

Write-Host "Starting FastAPI backend at http://127.0.0.1:8000 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList @("-NoExit", "-Command", $BackendCmd)

Write-Host "Starting Angular frontend at http://localhost:4200 ..." -ForegroundColor Green
Start-Process powershell -ArgumentList @("-NoExit", "-Command", $FrontendCmd)

Write-Host ""
Write-Host "Both servers are launching in separate windows. Keep those windows open." -ForegroundColor Yellow
Write-Host "Open: http://localhost:4200" -ForegroundColor Cyan
