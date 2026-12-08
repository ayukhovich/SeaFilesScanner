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

echo Starting worker services: scan loop, bot, web...
docker compose -f docker-compose.worker.yml up -d --build scan-loop telegram-bot web-ui
if errorlevel 1 (
    echo Start failed.
    exit /b 1
)

docker compose -f docker-compose.worker.yml ps
exit /b 0
