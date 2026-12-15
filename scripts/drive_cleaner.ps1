# ============================================================
# QuantAlgo Drive Cleaner
# ============================================================
# Frees disk space so npm / Vite / uvicorn can start (ENOSPC).
# Usage:
#   .\scripts\drive_cleaner.ps1              # interactive menu
#   .\scripts\drive_cleaner.ps1 -Quick       # safe caches only
#   .\scripts\drive_cleaner.ps1 -Deep        # + Docker volumes / old backups
#   .\scripts\drive_cleaner.ps1 -DockerOnly  # Rancher volumes + system prune
#   .\scripts\drive_cleaner.ps1 -Quick -WhatIf
# ============================================================

[CmdletBinding(SupportsShouldProcess = $true)]
param(
    [switch]$Quick,
    [switch]$Deep,
    [switch]$DockerOnly,
    [switch]$SkipConfirm
)

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $ProjectRoot) { $ProjectRoot = "D:\QuantAlgo_Main" }

function Get-DriveFreeGB {
    param([string]$Letter)
    $d = Get-PSDrive -Name $Letter -PSProvider FileSystem -ErrorAction SilentlyContinue
    if (-not $d) { return $null }
    [math]::Round($d.Free / 1GB, 2)
}

function Show-DriveStatus {
    Write-Host ""
    Write-Host "  Drive free space" -ForegroundColor Cyan
    foreach ($letter in @("C", "D", "E")) {
        $free = Get-DriveFreeGB $letter
        if ($null -ne $free) {
            $color = if ($free -lt 2) { "Red" } elseif ($free -lt 5) { "Yellow" } else { "Green" }
            Write-Host ("    {0}:  {1} GB free" -f $letter, $free) -ForegroundColor $color
        }
    }
    Write-Host ""
}

function Get-FolderSizeGB {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return 0 }
    try {
        $sum = (Get-ChildItem -LiteralPath $Path -Recurse -Force -File -ErrorAction SilentlyContinue |
            Measure-Object -Property Length -Sum).Sum
        if (-not $sum) { return 0 }
        return [math]::Round($sum / 1GB, 3)
    } catch {
        return 0
    }
}

function Clear-PathContents {
    param(
        [string]$Path,
        [string]$Label,
        [switch]$RemoveRoot
    )
    if (-not (Test-Path -LiteralPath $Path)) {
        Write-Host "  skip  $Label (not found)" -ForegroundColor DarkGray
        return 0
    }
    $before = Get-FolderSizeGB $Path
    if ($WhatIfPreference) {
        Write-Host ("  whatif {0}: ~{1} GB @ {2}" -f $Label, $before, $Path) -ForegroundColor Yellow
        return $before
    }
    if (-not $PSCmdlet.ShouldProcess($Path, "Clear $Label")) { return 0 }

    Write-Host ("  clean {0} (~{1} GB)..." -f $Label, $before) -ForegroundColor White
    try {
        if ($RemoveRoot) {
            Remove-Item -LiteralPath $Path -Recurse -Force -ErrorAction SilentlyContinue
        } else {
            Get-ChildItem -LiteralPath $Path -Force -ErrorAction SilentlyContinue |
                Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        }
        $after = if (Test-Path -LiteralPath $Path) { Get-FolderSizeGB $Path } else { 0 }
        $freed = [math]::Max(0, $before - $after)
        Write-Host ("    ok   freed ~{0} GB" -f $freed) -ForegroundColor Green
        return $freed
    } catch {
        Write-Host ("    warn {0}" -f $_.Exception.Message) -ForegroundColor Yellow
        return 0
    }
}

