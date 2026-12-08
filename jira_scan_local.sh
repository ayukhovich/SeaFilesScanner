#!/bin/sh
set -eu
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN=python
exec "$PYTHON_BIN" run_jira_scan_once.py
