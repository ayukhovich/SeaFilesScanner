#!/bin/sh
set -eu
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN=python

if [ ! -f jira_web/frontend/dist/index.html ]; then
    echo "Building Jira React SPA..."
    (cd jira_web/frontend && npm install --no-audit --no-fund && npm run build)
fi

"$PYTHON_BIN" run_jira_rest.py &
REST_PID=$!
sleep 2

echo "Ingesting Jira issue..."
"$PYTHON_BIN" run_jira_scan_once.py || true

"$PYTHON_BIN" run_jira_web.py &
WEB_PID=$!

trap 'kill "$REST_PID" "$WEB_PID" 2>/dev/null || true' EXIT INT TERM

echo "Jira REST: http://127.0.0.1:8101/docs"
echo "Jira web:  http://127.0.0.1:8100"
wait
