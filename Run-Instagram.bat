@echo off
setlocal
title AquaCart - Preview and published Instagram post
cd /d "%~dp0" || exit /b 1
echo AquaCart ^| Fresh preview and last published Instagram post
echo This preview will not publish a new post.
echo.
echo [1/3] Checking the local n8n server...
powershell.exe -NoProfile -NonInteractive -File "%~dp0Start-Instagram.ps1" -ForPreview
if errorlevel 1 goto failed
if not exist ".venv\Scripts\python.exe" (
    echo Python environment missing. Run py -3.12 -m venv .venv in this folder.
    goto failed
)
".venv\Scripts\python.exe" -u "instagram_preview.py"
if errorlevel 1 goto failed
exit /b 0

:failed
echo.
echo The preview could not finish. See the message above.
echo Check http://localhost:5678/workflow/YOUR_N8N_WORKFLOW_ID/executions
pause
exit /b 1
