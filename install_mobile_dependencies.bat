@echo off
setlocal EnableExtensions
cd /d "%~dp0"
chcp 65001 >nul
title KeNeng Warehouse - Install Dependencies

if not exist "logs" mkdir "logs"
set "LOGFILE=%~dp0logs\install_mobile_dependencies.log"
echo ============================================================
echo   KeNeng Warehouse V3.1 - Install Dependencies
echo ============================================================
echo.

set "PYTHON_CMD="
where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 --version >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=py -3.12"
)
if not defined PYTHON_CMD (
    where py >nul 2>nul
    if not errorlevel 1 (
        py -3 --version >nul 2>nul
        if not errorlevel 1 set "PYTHON_CMD=py -3"
    )
)
if not defined PYTHON_CMD (
    where python >nul 2>nul
    if not errorlevel 1 set "PYTHON_CMD=python"
)
if not defined PYTHON_CMD (
    echo [ERROR] Python was not found. Install Python 3.10-3.13 64-bit first.
    pause
    exit /b 1
)

echo [INFO] Using %PYTHON_CMD%
%PYTHON_CMD% -c "import sys; print(sys.executable); print(sys.version)"
echo [INFO] Installing packages from requirements.txt...
%PYTHON_CMD% -m pip install -r requirements.txt > "%LOGFILE%" 2>&1
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Details:
    type "%LOGFILE%"
    echo.
    echo Log saved to: %LOGFILE%
    pause
    exit /b 2
)
%PYTHON_CMD% -c "import flask, cryptography, openpyxl, PIL, zxingcpp, tkinter; print('All required modules are available.')"
if errorlevel 1 (
    echo [ERROR] Package verification failed. Check the selected Python environment.
    pause
    exit /b 3
)
echo.
echo [OK] Dependencies are ready. Double-click run_mobile_windows.bat to start the system.
pause
