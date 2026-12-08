@echo off
call "%~dp0docker_start_service.cmd" incremental-import
exit /b %errorlevel%
