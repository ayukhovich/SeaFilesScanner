@echo off
setlocal
cd /d "%~dp0"

echo [webReact] Generating OpenAPI spec from REST...
python generate-openapi.py
if errorlevel 1 exit /b %errorlevel%

echo [webReact] Generating Orval client...
cd frontend
call npx --yes orval --config orval.config.mjs
if errorlevel 1 exit /b %errorlevel%

echo [webReact] API generation done.
