# ============================================================
# Signal Generation Diagnostics Launcher (PowerShell)
# ============================================================
# Comprehensive testing of signal generation pipeline
# ============================================================

param(
    [switch]$Verbose,
    [switch]$FixConfig,
    [switch]$Install
)

$ErrorActionPreference = "Stop"
$BackendDir = Split-Path -Parent $PSScriptRoot | Join-Path -ChildPath "backend"

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  🔍 SIGNAL GENERATION DIAGNOSTICS" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# Check if in correct directory
if (-not (Test-Path "$BackendDir\test_signal_diagnostics.py")) {
    Write-Host "Error: Cannot find test_signal_diagnostics.py" -ForegroundColor Red
    Write-Host "Please run from project root or backend directory" -ForegroundColor Yellow
    exit 1
}

# Install dependencies if requested
if ($Install) {
    Write-Host "Installing required packages..." -ForegroundColor Yellow
    pip install colorama requests python-dotenv psycopg2-binary redis
    Write-Host "✅ Dependencies installed" -ForegroundColor Green
    Write-Host ""
}

# Check for colorama (needed for colored output)
$hasColorama = python -c "import colorama" 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "⚠️  colorama not installed - installing for colored output..." -ForegroundColor Yellow
    pip install colorama | Out-Null
    Write-Host "✅ colorama installed" -ForegroundColor Green
    Write-Host ""
}

# Build command
$cmd = "python"
$args = @("$BackendDir\test_signal_diagnostics.py")

if ($Verbose) {
    $args += "-v"
}

if ($FixConfig) {
    $args += "--fix-config"
}

# Run diagnostics
Write-Host "Running diagnostics..." -ForegroundColor Cyan
Write-Host ""

Set-Location $BackendDir
& $cmd @args

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Diagnostics Complete" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

if ($FixConfig) {
    Write-Host ""
    Write-Host "⚠️  Configuration updated - Restart backend to apply changes:" -ForegroundColor Yellow
    Write-Host "   1. Stop backend (Ctrl+C)" -ForegroundColor Cyan
    Write-Host "   2. Start again: python mcx.py" -ForegroundColor Cyan
}

Write-Host ""
Write-Host "Press any key to continue..." -ForegroundColor Gray
$null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
