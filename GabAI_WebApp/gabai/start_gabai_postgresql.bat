@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo ERROR: Virtual environment not found. Run setup_and_run.bat first.
  pause
  exit /b 1
)
if not exist ".env" (
  echo ERROR: .env not found. Copy .env.example to .env and set DATABASE_URL.
  pause
  exit /b 1
)
if not exist "storage" mkdir "storage"
REM Host the API binds to. Use 0.0.0.0 so a frontend served from a LAN IP
REM (e.g. XAMPP at http://192.168.x.x/gabai) can reach the API on port 8000.
set "BIND_HOST=0.0.0.0"
echo Starting GabAI with DATABASE_URL from .env
echo Open http://127.0.0.1:8000  (or http://YOUR_LAN_IP:8000 from other devices)
echo Keep this window open. Press Ctrl+C to stop.
".venv\Scripts\python.exe" -m uvicorn app.main:app --host %BIND_HOST% --port 8000
pause
