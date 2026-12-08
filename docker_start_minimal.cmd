@echo off
setlocal
cd /d "%~dp0"

echo === Minimal Docker stack: REST + scan loop + bot/scheduler + incremental import + webReact ===

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

python config_tool.py env --output .env
if errorlevel 1 (
    echo Failed to regenerate .env.
    exit /b 1
)

set "BUILD_FLAG="
if /I "%REBUILD_IMAGES%"=="1" set "BUILD_FLAG=--build"

if not "%REBUILD_IMAGES%"=="1" (
    echo Checking local images...
    docker image inspect seafiles-bot:latest >nul 2>&1
    if errorlevel 1 (
        echo seafiles-bot:latest is missing; building it once...
        docker compose -f docker-compose.rest.yml build rest-api
        if errorlevel 1 (
            echo Image build failed. Docker Hub may be unreachable.
            exit /b 1
        )
    )
    docker image inspect seafiles-webreact:latest >nul 2>&1
    if errorlevel 1 (
        echo seafiles-webreact:latest is missing; building it once...
        docker compose -f docker-compose.webreact.yml build webreact
        if errorlevel 1 (
            echo Image build failed. Docker Hub may be unreachable.
            exit /b 1
        )
    )
)

echo [1/4] Starting REST core and SQLite volume...
docker compose -f docker-compose.rest.yml up -d %BUILD_FLAG% rest-api
if errorlevel 1 (
    echo REST start failed.
    exit /b 1
)

echo Waiting for REST core to accept requests...
set /a REST_TRIES=0
:wait_rest
set /a REST_TRIES+=1
docker compose -f docker-compose.rest.yml exec -T rest-api python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('REST_API_PORT', '8001') + '/', timeout=2)" >nul 2>&1
if not errorlevel 1 goto rest_ready
if %REST_TRIES% GEQ 15 goto rest_timeout
ping -n 3 127.0.0.1 >nul
goto wait_rest

:rest_timeout
echo REST core did not become ready in time; continuing anyway.

:rest_ready
echo [2/4] Starting scan loop and Telegram bot with email scheduler...
docker compose -f docker-compose.worker.yml up -d %BUILD_FLAG% scan-loop telegram-bot
if errorlevel 1 (
    echo Worker start failed.
    exit /b 1
)

echo [3/4] Starting incremental import (writes directly to shared SQLite)...
docker compose -f docker-compose.yml up -d %BUILD_FLAG% --force-recreate --no-deps incremental-import
if errorlevel 1 (
    echo Incremental import start failed.
    exit /b 1
)

echo [4/4] Starting webReact BFF + SPA on http://localhost:8090 ...
docker compose -f docker-compose.webreact.yml up -d %BUILD_FLAG% webreact
if errorlevel 1 (
    echo webReact start failed.
    exit /b 1
)

echo Status:
docker compose -f docker-compose.rest.yml ps rest-api
docker compose -f docker-compose.worker.yml ps scan-loop telegram-bot
docker compose -f docker-compose.yml ps incremental-import
docker compose -f docker-compose.webreact.yml ps webreact

echo.
echo Minimal stack is up.
echo   REST:      http://localhost:8001  ^(docs: /docs^)
echo   webReact:  http://localhost:8090
echo   Scan loop: local INPUT_FOLDER -^> REST
echo   Incremental import: run_import_loop.py -^> shared SQLite
echo   Bot/scheduler: run_bot_only.py -^> hourly email
echo If webReact cannot reach REST, set WEBREACT_REST_URL before running this script.
echo To force a rebuild, run: set REBUILD_IMAGES=1 ^&^& docker_start_minimal.cmd
exit /b 0
