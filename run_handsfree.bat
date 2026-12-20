@echo off
rem Voice input system - Phase 2 hands-free launcher (double-click to start)
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
".venv\Scripts\python.exe" voice_handsfree.py
pause