function Invoke-NpmCacheClean {
    if ($WhatIfPreference) {
        Write-Host "  whatif npm cache clean --force" -ForegroundColor Yellow
        return
    }
    $npm = Get-Command npm -ErrorAction SilentlyContinue
    if (-not $npm) {
        Write-Host "  skip  npm (not on PATH)" -ForegroundColor DarkGray
        return
    }
    Write-Host "  clean npm cache --force..." -ForegroundColor White
    try {
        & npm cache clean --force 2>$null | Out-Null
        Write-Host "    ok   npm cache" -ForegroundColor Green
    } catch {
        Write-Host ("    warn npm: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
    }
}

function Invoke-QuickClean {
    Write-Host ""
    Write-Host "=== QUICK CLEAN (safe caches / temp / project junk) ===" -ForegroundColor Cyan
    $total = 0.0

    Invoke-NpmCacheClean

    $targets = @(
        @{ Path = Join-Path $env:LOCALAPPDATA "npm-cache"; Label = "npm-cache (AppData)" },
        @{ Path = $env:TEMP; Label = "User TEMP" },
        @{ Path = $env:TMP; Label = "User TMP" },
        @{ Path = Join-Path $env:LOCALAPPDATA "Temp"; Label = "LocalAppData Temp" },
        @{ Path = Join-Path $env:LOCALAPPDATA "pip\Cache"; Label = "pip cache" },
        @{ Path = Join-Path $env:LOCALAPPDATA "pnpm-cache"; Label = "pnpm-cache" },
        @{ Path = Join-Path $env:LOCALAPPDATA "Yarn\Cache"; Label = "Yarn cache" },
        @{ Path = Join-Path $env:LOCALAPPDATA "Vite"; Label = "Vite cache" },
        @{ Path = Join-Path $env:LOCALAPPDATA "cursor-agent"; Label = "cursor-agent temp (if present)" },
        @{ Path = Join-Path $ProjectRoot "frontend\node_modules\.cache"; Label = "frontend node_modules/.cache" },
        @{ Path = Join-Path $ProjectRoot "frontend\.vite"; Label = "frontend .vite" },
        @{ Path = Join-Path $ProjectRoot "backend\logs"; Label = "backend logs" },
        @{ Path = Join-Path $ProjectRoot "logs"; Label = "repo logs" },
        @{ Path = Join-Path $ProjectRoot "backend\__pycache__"; Label = "backend __pycache__" }
    )

    foreach ($t in $targets) {
        if (-not $t.Path) { continue }
        $total += [double](Clear-PathContents -Path $t.Path -Label $t.Label)
    }

    # One-off junk files from recent debugging
    $junkFiles = @(
        (Join-Path $ProjectRoot "backend\mcx.py.broken_indent_bak"),
        (Join-Path $ProjectRoot "backend\mcx.py.head")
    )
    foreach ($f in $junkFiles) {
        if (Test-Path -LiteralPath $f) {
            if ($WhatIfPreference) {
                Write-Host "  whatif delete $f" -ForegroundColor Yellow
            } else {
                Remove-Item -LiteralPath $f -Force -ErrorAction SilentlyContinue
                Write-Host "  clean deleted $(Split-Path $f -Leaf)" -ForegroundColor Green
            }
        }
    }

    # Python __pycache__ under backend (shallow walk)
    if (-not $WhatIfPreference) {
        Get-ChildItem -Path (Join-Path $ProjectRoot "backend") -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
            ForEach-Object {
                Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue
            }
        Write-Host "  clean backend **/__pycache__" -ForegroundColor Green
    }

    Write-Host ("Quick clean estimate freed: ~{0} GB" -f ([math]::Round($total, 2))) -ForegroundColor Cyan
}

function Invoke-DockerVolumeClean {
    Write-Host ""
    Write-Host "=== DOCKER / RANCHER VOLUME CLEAN ===" -ForegroundColor Magenta
    $docker = Get-Command docker -ErrorAction SilentlyContinue
    if (-not $docker) {
        Write-Host "  skip  docker (not on PATH) — start Rancher Desktop first" -ForegroundColor DarkGray
        return
    }

    if ($WhatIfPreference) {
        Write-Host "  whatif docker volume prune -f ; docker system prune -af --volumes" -ForegroundColor Yellow
        try {
            $n = @(& docker volume ls -q 2>$null).Count
            Write-Host ("         currently {0} volume(s)" -f $n) -ForegroundColor DarkGray
            & docker volume ls 2>&1 | Select-Object -First 15 | Out-Host
        } catch { }
        return
    }

    try {
        $beforeVols = @(& docker volume ls -q 2>$null).Count
        Write-Host ("  volumes before: {0}" -f $beforeVols) -ForegroundColor White
        # Unused anonymous volumes (hash names like in Rancher UI)
        & docker volume prune -f 2>&1 | Out-Host
        # Stopped containers, dangling images, unused networks + volumes
        & docker system prune -af --volumes 2>&1 | Out-Host
        $afterVols = @(& docker volume ls -q 2>$null).Count
        Write-Host ("    ok   volumes {0} → {1}" -f $beforeVols, $afterVols) -ForegroundColor Green
        if ($afterVols -gt 0) {
            Write-Host "  note  Remaining volumes are still referenced by a container." -ForegroundColor DarkYellow
            Write-Host "        Stop/remove those containers first, then re-run -DockerOnly." -ForegroundColor DarkYellow
            Write-Host "        List: docker ps -a" -ForegroundColor DarkGray
            Write-Host "        Nuke one: docker rm -f <id> ; docker volume prune -f" -ForegroundColor DarkGray
        }
    } catch {
        Write-Host ("    warn docker: {0}" -f $_.Exception.Message) -ForegroundColor Yellow
        Write-Host "         Is Rancher Desktop running? Wait until CE=moby is ready." -ForegroundColor DarkYellow
    }
}

function Invoke-DeepClean {
    Write-Host ""
    Write-Host "=== DEEP CLEAN (Docker volumes / old backups) ===" -ForegroundColor Magenta

    Invoke-DockerVolumeClean

    # Old dated backups folder (keep newest 2)
    $backupRoot = Join-Path $ProjectRoot "backups"
    if (Test-Path -LiteralPath $backupRoot) {
        $dirs = Get-ChildItem -LiteralPath $backupRoot -Directory -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending
        if ($dirs.Count -gt 2) {
            $drop = $dirs | Select-Object -Skip 2
            foreach ($d in $drop) {
                $sz = Get-FolderSizeGB $d.FullName
                if ($WhatIfPreference) {
                    Write-Host ("  whatif remove old backup {0} (~{1} GB)" -f $d.Name, $sz) -ForegroundColor Yellow
                } else {
                    Write-Host ("  clean old backup {0} (~{1} GB)..." -f $d.Name, $sz) -ForegroundColor White
                    Remove-Item -LiteralPath $d.FullName -Recurse -Force -ErrorAction SilentlyContinue
                }
            }
        } else {
            Write-Host "  skip  backups (≤2 snapshots kept)" -ForegroundColor DarkGray
        }
    }

    # Windows Update download cache (often large; needs admin for full effect)
    $wu = "C:\Windows\SoftwareDistribution\Download"
    if (Test-Path -LiteralPath $wu) {
        Write-Host "  note  Windows Update cache exists — run as Admin + Disk Cleanup for full wipe" -ForegroundColor DarkYellow
        $sz = Get-FolderSizeGB $wu
        Write-Host ("         ~{0} GB at {1}" -f $sz, $wu) -ForegroundColor DarkGray
    }

    Write-Host "  tip   Empty Recycle Bin manually if still tight: Clear-RecycleBin -Force" -ForegroundColor DarkYellow
}

function Show-Menu {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  QUANTALGO DRIVE CLEANER" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  1) Quick clean    — npm/pip/temp/logs/vite cache (safe)"
    Write-Host "  2) Deep clean     — quick + Docker volumes + old backups"
    Write-Host "  3) Docker only    — prune Rancher anonymous volumes"
    Write-Host "  4) Status only    — show free space"
    Write-Host "  5) What-if Docker — list volumes, delete nothing"
    Write-Host "  Q) Quit"
    Write-Host ""
}

# ---------- entry ----------
Show-DriveStatus

$mode = $null
if ($Quick) { $mode = "quick" }
elseif ($Deep) { $mode = "deep" }
elseif ($DockerOnly) { $mode = "docker" }

if (-not $mode) {
    Show-Menu
    $choice = Read-Host "Select"
    switch ($choice.Trim().ToUpper()) {
        "1" { $mode = "quick" }
        "2" { $mode = "deep" }
        "3" { $mode = "docker" }
        "4" { $mode = "status" }
        "5" { $WhatIfPreference = $true; $mode = "docker" }
        "Q" { return }
        default { Write-Host "Cancelled." -ForegroundColor Yellow; return }
    }
}

if ($mode -eq "status") {
    Show-DriveStatus
    return
}

if (-not $SkipConfirm -and -not $WhatIfPreference) {
    $ans = Read-Host "Proceed with $mode clean? (y/N)"
    if ($ans -notmatch '^(y|yes)$') {
        Write-Host "Cancelled." -ForegroundColor Yellow
        return
    }
}

$beforeC = Get-DriveFreeGB "C"
$beforeD = Get-DriveFreeGB "D"

if ($mode -eq "quick" -or $mode -eq "deep") {
    Invoke-QuickClean
}
if ($mode -eq "deep") {
    Invoke-DeepClean
}
if ($mode -eq "docker") {
    Invoke-DockerVolumeClean
}

Show-DriveStatus
$afterC = Get-DriveFreeGB "C"
$afterD = Get-DriveFreeGB "D"
if ($null -ne $beforeC -and $null -ne $afterC) {
    Write-Host ("  C:  {0} → {1} GB  (Δ {2})" -f $beforeC, $afterC, ([math]::Round($afterC - $beforeC, 2))) -ForegroundColor White
}
if ($null -ne $beforeD -and $null -ne $afterD) {
    Write-Host ("  D:  {0} → {1} GB  (Δ {2})" -f $beforeD, $afterD, ([math]::Round($afterD - $beforeD, 2))) -ForegroundColor White
}

$need = 2.0
$okC = ($null -eq $afterC) -or ($afterC -ge $need)
$okD = ($null -eq $afterD) -or ($afterD -ge $need)
if ($okC -and $okD) {
    Write-Host ""
    Write-Host "  Ready — try: cd D:\QuantAlgo_Main ; .\start.ps1" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "  Still low on space (< ${need} GB). Run Deep clean, empty Recycle Bin, or free large files on C:." -ForegroundColor Red
}
