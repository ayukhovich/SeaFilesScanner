@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist "jira_web\frontend\dist\index.html" (
    echo Building Jira React SPA...
    pushd "jira_web\frontend" >nul
    call npm install --no-audit --no-fund
    if errorlevel 1 (
        popd
        echo npm install failed.
        exit /b 1
    )
    call npm run build
    if errorlevel 1 (
        popd
        echo npm run build failed.
        exit /b 1
    )
    popd >nul
)

start "jira-rest" /MIN python run_jira_rest.py
timeout /t 2 >nul

echo Ingesting Jira issue...
python run_jira_scan_once.py

start "jira-web" /MIN python run_jira_web.py

echo Jira REST: http://127.0.0.1:8101/docs
echo Jira web:  http://127.0.0.1:8100
exit /b 0
