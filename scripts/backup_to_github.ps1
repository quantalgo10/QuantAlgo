# ============================================================
# GitHub Backup Script - Simple & Safe v5.1
# ============================================================
# Usage: Double-click or run .\scripts\backup_to_github.ps1
# Features: Backup, View History, Restore, Snapshot Repos
# Owner: quantalgo10 (personal account — GITHUB_TOKEN in .env)
# ============================================================

$ErrorActionPreference = "Continue"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

$GITHUB_USER = "quantalgo10"
$GITHUB_REPO = "QuantAlgo"
$GITHUB_URL = "https://github.com/$GITHUB_USER/$GITHUB_REPO"

# Load GITHUB_TOKEN from environment or .env file
$GITHUB_TOKEN = $env:GITHUB_TOKEN
if (-not $GITHUB_TOKEN) {
    $envFile = Join-Path $ProjectRoot ".env"
    if (Test-Path $envFile) {
        $envContent = Get-Content $envFile
        foreach ($line in $envContent) {
            # Standard .env format: GITHUB_TOKEN=value
            if ($line -match "^GITHUB_TOKEN=(.+)$") {
                $GITHUB_TOKEN = $matches[1].Trim('"', "'", ' ')
                break
            }
            # PowerShell format: $env:GITHUB_TOKEN = "value"
            if ($line -match '\$env:GITHUB_TOKEN\s*=\s*["\u0027](.+)["\u0027]') {
                $GITHUB_TOKEN = $matches[1]
                break
            }
        }
    }
}

# Prefer .env token for gh + HTTPS push (overrides any stale gh login)
if ($GITHUB_TOKEN) {
    $env:GITHUB_TOKEN = $GITHUB_TOKEN
    $env:GH_TOKEN = $GITHUB_TOKEN
}

function Get-GitHubAuthRemote([string]$RepoName) {
    if ($GITHUB_TOKEN) {
        return "https://x-access-token:$GITHUB_TOKEN@github.com/$GITHUB_USER/$RepoName.git"
    }
    return "https://github.com/$GITHUB_USER/$RepoName.git"
}

function Show-Menu {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  GITHUB BACKUP - QuantAlgo Trading App v5.1" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Account: $GITHUB_USER  |  Main: $GITHUB_REPO" -ForegroundColor DarkGray
    Write-Host ""
    Write-Host "  [1] Backup Now (Push to GitHub)" -ForegroundColor Green
    Write-Host "  [2] View All Backups (History)" -ForegroundColor Yellow
    Write-Host "  [3] View Changes in Each Backup" -ForegroundColor Yellow
    Write-Host "  [4] Search Backups by Date" -ForegroundColor Yellow
    Write-Host "  [5] View Specific Backup Details" -ForegroundColor Yellow
    Write-Host "  [6] Restore File from Old Backup" -ForegroundColor Magenta
    Write-Host "  [7] Open GitHub in Browser" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "  [8] Create Snapshot Repo (Date-Time)" -ForegroundColor Blue
    Write-Host "  [9] List All Snapshot Repos" -ForegroundColor Blue
    Write-Host ""
    Write-Host "  [0] Exit" -ForegroundColor DarkGray
    Write-Host ""
}

