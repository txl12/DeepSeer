@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%1]==[] exit /b 2
"%~dp0runtime\python.exe" -I -B -X utf8 "%~dp0engine\action_reload.py"
if errorlevel 1 (
    pause
    exit /b 1
)
exit /b 0
