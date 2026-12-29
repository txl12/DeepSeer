@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
title DeepSeer - AutoBattle 1600x900
if not exist "runtime\python.exe" goto missing
if not exist "app\SeerAssistant.exe" goto missing
if not exist "engine\controller.py" goto missing
if exist ".autobattle\listening" (
    echo Another controller may be running. Check .autobattle\listening.
    pause
    exit /b 1
)
tasklist /FI "IMAGENAME eq SeerAssistant.exe" /NH | findstr /I /L "SeerAssistant.exe" >nul
if not errorlevel 1 (
    echo Close any previous SeerAssistant window before starting the test copy.
    pause
    exit /b 1
)
start "" "app\SeerAssistant.exe"
if errorlevel 1 goto missing
"runtime\python.exe" -X utf8 -u -c "import sys,runpy;sys.path.insert(0,'engine');runpy.run_module('controller',run_name='__main__')" --seer1600
if errorlevel 1 pause
exit /b
:missing
echo Place this launcher in the patched DeepSeer release folder.
pause
exit /b 1
