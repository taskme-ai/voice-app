@echo off
rem Voice input with the Haas engine (trial). The usual desktop icon still uses Whisper.
cd /d "%~dp0"
set VOICE_ENGINE=haas
start "" ".venv\Scripts\pythonw.exe" voice_app.py
