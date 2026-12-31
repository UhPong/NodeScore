@echo off
cd /d "%~dp0"
if exist "dist\NodeScore\NodeScore.exe" (
  start "" "dist\NodeScore\NodeScore.exe"
  exit /b
)
if exist ".venv\Scripts\pythonw.exe" (
  start "" ".venv\Scripts\pythonw.exe" "NodeScore.pyw"
  exit /b
)
python -c "import PySide6" >nul 2>&1
if errorlevel 1 (
  echo Install Python and PySide6 first. See README.md or download the Windows ZIP.
  pause
  exit /b 1
)
start "" pythonw.exe "NodeScore.pyw"
