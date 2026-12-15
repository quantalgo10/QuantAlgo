#!/usr/bin/env pwsh
<#
.SYNOPSIS
    QuantAlgo Database Migration Manager - Interactive Menu

.DESCRIPTION
    Easy-to-use PowerShell script with interactive menu for managing PostgreSQL database migrations.
    
    Just run: .\migrate.ps1
    Then select an option from the menu (1, 2, 3, etc.)

.EXAMPLE
    .\migrate.ps1
    Opens interactive menu

.EXAMPLE
    .\migrate.ps1 -Auto upgrade
    Run specific command without menu (for scripts/automation)
#>

param(
    [Parameter(Position=0)]
    [string]$Auto = ''
)

# Colors
$Colors = @{
    Success = 'Green'
    Warning = 'Yellow'
    Error = 'Red'
    Info = 'Cyan'
    Muted = 'DarkGray'
    Menu = 'White'
    Highlight = 'Magenta'
}

function Write-Banner {
    Clear-Host
    Write-Host ""
    Write-Host "  ╔═══════════════════════════════════════════════════╗" -ForegroundColor $Colors.Info
    Write-Host "  ║                                                   ║" -ForegroundColor $Colors.Info
    Write-Host "  ║  🗄️  QuantAlgo Database Migration Manager         ║" -ForegroundColor $Colors.Info
    Write-Host "  ║                                                   ║" -ForegroundColor $Colors.Info
    Write-Host "  ╚═══════════════════════════════════════════════════╝" -ForegroundColor $Colors.Info
    Write-Host ""
}

function Write-Menu {
    Write-Host "  ┌─────────────────────────────────────────────────┐" -ForegroundColor $Colors.Muted
    Write-Host "  │                  SELECT OPTION                  │" -ForegroundColor $Colors.Muted
    Write-Host "  ├─────────────────────────────────────────────────┤" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "1" -NoNewline -ForegroundColor $Colors.Highlight
    Write-Host "]  📋 Status    " -NoNewline -ForegroundColor $Colors.Menu
    Write-Host "- Check current state        │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "2" -NoNewline -ForegroundColor $Colors.Highlight
    Write-Host "]  ⬆️  Upgrade   " -NoNewline -ForegroundColor $Colors.Menu
    Write-Host "- Apply pending migrations   │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "3" -NoNewline -ForegroundColor $Colors.Highlight
    Write-Host "]  📜 History   " -NoNewline -ForegroundColor $Colors.Menu
    Write-Host "- Show all migrations        │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "4" -NoNewline -ForegroundColor $Colors.Highlight
    Write-Host "]  📝 Create    " -NoNewline -ForegroundColor $Colors.Menu
    Write-Host "- Create new migration       │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "5" -NoNewline -ForegroundColor $Colors.Warning
    Write-Host "]  ⬇️  Downgrade " -NoNewline -ForegroundColor $Colors.Warning
    Write-Host "- Rollback last migration    │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "6" -NoNewline -ForegroundColor $Colors.Highlight
    Write-Host "]  ❓ Help      " -NoNewline -ForegroundColor $Colors.Menu
    Write-Host "- How migrations work        │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  │   [" -NoNewline -ForegroundColor $Colors.Muted
    Write-Host "0" -NoNewline -ForegroundColor $Colors.Error
    Write-Host "]  🚪 Exit                                   │" -ForegroundColor $Colors.Muted
    Write-Host "  │                                                 │" -ForegroundColor $Colors.Muted
    Write-Host "  └─────────────────────────────────────────────────┘" -ForegroundColor $Colors.Muted
    Write-Host ""
}

