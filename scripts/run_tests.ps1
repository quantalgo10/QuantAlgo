# QuantAlgo Test Runner
# Usage: .\run_tests.ps1 [unit|integration|all|coverage]

param(
    [string]$TestType = "unit"
)

Write-Host ""
Write-Host "  QuantAlgo Test Runner" -ForegroundColor Cyan
Write-Host "  =====================" -ForegroundColor Cyan
Write-Host ""

# Set PYTHONPATH to include source directories
$env:PYTHONPATH = "$PWD;$PWD\backend;$PWD\backend\src;$env:PYTHONPATH"

switch ($TestType) {
    "unit" {
        # Run backend unit tests (130 tests) - these have proper coverage
        Write-Host "  Running Backend Unit Tests (130 tests)..." -ForegroundColor Yellow
        Write-Host ""
        Push-Location backend
        python -m pytest tests/ -v --tb=short
        Pop-Location
    }
    "integration" {
        # Run root integration tests (25 tests) - these hit live backend
        Write-Host "  Running Integration Tests (25 tests)..." -ForegroundColor Yellow
        Write-Host "  Note: Requires backend to be running on port 8000" -ForegroundColor DarkYellow
        Write-Host ""
        python -m pytest tests/ -v --tb=short
    }
    "all" {
        # Run both test suites
        Write-Host "  Running ALL Tests (155 total)..." -ForegroundColor Yellow
        Write-Host ""
        
        Write-Host "  [1/2] Backend Unit Tests..." -ForegroundColor Cyan
        Push-Location backend
        python -m pytest tests/ -v --tb=short
        $unitResult = $LASTEXITCODE
        Pop-Location
        
        Write-Host ""
        Write-Host "  [2/2] Integration Tests..." -ForegroundColor Cyan
        Write-Host "  Note: Requires backend running on port 8000" -ForegroundColor DarkYellow
        python -m pytest tests/ -v --tb=short
        $integrationResult = $LASTEXITCODE
        
        if ($unitResult -ne 0 -or $integrationResult -ne 0) {
            Write-Host ""
            Write-Host "  Some tests failed!" -ForegroundColor Red
            exit 1
        }
    }
    "coverage" {
        # Run unit tests with coverage (meaningful coverage)
        Write-Host "  Running Unit Tests with Coverage..." -ForegroundColor Yellow
        Write-Host "  Note: Coverage only works for unit tests (same process)" -ForegroundColor DarkYellow
        Write-Host ""
        Push-Location backend
        python -m pytest tests/ --cov=src --cov-report=html --cov-report=term-missing -v
        Pop-Location
        
        # Move coverage report to root for easy access
        if (Test-Path "backend\htmlcov") {
            if (Test-Path "htmlcov") { Remove-Item -Recurse -Force "htmlcov" }
            Move-Item "backend\htmlcov" "htmlcov"
        }
        
        Write-Host ""
        Write-Host "  Coverage report: htmlcov/index.html" -ForegroundColor Green
        Start-Process "htmlcov/index.html"
    }
    "fast" {
        # Quick unit test run with minimal output
        Write-Host "  Running Fast Unit Tests..." -ForegroundColor Yellow
        Write-Host ""
        Push-Location backend
        python -m pytest tests/ -q --tb=line
        Pop-Location
    }
    default {
        Write-Host "  Usage: .\run_tests.ps1 [unit|integration|all|coverage|fast]" -ForegroundColor Yellow
        Write-Host ""
        Write-Host "  Options:" -ForegroundColor White
        Write-Host "    unit        - Backend unit tests (130 tests, fast)" -ForegroundColor Gray
        Write-Host "    integration - Integration tests (25 tests, needs backend running)" -ForegroundColor Gray
        Write-Host "    all         - Run both test suites (155 tests)" -ForegroundColor Gray
        Write-Host "    coverage    - Unit tests with HTML coverage report" -ForegroundColor Gray
        Write-Host "    fast        - Quick unit test run, minimal output" -ForegroundColor Gray
        Write-Host ""
    }
}

Write-Host ""
Write-Host "  Test run complete!" -ForegroundColor Green
Write-Host ""
