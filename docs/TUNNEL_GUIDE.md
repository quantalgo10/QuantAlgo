# 🌐 QuantAlgo Tunnel Guide

Complete guide for connecting to your QuantAlgo application remotely using various tunnel methods.

## 🚀 Quick Start

### Option 1: Cloudflare Tunnel (Recommended)
```powershell
# Start the tunnel manager
.\scripts\tunnel_manager.ps1

# Or directly start Cloudflare tunnel
.\scripts\tunnel_manager.ps1 -Mode cloudflare
```
**Access**: https://quantalgo.rudrapriyam.in

### Option 2: SSH Tunnel
```powershell
# Interactive setup
.\scripts\tunnel_manager.ps1

# Quick SSH tunnel
.\scripts\quick_ssh_tunnel.ps1 -Server "5.223.57.161" -User "root"
```

## 📋 Available Methods

### 🌐 1. Cloudflare Tunnel
**Best for**: Production use, public access, security

**Advantages**:
- ✅ No port forwarding needed
- ✅ Automatic HTTPS with SSL certificates
- ✅ DDoS protection
- ✅ Global CDN performance
- ✅ No IP address exposure

**Setup**:
```powershell
# Use existing configuration
.\scripts\tunnel_manager.ps1 -Mode cloudflare

# Or use the production script
.\scripts\start_prod_with_tunnel.ps1
```

**Access URLs**:
- Main app: https://quantalgo.rudrapriyam.in
- API docs: https://quantalgo-api.rudrapriyam.in/docs
- Health check: https://quantalgo-api.rudrapriyam.in/api/v2/health

### 🔐 2. SSH Forward Tunnel
**Best for**: Accessing remote QuantAlgo server locally

**Use case**: You have QuantAlgo running on a remote server and want to access it as if it's local.

```powershell
# Interactive setup
.\scripts\tunnel_manager.ps1

# Direct command
.\scripts\quick_ssh_tunnel.ps1 -Server "5.223.57.161" -User "root"

# Custom ports
.\scripts\quick_ssh_tunnel.ps1 -Server "server.com" -User "user" -LocalPort 8080 -RemotePort 8000
```

**Access**: http://localhost:8000 (or your chosen local port)

### 🔄 3. SSH Reverse Tunnel
**Best for**: Exposing local QuantAlgo to others via remote server

**Use case**: You're running QuantAlgo locally but want others to access it through a remote server.

```powershell
# Interactive setup
.\scripts\tunnel_manager.ps1

# Direct command
.\scripts\quick_ssh_tunnel.ps1 -Server "5.223.57.161" -User "root" -Reverse

# Custom ports
.\scripts\quick_ssh_tunnel.ps1 -Server "server.com" -User "user" -Reverse -LocalPort 8000 -RemotePort 8080
```

**Access**: http://5.223.57.161:8000 (others can access your local QuantAlgo)

## 🛠️ Setup Requirements

### For Cloudflare Tunnel
- ✅ Already configured in your project
- ✅ Domain: quantalgo.rudrapriyam.in
- ✅ Tunnel ID: b9943fbf-6a82-4db6-ad29-1cc57de6eb3c

### For SSH Tunnels
1. **Install OpenSSH Client** (Windows):
   ```powershell
   # Via Settings
   Settings > Apps > Optional Features > Add Feature > OpenSSH Client
   
   # Via winget
   winget install Microsoft.OpenSSH.Beta
   
   # Via PowerShell (Admin)
   Add-WindowsCapability -Online -Name OpenSSH.Client~~~~0.0.1.0
   ```

2. **SSH Key Setup** (recommended):
   ```powershell
   # Generate SSH key
   ssh-keygen -t rsa -b 4096 -C "your-email@example.com"
   
   # Copy public key to remote server
   ssh-copy-id root@5.223.57.161
   ```

## 🔧 Usage Examples

### Example 1: Development Access
```powershell
# Start local QuantAlgo
python start_server.py

# In another terminal, start Cloudflare tunnel
.\scripts\tunnel_manager.ps1 -Mode cloudflare

# Access from anywhere: https://quantalgo.rudrapriyam.in
```

### Example 2: Access Remote Production Server
```powershell
# Connect to production server running QuantAlgo
.\scripts\quick_ssh_tunnel.ps1 -Server "prod.example.com" -User "quantalgo"

# Access locally: http://localhost:8000
```

