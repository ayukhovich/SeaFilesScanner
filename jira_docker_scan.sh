#!/bin/sh
set -eu
cd "$(dirname "$0")"

docker info >/dev/null 2>&1 || {
    echo "Docker is not running or not available." >&2
    exit 1
}

docker compose -f docker-compose.jira.yml run --rm jira-scan
