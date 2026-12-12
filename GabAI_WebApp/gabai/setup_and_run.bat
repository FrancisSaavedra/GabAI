@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    where py >nul 2>nul
    if %errorlevel%==0 (
        py -3 -m venv .venv
    ) else (
        python -m venv .venv
    )
    if not exist ".venv\Scripts\python.exe" (
        echo ERROR: Python 3.11+ is required. Please install Python from https://www.python.org/downloads/ and check "Add Python to PATH".
        pause
        exit /b 1
    )
    echo Installing required packages...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
)

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Created .env from .env.example. Edit .env to add GEMINI_API_KEY or PostgreSQL credentials if needed.
)

if not exist "storage" mkdir "storage"
rem DATABASE_URL is loaded from .env; do not override it here.
echo ============================================================
echo   GabAI Server starting at http://127.0.0.1:8000
echo   Keep this window open while using GabAI in your browser.
echo   Press Ctrl+C to stop.
echo ============================================================
".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause
