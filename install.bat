@echo off
title qstar - first-time setup
REM Double-click to install qstar. Runs the PowerShell installer.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
echo.
pause
