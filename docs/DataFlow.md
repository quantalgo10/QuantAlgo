# QuantAlgo Data Flow (live)

**Updated:** 2026-12-04 · Matches VPS production after Instrument Fence.  
**Related:** [INSTRUMENT_FENCE.md](./INSTRUMENT_FENCE.md) · [ARCHITECTURE.md](./ARCHITECTURE.md) · [NORTH_STAR_CHECKLIST.md](./NORTH_STAR_CHECKLIST.md)

---

## End-to-end (one picture)

```
Angel One SmartAPI (WS ticks)
        │
        ▼
┌───────────────────────────────────────────────────────────────┐
│  MAIN APP  mcx.py :8000  (Caddy → all /api/* here)            │
│                                                               │
│  CrudeATMWebSocket  (src/ws_handler/crude_atm_websocket.py)   │
│    • Phase 1: underlying FUT/SPOT                             │
│    • Phase 2: ATM CE + PE (trading)                           │
│    • OC subscribe: ATM ± N strikes → Redis latest_ticks only  │
│                                                               │
│  ┌─────────────┐  ┌──────────────┐  ┌─────────────────────┐   │
│  │ Redis       │  │ QuestDB      │  │ PostgreSQL          │   │
│  │ latest_ticks│  │ OHLC / ticks │  │ instruments, trade  │   │
│  │ :option_chain│ │              │  │ session metadata    │   │
│  └──────┬──────┘  └──────┬───────┘  └──────────┬──────────┘   │
│         │                │                     │              │
│  CE/PE Strategy ──► SignalExecutor ──► PaperTrader / Live     │
│         │                │                     │              │
│  signal_monitor · profit loop · Socket.IO emits               │
└─────────┼────────────────┼─────────────────────┼──────────────┘
          │                │                     │
          ▼                ▼                     ▼
   REST /api/*        Socket.IO            trade table
          │                │               (analytics)
          ▼                ▼
   React + Zustand stores (session / signals / OC / performance)
```

**NSE/BSE full chain** runs in a sibling process (`option_chain_nse.py` :8081). The browser never talks to 8081 directly — `mcx.py` proxies when the **session instrument** is NSE/BSE.

---

## 1. Tick ingest (trading path)

| Step | Module | What happens |
|------|--------|----------------|
| 1 | Angel WS | SnapQuote ticks for subscribed tokens |
| 2 | `crude_atm_websocket.on_data` | Parse LTP (÷100), route by token |
| 3a | Trading tokens (FUT/CE/PE) | FastTickProcessor → strategy update → Redis via `HybridTickManager` (`redis_tick_buffer.py`) |
| 3b | OC-only tokens | Write JSON tick into Redis `latest_ticks` only (no strategy) |
| 4 | QuestDB | OHLC / historical bars for charts |
| 5 | Strategy | `strategy_ce` / `strategy_pe` → signals, EQ, exits |

**Redis config:** Prefer `REDIS_URL` (`redis://redis:6379/0` in Docker). Compose must override host `.env` `REDIS_HOST=localhost`.

### Tick vs bar (contract)

| Consumer | Source |
|----------|--------|
| Signals LTP, paper marks, live P&L | **Tick** LTP |
| EMA / MACD / RSI / charts | **Bar** OHLC |
| `tick_heartbeat` “Last tick” | Often **FUT/SPOT** — not option LTP |

---

## 2. Option chain

### MCX (e.g. CRUDEOIL)

```
WS ATM±N ticks → Redis latest_ticks
        → LiveOptionChainBuilder (live_option_chain.py)
        → Redis key  {instrument}:option_chain
        → publish option_chain_updates
        → mcx relay → Socket.IO option_chain_update  (session filter)
        → GET /api/option_chain  (cache / rebuild)
```

Profit monitor (`mcx.py`) also refreshes `{instrument}:option_chain` for Performance.

### NSE/BSE (e.g. NIFTY)

```
Session NIFTY → GET /api/option_chain
        → mcx.py proxies → option_chain_nse.py :8081
        → Redis nifty:option_chain + option_chain_updates
        → same Socket relay (instrument must match session)
```

Skeleton (strikes without prices): `GET /api/option_chain/skeleton` from PostgreSQL (NSE indices).

---

## 3. Signals & execution

```
Tick CE/PE
  → strategy.generate_signals / check_exit_conditions
  → _publish_signal_snapshot(+ live_ltp) → signal_monitor + Socket signal_snapshot
  → strategy_update { type, instrument, indicators.ltp=tick, … }
  → SignalExecutor → PaperTrader.execute_signal (BUY/SELL + reason)
  → on close: trade row (entry_time, exit via timestamp, exit_reason, pnl)
```

Layers (north star): **Signal ≠ Quality ≠ Execution** — EQ/confidence soft-gate; execution owns risk/size.

---

## 4. Frontend

| Path | Data |
|------|------|
| Caddy | Static SPA + `/api/*` → `:8000` only |
| REST | Session, OC, signals/monitor, profit_report, analytics/trades, paper |
| Socket.IO | `strategy_update`, `signal_snapshot`, `tick_heartbeat`, `option_chain_update`, `profit_report_update`, `paper_trade_update`, … |
| Stores | `sessionStore`, `signalStore`, `optionChainStore`, `performanceStore`, … |

**Instrument fence (UI):** On session instrument change, App resets OC / Signals / Performance stores. Socket handlers drop payloads whose `instrument ≠ session`.

---

## 5. Persistence

| Store | Role |
|-------|------|
| PostgreSQL `instruments` | Tokens, strikes, expiry (daily) |
| PostgreSQL `trade` | Completed round-trips (`trade_store.py` → Trade Analytics) |
| Redis `latest_ticks` | Live LTPs for OC builder |
| Redis `{inst}:option_chain` | Snapshot for OC page + profit loop |
| QuestDB | Tick/OHLC time series |

Analytics: `GET /api/analytics/trades` → `fetch_trades_since` maps `timestamp` → **exit_time**, `exit_reason`, `COALESCE(entry_time, timestamp)` → entry.

---

## 6. What not to do (regressions)

1. Caddy `handle /api/option_chain* → :8081` — always painted NIFTY over CRUDE sessions.  
2. Docker with `REDIS_HOST=localhost` and no compose override — ticks never reach OC Redis.  
3. Emitting Signals `indicators.ltp` from candle row — LTP freezes while “Last tick” moves.  
4. Accepting Socket OC/profit/strategy updates without session `instrument` match.

---

## Quick path map

| Concern | Primary files |
|---------|----------------|
| WS + strategy loop | `backend/src/ws_handler/crude_atm_websocket.py` |
| App / APIs / OC route / profit / relay | `backend/mcx.py` |
| Redis ticks | `backend/src/data/redis_tick_buffer.py` |
| MCX OC builder | `backend/src/data/live_option_chain.py` |
| NSE OC server | `backend/option_chain_nse.py` |
| Paper fills | `backend/src/trading/paper_trader.py` |
| Trade analytics rows | `backend/src/core/trade_store.py` |
| Socket + stores | `frontend/src/hooks/useSocketIO.js`, `frontend/src/stores/*` |
| Proxy | `deploy/caddy/Caddyfile` · VPS `/etc/caddy/Caddyfile` |
