param(
    [int]$CheckIntervalSeconds = 10,
    [int]$TimeoutSeconds = 5,
    [switch]$DevMode,  # Enable hot-reload for development
    [switch]$Force     # Replace healthy backend already on :8000
)

$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Definition
$ProjectRoot = Split-Path -Parent $ScriptRoot
$BackendPath = Join-Path $ProjectRoot "backend"

. (Join-Path $ScriptRoot "_port_guard.ps1")

Write-Host "* Backend Watchdog Started" -ForegroundColor Cyan
Write-Host "   Check Interval: $CheckIntervalSeconds seconds" -ForegroundColor Gray
Write-Host "   Health Timeout: $TimeoutSeconds seconds" -ForegroundColor Gray
if ($DevMode) {
    Write-Host "   Dev Mode: ENABLED (hot-reload on file changes)" -ForegroundColor Yellow
}
Write-Host ""

$backendProcess = $null
$restartCount = 0
$adoptedExisting = $false

function Start-Backend {
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] > Starting backend..." -ForegroundColor Green

    if (-not (Assert-BackendOwnership -Port 8000 -Force:$Force)) {
        return $null
    }
    
    # Uvicorn only watches *.py by default, so JSON/log writes never trigger a reload.
    $reloadFlag = if ($DevMode) { " --reload" } else { "" }
    $proc = Start-Process pwsh -ArgumentList @(
        "-NoExit",
        "-Command",
        "cd `"$BackendPath`"; pyenv exec uvicorn mcx:socket_app --host 127.0.0.1 --port 8000 --timeout-keep-alive 30$reloadFlag"
    ) -PassThru
    
    Start-Sleep -Seconds 8  # Wait for startup
    
    return $proc
}

function Test-BackendHealth {
    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:8000/healthz" -TimeoutSec $TimeoutSeconds -UseBasicParsing -ErrorAction Stop
        return $response.StatusCode -eq 200
    }
    catch {
        return $false
    }
}

function Stop-BackendProcess {
    param($Process)
    
    if ($null -eq $Process -or $Process.HasExited) {
        return
    }
    
    try {
        Write-Host "[$(Get-Date -Format 'HH:mm:ss')] ! Stopping backend process..." -ForegroundColor Yellow
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }
    catch {
        Write-Host "   Failed to stop process: $_" -ForegroundColor Red
    }
}

# Initial start — adopt healthy owner instead of starting a second uvicorn
if ((-not $Force) -and (Test-QuantAlgoBackendHealthy -Port 8000)) {
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [OK] Adopting existing healthy backend on :8000 (no second process)" -ForegroundColor Green
    $adoptedExisting = $true
    $backendProcess = $null
} else {
    $backendProcess = Start-Backend
    if (-not $backendProcess -and -not (Test-QuantAlgoBackendHealthy -Port 8000)) {
        Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [FAIL] Could not start backend" -ForegroundColor Red
        exit 1
    }
}
$lastHealthy = Get-Date

Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [OK] Watchdog monitoring..." -ForegroundColor Green
Write-Host ""

# Monitoring loop
while ($true) {
    Start-Sleep -Seconds $CheckIntervalSeconds
    
    $isHealthy = Test-BackendHealth
    $now = Get-Date
    
    if ($isHealthy) {
        $lastHealthy = $now
        Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [+] Backend healthy" -ForegroundColor DarkGreen
    }
    else {
        $timeSinceHealthy = ($now - $lastHealthy).TotalSeconds
        Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [!] Backend unhealthy (${timeSinceHealthy}s since last OK)" -ForegroundColor Red
        
        # If unhealthy for more than 2 check intervals, restart
        if ($timeSinceHealthy -gt ($CheckIntervalSeconds * 2)) {
            $restartCount++
            Write-Host ""
            Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Yellow
            Write-Host "[WARN]  Backend frozen/crashed. Restarting... (restart #$restartCount)" -ForegroundColor Yellow
            Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Yellow
            Write-Host ""
            
            if ($adoptedExisting) {
                # We did not own the process — free port then start under watchdog
                Stop-PortListeners -Ports @(8000)
                $adoptedExisting = $false
                $Force = $true
            } else {
                Stop-BackendProcess -Process $backendProcess
            }
            $backendProcess = Start-Backend
            $lastHealthy = Get-Date
            
            Write-Host "[$(Get-Date -Format 'HH:mm:ss')] [OK] Backend restarted successfully" -ForegroundColor Green
            Write-Host ""
        }
    }
}
