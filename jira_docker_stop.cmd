@echo off
setlocal
cd /d "%~dp0"
docker compose -f docker-compose.jira.yml down
exit /b %ERRORLEVEL%
