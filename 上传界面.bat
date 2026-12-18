@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo [ERROR] python not found in PATH. Install Python 3 first.
  pause
  exit /b 1
)

echo Starting upload UI on http://127.0.0.1:8765 ...
echo Close this window to stop the server.
echo.

rem Open the browser a moment after the server starts listening.
start "" cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:8765"

python "scripts\upload_ui.py" --port 8765

echo.
echo Server stopped.
pause
