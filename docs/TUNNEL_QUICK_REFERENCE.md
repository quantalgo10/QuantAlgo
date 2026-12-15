# QuantAlgo Tunnel Quick Reference

## Production (current)

| Item | Value |
|------|--------|
| VPS | `5.223.57.161` / `ssh quantalgo-vps` |
| Web | https://quantalgo.rudrapriyam.in |
| API | https://quantalgo-api.rudrapriyam.in |

Public HTTPS is preferred. SSH tunnels are optional for local port forwards.

## One-Liners

### Status
```powershell
.\check_vps_status.ps1
```

### Interactive Menu
```powershell
.\scripts\tunnel_manager.ps1
```

### Cloudflare Tunnel (local cloudflared, rudrapriyam config)
```powershell
.\scripts\tunnel_manager.ps1 -Mode cloudflare
# Access: https://quantalgo.rudrapriyam.in
```

### SSH Forward Tunnel (access VPS API on localhost)
```powershell
.\scripts\quick_ssh_tunnel.ps1
# or: .\scripts\quick_ssh_tunnel.ps1 -Server "5.223.57.161" -User "root"
# Access: http://localhost:8000
```

### SSH Reverse Tunnel
```powershell
.\scripts\quick_ssh_tunnel.ps1 -Reverse
```

### SSH key / alias setup
```powershell
.\scripts\setup_ssh_key.ps1
ssh quantalgo-vps
```

## Advanced

```powershell
.\scripts\ssh_tunnel.ps1 -LocalPort 18000 -RemotePort 8000
.\scripts\tunnel_manager.ps1   # option [4] status
```

## Troubleshooting

```powershell
curl https://quantalgo-api.rudrapriyam.in/health
curl http://5.223.57.161:8000/health
Get-Process ssh -ErrorAction SilentlyContinue | Stop-Process -Force
Get-Process cloudflared -ErrorAction SilentlyContinue | Stop-Process -Force
```

## Access URLs

| Method | Access |
|--------|--------|
| **Production HTTPS** | https://quantalgo.rudrapriyam.in |
| **API** | https://quantalgo-api.rudrapriyam.in |
| **SSH Forward** | http://localhost:8000 |
| **SSH** | `ssh quantalgo-vps` |

Legacy `quantalgo.info` / IP `5.223.43.83` are retired for this deployment.
