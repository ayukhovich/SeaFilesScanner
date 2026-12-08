@echo off
call "%~dp0docker_start_service.cmd" web-ui
exit /b %errorlevel%
