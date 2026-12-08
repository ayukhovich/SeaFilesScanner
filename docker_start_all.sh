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

echo "Stopping previous stack..."
docker compose down --remove-orphans

echo "Building image..."
docker compose build

echo "Starting all containers..."
docker compose up -d --force-recreate

echo "Status:"
docker compose ps
