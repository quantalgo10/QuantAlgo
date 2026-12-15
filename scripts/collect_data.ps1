#Requires -Version 5.1
<#
.SYNOPSIS
    Multi-Exchange Options Data Collector - Interactive Menu
.DESCRIPTION
    Interactive PowerShell script to collect options data from multiple exchanges
    Supports MCX, NSE (NFO), and BSE (BFO) exchanges
.NOTES
    Author: QuantAlgo
    Date: 2025-12-30
#>

param(
    [int]$DefaultDays = 7
)

$ErrorActionPreference = "Stop"
$Host.UI.RawUI.WindowTitle = "Multi-Exchange Options Data Collector"

# Script paths
$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDataPath = Join-Path $ScriptRoot "..\backend\src\data"
$RunCollector = Join-Path $BackendDataPath "run_collector.py"

# Configuration
$Days = $DefaultDays

# Menu options
$MenuOptions = @{
    "1"  = @{ Name = "CRUDEOIL";    Command = "crude";     Exchange = "MCX" }
    "2"  = @{ Name = "NATURALGAS";  Command = "gas";       Exchange = "MCX" }
    "3"  = @{ Name = "GOLD";        Command = "gold";      Exchange = "MCX" }
    "4"  = @{ Name = "SILVER";      Command = "silver";    Exchange = "MCX" }
    "5"  = @{ Name = "NIFTY";       Command = "nifty";     Exchange = "NSE" }
    "6"  = @{ Name = "BANKNIFTY";   Command = "banknifty"; Exchange = "NSE" }
    "7"  = @{ Name = "FINNIFTY";    Command = "finnifty";  Exchange = "NSE" }
    "8"  = @{ Name = "MIDCPNIFTY";  Command = "midcap";    Exchange = "NSE" }
    "9"  = @{ Name = "SENSEX";      Command = "sensex";    Exchange = "BSE" }
    "10" = @{ Name = "BANKEX";      Command = "bankex";    Exchange = "BSE" }
}

function Show-Menu {
    Clear-Host
    Write-Host ""
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|            Multi-Exchange Options Data Collector             |" -ForegroundColor Cyan
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|  MCX Commodities:                                            |" -ForegroundColor Yellow
    Write-Host "|    [1]  CRUDEOIL                                             |" -ForegroundColor White
    Write-Host "|    [2]  NATURALGAS                                           |" -ForegroundColor White
    Write-Host "|    [3]  GOLD                                                 |" -ForegroundColor White
    Write-Host "|    [4]  SILVER                                               |" -ForegroundColor White
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|  NSE Index Options:                                          |" -ForegroundColor Yellow
    Write-Host "|    [5]  NIFTY                                                |" -ForegroundColor White
    Write-Host "|    [6]  BANKNIFTY                                            |" -ForegroundColor White
    Write-Host "|    [7]  FINNIFTY                                             |" -ForegroundColor White
    Write-Host "|    [8]  MIDCPNIFTY                                           |" -ForegroundColor White
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|  BSE Index Options:                                          |" -ForegroundColor Yellow
    Write-Host "|    [9]  SENSEX                                               |" -ForegroundColor White
    Write-Host "|    [10] BANKEX                                               |" -ForegroundColor White
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|  Batch Operations:                                           |" -ForegroundColor Green
    Write-Host "|    [11] All MCX Commodities                                  |" -ForegroundColor White
    Write-Host "|    [12] All NSE Indices                                      |" -ForegroundColor White
    Write-Host "|    [13] All BSE Indices                                      |" -ForegroundColor White
    Write-Host "|    [14] ALL Underlyings                                      |" -ForegroundColor White
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host "|  Settings:                                                   |" -ForegroundColor Magenta
    Write-Host "|    [D]  Change Days (Current: $($Days.ToString().PadRight(3)))                          |" -ForegroundColor White
    Write-Host "|    [L]  List Available Configurations                        |" -ForegroundColor White
    Write-Host "|    [Q]  Quit                                                 |" -ForegroundColor White
    Write-Host "+--------------------------------------------------------------+" -ForegroundColor Cyan
    Write-Host ""
}

