@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%1]==[] exit /b 2
cd /d "%~dp0" || exit /b 1
if exist ".autobattle\run-once" exit /b 1
if exist ".autobattle\reload.status" exit /b 1
echo One match only. Ranked play affects points. Focus Seer in the competitive lobby. F9 cancels.
set "ERRORLEVEL="
"runtime\python.exe" -I -B -X utf8 "engine\auto_one.py"
set "selected=%ERRORLEVEL%"
if "%selected%"=="10" goto practice
if "%selected%"=="20" goto ranked
echo Lobby not verified. No match requested.
exit /b 1
:practice
if not exist "%~dp0Practice-One.cmd" exit /b 1
"%~dp0Practice-One.cmd"
exit /b 1
:ranked
if not exist "%~dp0Ranked-One.cmd" exit /b 1
"%~dp0Ranked-One.cmd"