function Do-Backup {
    Write-Host ""
    Write-Host "Starting Backup..." -ForegroundColor Cyan
    Write-Host ""
    
    # Check git
    $gitVersion = git --version 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[ERROR] Git not found!" -ForegroundColor Red
        return
    }
    Write-Host "[OK] $gitVersion" -ForegroundColor Green

    # Stage all changes
    Write-Host ""
    Write-Host "Staging changes..." -ForegroundColor Yellow
    git add -A

    # Check if there are changes
    $status = git status --porcelain
    if (-not $status) {
        Write-Host ""
        Write-Host "[OK] No changes to backup. Everything is up to date!" -ForegroundColor Green
        return
    }

    # Show changes
    Write-Host ""
    Write-Host "Files to backup:" -ForegroundColor Yellow
    git status --short | Select-Object -First 15
    $totalFiles = (git status --short | Measure-Object -Line).Lines
    if ($totalFiles -gt 15) {
        Write-Host "  ... and $($totalFiles - 15) more files" -ForegroundColor DarkGray
    }

    # Commit
    $commitMsg = "Backup $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    Write-Host ""
    Write-Host "Committing: $commitMsg" -ForegroundColor Yellow
    git commit -m $commitMsg

    # Ensure remote points at quantalgo10/QuantAlgo_Main (token auth when available)
    $pushUrl = Get-GitHubAuthRemote $GITHUB_REPO
    git remote remove origin 2>$null
    git remote add origin $pushUrl

    # Push
    Write-Host ""
    Write-Host "Pushing to GitHub ($GITHUB_USER/$GITHUB_REPO)..." -ForegroundColor Yellow
    git push -u origin HEAD:main
    if ($LASTEXITCODE -ne 0) {
        git push -u origin HEAD:master
    }

    if ($LASTEXITCODE -eq 0) {
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host "  BACKUP COMPLETE!" -ForegroundColor Green
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host ""
        Write-Host "View at: $GITHUB_URL" -ForegroundColor Cyan
    } else {
        Write-Host ""
        Write-Host "[ERROR] Push failed. Check GITHUB_TOKEN in .env and that $GITHUB_USER/$GITHUB_REPO exists." -ForegroundColor Red
        Write-Host "Create it with: gh repo create $GITHUB_USER/$GITHUB_REPO --private" -ForegroundColor Yellow
    }
}

function View-AllBackups {
    Write-Host ""
    Write-Host "=== All Backups (Recent First) ===" -ForegroundColor Cyan
    Write-Host ""
    git log --oneline -20
    Write-Host ""
    Write-Host "(Showing last 20 backups)" -ForegroundColor DarkGray
}

function View-BackupChanges {
    Write-Host ""
    Write-Host "=== Backup History with Changes ===" -ForegroundColor Cyan
    Write-Host ""
    git log --stat -10
}

function Search-ByDate {
    Write-Host ""
    $startDate = Read-Host "Enter start date (YYYY-MM-DD)"
    $endDate = Read-Host "Enter end date (YYYY-MM-DD, or press Enter for same day)"
    
    if (-not $endDate) {
        # Add one day for same-day search
        $endDate = (Get-Date $startDate).AddDays(1).ToString("yyyy-MM-dd")
    }
    
    Write-Host ""
    Write-Host "=== Backups from $startDate to $endDate ===" -ForegroundColor Cyan
    Write-Host ""
    git log --oneline --after="$startDate" --before="$endDate"
}

function View-BackupDetails {
    Write-Host ""
    Write-Host "Recent backups:" -ForegroundColor Yellow
    git log --oneline -10
    Write-Host ""
    $commitId = Read-Host "Enter commit ID (first 7 chars)"
    
    if ($commitId) {
        Write-Host ""
        Write-Host "=== Details for $commitId ===" -ForegroundColor Cyan
        Write-Host ""
        git show $commitId --stat
        Write-Host ""
        $showCode = Read-Host "Show code changes? (y/n)"
        if ($showCode -eq "y") {
            git show $commitId
        }
    }
}

function Restore-File {
    Write-Host ""
    Write-Host "Recent backups:" -ForegroundColor Yellow
    git log --oneline -10
    Write-Host ""
    $commitId = Read-Host "Enter commit ID to restore from"
    $filePath = Read-Host "Enter file path (e.g., backend/mcx.py)"
    
    if ($commitId -and $filePath) {
        Write-Host ""
        Write-Host "Restoring $filePath from $commitId..." -ForegroundColor Yellow
        git checkout $commitId -- $filePath
        
        if ($LASTEXITCODE -eq 0) {
            Write-Host "[OK] File restored! Check your working directory." -ForegroundColor Green
        } else {
            Write-Host "[ERROR] Could not restore file." -ForegroundColor Red
        }
    }
}

