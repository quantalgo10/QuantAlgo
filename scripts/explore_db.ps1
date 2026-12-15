# ============================================================
# PostgreSQL Database Explorer
# ============================================================

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

python scripts/explore_db.py

Write-Host ""
pause
