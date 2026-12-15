# Start full QuantAlgo dev environment (frontend + backend)
# Usage: launched from start.ps1 dashboard (Local Dev) or run directly

$ErrorActionPreference = "Stop"
$FrontendPath = Join-Path $PSScriptRoot "..\frontend"
$BackendPort = 8000
$FrontendPort = 5173

. (Join-Path $PSScriptRoot "_port_guard.ps1")

Write-Host ""
Write-Host "Starting QuantAlgo local stack (Vite + uvicorn)..." -ForegroundColor Cyan
Write-Host "  Replacing any listeners on $BackendPort / $FrontendPort..." -ForegroundColor DarkGray
# Local Dev intentionally owns both ports (Force).
Stop-PortListeners -Ports @($BackendPort, $FrontendPort)

Set-Location $FrontendPath
Write-Host "  Running npm run dev:all from $FrontendPath" -ForegroundColor DarkGray
npm run dev:all
