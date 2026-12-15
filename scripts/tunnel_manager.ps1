# QuantAlgo Tunnel Manager
# Unified script for SSH tunnels and Cloudflare tunnels

param(
    [string]$Mode = "menu",
    [string]$RemoteHost = "5.223.57.161",
    [string]$Username = "root",
    [int]$Port = 8000,
    [switch]$Help
)

if ($Help) {
    Write-Host ""
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host " QuantAlgo Tunnel Manager" -ForegroundColor Yellow
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Usage:" -ForegroundColor Green
    Write-Host "  .\tunnel_manager.ps1                    # Interactive menu" -ForegroundColor White
    Write-Host "  .\tunnel_manager.ps1 -Mode cloudflare   # Start Cloudflare tunnel" -ForegroundColor White
    Write-Host "  .\tunnel_manager.ps1 -Mode ssh-forward" -ForegroundColor White
    Write-Host "  .\tunnel_manager.ps1 -Mode ssh-forward -RemoteHost 5.223.57.161 -Username root" -ForegroundColor White
    Write-Host ""
    Write-Host "Production:" -ForegroundColor Yellow
    Write-Host "  SSH: ssh quantalgo-vps  (5.223.57.161)" -ForegroundColor White
    Write-Host "  Web: https://quantalgo.rudrapriyam.in" -ForegroundColor White
    Write-Host "  API: https://quantalgo-api.rudrapriyam.in" -ForegroundColor White
    Write-Host ""
    Write-Host "Modes:" -ForegroundColor Yellow
    Write-Host "  menu        : Interactive selection" -ForegroundColor White
    Write-Host "  cloudflare  : Use rudrapriyam Cloudflare tunnel config" -ForegroundColor White
    Write-Host "  ssh-forward : SSH forward tunnel (access VPS locally)" -ForegroundColor White
    Write-Host "  ssh-reverse : SSH reverse tunnel (expose local remotely)" -ForegroundColor White
    Write-Host ""
    exit 0
}

function Show-TunnelMenu {
    Clear-Host
    Write-Host ""
    Write-Host "╔════════════════════════════════════════════╗" -ForegroundColor Cyan
    Write-Host "║           QuantAlgo Tunnel Manager         ║" -ForegroundColor Yellow
    Write-Host "╚════════════════════════════════════════════╝" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Choose your tunnel method:" -ForegroundColor Green
    Write-Host ""
    Write-Host "  [1] 🌐 Cloudflare Tunnel (Recommended)" -ForegroundColor Cyan
    Write-Host "      → Secure, fast, no port forwarding needed" -ForegroundColor Gray
    Write-Host "      → Access via: https://quantalgo.rudrapriyam.in" -ForegroundColor Gray
    Write-Host ""
    Write-Host "  [2] 🔐 SSH Forward Tunnel" -ForegroundColor Yellow
    Write-Host "      → Access remote QuantAlgo server locally" -ForegroundColor Gray
    Write-Host "      → Requires SSH access to remote server" -ForegroundColor Gray
    Write-Host ""
    Write-Host "  [3] 🔄 SSH Reverse Tunnel" -ForegroundColor Magenta
    Write-Host "      → Expose local QuantAlgo to remote server" -ForegroundColor Gray
    Write-Host "      → Others can access via remote server" -ForegroundColor Gray
    Write-Host ""
    Write-Host "  [4] 📊 Tunnel Status" -ForegroundColor Green
    Write-Host "      → Check active tunnels and connections" -ForegroundColor Gray
    Write-Host ""
    Write-Host "  [0] Exit" -ForegroundColor Red
    Write-Host ""
    Write-Host "Enter your choice: " -ForegroundColor White -NoNewline
}

