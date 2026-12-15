# Kill process using port 8000
$port = 8000
$process = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue | 
    Select-Object -ExpandProperty OwningProcess -Unique

if ($process) {
    Write-Host "Found process $process using port $port" -ForegroundColor Yellow
    Stop-Process -Id $process -Force
    Write-Host "✅ Killed process on port $port" -ForegroundColor Green
} else {
    Write-Host "✅ Port $port is free" -ForegroundColor Green
}
