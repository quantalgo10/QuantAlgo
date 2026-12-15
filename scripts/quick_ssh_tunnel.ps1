# Quick SSH Tunnel for QuantAlgo production VPS
# Forward: access VPS API on localhost | Reverse: expose local to VPS

param(
    [string]$Server = "5.223.57.161",
    [string]$User = "root",
    [int]$LocalPort = 8000,
    [int]$RemotePort = 8000,
    [switch]$Reverse,
    [switch]$Background
)

Write-Host ""
Write-Host "QuantAlgo SSH Tunnel" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "VPS: ${User}@${Server}" -ForegroundColor Gray
Write-Host "Tip: prefer https://quantalgo.rudrapriyam.in (no tunnel needed)" -ForegroundColor Gray
Write-Host ""

if (-not (Get-Command ssh -ErrorAction SilentlyContinue)) {
    Write-Host "SSH not found! Install OpenSSH Client." -ForegroundColor Red
    Write-Host "   Windows: Settings > Apps > Optional Features > OpenSSH Client" -ForegroundColor Yellow
    exit 1
}

$sshArgs = @()

if ($Reverse) {
    Write-Host "Creating reverse tunnel..." -ForegroundColor Green
    Write-Host "   Local:${LocalPort} -> ${Server}:${RemotePort}" -ForegroundColor White
    Write-Host "Access: http://${Server}:${RemotePort}" -ForegroundColor Yellow
    $sshArgs += "-R", "${RemotePort}:localhost:${LocalPort}"
} else {
    Write-Host "Creating forward tunnel..." -ForegroundColor Green
    Write-Host "   ${Server}:${RemotePort} -> Local:${LocalPort}" -ForegroundColor White
    Write-Host "Access: http://localhost:${LocalPort}" -ForegroundColor Yellow
    $sshArgs += "-L", "${LocalPort}:localhost:${RemotePort}"
}

$sshArgs += "-N"
$sshArgs += "-o", "BatchMode=yes"
$sshArgs += "-o", "ServerAliveInterval=30"
$sshArgs += "-o", "IdentitiesOnly=yes"
$sshArgs += "-i", "$env:USERPROFILE\.ssh\id_ed25519"

if ($Background) {
    $sshArgs += "-f"
}

$sshArgs += "${User}@${Server}"

Write-Host ""
Write-Host "SSH Command: ssh $($sshArgs -join ' ')" -ForegroundColor Gray
Write-Host "Press Ctrl+C to stop tunnel" -ForegroundColor Gray
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

try {
    & ssh @sshArgs
} catch {
    Write-Host "SSH tunnel failed: $_" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Tunnel closed." -ForegroundColor Yellow
