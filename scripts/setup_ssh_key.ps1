# SSH Key Setup for QuantAlgo VPS
# Helps set up SSH key authentication for secure, password-free connections

param(
    [string]$Server = "5.223.57.161",
    [string]$Username = "root",
    [switch]$Help
)

if ($Help) {
    Write-Host ""
    Write-Host "SSH Key Setup for QuantAlgo" -ForegroundColor Cyan
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "Usage:" -ForegroundColor Yellow
    Write-Host "  .\scripts\setup_ssh_key.ps1" -ForegroundColor White
    Write-Host "  .\scripts\setup_ssh_key.ps1 -Server '5.223.57.161' -Username 'root'" -ForegroundColor White
    Write-Host ""
    Write-Host "SSH alias (after ~/.ssh/config is set):" -ForegroundColor Green
    Write-Host "  ssh quantalgo-vps" -ForegroundColor White
    Write-Host ""
    Write-Host "This script will:" -ForegroundColor Green
    Write-Host "  1. Generate SSH key pair (if not exists)" -ForegroundColor White
    Write-Host "  2. Show you how to copy public key to server" -ForegroundColor White
    Write-Host "  3. Test the connection" -ForegroundColor White
    Write-Host ""
    exit 0
}

Write-Host ""
Write-Host "Setting up SSH Key Authentication" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "Target: ${Username}@${Server}" -ForegroundColor Gray
Write-Host ""

$sshDir = "$env:USERPROFILE\.ssh"
$keyPath = "$sshDir\id_ed25519"
$pubKeyPath = "$keyPath.pub"
$configPath = "$sshDir\config"

# Create .ssh directory if it doesn't exist
if (-not (Test-Path $sshDir)) {
    Write-Host "Creating .ssh directory..." -ForegroundColor Yellow
    New-Item -ItemType Directory -Path $sshDir -Force | Out-Null
}

# Generate SSH key if it doesn't exist
if (-not (Test-Path $keyPath)) {
    Write-Host "Generating SSH key pair..." -ForegroundColor Yellow
    Write-Host "   Key type: ED25519 (modern, secure)" -ForegroundColor Gray
    Write-Host "   Location: $keyPath" -ForegroundColor Gray
    Write-Host ""

    $email = Read-Host "Enter your email for the key comment (optional)"
    if (-not $email) { $email = "quantalgo-production" }

    ssh-keygen -t ed25519 -C $email -f $keyPath

    if ($LASTEXITCODE -ne 0) {
        Write-Host "Failed to generate SSH key" -ForegroundColor Red
        exit 1
    }

    Write-Host "SSH key generated successfully!" -ForegroundColor Green
} else {
    Write-Host "SSH key already exists: $keyPath" -ForegroundColor Green
}

# Ensure SSH config alias for production VPS
$configBlock = @"
Host quantalgo-vps
  HostName $Server
  User $Username
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes

Host $Server
  HostName $Server
  User $Username
  IdentityFile ~/.ssh/id_ed25519
  IdentitiesOnly yes
"@

if (-not (Test-Path $configPath)) {
    Set-Content -Path $configPath -Value $configBlock -Encoding ascii
    Write-Host "Created SSH config with quantalgo-vps alias" -ForegroundColor Green
} elseif (-not (Select-String -Path $configPath -Pattern "Host quantalgo-vps" -Quiet)) {
    Add-Content -Path $configPath -Value "`n$configBlock"
    Write-Host "Appended quantalgo-vps alias to SSH config" -ForegroundColor Green
} else {
    Write-Host "SSH config already has quantalgo-vps alias" -ForegroundColor Green
}

# Show public key
if (Test-Path $pubKeyPath) {
    Write-Host ""
    Write-Host "Your Public Key:" -ForegroundColor Cyan
    Write-Host "============================================" -ForegroundColor Cyan
    $publicKey = Get-Content $pubKeyPath -Raw
    $publicKey = $publicKey.Trim()
    Write-Host $publicKey -ForegroundColor Yellow
    Write-Host "============================================" -ForegroundColor Cyan
    Write-Host ""

    try {
        $publicKey | Set-Clipboard
        Write-Host "Public key copied to clipboard!" -ForegroundColor Green
    } catch {
        Write-Host "Could not copy to clipboard automatically" -ForegroundColor Yellow
    }

    Write-Host ""
    Write-Host "Next Steps:" -ForegroundColor Cyan
    Write-Host ""
    Write-Host "1. Ensure this public key is in the VPS authorized_keys (already done if deploy used this key)" -ForegroundColor White
    Write-Host ""
    Write-Host "2. Test:" -ForegroundColor White
    Write-Host "   ssh quantalgo-vps" -ForegroundColor Gray
    Write-Host "   ssh -i `"$keyPath`" ${Username}@${Server}" -ForegroundColor Gray
    Write-Host ""

    $test = Read-Host "Would you like to test the connection now? (y/N)"
    if ($test -eq 'y' -or $test -eq 'Y') {
        Write-Host ""
        Write-Host "Testing SSH connection..." -ForegroundColor Yellow
        ssh -i "$keyPath" -o BatchMode=yes -o ConnectTimeout=10 "${Username}@${Server}" "echo SSH_OK"

        if ($LASTEXITCODE -eq 0) {
            Write-Host ""
            Write-Host "SSH key authentication is working!" -ForegroundColor Green
            Write-Host ""
            Write-Host "Useful commands:" -ForegroundColor Cyan
            Write-Host "  ssh quantalgo-vps" -ForegroundColor White
            Write-Host "  .\scripts\quick_ssh_tunnel.ps1" -ForegroundColor White
            Write-Host "  .\check_vps_status.ps1" -ForegroundColor White
        } else {
            Write-Host ""
            Write-Host "SSH key authentication failed" -ForegroundColor Red
            Write-Host "Add the public key to ${Username}@${Server}:~/.ssh/authorized_keys" -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "Public key file not found: $pubKeyPath" -ForegroundColor Red
}

Write-Host ""
Write-Host "Production VPS: $Server (Singapore)" -ForegroundColor Cyan
Write-Host "Web: https://quantalgo.rudrapriyam.in" -ForegroundColor White
Write-Host "API: https://quantalgo-api.rudrapriyam.in" -ForegroundColor White
Write-Host "Legacy IP 5.223.43.83 is retired." -ForegroundColor Gray
Write-Host ""
