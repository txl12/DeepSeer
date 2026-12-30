@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0"
if errorlevel 1 exit /b 1
"runtime\python.exe" -B -I -X utf8 "engine\seer_catalog.py" --refresh
set "status=%errorlevel%"
popd
if not "%status%"=="0" pause
exit /b %status%