function Open-GitHub {
    Start-Process $GITHUB_URL
    Write-Host "Opened GitHub in browser!" -ForegroundColor Green
}

function Create-SnapshotRepo {
    Write-Host ""
    Write-Host "=== Create Timestamped Snapshot Repository ===" -ForegroundColor Blue
    Write-Host ""
    
    # Generate repo name with timestamp
    $timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
    $snapshotRepoName = "QuantAlgo_Snapshot_$timestamp"
    
    Write-Host "This will create a NEW GitHub repository:" -ForegroundColor Yellow
    Write-Host "  Name: $snapshotRepoName" -ForegroundColor Cyan
    Write-Host "  URL:  https://github.com/$GITHUB_USER/$snapshotRepoName" -ForegroundColor Cyan
    Write-Host ""
    
    $confirm = Read-Host "Continue? (y/n)"
    if ($confirm -ne "y") {
        Write-Host "Cancelled." -ForegroundColor DarkGray
        return
    }
    
    # Check for GitHub CLI
    $ghExists = Get-Command gh -ErrorAction SilentlyContinue
    
    if ($ghExists) {
        # Use GitHub CLI (authenticated via GH_TOKEN from .env)
        Write-Host "Creating repository with GitHub CLI under $GITHUB_USER..." -ForegroundColor Yellow
        gh repo create "$GITHUB_USER/$snapshotRepoName" --private --description "Snapshot backup $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
        
        if ($LASTEXITCODE -ne 0) {
            Write-Host "[ERROR] Failed to create repo with GitHub CLI" -ForegroundColor Red
            return
        }
        Write-Host "[OK] Repository created!" -ForegroundColor Green
    } else {
        Write-Host ""
        Write-Host "[INFO] GitHub CLI (gh) not found. Using API method..." -ForegroundColor Yellow
        
        if (-not $GITHUB_TOKEN) {
            Write-Host "[ERROR] GITHUB_TOKEN not set in environment or .env!" -ForegroundColor Red
            Write-Host ""
            Write-Host "Put GITHUB_TOKEN=ghp_... in .env (quantalgo10 PAT with repo scope)" -ForegroundColor Yellow
            Write-Host "Or install GitHub CLI: winget install GitHub.cli" -ForegroundColor Yellow
            return
        }
        
        # Create repo via API under authenticated user (quantalgo10)
        Write-Host "Creating repository via GitHub API..." -ForegroundColor Yellow
        
        $headers = @{
            "Authorization" = "Bearer $GITHUB_TOKEN"
            "Accept" = "application/vnd.github+json"
            "X-GitHub-Api-Version" = "2022-11-28"
        }
        $body = @{
            name = $snapshotRepoName
            private = $true
            description = "Snapshot backup created on $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
        } | ConvertTo-Json
        
        try {
            $response = Invoke-RestMethod -Uri "https://api.github.com/user/repos" -Method Post -Headers $headers -Body $body -ContentType "application/json"
            Write-Host "[OK] Repository created!" -ForegroundColor Green
        } catch {
            Write-Host "[ERROR] Failed to create repo: $_" -ForegroundColor Red
            return
        }
    }
    
    # Create temp directory and copy files
    Write-Host ""
    Write-Host "Preparing snapshot..." -ForegroundColor Yellow
    $tempDir = "$env:TEMP\quantalgo_snapshot_$timestamp"
    
    # Copy essential files (exclude .git, node_modules, large executables, secrets, etc.)
    Write-Host "Copying files..." -ForegroundColor Yellow
    robocopy $ProjectRoot $tempDir /E /XD .git node_modules __pycache__ .venv venv backups logs htmlcov catboost_info frontend\dist /XF *.log *.pyc cloudflared.exe caddy.exe .env /NFL /NDL /NJH /NJS /NC /NS
    
    # Initialize git in temp dir
    Push-Location $tempDir
    git init
    git add -A
    git commit -m "Snapshot backup $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    
    # Push to new repo (token URL — no interactive auth)
    Write-Host ""
    Write-Host "Pushing to GitHub..." -ForegroundColor Yellow
    git remote add origin (Get-GitHubAuthRemote $snapshotRepoName)
    git branch -M main
    git push -u origin main
    
    Pop-Location
    
    # Cleanup temp dir
    Remove-Item -Recurse -Force $tempDir -ErrorAction SilentlyContinue
    
    if ($LASTEXITCODE -eq 0) {
        Write-Host ""
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host "  SNAPSHOT CREATED!" -ForegroundColor Green
        Write-Host "============================================================" -ForegroundColor Green
        Write-Host ""
        Write-Host "Repository: https://github.com/$GITHUB_USER/$snapshotRepoName" -ForegroundColor Cyan
        Write-Host ""
        Write-Host "You can download this snapshot anytime from GitHub!" -ForegroundColor DarkGray
    } else {
        Write-Host "[ERROR] Push failed. Check GITHUB_TOKEN scopes (need 'repo')." -ForegroundColor Red
    }
}

