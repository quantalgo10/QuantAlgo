param(
    [switch]$RebuildFrontend,
    [switch]$SkipCaddy,
    [switch]$SkipTunnel
)

# Ensure we always run relative to the repo root.
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Definition
$ProjectRoot = Split-Path -Parent $ScriptRoot
Set-Location $ProjectRoot

function Invoke-Npm {
    param($Command)
    push-location "$ScriptRoot/" | Out-Null
    & npm $Command
    pop-location | Out-Null
}

# 1) Build the frontend if requested or if dist folder is missing.
$distPath = Join-Path $ProjectRoot "frontend/dist/index.html"
if ($RebuildFrontend -or -not (Test-Path $distPath)) {
    Write-Host "Building frontend bundle..." -ForegroundColor Cyan
    Push-Location (Join-Path $ProjectRoot "frontend")
    try {
        & npm install
        if ($LASTEXITCODE -ne 0) { throw "npm install failed" }
        & npm run build
        if ($LASTEXITCODE -ne 0) { throw "npm run build failed" }
    }
    finally {
        Pop-Location | Out-Null
    }
} else {
    Write-Host "Skipping frontend build (use -RebuildFrontend to force)." -ForegroundColor Yellow
}

# 2) Start the FastAPI backend on port 8000.
Write-Host "Starting backend with watchdog..." -ForegroundColor Cyan
Start-Process pwsh -ArgumentList "-NoExit","-Command","cd `"$ProjectRoot\scripts`"; .\backend_watchdog.ps1"

# 3) Start Caddy unless explicitly skipped.
if (-not $SkipCaddy) {
    $caddyExe = Join-Path $ProjectRoot "deploy\caddy\bin\caddy.exe"
    $caddyCmd = "`"$caddyExe`" run --config `"$ProjectRoot\deploy\caddy\Caddyfile`" --watch"
    Write-Host "Starting Caddy: $caddyCmd" -ForegroundColor Cyan
    Start-Process pwsh -ArgumentList "-NoExit","-Command","cd `"$ProjectRoot`"; $caddyCmd"
} else {
    Write-Host "Skipping Caddy launch." -ForegroundColor Yellow
}

# 4) Start Cloudflare Tunnel unless explicitly skipped
if (-not $SkipTunnel) {
    $tunnelConfigPath = Join-Path $ProjectRoot "deploy\cloudflared\config.yml"
    $tunnelExe = Join-Path $ProjectRoot "deploy\cloudflared\cloudflared.exe"
    
    if ((Test-Path $tunnelConfigPath) -and (Test-Path $tunnelExe)) {
        $tunnelCmd = "`"$tunnelExe`" tunnel --config `"$tunnelConfigPath`" run quantalgo-tunnel"
        Write-Host "Starting Cloudflare Tunnel: $tunnelCmd" -ForegroundColor Cyan
        Start-Process pwsh -ArgumentList "-NoExit","-Command","cd `"$ProjectRoot`"; $tunnelCmd"
    } else {
        Write-Host "Cloudflare tunnel config or executable not found at $tunnelConfigPath" -ForegroundColor Yellow
    }
} else {
    Write-Host "Skipping Cloudflare Tunnel launch." -ForegroundColor Yellow
}

Write-Host "All services launched. Use Ctrl+C in the spawned terminals to stop them." -ForegroundColor Green
