@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
title DeepSeer - AutoBattle 1600x900
set "PATH=%SystemRoot%\System32;%SystemRoot%"
if not exist "runtime\python.exe" goto missing
if not exist "app\SeerAssistant.exe" goto missing
if not exist "engine\controller.py" goto missing
if not exist ".vision312\PIL\ImageGrab.py" goto missing
tasklist /FI "IMAGENAME eq SeerAssistant.exe" /NH | findstr /I /L "SeerAssistant.exe" >nul
if not errorlevel 1 (
    echo Close any previous SeerAssistant window before starting the test copy.
    pause
    exit /b 1
)
set "DEEPSEER_AUTOPLAY=practice-match"
if /I "%~1"=="ranked" set "DEEPSEER_AUTOPLAY=sports-match"
if /I "%~1"=="watch" set "DEEPSEER_AUTOPLAY=sports"
echo %DEEPSEER_AUTOPLAY%, one game only. F9 pauses. F8 resumes on new advice.
echo See .autobattle\sports.log for receipts.
if not exist ".autobattle" mkdir ".autobattle"
> ".autobattle\run-once" echo %DEEPSEER_AUTOPLAY%
if errorlevel 1 exit /b 1
start "" /wait "%~dp0app\SeerAssistant.exe"
if exist ".autobattle\run-once" del ".autobattle\run-once"
exit /b
:missing
echo Place this launcher in the patched DeepSeer release folder.
pause
exit /b 1