function List-SnapshotRepos {
    Write-Host ""
    Write-Host "=== Your Snapshot Repositories ===" -ForegroundColor Blue
    Write-Host ""
    
    # Check for GitHub CLI
    if (Get-Command "gh" -ErrorAction SilentlyContinue) {
        Write-Host "Fetching from GitHub..." -ForegroundColor Yellow
        Write-Host ""
        gh repo list $GITHUB_USER --limit 50 | Select-String "Snapshot"
        Write-Host ""
    } else {
        if (-not $GITHUB_TOKEN) {
            Write-Host "[ERROR] Need GITHUB_TOKEN or GitHub CLI (gh) installed" -ForegroundColor Red
            return
        }
        
        # Use API
        try {
            $headers = @{
                "Authorization" = "Bearer $GITHUB_TOKEN"
                "Accept" = "application/vnd.github+json"
                "X-GitHub-Api-Version" = "2022-11-28"
            }
            $repos = Invoke-RestMethod -Uri "https://api.github.com/user/repos?per_page=100&affiliation=owner" -Headers $headers
            $snapshots = $repos | Where-Object { $_.name -like "*Snapshot*" }
            
            if ($snapshots) {
                foreach ($repo in $snapshots) {
                    $date = [DateTime]::Parse($repo.created_at).ToString("yyyy-MM-dd HH:mm")
                    Write-Host "  $($repo.name)" -ForegroundColor Cyan -NoNewline
                    Write-Host " - $date" -ForegroundColor DarkGray
                }
            } else {
                Write-Host "No snapshot repositories found under $GITHUB_USER." -ForegroundColor DarkGray
            }
        } catch {
            Write-Host "[ERROR] Failed to fetch repos: $_" -ForegroundColor Red
        }
    }
    
    Write-Host ""
    Write-Host "View all: https://github.com/$GITHUB_USER?tab=repositories" -ForegroundColor Yellow
}

# Main loop
while ($true) {
    Show-Menu
    $choice = Read-Host "Select option"
    
    switch ($choice) {
        "1" { Do-Backup }
        "2" { View-AllBackups }
        "3" { View-BackupChanges }
        "4" { Search-ByDate }
        "5" { View-BackupDetails }
        "6" { Restore-File }
        "7" { Open-GitHub }
        "8" { Create-SnapshotRepo }
        "9" { List-SnapshotRepos }
        "0" { 
            Write-Host "Goodbye!" -ForegroundColor Cyan
            exit 0 
        }
        default { Write-Host "Invalid option. Try again." -ForegroundColor Red }
    }
    
    Write-Host ""
    pause
}
