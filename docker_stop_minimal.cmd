@echo off
setlocal
cd /d "%~dp0"

echo === Stopping minimal Docker stack ===

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

echo Stopping webReact...
docker compose -f docker-compose.webreact.yml down --remove-orphans

echo Stopping scan loop and bot/scheduler...
docker compose -f docker-compose.worker.yml down --remove-orphans

echo Stopping REST core...
docker compose -f docker-compose.rest.yml down --remove-orphans

echo Minimal stack stopped. Bound-mounted data ^(DB, downloads, logs^) is preserved.
exit /b 0
