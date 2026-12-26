#!/usr/bin/env bash
set -euo pipefail

echo "=== Bag Beacon Startup (Linux/macOS) ==="

if ! command -v python3 >/dev/null 2>&1; then
  echo "ERROR: python3 (3.12+) is not installed."
  exit 1
fi

if [ ! -f ".venv/bin/python" ]; then
  echo "Creating virtual environment..."
  python3 -m venv .venv
fi

echo "Installing dependencies..."
.venv/bin/python -m pip install --quiet -r requirements.txt

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
fi

echo "Starting Bag Beacon Admin Dashboard on http://127.0.0.1:8001 ..."
.venv/bin/uvicorn admin_app:admin_app --host 127.0.0.1 --port 8001 &
ADMIN_PID=$!
trap 'kill $ADMIN_PID 2>/dev/null || true' EXIT

echo "Starting Bag Beacon Website on http://127.0.0.1:8000 ..."
exec .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
