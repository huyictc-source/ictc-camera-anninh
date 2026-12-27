@echo off
chcp 65001 >nul
title ICTC Camera An Ninh 2.0 — AI Command Center
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [!] Chua tim thay moi truong .venv. Dang chay setup_windows.ps1...
    powershell -ExecutionPolicy Bypass -File setup_windows.ps1
)

echo [*] Dang khoi dong ICTC Camera An Ninh 2.0 (Desktop + Tray + AI Engine)...
".venv\Scripts\python.exe" desktop_app.py
pause
