@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%2]==[] exit /b 2
if /I "%~1"=="manual" (
    "%~dp0AutoBattle-1600.cmd" practice-panel-manual
    exit /b
)
if not [%1]==[] exit /b 2
"%~dp0AutoBattle-1600.cmd" practice-panel
