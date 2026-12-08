@echo off
setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

echo Stopping and removing all containers...
docker compose down --remove-orphans
if errorlevel 1 (
    echo Stop failed.
    exit /b 1
)

echo All containers stopped and removed.
exit /b 0
