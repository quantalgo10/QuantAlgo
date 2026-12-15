# Instrument Fence (ops contract)

**Goal:** CRUDE and NIFTY (any instruments) cannot contaminate each other after restart, switch, or stale cache.

**Pace:** Tortoise. No new alpha until the smoke gate passes twice on VPS.

---

## 1. Proxy / env freeze

| Rule | Why |
|------|-----|
| Caddy: **all** `/api/*` → main app `:8000` only | Direct `:8081` always returned NIFTY and blanked CRUDE Option Chain |
| Main app routes OC by **session** (MCX → Redis/LiveBuilder; NSE → 8081) | One front door, session decides |
| Docker Compose sets `REDIS_URL=redis://redis:6379/0` **and** `REDIS_HOST=redis` / `REDIS_PORT=6379` | Host `.env` (`localhost:6380`) must not win inside containers |
| Tick buffer prefers `REDIS_URL` over `REDIS_HOST` | Code-level belt if compose drifts |

**Do not** re-add `handle /api/option_chain* { reverse_proxy …:8081 }` in Caddy.

---

## 2. Emit / store fence

| Rule | Where |
|------|--------|
| Every OC payload includes `instrument` | Builder / NSE worker / Redis snapshot |
| Socket relay drops payload if `instrument ≠ session` | `mcx.py` option_chain relay |
| Zustand OC store: UI ignores mismatched store vs session | `OptionChain.jsx` |
| Socket `option_chain_update`: require session match | `useSocketIO.js` |
| On instrument switch: reset OC + Signals + Performance stores | `App.jsx` |
| MCX chain refresh publishes `option_chain_updates` (with instrument) | `live_option_chain.py` |

---

## 3. Tick vs bar contract

| Field | Source |
|-------|--------|
| Signals CE/PE **LTP**, paper marks, live P&amp;L | **Tick** (`last_traded_price` / live LTP) |
| EMA / MACD / RSI / chart candles | **Bars** (OHLC) |
| “Last tick” heartbeat | May be FUT/SPOT; must not be confused with option LTP |

If LTP is frozen while “Last tick” moves, check candle-vs-tick wiring first.

---

## 4. Smoke gate (paper / VPS)

Run once, then again after a backend restart:

1. Start **CRUDEOIL** from Welcome  
2. Option Chain title + rows = **CRUDEOIL** (ATM ~ futures, not 25k NIFTY strikes)  
3. Signals CE/PE **LTP moves** with Redis within ~1s  
4. Performance leaves warming; PCR/instrument = CRUDE  
5. Switch to **NIFTY** → no CRUDE rows/LTP residue  
6. Switch back to **CRUDE** → clean CRUDE chain again  

Pass twice → fence done; resume north-star slices.

---

## Regression watchlist

- Caddyfile “shortcut” to 8081  
- `.env` `REDIS_HOST=localhost` without compose override  
- Global OC store without session check  
- `strategy_update.indicators.ltp` from candle row instead of tick  
