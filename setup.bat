@echo off
rem One-time setup on Windows: installs Python and Stockfish if missing, installs the app
rem into .venv, and puts a "Chess Review" shortcut (with the knight icon) on the desktop.
rem Run it again any time; it only does what is still missing.
setlocal
cd /d "%~dp0"
title Chess Review setup

rem ---- Python 3.10+ (the py launcher first, then python on PATH, then a fresh winget install)
set PY=
py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY=py -3
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1 && set PY=python
if not defined PY (
  echo Installing Python 3.12 with winget...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY (
  echo Could not find or install Python 3.10+. Install it from https://www.python.org and run setup.bat again.
  pause & exit /b 1
)

rem ---- the app, in .venv
if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv...
  %PY% -m venv .venv || (echo Could not create .venv & pause & exit /b 1)
)
echo Installing the app and its packages...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -e . || (echo pip install failed & pause & exit /b 1)

rem ---- Stockfish: the official release from GitHub, or else winget's
".venv\Scripts\python.exe" -m chessreview.getengine --if-missing
if errorlevel 1 (
  echo Trying winget instead...
  winget install -e --id Stockfish.Stockfish --accept-package-agreements --accept-source-agreements
)

rem ---- desktop shortcut (the real Desktop folder, also when OneDrive moved it)
rem (the folder goes in a variable: an apostrophe in its name would end the text between quotes)
set "HERE=%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$d = [Environment]::GetFolderPath('Desktop');" ^
  "$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $d 'Chess Review.lnk'));" ^
  "$s.TargetPath = $env:HERE + 'start.bat';" ^
  "$s.WorkingDirectory = $env:HERE;" ^
  "$s.IconLocation = $env:HERE + 'chessreview\static\icon.ico,0';" ^
  "$s.WindowStyle = 7;" ^
  "$s.Description = 'Chess Review: start the viewer and open it in the browser';" ^
  "$s.Save(); Write-Host ('Shortcut: ' + (Join-Path $d 'Chess Review.lnk'))"

echo.
echo Done. Chess Review opens in your browser now.
echo Next time, double-click "Chess Review" on your desktop.
start "" /min cmd /c ""%~dp0start.bat""
pause
