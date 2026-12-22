@echo off
rem Installs (or updates) the HomeFlix server on this PC. Double-click it.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
pause
