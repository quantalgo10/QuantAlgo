# ============================================
# QuantAlgo Remote Access Startup Script
# ============================================
# Run this script to enable remote access via Cloudflare Tunnel
# Usage: .\start_remote.ps1
# ============================================

$ErrorActionPreference = "Continue"
$Host.UI.RawUI.WindowTitle = "QuantAlgo Remote Access"

# Colors for output
function Write-Step { param($msg) Write-Host "`n[$([char]0x2192)] $msg" -ForegroundColor Cyan }
function Write-OK { param($msg) Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Fail { param($msg) Write-Host "  [FAIL] $msg" -ForegroundColor Red }
function Write-Info { param($msg) Write-Host "  [INFO] $msg" -ForegroundColor Yellow }
function Write-Check { param($msg) Write-Host "  [CHECK] $msg" -ForegroundColor Magenta }

Clear-Host
# Write-Host @"

#   +===============================================================+
#   |                                                               |
#   |   â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  â–ˆâ–ˆ    â–ˆâ–ˆ  â–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  â–ˆâ–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  â–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  â–ˆâ–ˆ      |
#   |  â–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆâ–ˆâ–ˆ   â–ˆâ–ˆ    â–ˆâ–ˆ    â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆ      |
#   |  â–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ â–ˆâ–ˆ â–ˆâ–ˆ  â–ˆâ–ˆ    â–ˆâ–ˆ    â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ â–ˆâ–ˆ      |
#   |  â–ˆâ–ˆ â–„â–„ â–ˆâ–ˆ â–ˆâ–ˆ    â–ˆâ–ˆ â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆ  â–ˆâ–ˆ â–ˆâ–ˆ    â–ˆâ–ˆ    â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆ      |
#   |   â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ   â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆ   â–ˆâ–ˆâ–ˆâ–ˆ    â–ˆâ–ˆ    â–ˆâ–ˆ   â–ˆâ–ˆ â–ˆâ–ˆâ–ˆâ–ˆâ–ˆâ–ˆ  |
#   |      â–€â–€                                                       |
#   |            Remote Access Startup Script                       |
#   +===============================================================+
# "@ -ForegroundColor Magenta

# ============================================
# CONFIGURATION
# ============================================
$ProjectRoot = "D:\QuantAlgo_Main"
$BackendPath = "$ProjectRoot\backend"
$CloudflaredConfig = "$ProjectRoot\deploy\cloudflared\config.yml"
$CloudflaredExe = "C:\Program Files (x86)\cloudflared\cloudflared.exe"
$TunnelCredFile = "C:\Users\$env:USERNAME\.cloudflared\b9943fbf-6a82-4db6-ad29-1cc57de6eb3c.json"
$BackendPort = 8000

# ============================================
# PRE-FLIGHT CHECKLIST
# ============================================
Write-Host "`n" -NoNewline
Write-Host "===============================================================" -ForegroundColor White
Write-Host "                    PRE-FLIGHT CHECKLIST                       " -ForegroundColor White
Write-Host "===============================================================" -ForegroundColor White

$allChecks = $true

# Check 1: cloudflared
Write-Step "Checking cloudflared installation"
if (Test-Path $CloudflaredExe) {
    $version = & $CloudflaredExe --version 2>&1 | Select-String "cloudflared version"
    Write-OK "cloudflared installed: $version"
} else {
    Write-Fail "cloudflared NOT found at: $CloudflaredExe"
    Write-Info "Download: https://developers.cloudflare.com/cloudflare-one/connections/connect-apps/install-and-setup/installation/"
    $allChecks = $false
}

# Check 2: Tunnel config
Write-Step "Checking tunnel configuration"
if (Test-Path $CloudflaredConfig) {
    Write-OK "Config exists: $CloudflaredConfig"
    $configContent = Get-Content $CloudflaredConfig -Raw
    if ($configContent -match "quantalgo-api\.rudrapriyam\.in|api\.quantalgo\.info") {
        Write-OK "quantalgo-api.rudrapriyam.in route configured"
    } else {
        Write-Fail "quantalgo-api.rudrapriyam.in route NOT configured"
        $allChecks = $false
    }
} else {
    Write-Fail "Config NOT found: $CloudflaredConfig"
    $allChecks = $false
}

# Check 3: Credentials
Write-Step "Checking tunnel credentials"
if (Test-Path $TunnelCredFile) {
    Write-OK "Credentials file exists"
} else {
    Write-Fail "Credentials NOT found: $TunnelCredFile"
    Write-Info "Run: cloudflared tunnel login"
    $allChecks = $false
}

# Check 4: Python
Write-Step "Checking Python environment"
try {
    $pyVersion = python --version 2>&1
    Write-OK "Python: $pyVersion"
} catch {
    Write-Fail "Python NOT available"
    $allChecks = $false
}

# Check 5: Backend files
Write-Step "Checking backend files"
$mcxPath = Join-Path $BackendPath "mcx.py"
if (Test-Path $mcxPath) {
    Write-OK "Backend entry point: mcx.py"
} else {
    Write-Fail "mcx.py NOT found in $BackendPath"
    $allChecks = $false
}

# Check 6: Redis
Write-Step "Checking Redis"
$redis = Get-Process redis-server -ErrorAction SilentlyContinue
$redisPort = netstat -an | Select-String ":6379.*LISTENING" -Quiet
if ($redis) {
    Write-OK "Redis running (PID: $($redis.Id))"
} elseif ($redisPort) {
    Write-OK "Redis listening on port 6379 (Docker/WSL/Service)"
} else {
    Write-Info "Redis not running - will attempt to start"
}

# Check 7: Auth config (Microsoft Entra / Azure AD login removed from app)
Write-Step "Auth configuration"
Write-Info "Local email/password auth â€” Azure AD / MSAL is no longer required"
$envFile = "$ProjectRoot\frontend\.env"
if (-not (Test-Path $envFile)) {
    Write-Fail "Frontend .env file not found: $envFile"
    $allChecks = $false
} else {
    Write-OK "Frontend .env present"
}

# Check 8: Azure Portal reminders (optional hosting only)
Write-Step "Azure Portal Configuration Checklist (optional hosting)"
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  Only if deploying to Azure App Service / Static Web Apps:" -ForegroundColor Yellow
Write-Host "  " -NoNewline
Write-Host '[?]' -ForegroundColor Cyan -NoNewline
Write-Host " Redirect URIs include:" -ForegroundColor White
Write-Host "      * https://quantalgo.rudrapriyam.in/auth/callback" -ForegroundColor Gray
Write-Host "      * http://localhost:5173/auth/callback (dev)" -ForegroundColor Gray
Write-Host "  " -NoNewline
Write-Host '[?]' -ForegroundColor Cyan -NoNewline
Write-Host " Supported account types: Personal + Work accounts" -ForegroundColor White
Write-Host "  " -NoNewline
Write-Host '[?]' -ForegroundColor Cyan -NoNewline
Write-Host " Platform: Single-page application (SPA)" -ForegroundColor White
Write-Host "  " -NoNewline
Write-Host '[?]' -ForegroundColor Cyan -NoNewline
Write-Host " ID tokens enabled (implicit grant)" -ForegroundColor White
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray

# Test Azure login endpoint reachability
Write-Step "Testing Microsoft login endpoint"
try {
    $msResponse = Invoke-WebRequest -Uri "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration" -TimeoutSec 5 -UseBasicParsing -ErrorAction Stop
    if ($msResponse.StatusCode -eq 200) {
        Write-OK "Microsoft login endpoint reachable"
    }
} catch {
    Write-Fail "Cannot reach Microsoft login endpoint"
    Write-Info "Check internet connection"
    $allChecks = $false
}

if (-not $allChecks) {
    Write-Host "`n" -NoNewline
    Write-Host "===============================================================" -ForegroundColor Red
    Write-Host "  PRE-FLIGHT CHECK FAILED - Fix issues above before continuing " -ForegroundColor Red
    Write-Host "===============================================================" -ForegroundColor Red
    exit 1
}

Write-Host "`n" -NoNewline
Write-Host "===============================================================" -ForegroundColor Green
Write-Host "              ALL PRE-FLIGHT CHECKS PASSED [OK]                   " -ForegroundColor Green
Write-Host "===============================================================" -ForegroundColor Green

# ============================================
# START SERVICES
# ============================================
Write-Host "`n" -NoNewline
Write-Host "===============================================================" -ForegroundColor White
Write-Host "                    STARTING SERVICES                          " -ForegroundColor White
Write-Host "===============================================================" -ForegroundColor White

# Step 1: Clean up existing processes
Write-Step "Cleaning up existing processes"
$existingTunnel = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($existingTunnel) {
    $existingTunnel | Stop-Process -Force
    Write-OK "Stopped existing tunnel process"
    Start-Sleep -Seconds 2
} else {
    Write-Info "No existing tunnel process"
}

# Step 2: Check if backend already running
Write-Step "Checking backend status"
$backendRunning = $false
try {
    $healthCheck = Invoke-RestMethod -Uri "http://localhost:$BackendPort/health" -TimeoutSec 3 -ErrorAction SilentlyContinue
    if ($healthCheck.status -eq "healthy") {
        Write-OK "Backend already running on port $BackendPort"
        $backendRunning = $true
    }
} catch {
    Write-Info "Backend not running - will start it"
}

# Step 3: Start backend if needed
if (-not $backendRunning) {
    Write-Step "Starting Backend (port $BackendPort)"
    $cmdArgs = "/k cd /d `"$BackendPath`" `& python -m uvicorn mcx:socket_app --host 0.0.0.0 --port $BackendPort"
    $backendProcess = Start-Process -FilePath "cmd.exe" `
        -ArgumentList $cmdArgs `
        -PassThru -WindowStyle Normal
    
    Write-Info "Backend window opened (PID: $($backendProcess.Id))"
    Write-Info "Waiting for backend to initialize..."
    
    # Wait for backend with retries
    $maxAttempts = 10
    for ($i = 1; $i -le $maxAttempts; $i++) {
        Start-Sleep -Seconds 3
        try {
            $healthCheck = Invoke-RestMethod -Uri "http://localhost:$BackendPort/health" -TimeoutSec 5 -ErrorAction Stop
            if ($healthCheck.status -eq "healthy") {
                Write-OK "Backend is HEALTHY (attempt $i/$maxAttempts)"
                $backendRunning = $true
                break
            }
        } catch {
            Write-Check "Waiting... (attempt $i/$maxAttempts)"
        }
    }
    
    if (-not $backendRunning) {
        Write-Fail "Backend failed to start after $maxAttempts attempts"
        Write-Info "Check the backend window for errors"
        exit 1
    }
}

# Step 4: Start Cloudflare Tunnel
Write-Step "Starting Cloudflare Tunnel"
$tunnelProcess = Start-Process -FilePath $CloudflaredExe `
    -ArgumentList "tunnel", "--config", $CloudflaredConfig, "run" `
    -PassThru -WindowStyle Normal

Write-Info "Tunnel window opened (PID: $($tunnelProcess.Id))"
Write-Info "Waiting for tunnel to connect..."
Start-Sleep -Seconds 5

# Verify tunnel is running
$tunnelCheck = Get-Process cloudflared -ErrorAction SilentlyContinue
if ($tunnelCheck) {
    Write-OK "Tunnel process is running"
} else {
    Write-Fail "Tunnel process died - check the tunnel window"
    exit 1
}

# Step 5: Test remote access
Write-Step "Testing remote API access"
Start-Sleep -Seconds 3

$remoteWorking = $false
$maxAttempts = 5
for ($i = 1; $i -le $maxAttempts; $i++) {
    try {
        $remoteCheck = Invoke-RestMethod -Uri "https://quantalgo-api.rudrapriyam.in/health" -TimeoutSec 10 -ErrorAction Stop
        if ($remoteCheck.status -eq "healthy") {
            Write-OK "Remote API ACCESSIBLE (attempt $i/$maxAttempts)"
            $remoteWorking = $true
            break
        }
    } catch {
        Write-Check "Waiting for tunnel... (attempt $i/$maxAttempts)"
        Start-Sleep -Seconds 3
    }
}

if (-not $remoteWorking) {
    Write-Fail "Remote API not accessible yet"
    Write-Info "The tunnel may need more time - try manually: https://quantalgo-api.rudrapriyam.in/health"
}

# ============================================
# FINAL STATUS
# ============================================
Write-Host "`n" -NoNewline
Write-Host "===============================================================" -ForegroundColor White
Write-Host "                      STATUS SUMMARY                           " -ForegroundColor White
Write-Host "===============================================================" -ForegroundColor White

Write-Host "`n  ENDPOINTS:" -ForegroundColor Cyan
Write-Host "  -------------------------------------------------------------"
Write-Host "  Local Backend:  " -NoNewline -ForegroundColor White
Write-Host "http://localhost:$BackendPort" -ForegroundColor Green
Write-Host "  Remote API:     " -NoNewline -ForegroundColor White
Write-Host "https://quantalgo-api.rudrapriyam.in" -ForegroundColor $(if($remoteWorking){"Green"}else{"Yellow"})
Write-Host "  Frontend:       " -NoNewline -ForegroundColor White
Write-Host "https://quantalgo.rudrapriyam.in" -ForegroundColor Green

Write-Host "`n  RUNNING PROCESSES:" -ForegroundColor Cyan
Write-Host "  -------------------------------------------------------------"

# Check Redis by port (works for Docker/WSL/Service)
$redisListening = netstat -an | Select-String ":6379.*LISTENING" -Quiet

$procs = @(
    @{Name="Backend (Python)"; Proc=(Get-Process python -ErrorAction SilentlyContinue | Select-Object -First 1)}
    @{Name="Cloudflare Tunnel"; Proc=(Get-Process cloudflared -ErrorAction SilentlyContinue | Select-Object -First 1)}
)

foreach ($p in $procs) {
    if ($p.Proc) {
        Write-Host '  [OK] ' -ForegroundColor Green -NoNewline
        Write-Host "$($p.Name)" -ForegroundColor Green -NoNewline
        Write-Host " (PID: $($p.Proc.Id))" -ForegroundColor DarkGray
    } else {
        Write-Host '  [--] ' -ForegroundColor Red -NoNewline
        Write-Host "$($p.Name)" -ForegroundColor Red -NoNewline
        Write-Host " (not running)" -ForegroundColor DarkGray
    }
}

# Redis status (port-based detection)
if ($redisListening) {
    Write-Host '  [OK] ' -ForegroundColor Green -NoNewline
    Write-Host "Redis Server" -ForegroundColor Green -NoNewline
    Write-Host " (port 6379 listening)" -ForegroundColor DarkGray
} else {
    Write-Host '  [--] ' -ForegroundColor Red -NoNewline
    Write-Host "Redis Server" -ForegroundColor Red -NoNewline
    Write-Host " (not running)" -ForegroundColor DarkGray
}

Write-Host ""
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  MOBILE ACCESS:" -ForegroundColor Yellow
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  1. Open phone browser: https://quantalgo.rudrapriyam.in" -ForegroundColor Yellow
Write-Host "  2. Sign in with Microsoft" -ForegroundColor Yellow
Write-Host "  3. Install as PWA: Browser menu -> Add to Home Screen" -ForegroundColor Yellow
Write-Host ""
Write-Host "  QUICK TEST URLs:" -ForegroundColor Yellow
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  * API Health:    https://quantalgo-api.rudrapriyam.in/health" -ForegroundColor Yellow
Write-Host "  * API Docs:      https://quantalgo-api.rudrapriyam.in/docs" -ForegroundColor Yellow
Write-Host "  * Frontend:      https://quantalgo.rudrapriyam.in" -ForegroundColor Yellow
Write-Host ""
Write-Host "  AZURE ENTRA ID (if login issues):" -ForegroundColor Yellow
Write-Host "  -------------------------------------------------------------" -ForegroundColor DarkGray
Write-Host "  * Portal:        https://portal.azure.com" -ForegroundColor Yellow
Write-Host "  * Client ID:     bbaec220-e5f3-489b-90ab-d071bb5f1aa7" -ForegroundColor Yellow
Write-Host "  * Tenant ID:     2a28a25e-22ab-4176-ba5c-4f9ac93edf24" -ForegroundColor Yellow
Write-Host ""
Write-Host "  Required Redirect URIs:" -ForegroundColor Yellow
Write-Host "    [OK] https://quantalgo.rudrapriyam.in/auth/callback" -ForegroundColor Green
Write-Host "    [OK] http://localhost:5173/auth/callback" -ForegroundColor Green
Write-Host ""

Write-Host "=================================================================" -ForegroundColor Green
Write-Host "       REMOTE ACCESS ENABLED - Keep windows open!              " -ForegroundColor Green
Write-Host "=================================================================" -ForegroundColor Green
Write-Host ""