function Start-CloudflareTunnel {
    Write-Host ""
    Write-Host "🌐 Starting Cloudflare Tunnel..." -ForegroundColor Cyan
    Write-Host ""
    
    # Check if cloudflared exists
    $cloudflaredPath = "deploy\cloudflared\cloudflared.exe"
    if (-not (Test-Path $cloudflaredPath)) {
        Write-Host "❌ Cloudflared not found at: $cloudflaredPath" -ForegroundColor Red
        Write-Host "Please run the setup script first." -ForegroundColor Yellow
        return $false
    }
    
    # Prefer rudrapriyam production config; fall back to legacy quantalgo.info
    $configPath = "deploy\cloudflared\config.rudrapriyam.yml"
    if (-not (Test-Path $configPath)) {
        $configPath = "deploy\cloudflared\config.yml"
    }
    if (-not (Test-Path $configPath)) {
        Write-Host "Config file not found (config.rudrapriyam.yml / config.yml)" -ForegroundColor Red
        return $false
    }
    
    Write-Host "Starting tunnel with config: $configPath" -ForegroundColor Green
    Write-Host ""
    Write-Host "Your QuantAlgo will be available at:" -ForegroundColor Cyan
    Write-Host "  https://quantalgo.rudrapriyam.in" -ForegroundColor Yellow
    Write-Host "  https://quantalgo-api.rudrapriyam.in/docs" -ForegroundColor Yellow
    Write-Host "  (legacy quantalgo.info configs remain under deploy/cloudflared/)" -ForegroundColor Gray
    Write-Host ""
    Write-Host "Press Ctrl+C to stop tunnel" -ForegroundColor Gray
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    
    # Start the tunnel
    & $cloudflaredPath tunnel --config $configPath run
    return $true
}

function Start-SSHForwardTunnel {
    param([string]$HostName, [string]$User, [int]$LocalPort, [int]$RemotePort)
    
    Write-Host ""
    Write-Host "🔐 Starting SSH Forward Tunnel..." -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Connecting to: ${User}@${HostName}" -ForegroundColor White
    Write-Host "Tunnel: localhost:${LocalPort} ← ${HostName}:${RemotePort}" -ForegroundColor White
    Write-Host ""
    Write-Host "After connection, access remote QuantAlgo at:" -ForegroundColor Cyan
    Write-Host "  http://localhost:${LocalPort}" -ForegroundColor Yellow
    Write-Host "  http://localhost:${LocalPort}/docs" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Press Ctrl+C to stop tunnel" -ForegroundColor Gray
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    
    ssh -L ${LocalPort}:localhost:${RemotePort} ${User}@${HostName} -N -v
}

function Start-SSHReverseTunnel {
    param([string]$HostName, [string]$User, [int]$LocalPort, [int]$RemotePort)
    
    Write-Host ""
    Write-Host "🔄 Starting SSH Reverse Tunnel..." -ForegroundColor Magenta
    Write-Host ""
    Write-Host "Connecting to: ${User}@${HostName}" -ForegroundColor White
    Write-Host "Tunnel: localhost:${LocalPort} → ${HostName}:${RemotePort}" -ForegroundColor White
    Write-Host ""
    Write-Host "After connection, others can access your QuantAlgo at:" -ForegroundColor Cyan
    Write-Host "  http://${HostName}:${RemotePort}" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "Press Ctrl+C to stop tunnel" -ForegroundColor Gray
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    
    ssh -R ${RemotePort}:localhost:${LocalPort} ${User}@${HostName} -N -v
}

