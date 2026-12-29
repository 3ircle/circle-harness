@echo off
title Circle Harness - Agent Cockpit
cd /d "%~dp0"

if exist "desktop\node_modules\electron\dist\electron.exe" (
    echo Starting Circle Harness Desktop App (Electron)...
    cd desktop
    call npm run start:electron
) else (
    echo Electron binary is still downloading. Launching standalone Chrome App window + Backend...
    start "Circle Backend" cmd /k "cd /d %~dp0backend && .venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000 --noreload"
    start "Circle UI" cmd /k "cd /d %~dp0desktop && npm run preview:ui -- --host 127.0.0.1 --port 4173"
    timeout /t 3 /nobreak >nul
    if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
        start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" --app=http://127.0.0.1:4173
    ) else (
        start http://127.0.0.1:4173
    )
)

