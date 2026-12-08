#!/bin/sh
set -eu
cd "$(dirname "$0")"

docker info >/dev/null 2>&1 || {
    echo "Docker is not running or not available." >&2
    exit 1
}

echo "Stopping all-in-one stack..."
docker compose down --remove-orphans || true

echo "Stopping REST server stack..."
docker compose -f docker-compose.rest.yml down --remove-orphans || true

echo "Stopping worker stack..."
docker compose -f docker-compose.worker.yml down --remove-orphans || true

echo "All containers stopped and removed."
