#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f "jira_web/frontend/dist/index.html" ]; then
  if command -v npm >/dev/null 2>&1; then
    (cd jira_web/frontend && npm install && npm run build)
  else
    echo "npm not found; build jira_web/frontend manually, then run run_jira_web.py"
  fi
fi
python run_jira_web.py
