@echo off
setlocal
cd /d "%~dp0"

call "%~dp0docker_stop_all.cmd"
if errorlevel 1 exit /b 1

if not exist ".env" (
    echo File .env not found in %CD%
    exit /b 1
)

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
