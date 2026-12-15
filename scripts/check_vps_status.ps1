# QuantAlgo VPS Status Checker
# Checks the status of the current Hetzner production deployment

param(
    [string]$VpsIP = "5.223.57.161",
    [string]$Username = "root",
    [switch]$Detailed
)

$UiUrl = "https://quantalgo.rudrapriyam.in"
$ApiHealthUrl = "https://quantalgo-api.rudrapriyam.in/health"
$ApiV2HealthUrl = "https://quantalgo-api.rudrapriyam.in/api/v2/health"
$DirectHealthUrl = "http://${VpsIP}:8000/health"

Write-Host ""
Write-Host "QuantAlgo VPS Status Check" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

$results = @{
    Ssh = $false
    DirectApi = $false
    PublicApi = $false
    PublicUi = $false
}

Write-Host "1. VPS Connectivity..." -ForegroundColor Yellow
Write-Host "   Server: $VpsIP (Singapore / Hetzner)" -ForegroundColor Gray

try {
    $sshTest = Test-NetConnection -ComputerName $VpsIP -Port 22 -InformationLevel Quiet -WarningAction SilentlyContinue
    if ($sshTest) {
        Write-Host "   OK SSH accessible (port 22)" -ForegroundColor Green
        $results.Ssh = $true
    } else {
        Write-Host "   FAIL SSH not accessible" -ForegroundColor Red
    }
} catch {
    Write-Host "   WARN Connection test failed" -ForegroundColor Yellow
}

Write-Host ""
Write-Host "2. QuantAlgo Backend (direct)..." -ForegroundColor Yellow
try {
    Write-Host "   Testing: $DirectHealthUrl" -ForegroundColor Gray
    $apiTest = Invoke-WebRequest -Uri $DirectHealthUrl -TimeoutSec 10 -UseBasicParsing -ErrorAction Stop
    Write-Host "   OK Backend API running (port 8000) - $($apiTest.StatusCode)" -ForegroundColor Green
    $results.DirectApi = $true
} catch {
    Write-Host "   FAIL Backend API not accessible on :8000" -ForegroundColor Red
    Write-Host "   Error: $($_.Exception.Message)" -ForegroundColor Gray
}

Write-Host ""
Write-Host "3. Public endpoints (rudrapriyam)..." -ForegroundColor Yellow
$endpoints = @(
    @{ Name = "Main API /health"; Url = $ApiHealthUrl; Key = "PublicApi" },
    @{ Name = "Main API /api/v2/health"; Url = $ApiV2HealthUrl; Key = "PublicApi" },
    @{ Name = "Main Site"; Url = $UiUrl; Key = "PublicUi" }
)

foreach ($endpoint in $endpoints) {
    try {
        $response = Invoke-WebRequest -Uri $endpoint.Url -TimeoutSec 10 -UseBasicParsing -ErrorAction Stop
        Write-Host "   OK $($endpoint.Name): $($response.StatusCode)" -ForegroundColor Green
        $results[$endpoint.Key] = $true
    } catch {
        Write-Host "   FAIL $($endpoint.Name): $($_.Exception.Message)" -ForegroundColor Red
    }
}

Write-Host ""
Write-Host "4. SSH Tunnels..." -ForegroundColor Yellow
$sshProcesses = Get-Process ssh -ErrorAction SilentlyContinue
if ($sshProcesses) {
    Write-Host "   OK Active SSH processes: $($sshProcesses.Count)" -ForegroundColor Green
    $sshProcesses | ForEach-Object {
        Write-Host "   PID: $($_.Id) | Memory: $([math]::Round($_.WorkingSet/1MB, 1))MB" -ForegroundColor Gray
    }
} else {
    Write-Host "   INFO No local SSH tunnels (not required - use $UiUrl)" -ForegroundColor Gray
}

if ($Detailed) {
    Write-Host ""
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host "Detailed VPS Information" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Server Details:" -ForegroundColor Cyan
    Write-Host "  - IP Address: $VpsIP" -ForegroundColor White
    Write-Host "  - Location: Singapore" -ForegroundColor White
    Write-Host "  - Provider: Hetzner Cloud CPX32" -ForegroundColor White
    Write-Host "  - OS: Ubuntu 24.04" -ForegroundColor White
    Write-Host ""
    Write-Host "Services Expected:" -ForegroundColor Cyan
    Write-Host "  - FastAPI Backend (port 8000)" -ForegroundColor White
    Write-Host "  - Caddy (80/443) proxy to UI + API" -ForegroundColor White
    Write-Host "  - PostgreSQL / Redis / QuestDB" -ForegroundColor White
    Write-Host "  - mcx-worker + nse-optionchain" -ForegroundColor White
    Write-Host ""
    Write-Host "Access Methods:" -ForegroundColor Cyan
    Write-Host "  - SSH: ssh quantalgo-vps   (or ssh root@$VpsIP)" -ForegroundColor White
    Write-Host "  - Web: $UiUrl" -ForegroundColor White
    Write-Host "  - API: https://quantalgo-api.rudrapriyam.in" -ForegroundColor White
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan

if ($results.Ssh -and $results.DirectApi -and $results.PublicApi -and $results.PublicUi) {
    Write-Host "VPS Status: HEALTHY" -ForegroundColor Green
    Write-Host ""
    Write-Host "QuantAlgo is running on Hetzner $VpsIP" -ForegroundColor Cyan
    Write-Host "- Web: $UiUrl" -ForegroundColor White
    Write-Host "- API: https://quantalgo-api.rudrapriyam.in" -ForegroundColor White
    Write-Host "- SSH: ssh quantalgo-vps" -ForegroundColor White
} else {
    Write-Host "VPS Status: NEEDS ATTENTION" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "SSH=$($results.Ssh) DirectAPI=$($results.DirectApi) PublicAPI=$($results.PublicApi) UI=$($results.PublicUi)" -ForegroundColor Gray
    Write-Host "Legacy IP 5.223.43.83 is retired - use $VpsIP / rudrapriyam.in" -ForegroundColor Gray
}

Write-Host ""