function Write-HowItWorks {
    Write-Host ""
    Write-Host "  ┌─────────────────────────────────────────────────┐" -ForegroundColor $Colors.Info
    Write-Host "  │           HOW MIGRATIONS WORK                   │" -ForegroundColor $Colors.Info
    Write-Host "  └─────────────────────────────────────────────────┘" -ForegroundColor $Colors.Info
    Write-Host ""
    Write-Host "  📁 Migration files live in:" -ForegroundColor $Colors.Menu
    Write-Host "     backend/alembic/versions/*.py" -ForegroundColor $Colors.Muted
    Write-Host ""
    Write-Host "  🔄 How it works:" -ForegroundColor $Colors.Menu
    Write-Host "     1. Each migration file has a unique ID" -ForegroundColor $Colors.Muted
    Write-Host "     2. Database tracks which ones are applied" -ForegroundColor $Colors.Muted
    Write-Host "     3. 'Upgrade' applies only NEW migrations" -ForegroundColor $Colors.Muted
    Write-Host "     4. Safe to run upgrade multiple times" -ForegroundColor $Colors.Muted
    Write-Host ""
    Write-Host "  ⏰ When to run:" -ForegroundColor $Colors.Menu
    Write-Host "     ✅ After pulling new code" -ForegroundColor $Colors.Success
    Write-Host "     ✅ During initial setup" -ForegroundColor $Colors.Success
    Write-Host "     ✅ After creating a migration" -ForegroundColor $Colors.Success
    Write-Host "     ❌ NOT needed daily/periodically" -ForegroundColor $Colors.Error
    Write-Host ""
    Write-Host "  Press any key to return to menu..." -ForegroundColor $Colors.Muted
    $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
}

function Get-BackendPath {
    $scriptDir = $PSScriptRoot
    if (-not $scriptDir) { $scriptDir = Get-Location }
    
    $possiblePaths = @(
        (Join-Path $scriptDir "backend"),
        $scriptDir,
        "D:\QuantAlgo_CrudeOil-FastUvi\backend",
        (Join-Path (Get-Location) "backend")
    )
    
    foreach ($path in $possiblePaths) {
        if (Test-Path (Join-Path $path "alembic")) {
            return $path
        }
    }
    return $null
}

function Invoke-Migration {
    param([string[]]$AlembicArgs)
    
    $backendPath = Get-BackendPath
    if (-not $backendPath) {
        Write-Host "  ❌ Could not find backend directory!" -ForegroundColor $Colors.Error
        return $false
    }
    
    Push-Location $backendPath
    try {
        # Load .env file
        $envFile = Join-Path (Split-Path $backendPath -Parent) ".env"
        if (Test-Path $envFile) {
            Get-Content $envFile | ForEach-Object {
                if ($_ -match '^([^#=]+)=(.*)$') {
                    $key = $matches[1].Trim()
                    $value = $matches[2].Trim()
                    [Environment]::SetEnvironmentVariable($key, $value, 'Process')
                }
            }
        }
        
        Write-Host ""
        Write-Host "  📂 Directory: $backendPath" -ForegroundColor $Colors.Muted
        Write-Host "  🔧 Command:   alembic $($AlembicArgs -join ' ')" -ForegroundColor $Colors.Info
        Write-Host ""
        Write-Host ("  " + "─" * 49) -ForegroundColor $Colors.Muted
        
        $cmd = "python -m alembic " + ($AlembicArgs -join ' ')
        Invoke-Expression $cmd
        $success = $LASTEXITCODE -eq 0
        
        Write-Host ("  " + "─" * 49) -ForegroundColor $Colors.Muted
        Write-Host ""
        
        if ($success) {
            Write-Host "  ✅ Completed successfully!" -ForegroundColor $Colors.Success
        } else {
            Write-Host "  ❌ Failed with exit code: $LASTEXITCODE" -ForegroundColor $Colors.Error
        }
        
        return $success
    }
    finally {
        Pop-Location
    }
}

function Show-Status {
    Write-Host ""
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    Write-Host "                    📋 STATUS                        " -ForegroundColor $Colors.Info
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    
    # Show migration files
    Write-Host ""
    Write-Host "  📁 Available migration files:" -ForegroundColor $Colors.Menu
    $backendPath = Get-BackendPath
    if ($backendPath) {
        $versionsPath = Join-Path $backendPath "alembic\versions"
        if (Test-Path $versionsPath) {
            Get-ChildItem $versionsPath -Filter "*.py" | 
                Where-Object { $_.Name -notlike "__*" } | 
                ForEach-Object {
                    Write-Host "     • $($_.Name)" -ForegroundColor $Colors.Muted
                }
        }
    }
    
    Write-Host ""
    Write-Host "  🔍 Current database state:" -ForegroundColor $Colors.Menu
    Invoke-Migration -AlembicArgs @('current', '-v')
}

