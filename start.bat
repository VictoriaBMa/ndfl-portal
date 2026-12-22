@echo off
rem Start NDFL portal: run server in separate console, open browser
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo .venv not found. Run: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  pause
  exit /b 1
)

start "NDFL portal server" cmd /c ".venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000"
timeout /t 3 /nobreak >nul
start "" http://localhost:8000
