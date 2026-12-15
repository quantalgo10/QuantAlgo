# 🔍 Signal Generation Diagnostics

## Overview

The diagnostic script systematically tests every component of the signal generation pipeline to identify why signals aren't being generated.

## Quick Start

### Windows
```bash
# Double-click or run:
.\run_diagnostics.bat

# Or with PowerShell:
python test_signal_diagnostics.py
```

### Linux/Mac
```bash
python test_signal_diagnostics.py
```

## Usage Options

### Basic Diagnostics (Recommended)
```bash
python test_signal_diagnostics.py
```
Tests all components and provides recommendations.

### Verbose Mode
```bash
python test_signal_diagnostics.py -v
```
Shows detailed information for every test.

### Auto-Fix Configuration
```bash
python test_signal_diagnostics.py --fix-config
```
Automatically applies recommended threshold and persistence settings.
**⚠️ Creates backup before modifying!**

## What It Tests

### ✅ Test 1: Backend Server Status
- Checks if backend is running on port 8000
- Verifies /api/health endpoint

### ✅ Test 2: Trading Session Status
- Validates active session
- Checks instrument and exchange selection
- Confirms session is running

### ✅ Test 3: Market Data Flow
- Verifies live ticker data (CE/PE prices)
- Checks real-time data streaming
- Validates price updates

### ✅ Test 4: Option Chain Data
- Confirms option chain loading
- Validates Greeks availability (IV, Delta, Theta, Gamma)
- Checks strike data completeness

### ✅ Test 5: Strategy Configuration
- Analyzes signal thresholds
- Reviews persistence requirements
- Checks adaptive penalties
- Identifies overly strict settings

### ✅ Test 6: Strategy State
- Current trade state (IDLE/OPEN)
- Daily trade count vs limits
- Last signal score vs threshold

### ✅ Test 7: Signal History Analysis
- Reviews recent signal attempts
- Identifies rejection patterns
- Highlights common blockers:
  - `score_below_threshold` - Score didn't meet threshold
  - `persistence_building` - Still building confirmation time
  - `position_already_open` - Already in trade
  - `trend_misaligned` - Option type vs underlying direction
  - `startup_warmup` - 30s warmup after restart
  - `signal_cooldown` - Too soon after last signal

### ✅ Test 8: Redis Connection
- Validates Redis connectivity
- Checks recent tick data storage
- Verifies CE/PE data caching

### ✅ Test 9: Database Connection
- Tests PostgreSQL connectivity
- Checks trade log availability
- Validates today's trade count

## Understanding Results

### Status Indicators

- ✅ **PASS** - Component working correctly
- ⚠️ **WARN** - Working but has issues that may affect signals
- ❌ **FAIL** - Critical issue blocking signal generation
- ℹ️ **INFO** - Informational status

### Common Issues & Fixes

#### Issue: "Base Threshold is high (0.50)"
**Fix:** Lower to 0.40 for more signals
```json
// in backend/src/config/strategy_params.json
"signal_thresholds": {
  "base_threshold": 0.40  // was 0.50
}
```

#### Issue: "Persistence Time is long (15s)"
**Fix:** Reduce to 8 seconds
```json
"adaptive_persistence": {
  "base_seconds": 8  // was 15
}
```

#### Issue: "High IV Penalty is strict (+0.10)"
**Fix:** Reduce penalty
```json
"adaptive_threshold": {
  "iv_adjustments": {
    "high_iv_penalty": 0.05  // was 0.10
  }
}
```

#### Issue: "No active session"
**Fix:** Start session via frontend or API
```bash
curl -X POST http://localhost:8000/api/session/start \
  -H "Content-Type: application/json" \
  -d '{"instrument":"CRUDEOIL","exchange":"MCX"}'
```

#### Issue: "Backend not running"
**Fix:** Start the backend
```bash
cd backend
python mcx.py
```

## Example Output