function Invoke-Upgrade {
    Write-Host ""
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Success
    Write-Host "               ⬆️  APPLYING MIGRATIONS                " -ForegroundColor $Colors.Success
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Success
    
    Invoke-Migration -AlembicArgs @('upgrade', 'head')
}

function Invoke-Downgrade {
    Write-Host ""
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Warning
    Write-Host "               ⬇️  ROLLBACK MIGRATION                 " -ForegroundColor $Colors.Warning
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Warning
    Write-Host ""
    Write-Host "  ⚠️  WARNING: This will undo the last migration!" -ForegroundColor $Colors.Warning
    Write-Host ""
    $confirm = Read-Host "  Type 'yes' to confirm"
    
    if ($confirm -eq 'yes') {
        Invoke-Migration -AlembicArgs @('downgrade', '-1')
    } else {
        Write-Host ""
        Write-Host "  Cancelled." -ForegroundColor $Colors.Muted
    }
}

function Show-History {
    Write-Host ""
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    Write-Host "                  📜 HISTORY                         " -ForegroundColor $Colors.Info
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    
    Invoke-Migration -AlembicArgs @('history', '--verbose')
}

function New-Migration {
    Write-Host ""
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    Write-Host "               📝 CREATE MIGRATION                   " -ForegroundColor $Colors.Info
    Write-Host "  ══════════════════════════════════════════════════" -ForegroundColor $Colors.Info
    Write-Host ""
    $msg = Read-Host "  Enter migration description"
    
    if (-not $msg) {
        Write-Host ""
        Write-Host "  ❌ Description is required!" -ForegroundColor $Colors.Error
        return
    }
    
    Invoke-Migration -AlembicArgs @('revision', '-m', "`"$msg`"")
    
    Write-Host ""
    Write-Host "  💡 Next steps:" -ForegroundColor $Colors.Info
    Write-Host "     1. Edit the new file in backend/alembic/versions/" -ForegroundColor $Colors.Muted
    Write-Host "     2. Add your SQL in upgrade() and downgrade()" -ForegroundColor $Colors.Muted
    Write-Host "     3. Run option [2] Upgrade to apply" -ForegroundColor $Colors.Muted
}

function Wait-ForKey {
    Write-Host ""
    Write-Host "  Press any key to continue..." -ForegroundColor $Colors.Muted
    $null = $Host.UI.RawUI.ReadKey('NoEcho,IncludeKeyDown')
}

# Handle automation mode
if ($Auto) {
    switch ($Auto.ToLower()) {
        'status'    { Show-Status; exit 0 }
        'upgrade'   { Invoke-Upgrade; exit $LASTEXITCODE }
        'downgrade' { Invoke-Downgrade; exit $LASTEXITCODE }
        'history'   { Show-History; exit 0 }
        default     { Write-Host "Unknown command: $Auto"; exit 1 }
    }
}

# Interactive menu loop
$running = $true
while ($running) {
    Write-Banner
    Write-Menu
    
    $choice = Read-Host "  Enter your choice (0-6)"
    
    switch ($choice) {
        '1' { 
            Show-Status
            Wait-ForKey
        }
        '2' { 
            Invoke-Upgrade
            Wait-ForKey
        }
        '3' { 
            Show-History
            Wait-ForKey
        }
        '4' { 
            New-Migration
            Wait-ForKey
        }
        '5' { 
            Invoke-Downgrade
            Wait-ForKey
        }
        '6' { 
            Write-Banner
            Write-HowItWorks
        }
        '0' { 
            $running = $false
            Write-Host ""
            Write-Host "  👋 Goodbye!" -ForegroundColor $Colors.Success
            Write-Host ""
        }
        default {
            Write-Host ""
            Write-Host "  ❌ Invalid option. Please enter 0-6" -ForegroundColor $Colors.Error
            Start-Sleep -Seconds 1
        }
    }
}
