@echo off
rem Stop the voice app completely (double-click when the top-right bar is missing).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0stop.ps1"
pause
