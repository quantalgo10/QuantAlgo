# Add QuantAlgo Dashboard to Windows Startup
# This script creates a shortcut in your Windows Startup folder

# Use batch file launcher (avoids PowerShell parsing issues)
# start.bat is in the ROOT folder, not scripts folder
$rootFolder = Split-Path $PSScriptRoot -Parent
$batPath = Join-Path $rootFolder "start.bat"
$startupFolder = [System.Environment]::GetFolderPath('Startup')
$shortcutPath = Join-Path $startupFolder "QuantAlgo Dashboard.lnk"

# Create shortcut to batch file
$WshShell = New-Object -ComObject WScript.Shell
$Shortcut = $WshShell.CreateShortcut($shortcutPath)
$Shortcut.TargetPath = $batPath
$Shortcut.WorkingDirectory = $rootFolder
$Shortcut.Description = "QuantAlgo Web Dashboard"
$Shortcut.Save()

Write-Host ""
Write-Host "  ================================================" -ForegroundColor DarkCyan
Write-Host "  SUCCESS! QuantAlgo Dashboard added to startup!" -ForegroundColor Green
Write-Host "  ================================================" -ForegroundColor DarkCyan
Write-Host ""
Write-Host "  Shortcut created at:" -ForegroundColor Gray
Write-Host "  $shortcutPath" -ForegroundColor White
Write-Host ""
Write-Host "  The dashboard will now launch automatically" -ForegroundColor Gray
Write-Host "  every time you log into Windows." -ForegroundColor Gray
Write-Host ""
Write-Host "  To remove, delete the shortcut from:" -ForegroundColor Yellow
Write-Host "  shell:startup" -ForegroundColor White
Write-Host ""
