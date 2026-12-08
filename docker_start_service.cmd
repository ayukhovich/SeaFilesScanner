@echo off
setlocal
set "SERVICE=%~1"
if "%SERVICE%"=="" (
    echo Usage: docker_start_service.cmd ^<service^>
    exit /b 1
)

cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

if not exist ".env" (
    echo File .env not found in %CD%
    exit /b 1
)

echo [1/4] Stopping %SERVICE%...
docker compose stop "%SERVICE%" >nul 2>&1
docker compose rm -f "%SERVICE%" >nul 2>&1

echo [2/4] Building %SERVICE%...
docker compose build "%SERVICE%"
if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

echo [3/4] Starting %SERVICE%...
docker compose up -d --force-recreate --no-deps "%SERVICE%"
if errorlevel 1 (
    echo Start failed.
    exit /b 1
)

echo [4/4] Status:
docker compose ps "%SERVICE%"
exit /b 0
