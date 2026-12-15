# ============================================================================
# Sentry Error Viewer - Interactive Menu
# ============================================================================
# Provides easy access to Sentry error reports with various filters and options
# ============================================================================

$ErrorActionPreference = "Stop"
$scriptRoot = Split-Path -Parent $PSScriptRoot

function Show-Menu {
    Clear-Host
    Write-Host "============================================================================" -ForegroundColor Cyan
    Write-Host "                    SENTRY ERROR VIEWER MENU" -ForegroundColor Yellow
    Write-Host "============================================================================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host " [1] 📊 View All Unresolved Errors (Last 14 Days)" -ForegroundColor White
    Write-Host " [2] ⚡ Last 24 Hours Errors Only" -ForegroundColor White
    Write-Host " [3] 🔴 Error Level Only (Filter)" -ForegroundColor White
    Write-Host " [4] ⚠️  Warning Level Only (Filter)" -ForegroundColor White
    Write-Host " [5] 📈 Analytics Dashboard" -ForegroundColor White
    Write-Host " [6] 📁 Export to JSON File" -ForegroundColor White
    Write-Host " [7] 📋 Quick Summary View" -ForegroundColor White
    Write-Host " [8] 🎯 Custom Query (Advanced)" -ForegroundColor White
    Write-Host " [9] 🔄 Last 7 Days + Analytics" -ForegroundColor White
    Write-Host " [0] ❌ Exit" -ForegroundColor Red
    Write-Host ""
    Write-Host "============================================================================" -ForegroundColor Cyan
    Write-Host ""
}

function Invoke-SentryCommand {
    param(
        [string]$Arguments
    )
    
    Write-Host "`n🚀 Running: python scripts\sentry_errors.py $Arguments" -ForegroundColor Green
    Write-Host "============================================================================`n" -ForegroundColor Gray
    
    # Change to project root
    Push-Location $scriptRoot
    
    try {
        # Run the command
        python scripts\sentry_errors.py $Arguments.Split(' ')
    } catch {
        Write-Host "`n❌ Error running command: $_" -ForegroundColor Red
    } finally {
        Pop-Location
    }
    
    Write-Host "`n============================================================================" -ForegroundColor Gray
    Write-Host "Press any key to return to menu..." -ForegroundColor Yellow
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}

function Show-CustomQuery {
    Clear-Host
    Write-Host "============================================================================" -ForegroundColor Cyan
    Write-Host "                    CUSTOM QUERY BUILDER" -ForegroundColor Yellow
    Write-Host "============================================================================" -ForegroundColor Cyan
    Write-Host ""
    
    # Time Period
    Write-Host "Select Time Period:" -ForegroundColor Yellow
    Write-Host "  [1] Last 24 hours"
    Write-Host "  [2] Last 7 days"
    Write-Host "  [3] Last 14 days (default)"
    Write-Host "  [4] Last 30 days"
    $periodChoice = Read-Host "`nEnter choice (1-4)"
    
    $period = switch ($periodChoice) {
        '1' { '24h' }
        '2' { '7d' }
        '3' { '14d' }
        '4' { '30d' }
        default { '14d' }
    }
    
    # Level Filter
    Write-Host "`nSelect Error Level (optional):" -ForegroundColor Yellow
    Write-Host "  [1] All levels"
    Write-Host "  [2] Error only"
    Write-Host "  [3] Warning only"
    Write-Host "  [4] Info only"
    $levelChoice = Read-Host "`nEnter choice (1-4)"
    
    $levelArg = switch ($levelChoice) {
        '2' { '--level error' }
        '3' { '--level warning' }
        '4' { '--level info' }
        default { '' }
    }
    
    # Limit
    $limit = Read-Host "`nMax issues to fetch (default 100, press Enter to skip)"
    $limitArg = if ($limit) { "--limit $limit" } else { '' }
    
    # Export
    $export = Read-Host "`nExport to JSON? Enter filename (or press Enter to skip)"
    $exportArg = if ($export) { "--export $export" } else { '' }
    
    # Analytics
    $analytics = Read-Host "`nShow analytics? (y/n)"
    $analyticsArg = if ($analytics -eq 'y') { '--analytics' } else { '' }
    
    # Build command
    $args = "--period $period $levelArg $limitArg $exportArg $analyticsArg".Trim()
    
    Invoke-SentryCommand $args
}

# Main Loop
do {
    Show-Menu
    $choice = Read-Host "Enter your choice (0-9)"
    
    switch ($choice) {
        '1' {
            # View All Unresolved Errors
            Invoke-SentryCommand ""
        }
        '2' {
            # Last 24 Hours
            Invoke-SentryCommand "--period 24h"
        }
        '3' {
            # Error Level Only
            Invoke-SentryCommand "--level error"
        }
        '4' {
            # Warning Level Only
            Invoke-SentryCommand "--level warning"
        }
        '5' {
            # Analytics Dashboard
            Invoke-SentryCommand "--analytics"
        }
        '6' {
            # Export to JSON
            $filename = Read-Host "`nEnter filename (e.g., sentry_report.json)"
            if (!$filename) { $filename = "sentry_report_$(Get-Date -Format 'yyyyMMdd_HHmmss').json" }
            Invoke-SentryCommand "--export $filename"
        }
        '7' {
            # Quick Summary
            Invoke-SentryCommand "--summary --analytics"
        }
        '8' {
            # Custom Query
            Show-CustomQuery
        }
        '9' {
            # Last 7 Days + Analytics
            Invoke-SentryCommand "--period 7d --analytics"
        }
        '0' {
            Write-Host "`n✅ Exiting Sentry Error Viewer. Goodbye!`n" -ForegroundColor Green
            exit
        }
        default {
            Write-Host "`n❌ Invalid choice. Please select 0-9.`n" -ForegroundColor Red
            Start-Sleep -Seconds 2
        }
    }
} while ($true)
