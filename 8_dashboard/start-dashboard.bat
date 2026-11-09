@echo off
rem BiBi review dashboard: double-click to start. Closing this window stops the dashboard.
rem Other PCs in the office open http://<this PC's name or IP>:8000 (HOST 0.0.0.0; allow port 8000 in the
rem Windows firewall once). Set HOST=127.0.0.1 to keep it to this PC only.
set HOST=0.0.0.0
set PORT=8000
cd /d "%~dp0.."
title BiBi dashboard - keep this window open
powershell -ExecutionPolicy Bypass -File scripts\postgres_server.ps1 start >nul 2>&1
start "" cmd /c "timeout /t 5 >nul & start http://localhost:%PORT%"
python -m uvicorn api:app --app-dir 8_dashboard --host %HOST% --port %PORT% --log-level warning
pause
