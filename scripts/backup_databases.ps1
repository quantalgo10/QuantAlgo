# ============================================================
# Database Backup - PostgreSQL + QuestDB
# ============================================================

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  DATABASE BACKUP - PostgreSQL + QuestDB" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan

python scripts/backup_databases.py

Write-Host ""
pause
