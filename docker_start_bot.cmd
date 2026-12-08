@echo off
call "%~dp0docker_start_service.cmd" telegram-bot
exit /b %errorlevel%
