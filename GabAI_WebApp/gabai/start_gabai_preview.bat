@echo off
cd /d "%~dp0"
if not exist "storage" mkdir "storage"
echo ============================================================
echo   GabAI Server starting at http://127.0.0.1:8000
echo   Uses DATABASE_URL from .env (PostgreSQL only).
echo   Keep this window open while using GabAI in your browser.
echo   Press Ctrl+C to stop the server.
echo ============================================================
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
