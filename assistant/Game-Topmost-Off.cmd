@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%1]==[] exit /b 2
"%~dp0runtime\python.exe" -I -B -X utf8 "%~dp0engine\game_topmost.py" off
if errorlevel 1 pause
