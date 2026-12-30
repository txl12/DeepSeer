@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not [%1]==[] (
    echo Usage: Ranked-Loop.cmd
    exit /b 2
)
"%~dp0AutoBattle-1600.cmd" ranked-loop
