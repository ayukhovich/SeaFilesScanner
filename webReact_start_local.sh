#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  PYTHON_BIN=python
fi
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python not found in PATH." >&2
  exit 1
fi
if ! command -v npm >/dev/null 2>&1; then
  echo "npm not found in PATH. Install Node.js first." >&2
  exit 1
fi

echo "[webReact] Local start (REST core must already be running at rest.url)"

if [ ! -d webReact/frontend/node_modules ]; then
  echo "[webReact] Installing frontend dependencies..."
  (cd webReact/frontend && npm install)
fi

echo "[webReact] Starting BFF on http://localhost:8090 ..."
"$PYTHON_BIN" webReact/run_service.py &
BFF_PID=$!
cleanup() {
  kill "$BFF_PID" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

echo "[webReact] Starting Vite on http://localhost:5173 ..."
echo "[webReact] Open http://localhost:5173 (Ctrl+C stops both)."
cd webReact/frontend
npm run dev
