@echo off
rem Voice input system - Phase 1 launcher (double-click to start)
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" voice_input.py
pause
