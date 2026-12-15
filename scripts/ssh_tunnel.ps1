# QuantAlgo SSH Tunnel Setup
# Creates secure SSH tunnels for remote access to production VPS

param(
    [string]$RemoteHost = "5.223.57.161",
    [string]$Username = "root",
    [int]$LocalPort = 8000,
    [int]$RemotePort = 8000,
    [switch]$Reverse,
    [switch]$Help
)

if ($Help) {
    Write-Host ""
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host " QuantAlgo SSH Tunnel Setup" -ForegroundColor Yellow
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Production defaults: root@5.223.57.161 (alias: quantalgo-vps)" -ForegroundColor Green
    Write-Host ""
    Write-Host "Usage Examples:" -ForegroundColor Green
    Write-Host ""
    Write-Host "Forward tunnel (access VPS API locally):" -ForegroundColor White
    Write-Host "  .\scripts\ssh_tunnel.ps1" -ForegroundColor Gray
    Write-Host "  .\scripts\ssh_tunnel.ps1 -RemoteHost '5.223.57.161' -Username 'root'" -ForegroundColor Gray
    Write-Host ""
    Write-Host "Reverse tunnel:" -ForegroundColor White
    Write-Host "  .\scripts\ssh_tunnel.ps1 -Reverse" -ForegroundColor Gray
    Write-Host ""
    Write-Host "Custom ports:" -ForegroundColor White
    Write-Host "  .\scripts\ssh_tunnel.ps1 -LocalPort 18000 -RemotePort 8000" -ForegroundColor Gray
    Write-Host ""
    Write-Host "Prefer public URLs (no tunnel):" -ForegroundColor Yellow
    Write-Host "  https://quantalgo.rudrapriyam.in" -ForegroundColor White
    Write-Host "  https://quantalgo-api.rudrapriyam.in" -ForegroundColor White
    Write-Host ""
    exit 0
}

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host " QuantAlgo SSH Tunnel" -ForegroundColor Yellow
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

try {
    ssh -V 2>&1 | Out-Null
} catch {
    Write-Host "SSH client not found!" -ForegroundColor Red
    Write-Host "Install OpenSSH Client from Windows Optional Features." -ForegroundColor Yellow
    exit 1
}

$common = @(
    "-o", "BatchMode=yes",
    "-o", "ServerAliveInterval=30",
    "-o", "IdentitiesOnly=yes",
    "-i", "$env:USERPROFILE\.ssh\id_ed25519",
    "-N"
)

if ($Reverse) {
    Write-Host "Creating REVERSE tunnel..." -ForegroundColor Green
    Write-Host "   Local localhost:${LocalPort} -> Remote ${RemoteHost}:${RemotePort}" -ForegroundColor White
    Write-Host "Access: http://${RemoteHost}:${RemotePort}" -ForegroundColor Yellow
    Write-Host "Press Ctrl+C to stop" -ForegroundColor Gray
    Write-Host ""
    ssh -R "${RemotePort}:localhost:${LocalPort}" @common "${Username}@${RemoteHost}"
} else {
    Write-Host "Creating FORWARD tunnel..." -ForegroundColor Green
    Write-Host "   Remote ${RemoteHost}:${RemotePort} -> Local localhost:${LocalPort}" -ForegroundColor White
    Write-Host "Access: http://localhost:${LocalPort}" -ForegroundColor Yellow
    Write-Host "Press Ctrl+C to stop" -ForegroundColor Gray
    Write-Host ""
    ssh -L "${LocalPort}:localhost:${RemotePort}" @common "${Username}@${RemoteHost}"
}
