@echo off
setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

if not exist ".env" (
    echo .env not found. Set JIRA_REST_TOKEN, Basic layer JIRA_BASIC_USER_1/JIRA_BASIC_PASSWORD_1 and/or Jira login JIRA_USERNAME/JIRA_PASSWORD.
    exit /b 1
)

if not exist "jira_data\db" mkdir "jira_data\db"
if not exist "jira_data\pdfs" mkdir "jira_data\pdfs"
if not exist "logs" mkdir "logs"

echo Starting Jira REST + web with persistent DB, PDF and logs...
docker compose -f docker-compose.jira.yml up -d --build jira-rest jira-web
if errorlevel 1 (
    echo Start failed.
    exit /b 1
)

if not "%JIRA_DOCKER_SKIP_SCAN%"=="1" (
    echo Ingesting Jira issue...
    docker compose -f docker-compose.jira.yml run --rm jira-scan
)

docker compose -f docker-compose.jira.yml ps
echo Jira REST docs: http://localhost:8101/docs
echo Jira web:       http://localhost:8100
exit /b 0