```
======================================================================
                    🔍 SIGNAL GENERATION DIAGNOSTICS
======================================================================

Testing signal generation pipeline components...

======================================================================
                      TEST 1: Backend Server Status
======================================================================

✅ Backend Server                        [PASS]
   → Running on http://localhost:8000

======================================================================
                     TEST 2: Trading Session Status
======================================================================

✅ Session Active                        [PASS]
   → CRUDEOIL on MCX
✅ Instrument                            [PASS]
   → CRUDEOIL
✅ Exchange                              [PASS]
   → MCX

...

======================================================================
                          📊 TEST SUMMARY
======================================================================

✅ Passed:   18/20 (90%)
❌ Failed:   0/20
⚠️  Warnings: 2/20

⚠️  System operational with some warnings.

======================================================================
                        🎯 RECOMMENDATIONS
======================================================================

Based on diagnostics, here are recommended fixes:

1. Signal threshold too high
   Fix: Lower base_threshold to 0.40 in strategy_params.json
   File: backend/src/config/strategy_params.json

2. Persistence time too long
   Fix: Reduce persistence base_seconds to 8s
   File: backend/src/config/strategy_params.json
```

## Auto-Fix Mode

The `--fix-config` option automatically applies recommended settings:

```bash
python test_signal_diagnostics.py --fix-config
```

**What it does:**
1. Creates backup: `strategy_params.json.backup`
2. Lowers thresholds: 0.50 → 0.40
3. Reduces persistence: 15s → 8s
4. Reduces IV penalties: 0.10 → 0.05
5. Reduces regime penalties: 0.08 → 0.04

**After applying:**
- Restart backend to load new configuration
- Monitor signal generation in real-time

## Integration with Main System

### Check Diagnostics Before Trading
```bash
# 1. Run diagnostics
python test_signal_diagnostics.py

# 2. Fix issues if found
python test_signal_diagnostics.py --fix-config

# 3. Restart backend
python mcx.py

# 4. Start trading session
# (via frontend at http://localhost:8000)
```

### Scheduled Health Checks
Add to startup script to verify system health before trading:
```powershell
# In start.ps1
python backend\test_signal_diagnostics.py
if ($LASTEXITCODE -eq 0) {
    Write-Host "✅ All systems operational"
} else {
    Write-Host "⚠️ Issues detected - review diagnostics"
}
```

## Dependencies

Required Python packages:
```bash
pip install requests colorama psycopg2-binary redis python-dotenv
```

All dependencies are already in `requirements.txt`.

## Troubleshooting

### "Module not found" errors
```bash
cd backend
pip install -r requirements.txt
```

### "Connection refused" errors
- Ensure backend is running: `python mcx.py`
- Check port 8000 is not blocked by firewall
- Verify no other service using port 8000

### "Config file not found"
- Ensure running from `backend/` directory
- Check path: `backend/src/config/strategy_params.json`

## Next Steps After Diagnostics

1. **If all tests pass:**
   - Check live market conditions
   - Verify market hours
   - Monitor signal evaluation logs

2. **If warnings found:**
   - Apply recommended fixes
   - Use `--fix-config` for automatic fixes
   - Restart backend

3. **If failures found:**
   - Start missing services (backend, Redis, PostgreSQL)
   - Start trading session
   - Check network connectivity

## Advanced Usage

### Integration with CI/CD
```yaml
# .github/workflows/test.yml
- name: Run Signal Diagnostics
  run: python backend/test_signal_diagnostics.py -v
```

### Monitoring Script
```bash
# Run every hour to detect issues
while true; do
  python test_signal_diagnostics.py > diagnostics_$(date +%Y%m%d_%H%M).log
  sleep 3600
done
```

## Support

If diagnostics show all systems operational but signals still not generating:

1. Check frontend "Strategy" page for real-time signal evaluation
2. Review backend logs: `backend/logs/app.log`
3. Monitor console output for "📊 SIGNAL EVALUATION" messages
4. Verify market conditions meet strategy criteria

For issues, check:
- [QUICK_REFERENCE.md](../docs/QUICK_REFERENCE.md)
- [ARCHITECTURE.md](../docs/ARCHITECTURE.md)
- Backend console logs for detailed signal scoring
