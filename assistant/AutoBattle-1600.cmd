@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%2]==[] goto usage
set "DEEPSEER_AUTOPLAY="
if [%1]==[] set "DEEPSEER_AUTOPLAY=practice-match"
if /I "%~1"=="practice" set "DEEPSEER_AUTOPLAY=practice-match"
if /I "%~1"=="practice-one" set "DEEPSEER_AUTOPLAY=practice-one"
if /I "%~1"=="practice-two" set "DEEPSEER_AUTOPLAY=practice-two"
if /I "%~1"=="loop" set "DEEPSEER_AUTOPLAY=practice-loop"
if /I "%~1"=="ranked" set "DEEPSEER_AUTOPLAY=sports-match"
if /I "%~1"=="ranked-one" set "DEEPSEER_AUTOPLAY=ranked-one"
if /I "%~1"=="ranked-two" set "DEEPSEER_AUTOPLAY=ranked-two"
if /I "%~1"=="ranked-loop" set "DEEPSEER_AUTOPLAY=ranked-loop"
if /I "%~1"=="watch" set "DEEPSEER_AUTOPLAY=sports"
if /I "%~1"=="panel" set "DEEPSEER_AUTOPLAY=panel"
if /I "%~1"=="practice-panel" set "DEEPSEER_AUTOPLAY=practice-panel"
if /I "%~1"=="practice-panel-manual" set "DEEPSEER_AUTOPLAY=practice-panel-manual"
if not defined DEEPSEER_AUTOPLAY goto usage
cd /d "%~dp0" || exit /b 1
title DeepSeer - AutoBattle 1600x900
set "PATH=%SystemRoot%\System32;%SystemRoot%"
if not exist "runtime\python.exe" goto missing
if not exist "app\SeerAssistant.exe" goto missing
if not exist "engine\controller.py" goto missing
if "%DEEPSEER_AUTOPLAY%"=="panel" (
    if not exist "engine\control_panel.py" goto missing
    if not exist "engine\panel_info.py" goto missing
)
if "%DEEPSEER_AUTOPLAY%"=="practice-panel" (
    if not exist "engine\control_panel.py" goto missing
    if not exist "engine\panel_info.py" goto missing
)
if "%DEEPSEER_AUTOPLAY%"=="practice-panel-manual" (
    if not exist "engine\control_panel.py" goto missing
    if not exist "engine\panel_info.py" goto missing
)
if not exist ".vision312\PIL\ImageGrab.py" goto missing
tasklist /FI "IMAGENAME eq SeerAssistant.exe" /NH | findstr /I /L "SeerAssistant.exe" >nul
if not errorlevel 1 (
    echo Close any previous SeerAssistant window before starting the test copy.
    pause
    exit /b 1
)
if "%DEEPSEER_AUTOPLAY%"=="practice-loop" (
    echo Practice matches only. F9 pauses. F8 resumes in the same window.
) else if "%DEEPSEER_AUTOPLAY%"=="practice-one" (
    echo Practice only. Queue once. Return to the lobby without requeueing. F9 pauses.
) else if "%DEEPSEER_AUTOPLAY%"=="practice-two" (
    echo Dismiss the previous score screen if present. Play up to two practice matches only.
    echo Never queue for ranked matches. F9 pauses. F8 resumes in the same window.
) else if "%DEEPSEER_AUTOPLAY%"=="ranked-one" (
    echo WARNING: Ranked matches affect your rank and points. Queue once. No requeue. F9 pauses.
) else if "%DEEPSEER_AUTOPLAY%"=="ranked-two" (
    echo WARNING: Ranked matches affect your rank and points. Queue at most twice.
    echo F9 pauses. F8 resumes in the same window.
) else if "%DEEPSEER_AUTOPLAY%"=="ranked-loop" (
    echo WARNING: Continuous ranked matches affect your rank. F9 pauses. F8 resumes in the same window.
) else if "%DEEPSEER_AUTOPLAY%"=="panel" (
    echo Manual first match. Both controls start off. F9 pauses, F8 resumes.
) else if "%DEEPSEER_AUTOPLAY%"=="practice-panel" (
    echo Practice only. Both controls ON; F9 pauses; returning to same game auto-resumes focus loss.
) else if "%DEEPSEER_AUTOPLAY%"=="practice-panel-manual" (
    echo Start the first practice match manually. Both controls ON; F9 pauses.
) else (
    echo %DEEPSEER_AUTOPLAY%, one game only. F9 pauses. F8 resumes on new advice.
)
echo See .autobattle\sports.log for receipts.
if not exist ".autobattle" mkdir ".autobattle"
rem Echo preserves findstr's no-instance status. Verify the file itself.
> ".autobattle\run-once" echo %DEEPSEER_AUTOPLAY%|| exit /b 1
findstr /X /L /C:"%DEEPSEER_AUTOPLAY%" ".autobattle\run-once" >nul || exit /b 1
rem Parse the entire tail before waiting. A release update may shift offsets
rem in this file while the assistant runs. Never re-read a matching request.
(
    start "" /wait "%~dp0app\SeerAssistant.exe"
    if exist ".autobattle\run-once" del ".autobattle\run-once"
    exit /b
)
:usage
echo Usage: AutoBattle-1600.cmd [panel ^| practice-panel ^| practice-panel-manual ^| practice ^| practice-one ^| practice-two ^| loop ^| watch ^| ranked ^| ranked-one ^| ranked-two ^| ranked-loop]
exit /b 2
:missing
echo Place this launcher in the patched DeepSeer release folder.
pause
exit /b 1
