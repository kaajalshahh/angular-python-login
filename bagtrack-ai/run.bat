@echo off
setlocal
echo === Bag Beacon Startup (Windows) ===

where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Python 3.12+ is not installed or not on PATH.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  python -m venv .venv
)

echo Installing dependencies...
.venv\Scripts\python.exe -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo ERROR: Failed to install dependencies.
  exit /b 1
)

if not exist ".env" (
  if exist ".env.example" copy ".env.example" ".env" >nul
)

echo Starting Bag Beacon Admin Dashboard on http://127.0.0.1:8001 ...
start "Bag Beacon Admin (8001)" /min .venv\Scripts\uvicorn.exe admin_app:admin_app --host 127.0.0.1 --port 8001

echo Starting Bag Beacon Website on http://127.0.0.1:8000 ...
.venv\Scripts\uvicorn.exe main:app --host 127.0.0.1 --port 8000
