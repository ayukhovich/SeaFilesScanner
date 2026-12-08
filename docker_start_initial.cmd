@echo off
call "%~dp0docker_start_service.cmd" initial-import
exit /b %errorlevel%
