# ============================================================
# Start Sentry - Initialize & Verify Sentry Connection
# Run: .\start_sentry.ps1
# ============================================================

param(
    [switch]$Test,      # Send test events
    [switch]$Verbose    # Show verbose output
)

$ErrorActionPreference = "Stop"

Write-Host ""
Write-Host "  SENTRY STARTUP" -ForegroundColor Cyan
Write-Host "  QuantAlgo Trading Platform" -ForegroundColor DarkGray
Write-Host ""

# Change to project root
$scriptPath = Split-Path -Parent $PSScriptRoot
$projectRoot = $scriptPath
Set-Location $projectRoot

# Check .env exists
if (-not (Test-Path ".\.env")) {
    Write-Host "  ERROR: .env file not found!" -ForegroundColor Red
    Write-Host "  Expected at: $projectRoot\.env" -ForegroundColor Yellow
    exit 1
}

# Get DSN from .env
$dsn = (Select-String -Path ".\.env" -Pattern "^SENTRY_DSN=(.+)$" | ForEach-Object { $_.Matches.Groups[1].Value })

if (-not $dsn -or $dsn -eq "") {
    Write-Host "  ERROR: SENTRY_DSN not set in .env" -ForegroundColor Red
    Write-Host ""
    Write-Host "  To fix:" -ForegroundColor Yellow
    Write-Host "  1. Go to https://sentry.io" -ForegroundColor Gray
    Write-Host "  2. Create a Python project" -ForegroundColor Gray
    Write-Host "  3. Copy the DSN and add to .env:" -ForegroundColor Gray
    Write-Host "     SENTRY_DSN=https://xxx@xxx.ingest.sentry.io/xxx" -ForegroundColor Gray
    Write-Host ""
    exit 1
}

Write-Host "  DSN: $($dsn.Substring(0, [Math]::Min(50, $dsn.Length)))..." -ForegroundColor Green

# Test connection
Set-Location "$projectRoot\backend"

$testScript = @'
import os
import sys
from dotenv import load_dotenv
load_dotenv('../.env')

import sentry_sdk

dsn = os.getenv('SENTRY_DSN', '')
env = os.getenv('SENTRY_ENVIRONMENT', 'development')

if not dsn:
    print('ERROR: No DSN')
    sys.exit(1)

# Initialize
sentry_sdk.init(dsn=dsn, traces_sample_rate=1.0, environment=env)

# Verify connection with a test event
event_id = sentry_sdk.capture_message('QuantAlgo Sentry startup check', level='debug')

if event_id:
    print(f'OK|{event_id}|{env}')
else:
    print('FAIL|No event ID returned')
    sys.exit(1)

sentry_sdk.flush(timeout=5)
'@

$result = python -c $testScript 2>&1

if ($LASTEXITCODE -ne 0) {
    Write-Host "  Connection FAILED" -ForegroundColor Red
    Write-Host "  $result" -ForegroundColor Red
    exit 1
}

$parts = $result -split '\|'
if ($parts[0] -eq 'OK') {
    Write-Host "  Environment: $($parts[2])" -ForegroundColor Green
    Write-Host "  Status: Connected" -ForegroundColor Green
    Write-Host ""
} else {
    Write-Host "  Connection FAILED: $result" -ForegroundColor Red
    exit 1
}

# Send test events if requested
if ($Test) {
    Write-Host "  Sending test events..." -ForegroundColor Yellow
    
    $testEvents = @'
import os
from dotenv import load_dotenv
load_dotenv('../.env')
import sentry_sdk

sentry_sdk.init(
    dsn=os.getenv('SENTRY_DSN'),
    traces_sample_rate=1.0,
    environment=os.getenv('SENTRY_ENVIRONMENT', 'development')
)

# Test exception
try:
    raise ValueError('QuantAlgo test exception from start_sentry.ps1')
except Exception as e:
    sentry_sdk.capture_exception(e)

# Test trading error with context
sentry_sdk.set_tag('trading.symbol', 'CRUDEOIL25JANFUT')
sentry_sdk.set_context('order', {'qty': 100, 'price': 6450.50, 'type': 'LIMIT'})
try:
    raise RuntimeError('QuantAlgo simulated order failure')
except Exception as e:
    sentry_sdk.capture_exception(e)

sentry_sdk.flush(timeout=10)
print('OK')
'@
    
    $testResult = python -c $testEvents 2>&1
    
    if ($testResult -eq 'OK') {
        Write-Host "  Test events sent!" -ForegroundColor Green
        Write-Host "  Check: https://sentry.io -> Issues" -ForegroundColor Gray
    } else {
        Write-Host "  Test events failed: $testResult" -ForegroundColor Red
    }
    Write-Host ""
}

Write-Host "  Sentry is ready!" -ForegroundColor Green
Write-Host ""

# Open Sentry dashboard
Write-Host "  Opening Sentry dashboard..." -ForegroundColor Cyan
Start-Process "https://sentry.io"
Write-Host ""
