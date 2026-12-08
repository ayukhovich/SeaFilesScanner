@echo off
setlocal
cd /d "%~dp0"

echo [webReact] Local start (REST core must already be running at rest.url)

python --version >nul 2>&1
if errorlevel 1 (
    echo Python not found in PATH.
    exit /b 1
)

where npm >nul 2>&1
if errorlevel 1 (
    echo npm not found in PATH. Install Node.js first.
    exit /b 1
)

if exist "webReact\frontend\node_modules" goto deps_done
echo [webReact] Installing frontend dependencies...
pushd "webReact\frontend"
call npm install
set "NPM_RC=%errorlevel%"
popd
if not "%NPM_RC%"=="0" exit /b 1

:deps_done
echo [webReact] Starting BFF on http://localhost:8090 ...
start "webReact BFF" cmd /k "python webReact\run_service.py"

pushd "webReact\frontend"
echo [webReact] Starting Vite on http://localhost:5173 ...
start "webReact Vite" cmd /k "npm run dev"
popd

echo [webReact] Open http://localhost:5173
echo [webReact] Close the two opened windows to stop the services.
exit /b 0
