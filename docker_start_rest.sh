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

echo "Starting REST core server..."
docker compose -f docker-compose.rest.yml up -d --build rest-api
docker compose -f docker-compose.rest.yml ps rest-api
