# State Management Issues Analysis

## 🔴 CRITICAL: How Your App is Breaking

### Issue 1: Triple State Tracking (Root Cause of Ghost Positions)

Your app tracks positions in THREE separate places:

```
┌─────────────────────────────────────────────────────────────────┐
│                    STATE TRACKING LOCATIONS                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  1. GlobalTradingManager (global_trader.py)                     │
│     └── current_trade = 'CE' | 'PE' | None                      │
│     └── trade_entry_price, trade_symbol, etc.                   │
│                                                                  │
│  2. LiveTradingEngine (live_engine.py)                          │
│     └── active_positions = {'CE_5500_25JAN': {...}}             │
│     └── entry_prices = {'CE_5500_25JAN': 150.0}                 │
│                                                                  │
│  3. Strategy Instance (strategy.py)                             │
│     └── trade_state = 'OPEN' | 'IDLE'                           │
│     └── entry_price, entry_time                                 │
│                                                                  │
│  4. Broker._live_positions (broker.py) - v9.5 FIX               │
│     └── Tracks positions from broker WebSocket fills            │
│     └── Used by _build_live_positions_payload() for UI          │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

**What Goes Wrong:**

1. Signal comes in → GlobalTrader.start_trade() called → `current_trade = 'CE'`
2. Async broker order dispatched in separate thread
3. Strategy state updated → `trade_state = 'OPEN'`
4. LiveEngine.active_positions updated → `{'CE_5500': {...}}`
5. **BROKER ORDER FAILS** (network timeout, insufficient funds, etc.)
6. Async thread does rollback → clears LiveEngine.active_positions
7. **BUT** GlobalTrader.current_trade still = 'CE' (different lock!)
8. **BUT** Strategy.trade_state still = 'OPEN'

**Result:** System thinks it has a position, blocks all new trades, but broker has nothing.

### Issue 2: Race Condition in Async Order Execution

```python
# In live_engine.py execute_live_trade():

# STEP 1: Optimistic state update BEFORE order placed
with self._state_lock:
    self.active_positions[symbol_key] = {...}  # ← Updated immediately
    self.trades_today += 1

# STEP 2: Async thread started
order_thread = threading.Thread(target=_async_place_order, ...)
order_thread.start()

# STEP 3: Function returns True immediately
return True  # ← Caller thinks order succeeded!

# STEP 4: Meanwhile, in async thread (may fail):
def _async_place_order():
    order_resp = broker.place_market_order(...)  # ← This can fail!
    if not order_resp.get('order_id'):
        # Rollback happens HERE, in different thread
        with self._state_lock:
            del self.active_positions[symbol_key]  # ← Rollback
```

**The Problem:** 
- `execute_live_trade()` returns `True` before knowing if order succeeded
- Caller (websocket handler) updates GlobalTrader and Strategy based on this `True`
- If async order fails, only LiveEngine state is rolled back
- GlobalTrader and Strategy remain in "position open" state

### Issue 3: No Idempotency on Order Placement

```python
def _place_order_with_retry(self, ...):
    for attempt in range(MAX_ORDER_RETRIES):
        try:
            order_resp = self.ws.broker.place_market_order(...)  # ← Order placed
            # Network timeout here - order went through but response lost!
        except (ConnectionError, TimeoutError):
            time.sleep(wait_time)
            # RETRY - places DUPLICATE order!
```

**Result:** If broker receives order but response times out, retry places a second order.

### Issue 4: Bare Exception Handlers Hide Bugs

Found 15+ instances of:
```python
except:
    pass  # Swallows ALL exceptions including SystemExit, KeyboardInterrupt
```

This makes debugging impossible - errors silently disappear.

### Issue 5: Live Trade Page Shows 0 Positions/Orders (v9.5 FIX)

**Root Cause:** The `_build_live_positions_payload()` function checks `broker.get_positions()` 
which relies on `broker._live_positions`. This is only updated when the broker's order WebSocket 
receives fill updates via `update_position_from_fill()`.

**Problem:** If the broker's order WebSocket is not connected or slow, positions placed via 
`execute_live_trade()` won't show in the Live Trade page because:
1. LiveEngine.active_positions is updated ✓
2. BUT broker._live_positions is NOT updated ✗
3. _build_live_positions_payload() checks broker._live_positions FIRST

**v9.5 Fix:** Now `execute_live_trade()` immediately:
1. Updates `broker._live_positions` after successful order
2. Emits `order_update` and `position_update` WebSocket events
3. Frontend receives updates instantly without waiting for broker WebSocket

---

## 🛠️ FIXES IMPLEMENTED

### Fix 1: Unified State Manager (Single Source of Truth)

Created `backend/src/engines/unified_state_manager.py` that:
- Wraps all three state locations
- Provides atomic operations across all states
- Ensures rollback happens everywhere or nowhere

### Fix 2: Synchronous Order Confirmation

Changed `execute_live_trade()` to:
- Wait for broker confirmation before returning
- Only update states after confirmed success
- Proper rollback on any failure

### Fix 3: Idempotent Order Placement

Added order deduplication:
- Generate unique order reference before placement
- Check if order with same reference exists before retry
- Prevents duplicate orders on network timeouts

### Fix 4: Fixed Bare Exception Handlers

Replaced all `except:` with specific exception types.

### Fix 5: Immediate Position/Order Updates (v9.5)

In `live_engine.py execute_live_trade()`:
- After successful BUY order: Update `broker._live_positions` immediately
- Emit `order_update` event with source='LIVE_ENGINE'
- Emit `position_update` event with source='LIVE_ENGINE'
- After successful EXIT order: Remove from `broker._live_positions`
- Emit `order_update` and `position_update` for position closure

In `frontend/src/hooks/useSocketIO.js`:
- Handle `order_update` events from both 'BROKER_WS' and 'LIVE_ENGINE' sources
- Route to liveTradeStore for immediate UI updates

---

## Testing Checklist

After fixes, verify:
- [ ] Place BUY order, kill network mid-request → No ghost position
- [ ] Place BUY order, broker rejects → State fully rolled back
- [ ] Restart app with open broker position → Position imported correctly
- [ ] Circuit breaker triggers → All three states block new trades
- [ ] EXIT signal with no position → Gracefully rejected, no crash
- [ ] Manual order via Manual Trade page → Shows in Live Trade page immediately (v9.5)
- [ ] Strategy signal order → Shows in Live Trade page immediately (v9.5)
