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

echo "Starting webReact BFF + SPA on http://localhost:8090 ..."
echo "REST core must be reachable at REST_API_URL (default http://rest-api:8001)."
docker compose -f docker-compose.webreact.yml up -d --build webreact
docker compose -f docker-compose.webreact.yml ps webreact
