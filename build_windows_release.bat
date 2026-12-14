@echo off
setlocal EnableExtensions
chcp 437 >nul
cd /d "%~dp0"
title KeNeng Warehouse V3.0.2 - Windows Portable Build

rem Keep the console open when launched by double-click.
if /i not "%~1"=="--run" (
  start "KeNeng Warehouse Build" cmd.exe /k ""%~f0" --run"
  exit /b
)

set "ROOT=%~dp0"
set "LOG=%ROOT%build_windows_release.log"
set "PRESERVED_DATA=%ROOT%build\preserved_data"
>"%LOG%" echo KeNeng Warehouse V3.0.2 Windows build log
>>"%LOG%" echo Started: %date% %time%

echo ======================================================
echo   KeNeng Warehouse V3.0.2 - Desktop manager primary entry
echo ======================================================
echo Project folder: %ROOT%
echo Build log: %LOG%
echo.

for %%F in (requirements.txt README_PORTABLE.txt CHANGELOG_V302.md warehouse_build.spec mobile_launcher.py mobile_server.py tls_manager.py certificate_portal.py app.py db.py excel_io.py templates\mobile.html static\qr_detect_worker.js) do (
  if not exist "%%F" (
    echo [ERROR] Missing project file: %%F
    >>"%LOG%" echo Missing project file: %%F
    goto :failed
  )
)

where py >nul 2>nul
if not errorlevel 1 (set "PYLAUNCHER=py -3") else (set "PYLAUNCHER=python")
%PYLAUNCHER% -c "import sys,struct; print('Build Python:',sys.version); raise SystemExit(0 if ((3,10) <= sys.version_info[:2] < (3,14) and struct.calcsize('P') == 8) else 1)" >>"%LOG%" 2>&1
if errorlevel 1 (
  echo [ERROR] Python 3.10-3.13 64-bit was not found.
  echo Install Python 3.12 64-bit and enable the Python PATH option.
  goto :failed
)

if not exist ".build_venv\Scripts\python.exe" (
  echo [1/6] Creating build environment...
  %PYLAUNCHER% -m venv .build_venv >>"%LOG%" 2>&1
  if errorlevel 1 goto :failed
)
set "PY=%ROOT%.build_venv\Scripts\python.exe"

echo [2/6] Installing build dependencies (first build requires Internet)...
"%PY%" -m pip install --upgrade pip >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
"%PY%" -m pip install -r requirements.txt "pyinstaller>=6.10,<7" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

rem Preserve the whole data directory, including warehouse.db and the persistent LAN CA keys.
if not exist "%PRESERVED_DATA%" mkdir "%PRESERVED_DATA%" 2>nul
if exist "release\KeNengWarehouse_Portable\data" (
  robocopy "release\KeNengWarehouse_Portable\data" "%PRESERVED_DATA%" /E /COPY:DAT /R:1 /W:1 >>"%LOG%" 2>&1
  if errorlevel 8 goto :failed
)

if exist "build\dist" rmdir /s /q "build\dist"
if exist "build\work" rmdir /s /q "build\work"
if not exist "build" mkdir "build"
echo [3/6] Building from the root-level spec file...
"%PY%" -m PyInstaller --noconfirm --clean --distpath build\dist --workpath build\work warehouse_build.spec >>"%LOG%" 2>&1
if errorlevel 1 goto :failed

if not exist "build\dist\KeNengWarehouse\KeNengWarehouse.exe" (
  echo [ERROR] Expected EXE was not created.
  >>"%LOG%" echo Expected EXE was not created.
  goto :failed
)
if not exist "build\dist\KeNengWarehouse\_internal" (
  echo [ERROR] PyInstaller runtime folder _internal is missing.
  >>"%LOG%" echo PyInstaller runtime folder _internal is missing.
  goto :failed
)

echo [4/6] Preparing portable release folder...
if exist "release\KeNengWarehouse_Portable" rmdir /s /q "release\KeNengWarehouse_Portable"
mkdir "release\KeNengWarehouse_Portable\data" 2>>"%LOG%"
if errorlevel 1 goto :failed
mkdir "release\KeNengWarehouse_Portable\logs" 2>>"%LOG%"
if errorlevel 1 goto :failed
xcopy "build\dist\KeNengWarehouse\*" "release\KeNengWarehouse_Portable\" /E /I /H /Y >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
copy /Y "README_PORTABLE.txt" "release\KeNengWarehouse_Portable\README_Usage.txt" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
copy /Y "CHANGELOG_V302.md" "release\KeNengWarehouse_Portable\CHANGELOG_V302.md" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
robocopy "%PRESERVED_DATA%" "release\KeNengWarehouse_Portable\data" /E /COPY:DAT /R:1 /W:1 >>"%LOG%" 2>&1
if errorlevel 8 goto :failed

echo [5/6] Checking required deployment files...
if not exist "release\KeNengWarehouse_Portable\KeNengWarehouse.exe" goto :failed
if not exist "release\KeNengWarehouse_Portable\_internal" goto :failed
if not exist "release\KeNengWarehouse_Portable\README_Usage.txt" goto :failed

echo [6/6] Creating portable ZIP...
if exist "release\KeNengWarehouse_Windows_Portable_V3.0.2.zip" del /q "release\KeNengWarehouse_Windows_Portable_V3.0.2.zip"
powershell -NoProfile -ExecutionPolicy Bypass -Command "Compress-Archive -Path 'release\KeNengWarehouse_Portable\*' -DestinationPath 'release\KeNengWarehouse_Windows_Portable_V3.0.2.zip' -Force" >>"%LOG%" 2>&1
if errorlevel 1 goto :failed
if not exist "release\KeNengWarehouse_Windows_Portable_V3.0.2.zip" goto :failed

if exist "%PRESERVED_DATA%" rmdir /s /q "%PRESERVED_DATA%"
echo.
echo [SUCCESS] Build completed.
echo EXE: %ROOT%release\KeNengWarehouse_Portable\KeNengWarehouse.exe
echo ZIP: %ROOT%release\KeNengWarehouse_Windows_Portable_V3.0.2.zip
echo Log: %LOG%
echo.
echo The final user does not need Python installed.
echo Keep the whole data folder when upgrading; it preserves the database and trusted LAN certificate identity.
echo Allow TCP 5000-5010 and 5100-5110 only on Private networks.
echo Do not expose either service to the public Internet.
echo.
pause
exit /b 0

:failed
echo.
echo [FAILED] Build did not complete.
echo Please send build_windows_release.log for troubleshooting.
echo Log: %LOG%
echo.
if exist "%LOG%" type "%LOG%"
echo.
pause
exit /b 1
