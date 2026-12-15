# Start NSE/BSE Option Chain Server
# Run this in a separate terminal alongside the main backend

Write-Host "🚀 Starting NSE/BSE Option Chain Server on port 8081..." -ForegroundColor Cyan
Write-Host ""
Write-Host "This server handles:" -ForegroundColor Yellow
Write-Host "  - NIFTY (NFO)"
Write-Host "  - BANKNIFTY (NFO)"
Write-Host "  - FINNIFTY (NFO)"
Write-Host "  - SENSEX (BFO)"
Write-Host "  - BANKEX (BFO)"
Write-Host ""
Write-Host "The main backend (port 8000) will route requests to port 8081 automatically." -ForegroundColor Green
Write-Host ""

# Navigate to project root's backend folder
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location "$projectRoot\backend"
python option_chain_nse.py
