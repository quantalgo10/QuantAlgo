# Angel One API - Static IP Setup

## Problem
Angel One requires a **static IP address** to create API credentials for security reasons.

## Solution: Use Your VPS IP Address

### Your VPS Static IP
```
5.223.57.161
```

This is your **permanent static IP** from Hetzner VPS in Singapore.

## Step-by-Step Setup

### Step 1: Get Your VPS IP (Already Done)
Your VPS IP: **5.223.57.161**

You can verify:
```powershell
ssh root@5.223.57.161 "curl -s ifconfig.me"
```

### Step 2: Register API with Angel One

1. **Go to**: https://smartapi.angelone.in/
2. **Login** with your Angel One credentials
3. **Click**: "Create New App" or "My Apps"
4. **Fill in the form**:
   - **App Name**: QuantAlgo Trading VPS
   - **Description**: Automated trading system running on VPS
   - **Redirect URL**: `http://5.223.57.161:8000/auth/callback`
   - **Static IP Address**: `5.223.57.161` ← **IMPORTANT!**
   - **App Type**: Trading/Algo Trading

5. **Submit** the application
6. **Wait for approval** (usually instant, but can take 1-2 hours)
7. **Copy** the API Key and API Secret once approved

### Step 3: Update Your .env File

Once you get the API credentials, update your `.env`:

```env
# Angel One API Credentials (VPS Static IP: 5.223.57.161)
ANGELONE_API_KEY=YOUR_NEW_API_KEY_HERE
ANGELONE_API_SECRET=YOUR_NEW_API_SECRET_HERE
ANGELONE_CLIENT_ID=YOUR_CLIENT_ID_HERE
ANGELONE_PASSWORD=YOUR_PIN_HERE
ANGELONE_TOTP_SECRET=YOUR_TOTP_SECRET_HERE
```

### Step 4: Test from VPS (IMPORTANT!)

Since the API is registered with VPS IP, you **MUST test from VPS**:

```powershell
# Upload test script to VPS
scp test_angel_api.py root@5.223.57.161:/root/QuantAlgo_Main/
scp .env root@5.223.57.161:/root/QuantAlgo_Main/

# Run test on VPS
ssh root@5.223.57.161 "cd /root/QuantAlgo_Main && python3 test_angel_api.py"
```

### Step 5: Update VPS Backend

```powershell
# Restart backend with new credentials
ssh root@5.223.57.161 "docker restart quantalgo-app"
```

## Important Notes

### ✅ What Will Work
- ✅ API calls from VPS (5.223.57.161)
- ✅ WebSocket connections from VPS
- ✅ Your live trading app on VPS
- ✅ Backend running on VPS

### ❌ What Will NOT Work
- ❌ API calls from your local PC (different IP)
- ❌ Testing from home internet (different IP)
- ❌ API calls from other servers

## Why This is Perfect for You

1. **VPS has static IP**: Your Hetzner VPS IP never changes
2. **100% VPS deployment**: Your app runs entirely on VPS
3. **No local PC dependency**: Your PC can be off, app still works
4. **Secure**: Angel One knows exactly which IP is accessing their API

## Alternative: If You Need Local Testing

If you want to test from your local PC too, you have two options:

### Option A: Add Multiple IPs (Recommended)
When creating the Angel One app, you can add multiple static IPs:
- Primary IP: `5.223.57.161` (VPS)
- Secondary IP: Your home static IP (if you have one)

### Option B: Use VPN with Static IP
Get a VPN service that provides static IP and use that for local testing.

### Option C: Always Test via VPS (Easiest)
Just SSH into VPS and run tests there. This is the simplest approach.

## Testing Workflow

### For Development/Testing:
```powershell
# SSH into VPS
ssh root@5.223.57.161

# Navigate to project
cd /root/QuantAlgo_Main

# Run tests
python3 test_angel_api.py
```

### For Production:
Your backend on VPS will automatically use the API since it's running on the registered IP.

## Troubleshooting

### Error: "IP not whitelisted"
**Solution**: Make sure you registered `5.223.57.161` in Angel One portal.

### Error: "Invalid API Key"
**Solution**: 
1. Check if API key is approved
2. Wait 1-2 hours if just created
3. Verify you copied the correct key

### Error: "Connection refused"
**Solution**: Make sure you're testing from VPS, not local PC.

## Summary

✅ **Your VPS IP**: 5.223.57.161
✅ **Register this IP** with Angel One
✅ **Test from VPS** only
✅ **Your app will work** perfectly since it runs on VPS

This is actually the **ideal setup** for algo trading - everything runs on a stable VPS with a static IP!
