@echo off
setlocal EnableExtensions

rem Keep a visible console open when this file is double-clicked.
if /i not "%~1"=="__RUN_IN_WINDOW" (
    start "KeNeng Warehouse Launcher" "%ComSpec%" /k ""%~f0" __RUN_IN_WINDOW"
    exit /b 0
)
shift

cd /d "%~dp0"
if errorlevel 1 (
    echo [ERROR] Cannot enter the project directory: %~dp0
    pause
    exit /b 1
)

chcp 65001 >nul
title KeNeng Warehouse Management System - V3.1.1
if not exist "logs" mkdir "logs"
set "LOGFILE=%~dp0logs\run_mobile_windows.log"

>>"%LOGFILE%" echo ============================================================
>>"%LOGFILE%" echo Start: %date% %time%
>>"%LOGFILE%" echo Working directory: %CD%

echo.
echo ============================================================
echo   KeNeng Warehouse Management System - V3.1.1
echo ============================================================
echo.
echo [INFO] Checking the Python environment...

set "PYTHON_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -c "import flask, cryptography, openpyxl, PIL, zxingcpp, tkinter" >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=py -3.12"
)
if not defined PYTHON_CMD (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 -c "import flask, cryptography, openpyxl, PIL, zxingcpp, tkinter" >nul 2>nul
        if not errorlevel 1 set "PYTHON_CMD=py -3"
    )
)
if not defined PYTHON_CMD (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import flask, cryptography, openpyxl, PIL, zxingcpp, tkinter" >nul 2>nul
        if not errorlevel 1 set "PYTHON_CMD=python"
    )
)

if not defined PYTHON_CMD (
    echo [ERROR] No Python interpreter with all required modules was found.
    echo [INFO] Required: Flask, cryptography, openpyxl, Pillow, zxing-cpp and Tkinter.
    echo [INFO] Re-run install_mobile_dependencies.bat with the Python version you intend to use.
    >>"%LOGFILE%" echo ERROR: No Python interpreter passed the dependency check.
    echo.
    echo Diagnostic details: %LOGFILE%
    pause
    exit /b 2
)

echo [OK] Selected interpreter: %PYTHON_CMD%
>>"%LOGFILE%" echo Selected interpreter: %PYTHON_CMD%
%PYTHON_CMD% -c "import sys; print('Python:', sys.executable); print('Version:', sys.version)"

if not exist "mobile_launcher.py" (
    echo [ERROR] mobile_launcher.py is missing. Please run this BAT from the warehouse_management folder.
    >>"%LOGFILE%" echo ERROR: mobile_launcher.py is missing.
    pause
    exit /b 3
)

if not exist "templates\mobile.html" (
    echo [ERROR] templates\mobile.html is missing.
    >>"%LOGFILE%" echo ERROR: templates/mobile.html is missing.
    pause
    exit /b 4
)

if not exist "data" mkdir "data"
if not exist "logs" mkdir "logs"
echo.
echo [INFO] Starting the full launcher (desktop manager + phone HTTPS service).
echo [INFO] The launcher window should appear shortly. Do not close this console while it is running.
echo [INFO] Runtime log: logs\server.log
>>"%LOGFILE%" echo Launch command: %PYTHON_CMD% -u mobile_launcher.py

echo.
%PYTHON_CMD% -u mobile_launcher.py
set "APP_EXIT=%ERRORLEVEL%"
>>"%LOGFILE%" echo Exit code: %APP_EXIT%
>>"%LOGFILE%" echo End: %date% %time%

echo.
if not "%APP_EXIT%"=="0" (
    echo [ERROR] The launcher exited with code %APP_EXIT%.
    echo Check logs\server.log and logs\run_mobile_windows.log.
) else (
    echo [INFO] The launcher has been closed.
)
echo.
echo This window will remain open. Press any key to close it.
pause >nul
exit /b %APP_EXIT%
