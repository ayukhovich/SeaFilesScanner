#!/bin/sh
set -eu
cd "$(dirname "$0")"

SERVICE="${1:-}"
if [ -z "$SERVICE" ]; then
    echo "Usage: $0 <service>" >&2
    exit 1
fi

PYTHON_BIN="${PYTHON:-python3}"
command -v "$PYTHON_BIN" >/dev/null 2>&1 || PYTHON_BIN=python

docker info >/dev/null 2>&1 || {
    echo "Docker is not running or not available." >&2
    exit 1
}

"$PYTHON_BIN" config_tool.py env --output .env

docker compose stop "$SERVICE" >/dev/null 2>&1 || true
docker compose rm -f "$SERVICE" >/dev/null 2>&1 || true
docker compose build "$SERVICE"
docker compose up -d --force-recreate --no-deps "$SERVICE"
docker compose ps "$SERVICE"
