# ============================================
# QuantAlgo Docker Management Script
# ============================================

$DockerComposePath = "docker/docker-compose.yml"
$Services = @("postgres", "redis", "questdb", "worker", "option-chain-nse", "prometheus", "grafana")

# Colors for output
function Write-Success { param($msg) Write-Host $msg -ForegroundColor Green }
function Write-Info { param($msg) Write-Host $msg -ForegroundColor Cyan }
function Write-Warn { param($msg) Write-Host $msg -ForegroundColor Yellow }
function Write-Err { param($msg) Write-Host $msg -ForegroundColor Red }

# Check if Docker is running
function Test-DockerRunning {
    try {
        docker info 2>&1 | Out-Null
        return $true
    } catch {
        return $false
    }
}

# Show main menu
function Show-Menu {
    Clear-Host
    Write-Host ""
    Write-Info "  ╔══════════════════════════════════════════════╗"
    Write-Info "  ║     QuantAlgo Docker Management Console      ║"
    Write-Info "  ╚══════════════════════════════════════════════╝"
    Write-Host ""
    Write-Host "  [1] Start All Services"
    Write-Host "  [2] Stop All Services"
    Write-Host "  [3] Restart All Services"
    Write-Host "  [4] Show Status"
    Write-Host "  [5] View Logs"
    Write-Host "  [6] Build/Rebuild Images"
    Write-Host "  [7] Start Specific Service"
    Write-Host "  [8] Stop Specific Service"
    Write-Host "  [9] Clean Up (Remove All)"
    Write-Host ""
    Write-Host "  [0] Exit"
    Write-Host ""
    Write-Info "  Access Points:"
    Write-Host "  Grafana: http://localhost:3001 (admin/quantalgo123)"
    Write-Host "  Prometheus: http://localhost:9090 | QuestDB: http://localhost:9000"
    Write-Host ""
}

# Show service selection menu
function Show-ServiceMenu {
    param([string]$Action)
    Write-Host ""
    Write-Info "  Select Service to $Action :"
    Write-Host ""
    for ($i = 0; $i -lt $Services.Count; $i++) {
        Write-Host "  [$($i + 1)] $($Services[$i])"
    }
    Write-Host ""
    Write-Host "  [0] Back to Main Menu"
    Write-Host ""
}

# Show logs menu
function Show-LogsMenu {
    Write-Host ""
    Write-Info "  Select Logs to View:"
    Write-Host ""
    Write-Host "  [1] All Services"
    for ($i = 0; $i -lt $Services.Count; $i++) {
        Write-Host "  [$($i + 2)] $($Services[$i])"
    }
    Write-Host ""
    Write-Host "  [0] Back to Main Menu"
    Write-Host ""
}

function Pause-Script {
    Write-Host ""
    Write-Host "  Press any key to continue..." -ForegroundColor DarkGray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

# Main execution
if (-not (Test-DockerRunning)) {
    Write-Err "Docker is not running! Please start Docker Desktop first."
    exit 1
}

# Main loop
do {
    Show-Menu
    $choice = Read-Host "  Enter choice"
    
    switch ($choice) {
        "1" {
            Write-Info "`n  Starting all services..."
            docker-compose -f $DockerComposePath up -d
            if ($LASTEXITCODE -eq 0) { Write-Success "  All services started!" }
            Pause-Script
        }
        "2" {
            Write-Info "`n  Stopping all services..."
            docker-compose -f $DockerComposePath down
            Write-Success "  All services stopped."
            Pause-Script
        }
        "3" {
            Write-Info "`n  Restarting all services..."
            docker-compose -f $DockerComposePath down
            docker-compose -f $DockerComposePath up -d
            Write-Success "  All services restarted."
            Pause-Script
        }
        "4" {
            Write-Info "`n  Container Status:`n"
            docker-compose -f $DockerComposePath ps
            Pause-Script
        }
        "5" {
            Show-LogsMenu
            $logChoice = Read-Host "  Enter choice"
            if ($logChoice -eq "0") { continue }
            elseif ($logChoice -eq "1") {
                Write-Info "`n  Showing all logs (Ctrl+C to exit)..."
                docker-compose -f $DockerComposePath logs -f --tail=50
            }
            elseif ($logChoice -ge 2 -and $logChoice -le ($Services.Count + 1)) {
                $svc = $Services[$logChoice - 2]
                Write-Info "`n  Showing logs for $svc (Ctrl+C to exit)..."
                docker-compose -f $DockerComposePath logs -f --tail=100 $svc
            }
        }
        "6" {
            Write-Info "`n  Building Docker images..."
            docker-compose -f $DockerComposePath build
            Write-Success "  Build complete."
            Pause-Script
        }
        "7" {
            Show-ServiceMenu "Start"
            $svcChoice = Read-Host "  Enter choice"
            if ($svcChoice -eq "0") { continue }
            elseif ($svcChoice -ge 1 -and $svcChoice -le $Services.Count) {
                $svc = $Services[$svcChoice - 1]
                Write-Info "`n  Starting $svc..."
                docker-compose -f $DockerComposePath up -d $svc
                Write-Success "  $svc started."
                Pause-Script
            }
        }
        "8" {
            Show-ServiceMenu "Stop"
            $svcChoice = Read-Host "  Enter choice"
            if ($svcChoice -eq "0") { continue }
            elseif ($svcChoice -ge 1 -and $svcChoice -le $Services.Count) {
                $svc = $Services[$svcChoice - 1]
                Write-Info "`n  Stopping $svc..."
                docker-compose -f $DockerComposePath stop $svc
                Write-Success "  $svc stopped."
                Pause-Script
            }
        }
        "9" {
            Write-Warn "`n  WARNING: This will remove all containers, networks, and volumes!"
            $confirm = Read-Host "  Are you sure? (y/N)"
            if ($confirm -eq "y" -or $confirm -eq "Y") {
                Write-Info "  Cleaning up..."
                docker-compose -f $DockerComposePath down -v --remove-orphans
                Write-Success "  Cleanup complete."
            } else {
                Write-Info "  Cancelled."
            }
            Pause-Script
        }
        "0" {
            Write-Info "`n  Goodbye!"
            break
        }
        default {
            Write-Warn "`n  Invalid choice. Please try again."
            Start-Sleep -Seconds 1
        }
    }
} while ($choice -ne "0")
