@echo off
cd /d "%~dp0"
if not exist "storage" mkdir "storage"
set "DATABASE_URL=sqlite:///storage/gabai_preview.db"
echo ============================================================
echo   GabAI Server starting at http://127.0.0.1:8000
echo   Keep this window open while using GabAI in your browser.
echo   Press Ctrl+C to stop the server.
echo ============================================================
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
