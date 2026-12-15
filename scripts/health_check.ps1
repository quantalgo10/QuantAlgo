# QuantAlgo Health Check Script
# ==============================
# Run this to verify all components are working

Write-Host "`n" -NoNewline
Write-Host "╔══════════════════════════════════════════════════════════╗" -ForegroundColor Cyan
Write-Host "║           QUANTALGO HEALTH CHECK                         ║" -ForegroundColor Cyan
Write-Host "╚══════════════════════════════════════════════════════════╝" -ForegroundColor Cyan
Write-Host ""

$passed = 0
$failed = 0
$warnings = 0

function Test-Component {
    param($Name, $TestScript, $Critical = $true)
    
    Write-Host "  [$Name] " -NoNewline
    try {
        $result = & $TestScript
        if ($result) {
            Write-Host "✅ OK" -ForegroundColor Green
            $script:passed++
            return $true
        } else {
            if ($Critical) {
                Write-Host "❌ FAILED" -ForegroundColor Red
                $script:failed++
            } else {
                Write-Host "⚠️  WARNING" -ForegroundColor Yellow
                $script:warnings++
            }
            return $false
        }
    } catch {
        if ($Critical) {
            Write-Host "❌ ERROR: $($_.Exception.Message)" -ForegroundColor Red
            $script:failed++
        } else {
            Write-Host "⚠️  $($_.Exception.Message)" -ForegroundColor Yellow
            $script:warnings++
        }
        return $false
    }
}

# ============================================
Write-Host "📡 BACKEND API" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "Backend Running (port 8000)" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/health" -TimeoutSec 5 -ErrorAction Stop
    return $response.status -eq "ok" -or $response.status -eq "healthy"
}

Test-Component "API Health Endpoint" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/v2/health" -TimeoutSec 5 -ErrorAction Stop
    return $true
}

Test-Component "WebSocket Ready" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/strategy_status" -TimeoutSec 10 -ErrorAction Stop
    return $null -ne $response
}

# ============================================
Write-Host "`n🖥️  FRONTEND" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "Frontend Running (port 5173)" {
    $response = Invoke-WebRequest -Uri "http://localhost:5173" -TimeoutSec 5 -ErrorAction Stop
    return $response.StatusCode -eq 200
} -Critical $false

# ============================================
Write-Host "`n🗄️  DATABASES" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "PostgreSQL Container" {
    $result = docker exec quantalgo_crudeoil-postgres pg_isready -U postgres 2>$null
    return $LASTEXITCODE -eq 0
} -Critical $false

Test-Component "Redis Container" {
    $result = docker exec quantalgo_crudeoil-redis redis-cli ping 2>$null
    return $result -eq "PONG"
} -Critical $false

# ============================================
Write-Host "`n📊 TRADING COMPONENTS" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "Live Positions API" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/live_positions" -TimeoutSec 10 -ErrorAction Stop
    return $null -ne $response
}

Test-Component "Paper Trading Status" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/paper_trading_status" -TimeoutSec 10 -ErrorAction Stop
    return $null -ne $response
}

Test-Component "Adaptive Weights" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/adaptive_weights" -TimeoutSec 5 -ErrorAction Stop
    return $null -ne $response.weights
} -Critical $false

# ============================================
Write-Host "`n🔌 BROKER CONNECTION" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "Angel One Connection" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/broker_status" -TimeoutSec 10 -ErrorAction Stop
    Write-Host " ($($response.status))" -NoNewline -ForegroundColor Gray
    return $response.connected -eq $true -or $response.status -eq "connected"
} -Critical $false

# ============================================
Write-Host "`n📈 MARKET DATA" -ForegroundColor Yellow
Write-Host "─────────────────────────────────────────────────────────────"

Test-Component "WebSocket Market Feed" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/strategy_status" -TimeoutSec 10 -ErrorAction Stop
    $wsState = $response.websocket_state
    Write-Host " ($wsState)" -NoNewline -ForegroundColor Gray
    return $wsState -eq "connected" -or $wsState -eq "running"
} -Critical $false

Test-Component "Current Underlying Price" {
    $response = Invoke-RestMethod -Uri "http://localhost:8000/api/strategy_status" -TimeoutSec 10 -ErrorAction Stop
    $price = $response.underlying_price
    if ($price -and $price -gt 0) {
        Write-Host " (₹$price)" -NoNewline -ForegroundColor Gray
        return $true
    }
    return $false
} -Critical $false

# ============================================
Write-Host "`n`n═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host "  SUMMARY" -ForegroundColor Cyan
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""
Write-Host "  ✅ Passed:   $passed" -ForegroundColor Green
Write-Host "  ⚠️  Warnings: $warnings" -ForegroundColor Yellow
Write-Host "  ❌ Failed:   $failed" -ForegroundColor Red
Write-Host ""

if ($failed -eq 0) {
    Write-Host "  🎉 YOUR APP IS WORKING!" -ForegroundColor Green
    if ($warnings -gt 0) {
        Write-Host "     (Some optional components have warnings)" -ForegroundColor Yellow
    }
} elseif ($failed -le 2) {
    Write-Host "  ⚠️  PARTIALLY WORKING - Some critical components failed" -ForegroundColor Yellow
} else {
    Write-Host "  ❌ APP HAS ISSUES - Multiple critical components failed" -ForegroundColor Red
}

Write-Host ""
Write-Host "═══════════════════════════════════════════════════════════" -ForegroundColor Cyan
Write-Host ""
