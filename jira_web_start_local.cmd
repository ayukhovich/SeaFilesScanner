@echo off
setlocal
cd /d "%~dp0"
if not exist "jira_web\frontend\dist\index.html" (
  where npm >nul 2>nul
  if errorlevel 1 (
    echo npm not found; build jira_web/frontend manually, then run run_jira_web.py
  ) else (
    pushd jira_web\frontend
    call npm install
    call npm run build
    popd
  )
)
python run_jira_web.py
