@echo off
setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

echo Stopping all-in-one stack...
docker compose down --remove-orphans

echo Stopping REST server stack...
docker compose -f docker-compose.rest.yml down --remove-orphans

echo Stopping worker stack...
docker compose -f docker-compose.worker.yml down --remove-orphans

echo All containers stopped and removed.
exit /b 0
