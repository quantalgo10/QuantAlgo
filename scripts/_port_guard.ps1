# Shared port/backend ownership helpers for QuantAlgo launchers
function Test-QuantAlgoBackendHealthy {
    param([int]$Port = 8000, [int]$TimeoutSec = 3)
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/trading/mode" -UseBasicParsing -TimeoutSec $TimeoutSec
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

function Get-PortListenerPids {
    param([int]$Port)
    return @(
        Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique |
            Where-Object { $_ -and $_ -ne 0 }
    )
}

function Stop-PortListeners {
    param([int[]]$Ports)
    foreach ($port in $Ports) {
        foreach ($procId in (Get-PortListenerPids -Port $port)) {
            $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
            $name = if ($proc) { $proc.ProcessName } else { "pid=$procId" }
            Write-Host "  Freeing port $port (stopping $name /$procId)..." -ForegroundColor Yellow
            Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
        }
    }
    Start-Sleep -Seconds 1
}

function Assert-BackendOwnership {
    <#
    .SYNOPSIS
      Refuse to start a second uvicorn when :8000 is already healthy,
      unless -Force is passed.
    #>
    param(
        [int]$Port = 8000,
        [switch]$Force
    )
    if ($Force) {
        Stop-PortListeners -Ports @($Port)
        return $true
    }
    if (Test-QuantAlgoBackendHealthy -Port $Port) {
        Write-Host "  Backend already healthy on :$Port — refusing second uvicorn." -ForegroundColor Yellow
        Write-Host "  Pass -Force to replace it, or stop the existing process first." -ForegroundColor DarkGray
        return $false
    }
    # Stale listen without healthy HTTP → free it
    $pids = Get-PortListenerPids -Port $Port
    if ($pids.Count -gt 0) {
        Write-Host "  Port $Port occupied but unhealthy — freeing..." -ForegroundColor Yellow
        Stop-PortListeners -Ports @($Port)
    }
    return $true
}
