#!/bin/sh
set -eu
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN=python

docker info >/dev/null 2>&1 || {
    echo "Docker is not running or not available." >&2
    exit 1
}

"$PYTHON_BIN" config_tool.py env --output .env

echo "Starting worker services: scan loop, bot, web..."
docker compose -f docker-compose.worker.yml up -d --build scan-loop telegram-bot web-ui
docker compose -f docker-compose.worker.yml ps
