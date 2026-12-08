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

echo Starting webReact BFF + SPA on http://localhost:8090 ...
echo REST core must be reachable at REST_API_URL (default http://rest-api:8001).
docker compose -f docker-compose.webreact.yml up -d --build webreact
if errorlevel 1 (
    echo Start failed.
    exit /b 1
)

docker compose -f docker-compose.webreact.yml ps webreact
exit /b 0
