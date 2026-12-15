# ============================================
# QuantAlgo Full Stack Startup Script
# Starts ALL services: App + Databases + Monitoring
# ============================================

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  QuantAlgo Full Stack Deployment" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
Write-Host ""

# Check if Docker is running
try {
    docker info | Out-Null
    Write-Host "[OK] Docker is running" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Docker is not running. Please start Docker Desktop first." -ForegroundColor Red
    exit 1
}

# Check if .env file exists
$scriptPath = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptPath
$envPath = Join-Path $projectRoot ".env"

if (-not (Test-Path $envPath)) {
    Write-Host "[WARNING] .env file not found. Using defaults." -ForegroundColor Yellow
    Write-Host "  Copy .env.example to .env and configure your credentials." -ForegroundColor Yellow
}

# Navigate to docker directory
$dockerPath = Join-Path $projectRoot "docker"
Set-Location $dockerPath
Write-Host "[INFO] Working directory: $dockerPath" -ForegroundColor Yellow

Write-Host ""
Write-Host "Building and starting all services..." -ForegroundColor Yellow
Write-Host "This may take a few minutes on first run." -ForegroundColor Gray
Write-Host ""

# Build and start all services
docker-compose up -d --build

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  All Services Started!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Application:" -ForegroundColor Cyan
    Write-Host "  Backend API:      http://localhost:8000" -ForegroundColor White
    Write-Host "  API Docs:         http://localhost:8000/docs" -ForegroundColor White
    Write-Host "  Metrics:          http://localhost:8000/metrics" -ForegroundColor White
    Write-Host "  Health:           http://localhost:8000/api/v2/health" -ForegroundColor White
    Write-Host "  Option Chain:     http://localhost:8081" -ForegroundColor White
    Write-Host ""
    Write-Host "Databases:" -ForegroundColor Cyan
    Write-Host "  PostgreSQL:       localhost:5432" -ForegroundColor White
    Write-Host "  Redis:            localhost:6379" -ForegroundColor White
    Write-Host "  QuestDB:          http://localhost:9000" -ForegroundColor White
    Write-Host ""
    Write-Host "Monitoring:" -ForegroundColor Cyan
    Write-Host "  Prometheus:       http://localhost:9090" -ForegroundColor White
    Write-Host "  Grafana:          http://localhost:3001 (admin/quantalgo123)" -ForegroundColor White
    Write-Host ""
    
    # Wait for services to initialize
    Write-Host "Waiting for services to initialize..." -ForegroundColor Yellow
    Start-Sleep -Seconds 5
    
    # Show service status
    Write-Host ""
    Write-Host "Service Status:" -ForegroundColor Cyan
    docker-compose ps
    
    Write-Host ""
    Write-Host "Quick Commands:" -ForegroundColor Cyan
    Write-Host "  View all logs:     docker-compose logs -f" -ForegroundColor Gray
    Write-Host "  View app logs:     docker-compose logs -f app" -ForegroundColor Gray
    Write-Host "  Stop all:          docker-compose down" -ForegroundColor Gray
    Write-Host "  Restart app:       docker-compose restart app" -ForegroundColor Gray
    Write-Host ""
    
    # Open browser
    Write-Host "Opening services in browser..." -ForegroundColor Yellow
    Start-Process "http://localhost:5000"
    Start-Sleep -Seconds 1
    Start-Process "http://localhost:9090/targets"
    
} else {
    Write-Host "[ERROR] Failed to start services" -ForegroundColor Red
    Write-Host "Check logs with: docker-compose logs" -ForegroundColor Yellow
    exit 1
}
