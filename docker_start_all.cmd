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

echo Stopping previous stack...
docker compose down --remove-orphans

echo Building image...
docker compose build
if errorlevel 1 (
    echo Build failed.
    exit /b 1
)

echo Starting all containers...
docker compose up -d --force-recreate
if errorlevel 1 (
    echo Start failed.
    exit /b 1
)

echo Status:
docker compose ps
exit /b 0
