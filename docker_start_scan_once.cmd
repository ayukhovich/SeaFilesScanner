@echo off
setlocal
cd /d "%~dp0"

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

python config_tool.py env --output .env
if errorlevel 1 exit /b 1

echo Running remote scan once...
docker compose -f docker-compose.worker.yml build scan-once
if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

docker compose -f docker-compose.worker.yml run --rm scan-once
exit /b %errorlevel%
