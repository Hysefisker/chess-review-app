@echo off
rem Starts the Chess Review viewer and opens it in the browser.
rem If it is already running, only opens the browser. Close this window to stop it.
title Chess Review - close this window to stop it
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  call setup.bat
  exit /b
)
echo Chess Review is starting. Close this window to stop it.
rem python -m, not chess-review.exe: Smart App Control blocks pip's unsigned .exe launchers
".venv\Scripts\python.exe" -m chessreview serve --open
if errorlevel 1 pause
