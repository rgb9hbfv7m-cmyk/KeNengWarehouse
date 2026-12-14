@echo off
title 科能仓库管理系统 - 桌面端
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo 未检测到 Python，请先安装 Python 3.10 或更高版本，并勾选 Add Python to PATH。
  pause
  exit /b 1
)
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo 依赖安装失败，请检查网络或手动执行：python -m pip install openpyxl
  pause
  exit /b 1
)
python app.py
if errorlevel 1 pause
