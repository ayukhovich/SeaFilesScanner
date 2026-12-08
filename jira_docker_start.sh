#!/bin/sh
set -eu
cd "$(dirname "$0")"

docker info >/dev/null 2>&1 || {
    echo "Docker is not running or not available." >&2
    exit 1
}

if [ ! -f .env ]; then
    echo ".env not found. Set JIRA_REST_TOKEN, Basic layer JIRA_BASIC_USER_1/JIRA_BASIC_PASSWORD_1 and/or Jira login JIRA_USERNAME/JIRA_PASSWORD." >&2
    exit 1
fi

mkdir -p jira_data/db jira_data/pdfs logs

echo "Starting Jira REST + web with persistent DB, PDF and logs..."
docker compose -f docker-compose.jira.yml up -d --build jira-rest jira-web

if [ "${JIRA_DOCKER_SKIP_SCAN:-0}" != "1" ]; then
    echo "Ingesting Jira issue..."
    docker compose -f docker-compose.jira.yml run --rm jira-scan
fi

docker compose -f docker-compose.jira.yml ps
echo "Jira REST docs: http://localhost:8101/docs"
echo "Jira web:       http://localhost:8100"