function Invoke-Collector {
    param(
        [string]$Command,
        [string]$Name,
        [string]$Exchange
    )
    
    Write-Host ""
    Write-Host "==============================================================" -ForegroundColor Green
    Write-Host "  Collecting: $Name ($Exchange) - Last $Days days" -ForegroundColor Green
    Write-Host "==============================================================" -ForegroundColor Green
    Write-Host ""
    
    Push-Location $BackendDataPath
    try {
        python run_collector.py --days $Days $Command
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Warning: Collector returned non-zero exit code" -ForegroundColor Yellow
        }
    }
    finally {
        Pop-Location
    }
}

function Invoke-BatchCollect {
    param(
        [string[]]$Commands,
        [string]$BatchName
    )
    
    Write-Host ""
    Write-Host "==============================================================" -ForegroundColor Green
    Write-Host "  Batch: $BatchName - Last $Days days" -ForegroundColor Green
    Write-Host "==============================================================" -ForegroundColor Green
    
    $total = $Commands.Count
    $current = 0
    
    foreach ($cmd in $Commands) {
        $current++
        $option = $MenuOptions.Values | Where-Object { $_.Command -eq $cmd } | Select-Object -First 1
        Write-Host ""
        Write-Host "[$current/$total] Collecting $($option.Name)..." -ForegroundColor Cyan
        
        Push-Location $BackendDataPath
        try {
            python run_collector.py --days $Days $cmd
        }
        finally {
            Pop-Location
        }
    }
}

function Show-CollectionComplete {
    Write-Host ""
    Write-Host "==============================================================" -ForegroundColor Green
    Write-Host "  Data collection completed!" -ForegroundColor Green
    Write-Host "==============================================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Press any key to return to menu..." -ForegroundColor Gray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

function Show-ListConfigurations {
    Write-Host ""
    Write-Host "==============================================================" -ForegroundColor Cyan
    Write-Host "  Available Configurations" -ForegroundColor Cyan
    Write-Host "==============================================================" -ForegroundColor Cyan
    
    Push-Location $BackendDataPath
    try {
        python run_collector.py list
    }
    finally {
        Pop-Location
    }
    
    Write-Host ""
    Write-Host "Press any key to return to menu..." -ForegroundColor Gray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

# Main loop
$running = $true
while ($running) {
    Show-Menu
    $choice = Read-Host "Enter your choice"
    
    switch ($choice.ToUpper()) {
        "Q" { 
            $running = $false 
            Write-Host ""
            Write-Host "Goodbye!" -ForegroundColor Cyan
        }
        "D" {
            $newDays = Read-Host "Enter number of days (current: $Days)"
            if ($newDays -match '^\d+$' -and [int]$newDays -gt 0) {
                $Days = [int]$newDays
                Write-Host "Days set to: $Days" -ForegroundColor Green
                Start-Sleep -Seconds 1
            } else {
                Write-Host "Invalid input. Using current value: $Days" -ForegroundColor Yellow
                Start-Sleep -Seconds 1
            }
        }
        "L" {
            Show-ListConfigurations
        }
        "11" {
            Invoke-BatchCollect -Commands @("crude", "gas", "gold", "silver") -BatchName "All MCX Commodities"
            Show-CollectionComplete
        }
        "12" {
            Invoke-BatchCollect -Commands @("nifty", "banknifty", "finnifty", "midcap") -BatchName "All NSE Indices"
            Show-CollectionComplete
        }
        "13" {
            Invoke-BatchCollect -Commands @("sensex", "bankex") -BatchName "All BSE Indices"
            Show-CollectionComplete
        }
        "14" {
            Invoke-Collector -Command "all" -Name "ALL Underlyings" -Exchange "ALL"
            Show-CollectionComplete
        }
        default {
            if ($MenuOptions.ContainsKey($choice)) {
                $option = $MenuOptions[$choice]
                Invoke-Collector -Command $option.Command -Name $option.Name -Exchange $option.Exchange
                Show-CollectionComplete
            } else {
                Write-Host "Invalid choice. Please try again." -ForegroundColor Red
                Start-Sleep -Seconds 1
            }
        }
    }
}
