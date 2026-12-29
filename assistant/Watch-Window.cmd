@echo off
setlocal EnableExtensions DisableDelayedExpansion
pushd "%~dp0" || exit /b 1
if not exist "runtime\python.exe" goto missing
if not exist "engine\check_mouse.py" goto missing
rem Pass data via environment only. Never forward command-line options to main().
set "DEEPSEER_WATCH_SECONDS=%~1"
set "DEEPSEER_WATCH_EXTRA=%~2"
"runtime\python.exe" -I -X utf8 -Bu -c "import os,sys,re; from pathlib import Path; s=os.getenv('DEEPSEER_WATCH_SECONDS','60'); valid=not os.getenv('DEEPSEER_WATCH_EXTRA') and re.fullmatch('[0-9]{1,3}',s) and 1<=int(s)<=300; valid or sys.exit('Usage: Watch-Window.cmd [1-300]'); sys.path.insert(0,'engine'); from check_mouse import watch; watch(int(s),Path.cwd())"
if errorlevel 1 goto failed
popd
exit /b 0
:missing
echo Place Watch-Window.cmd in the DeepSeer package next to runtime and engine.
:failed
popd
exit /b 1
