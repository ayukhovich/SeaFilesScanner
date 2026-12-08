@echo off
setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

docker compose -f docker-compose.jira.yml run --rm jira-scan
exit /b %ERRORLEVEL%
