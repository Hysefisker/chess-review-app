@echo off
rem Updates this copy of Chess Review to the newest version. Your games and settings stay.
rem One block in brackets: Windows reads it completely before the update replaces this file.
(
  title Chess Review update
  cd /d "%~dp0"
  if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" packaging\update_source.py
  ) else (
    echo Double-click setup.bat first.
  )
  pause
  exit /b
)
