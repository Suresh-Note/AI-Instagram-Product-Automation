@echo off
setlocal
title AquaCart - Instagram schedule
cd /d "%~dp0" || exit /b 1
powershell.exe -NoProfile -NonInteractive -File "%~dp0Start-Instagram.ps1"
if errorlevel 1 goto failed
exit /b 0
:failed
echo Unable to open the scheduler. Check the local n8n server.
pause
exit /b 1
