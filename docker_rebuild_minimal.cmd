@echo off
setlocal
cd /d "%~dp0"

echo === Force rebuild of minimal Docker stack ===

docker info >nul 2>&1
if errorlevel 1 (
    echo Docker is not running or not available.
    exit /b 1
)

echo [1/4] Stopping and removing minimal stack containers...
docker compose -f docker-compose.rest.yml down --remove-orphans
docker compose -f docker-compose.worker.yml down --remove-orphans
docker compose -f docker-compose.webreact.yml down --remove-orphans
for %%c in (seafiles-rest seafiles-scan-once seafiles-scan-loop seafiles-bot seafiles-web seafiles-incremental seafiles-webreact) do docker rm -f %%c >nul 2>&1

echo [2/4] Removing old images to force a fresh build...
docker image rm -f seafiles-bot:latest seafiles-webreact:latest >nul 2>&1

echo [3/4] Rebuilding and starting minimal stack...
set "REBUILD_IMAGES=1"
call docker_start_minimal.cmd
exit /b %ERRORLEVEL%
