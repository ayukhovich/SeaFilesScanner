@echo off
setlocal enabledelayedexpansion
chcp 65001 >nul

REM ============================================
REM  whois_port.cmd - показать процесс по порту
REM  Использование:
REM     whois_port.cmd          (по умолчанию порт 8000)
REM     whois_port.cmd 8001
REM ============================================

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8000"

echo.
echo ============================================
echo  Порт: %PORT%
echo ============================================
echo.

REM --- 1) Ищем PID по порту через netstat ---
set "FOUND=0"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":%PORT% .*LISTENING"') do (
    set "FOUND=1"
    call :show_pid %%P
)

if "%FOUND%"=="0" (
    echo [i] Ни один процесс не слушает порт %PORT%.
    echo.
    REM Проверим, есть ли вообще соединения на этом порту
    netstat -ano | findstr /C:":%PORT% " >nul
    if errorlevel 1 (
        echo [i] Соединений с портом %PORT% вообще нет.
    ) else (
        echo [i] Порт %PORT% используется для исходящих/ESTABLISHED соединений, но не LISTENING.
        echo.
        for /f "tokens=2,5" %%A in ('netstat -ano ^| findstr /C:":%PORT% "') do (
            echo     Локальный адрес: %%A   PID: %%B
        )
    )
    echo.
    goto :eof
)

echo.
goto :eof


REM ============================================
REM  Подпрограмма: показать детали по PID
REM ============================================
:show_pid
set "PID=%~1"
set "PNAME=неизвестно"
set "PPATH=неизвестно"

REM --- Имя и путь через wmic (если доступен) ---
where wmic >nul 2>&1
if not errorlevel 1 (
    for /f "usebackq tokens=1,* delims==" %%K in (`wmic process where "ProcessId=%PID%" get Name^,ExecutablePath /format:list 2^>nul ^| findstr /R /C:"^Name=" /C:"^ExecutablePath="`) do (
        if "%%K"=="Name" set "PNAME=%%L"
        if "%%K"=="ExecutablePath" set "PPATH=%%L"
    )
) else (
    REM Fallback: tasklist (без полного пути)
    for /f "tokens=1" %%N in ('tasklist /FI "PID eq %PID%" /NH /FO CSV 2^>nul') do (
        set "PNAME=%%~N"
    )
)

REM --- Если путь пустой, попробуем через wmic ещё раз (иногда пусто для системных) ---
if "%PPATH%"=="неизвестно" (
    for /f "usebackq tokens=*" %%X in (`wmic process where "ProcessId=%PID%" get ExecutablePath /value 2^>nul ^| findstr "="`) do (
        for /f "tokens=2 delims==" %%Y in ("%%X") do set "PPATH=%%Y"
    )
)

if "%PPATH%"=="" set "PPATH=(системный процесс или нет прав)"

echo   PID           : %PID%
echo   Имя процесса  : %PNAME%
echo   Полный путь   : %PPATH%
echo   --------------------------------------------
exit /b