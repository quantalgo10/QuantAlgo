$ErrorActionPreference = "Stop"
# Get project root (parent of scripts folder)
$root = Split-Path -Parent $PSScriptRoot

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "      AZURE STATIC WEB APP DEPLOY         " -ForegroundColor White
Write-Host "==========================================" -ForegroundColor Cyan

# check if we are in right directory
if (-not (Test-Path "$root\frontend")) {
    Write-Error "Frontend directory not found at $root\frontend"
    exit 1
}

Push-Location "$root\frontend"

try {
    Write-Host "`n[1/2] Building Frontend Bundle..." -ForegroundColor Yellow
    & npm run build
    
    if ($LASTEXITCODE -ne 0) {
        throw "Build failed with exit code $LASTEXITCODE"
    }
    
    Write-Host "`n[2/2] Deploying to Azure SWA..." -ForegroundColor Yellow
    # Using the provided token
    $token = "a47547ee2cdc1aa25a6e40aa344dc14a034d751492e14c3bef0dffefd404706b03-e2fbbdb6-8c7d-492b-bbb8-4f37c0cf60740101005070e9f610"
    & npx swa deploy "./dist" --deployment-token $token --env production
    
    if ($LASTEXITCODE -ne 0) {
        throw "Deployment failed with exit code $LASTEXITCODE"
    }

    Write-Host "`n[SUCCESS] Deployed successfully!" -ForegroundColor Green
}
catch {
    Write-Host "`n[ERROR] $_" -ForegroundColor Red
}
finally {
    Pop-Location
    Write-Host "`nPress any key to close..." -ForegroundColor Gray
    $null = $Host.UI.RawUI.ReadKey("NoEcho,IncludeKeyDown")
}
