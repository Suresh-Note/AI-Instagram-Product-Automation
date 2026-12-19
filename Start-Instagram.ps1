param([switch]$ForPreview)
$ErrorActionPreference = 'Stop'
$baseUrl = 'http://127.0.0.1:5678'
$workflowUrl = 'http://localhost:5678/workflow/YOUR_N8N_WORKFLOW_ID'

function Test-InstagramN8nReady {
    try {
        $health = Invoke-RestMethod -Uri "$baseUrl/healthz/readiness" -TimeoutSec 2
        return $health.status -eq 'ok'
    } catch {
        return $false
    }
}

if (-not (Test-InstagramN8nReady)) {
    if (-not (Get-NetTCPConnection -State Listen -LocalPort 5678 -ErrorAction SilentlyContinue)) {
        $env:N8N_LISTEN_ADDRESS = '127.0.0.1'
        $env:GENERIC_TIMEZONE = 'Asia/Kolkata'
        $env:N8N_DIAGNOSTICS_ENABLED = 'false'
        $env:N8N_VERSION_NOTIFICATIONS_ENABLED = 'false'
        $command = (Get-Command n8n.cmd).Source
        Start-Process -FilePath $command -ArgumentList 'start' -WindowStyle Hidden -WorkingDirectory $env:USERPROFILE
    }
    Write-Output 'Waiting for n8n to start...'
    $deadline = (Get-Date).AddSeconds(90)
    while (-not (Test-InstagramN8nReady)) {
        if ((Get-Date) -ge $deadline) {
            throw 'n8n did not become ready. Check port 5678 and run n8n.cmd start to see the startup log.'
        }
        Start-Sleep -Seconds 2
    }
}
if (-not $ForPreview) {
    Write-Output "n8n is ready. Open $workflowUrl"
    Write-Output 'The schedule window automatically applies the time and mode saved in .env.'
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $existing = Get-Process -Name python,pythonw -ErrorAction SilentlyContinue |
        Where-Object MainWindowTitle -eq 'AquaCart | Instagram schedule'
    if (-not $existing) {
        Start-Process -FilePath $python -ArgumentList 'instagram_schedule.py' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden
    }
}
