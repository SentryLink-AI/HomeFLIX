@echo off
rem Starts the HomeFlix server in this window. Close the window (or press Ctrl+C) to stop it.
cd /d "%~dp0..\server"
if not exist ".venv\Scripts\python.exe" (
  echo HomeFlix isn't installed yet. Run:  powershell -ExecutionPolicy Bypass -File windows-server\install-server.ps1
  pause
  exit /b 1
)
title HomeFlix server
".venv\Scripts\python.exe" -m homeflix --config config.yaml
pause