function Show-TunnelStatus {
    Write-Host ""
    Write-Host "📊 Tunnel Status Check" -ForegroundColor Green
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    
    # Check local QuantAlgo server
    Write-Host "🔍 Checking local QuantAlgo server..." -ForegroundColor Yellow
    try {
        $response = Invoke-WebRequest -Uri "http://localhost:8000/api/v2/health" -TimeoutSec 5 -UseBasicParsing
        Write-Host "✅ Local server: RUNNING (port 8000)" -ForegroundColor Green
    } catch {
        Write-Host "❌ Local server: NOT RUNNING" -ForegroundColor Red
        Write-Host "   Start with: python start_server.py" -ForegroundColor Gray
    }
    
    # Check Cloudflare tunnel
    Write-Host ""
    Write-Host "🔍 Checking Cloudflare tunnel..." -ForegroundColor Yellow
    $cloudflaredProcess = Get-Process -Name "cloudflared" -ErrorAction SilentlyContinue
    if ($cloudflaredProcess) {
        Write-Host "✅ Cloudflare tunnel: RUNNING" -ForegroundColor Green
        Write-Host "   Access at: https://quantalgo.rudrapriyam.in" -ForegroundColor Cyan
    } else {
        Write-Host "❌ Cloudflare tunnel: NOT RUNNING" -ForegroundColor Red
        Write-Host "   Start with option [1] in this menu" -ForegroundColor Gray
    }
    
    # Check SSH tunnels
    Write-Host ""
    Write-Host "🔍 Checking SSH tunnels..." -ForegroundColor Yellow
    $sshProcesses = Get-Process -Name "ssh" -ErrorAction SilentlyContinue
    if ($sshProcesses) {
        Write-Host "✅ SSH tunnels: $($sshProcesses.Count) active" -ForegroundColor Green
        foreach ($proc in $sshProcesses) {
            Write-Host "   PID: $($proc.Id)" -ForegroundColor Gray
        }
    } else {
        Write-Host "❌ SSH tunnels: NONE ACTIVE" -ForegroundColor Red
    }
    
    # Check network connections
    Write-Host ""
    Write-Host "🔍 Active network connections on port 8000..." -ForegroundColor Yellow
    $connections = netstat -ano | Select-String ":8000"
    if ($connections) {
        Write-Host "✅ Port 8000 connections:" -ForegroundColor Green
        $connections | ForEach-Object { Write-Host "   $_" -ForegroundColor Gray }
    } else {
        Write-Host "❌ No connections on port 8000" -ForegroundColor Red
    }
    
    Write-Host ""
    Write-Host "Press any key to continue..." -ForegroundColor Gray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

function Get-SSHCredentials {
    Write-Host ""
    Write-Host "SSH Connection Details:" -ForegroundColor Yellow
    Write-Host ""
    
    if (-not $RemoteHost) {
        $entered = Read-Host "Remote server hostname/IP [5.223.57.161]"
        $RemoteHost = if ($entered) { $entered } else { "5.223.57.161" }
    }
    
    if (-not $Username) {
        $enteredUser = Read-Host "SSH username [root]"
        $Username = if ($enteredUser) { $enteredUser } else { "root" }
    }
    
    $LocalPort = Read-Host "Local port (default: 8000)"
    if (-not $LocalPort) { $LocalPort = 8000 }
    
    $RemotePort = Read-Host "Remote port (default: 8000)"
    if (-not $RemotePort) { $RemotePort = 8000 }
    
    return @{
        Host = $RemoteHost
        User = $Username
        LocalPort = [int]$LocalPort
        RemotePort = [int]$RemotePort
    }
}

# Main execution
switch ($Mode.ToLower()) {
    "cloudflare" {
        Start-CloudflareTunnel
        break
    }
    "ssh-forward" {
        if (-not $RemoteHost -or -not $Username) {
            $creds = Get-SSHCredentials
            $RemoteHost = $creds.Host
            $Username = $creds.User
            $Port = $creds.LocalPort
        }
        Start-SSHForwardTunnel -HostName $RemoteHost -User $Username -LocalPort $Port -RemotePort $Port
        break
    }
    "ssh-reverse" {
        if (-not $RemoteHost -or -not $Username) {
            $creds = Get-SSHCredentials
            $RemoteHost = $creds.Host
            $Username = $creds.User
            $Port = $creds.LocalPort
        }
        Start-SSHReverseTunnel -HostName $RemoteHost -User $Username -LocalPort $Port -RemotePort $Port
        break
    }
    default {
        # Interactive menu
        do {
            Show-TunnelMenu
            $choice = Read-Host
            
            switch ($choice) {
                "1" {
                    Start-CloudflareTunnel
                    break
                }
                "2" {
                    $creds = Get-SSHCredentials
                    Start-SSHForwardTunnel -HostName $creds.Host -User $creds.User -LocalPort $creds.LocalPort -RemotePort $creds.RemotePort
                    break
                }
                "3" {
                    $creds = Get-SSHCredentials
                    Start-SSHReverseTunnel -HostName $creds.Host -User $creds.User -LocalPort $creds.LocalPort -RemotePort $creds.RemotePort
                    break
                }
                "4" {
                    Show-TunnelStatus
                }
                "0" {
                    Write-Host "Goodbye! 👋" -ForegroundColor Green
                    exit 0
                }
                default {
                    Write-Host "Invalid choice. Please try again." -ForegroundColor Red
                    Start-Sleep -Seconds 1
                }
            }
        } while ($choice -ne "0")
    }
}