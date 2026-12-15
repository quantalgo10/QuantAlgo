# ============================================
# QuantAlgo Monitoring Stack Startup Script
# Starts Prometheus + Grafana for metrics monitoring
# ============================================

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  QuantAlgo Monitoring Stack"            -ForegroundColor Cyan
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

# Navigate to docker directory
$scriptPath = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Split-Path -Parent $scriptPath
$dockerPath = Join-Path $projectRoot "docker"

if (-not (Test-Path $dockerPath)) {
    Write-Host "[ERROR] Docker directory not found at: $dockerPath" -ForegroundColor Red
    exit 1
}

Set-Location $dockerPath
Write-Host "[INFO] Working directory: $dockerPath" -ForegroundColor Yellow

# Check if prometheus.yml exists
if (-not (Test-Path "prometheus.yml")) {
    Write-Host "[ERROR] prometheus.yml not found in docker directory" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Starting monitoring services..." -ForegroundColor Yellow
Write-Host ""

# Start only monitoring services (prometheus + grafana)
docker-compose up -d prometheus grafana

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  Monitoring Stack Started!" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
    Write-Host ""
    Write-Host "Services:" -ForegroundColor Cyan
    Write-Host "  Prometheus:  http://localhost:9090" -ForegroundColor White
    Write-Host "  Grafana:     http://localhost:3001" -ForegroundColor White
    Write-Host ""
    Write-Host "Grafana Login:" -ForegroundColor Cyan
    Write-Host "  Username: admin" -ForegroundColor White
    Write-Host "  Password: quantalgo123" -ForegroundColor White
    Write-Host ""
    Write-Host "Your App Metrics:" -ForegroundColor Cyan
    Write-Host "  http://localhost:5000/metrics" -ForegroundColor White
    Write-Host ""
    Write-Host "Quick Commands:" -ForegroundColor Cyan
    Write-Host "  View logs:    docker-compose logs -f prometheus grafana" -ForegroundColor Gray
    Write-Host "  Stop:         docker-compose stop prometheus grafana" -ForegroundColor Gray
    Write-Host "  Restart:      docker-compose restart prometheus grafana" -ForegroundColor Gray
    Write-Host ""
    
    # Wait a moment for services to start
    Start-Sleep -Seconds 3
    
    # Check if services are healthy
    Write-Host "Checking service status..." -ForegroundColor Yellow
    docker-compose ps prometheus grafana
    
    Write-Host ""
    Write-Host "Opening Prometheus in browser..." -ForegroundColor Yellow
    Start-Process "http://localhost:9090/targets"
    
} else {
    Write-Host "[ERROR] Failed to start monitoring services" -ForegroundColor Red
    Write-Host "Check logs with: docker-compose logs prometheus grafana" -ForegroundColor Yellow
    exit 1
}