### Example 3: Share Local Development
```powershell
# Start local QuantAlgo
python start_server.py

# Create reverse tunnel to share with team
.\scripts\quick_ssh_tunnel.ps1 -Server "shared-server.com" -User "dev" -Reverse

# Team accesses: http://shared-server.com:8000
```

### Example 4: Multiple Services
```powershell
# Forward multiple services from remote server
ssh -L 8000:localhost:8000 -L 5173:localhost:5173 -L 6379:localhost:6379 user@server.com -N

# Access:
# - Backend: http://localhost:8000
# - Frontend: http://localhost:5173  
# - Redis: localhost:6379
```

## 📊 Monitoring & Status

### Check Tunnel Status
```powershell
# Use the tunnel manager
.\scripts\tunnel_manager.ps1

# Choose option [4] for status check
```

### Manual Status Checks
```powershell
# Check local QuantAlgo
curl http://localhost:8000/api/v2/health

# Check Cloudflare tunnel
Get-Process cloudflared

# Check SSH tunnels
Get-Process ssh

# Check network connections
netstat -ano | findstr :8000
```

## 🔒 Security Best Practices

### SSH Security
1. **Use SSH keys** instead of passwords
2. **Disable password authentication** on servers
3. **Use non-standard SSH ports** if possible
4. **Limit SSH access** by IP when possible
5. **Use SSH config file** for easier management:

```bash
# ~/.ssh/config
Host quantalgo-prod
    HostName 5.223.57.161
    User quantalgo
    Port 22
    IdentityFile ~/.ssh/quantalgo_rsa
    LocalForward 8000 localhost:8000
```

### Cloudflare Security
- ✅ Automatic DDoS protection
- ✅ Web Application Firewall (WAF)
- ✅ SSL/TLS encryption
- ✅ Access policies (can be configured)

## 🚨 Troubleshooting

### Common SSH Issues
```powershell
# Permission denied
# Solution: Check SSH key permissions, verify username

# Connection refused
# Solution: Check if SSH service is running on remote server

# Port already in use
# Solution: Use different local port or kill existing process
netstat -ano | findstr :8000
taskkill /PID <process_id> /F
```

### Cloudflare Issues
```powershell
# Tunnel not connecting
# Check credentials file exists
Test-Path "C:\Users\$env:USERNAME\.cloudflared\b9943fbf-6a82-4db6-ad29-1cc57de6eb3c.json"

# DNS not resolving
# Wait 2-5 minutes for DNS propagation
# Check DNS: nslookup quantalgo.rudrapriyam.in
```

### QuantAlgo Server Issues
```powershell
# Server not starting
# Check virtual environment
.\.venv\Scripts\Activate.ps1
python -c "import fastapi; print('FastAPI available')"

# Port conflicts
# Check what's using port 8000
netstat -ano | findstr :8000
```

## 📱 Mobile Access

All tunnel methods work on mobile devices:

- **Cloudflare**: https://quantalgo.rudrapriyam.in (works everywhere)
- **SSH Forward**: http://localhost:8000 (only on device running tunnel)
- **SSH Reverse**: http://server-ip:8000 (accessible to anyone with server access)

## 🔄 Automation

### Auto-start Tunnels
Add to Windows startup or create scheduled tasks:

```powershell
# Create startup shortcut
$startup = [Environment]::GetFolderPath("Startup")
$shortcut = (New-Object -ComObject WScript.Shell).CreateShortcut("$startup\QuantAlgo Tunnel.lnk")
$shortcut.TargetPath = "powershell.exe"
$shortcut.Arguments = "-WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PWD\scripts\tunnel_manager.ps1`" -Mode cloudflare"
$shortcut.Save()
```

### Systemd Service (Linux servers)
```bash
# /etc/systemd/system/quantalgo-tunnel.service
[Unit]
Description=QuantAlgo SSH Tunnel
After=network.target

[Service]
Type=simple
User=quantalgo
ExecStart=/usr/bin/ssh -N -R 8000:localhost:8000 root@5.223.57.161
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

## 📞 Support

If you encounter issues:

1. **Check the logs** in the PowerShell windows
2. **Verify network connectivity** to remote servers
3. **Test local QuantAlgo** first: http://localhost:8000/api/v2/health
4. **Use the status checker**: `.\scripts\tunnel_manager.ps1` → option [4]

---

**Happy tunneling! 🚀**