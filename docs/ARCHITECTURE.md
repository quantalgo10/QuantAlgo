# QuantAlgo Architecture & Organization

## Overview

QuantAlgo is a professional-grade algorithmic trading system for MCX Crude Oil Options with real-time market data streaming, automated signal generation, and both paper/live trading capabilities.

## Tech Stack

| Layer | Technology |
|-------|------------|
| Frontend | React 18 + Vite + TailwindCSS + TradingView Charts |
| Backend | FastAPI (Python) + Socket.IO |
| Databases | PostgreSQL + Redis + QuestDB |
| Broker | Angel One SmartAPI |
| Monitoring | Prometheus + Grafana |
| Deployment | Docker + Cloudflare Tunnel |

## Directory Structure

```
QuantAlgo_CrudeOil-FastUvi/
│
├── setup.ps1                  # First-time setup script
├── start.ps1                  # Main launcher menu
├── start.bat                  # Double-click launcher
├── .env                       # Environment variables
│
├── backend/                   # Python FastAPI Backend
│   ├── mcx.py                # Main application (~5100 lines)
│   ├── requirements.txt
│   │
│   ├── src/
│   │   ├── api/routes/       # API endpoints (modular)
│   │   │   ├── admin.py
│   │   │   ├── auth.py
│   │   │   ├── brokers.py
│   │   │   ├── legacy_views.py
│   │   │   ├── monitoring.py
│   │   │   ├── ohlc.py
│   │   │   ├── paper_trading.py
│   │   │   ├── session.py
│   │   │   ├── signals.py
│   │   │   ├── strategy.py
│   │   │   └── system.py
│   │   │
│   │   ├── core/             # Core functionality
│   │   │   ├── health_check.py
│   │   │   ├── indicators.py
│   │   │   ├── metrics.py
│   │   │   ├── middleware.py
│   │   │   ├── observability.py
│   │   │   └── structured_logging.py
│   │   │
│   │   ├── services/         # Business logic
│   │   │   └── instrument_service.py
│   │   │
│   │   ├── strategies/       # Trading strategies
│   │   │   └── strategy.py   # HighWinRateStrategy
│   │   │
│   │   ├── trading/          # Trading execution
│   │   │   ├── paper_trader.py
│   │   │   └── signal_executor.py
│   │   │
│   │   ├── engines/          # Trading engines
│   │   │   ├── global_trader.py
│   │   │   └── live_engine.py
│   │   │
│   │   ├── brokers/          # Broker integrations
│   │   │   ├── broker.py
│   │   │   └── angel_greeks.py
│   │   │
│   │   ├── data/             # Data management
│   │   │   ├── database_manager.py
│   │   │   ├── instrument_db_helper_final.py
│   │   │   ├── redis_tick_buffer.py
│   │   │   └── solid_mcx_manager.py
│   │   │
│   │   └── utils/            # Utilities
│   │       ├── json_encoder.py
│   │       ├── timezone_helpers.py
│   │       └── websocket_helpers.py
│   │
│   ├── src/config/          # Configuration (strategy_params.json)
│   ├── config/              # Multi-exchange config (strategy_params_v2.json)
│   │
│   └── tests/                # Backend tests
│       ├── unit/             # 85 unit tests
│       └── integration/      # 28 integration tests
│
├── frontend/                  # React/Vite Frontend
│   ├── src/
│   │   ├── pages/            # React pages
│   │   ├── components/       # Reusable components
│   │   ├── stores/           # Zustand state
│   │   └── services/         # API services
│   └── package.json
│
├── docker/                    # Docker Configuration
│   ├── docker-compose.yml
│   ├── prometheus.yml
│   └── grafana/
│
├── scripts/                   # Utility Scripts
│   ├── start_local.ps1
│   ├── start_prod.ps1
│   └── ...
│
├── deploy/                    # Deployment
│   ├── cloudflared/
│   └── caddy/
│
└── docs/                      # Documentation
```

## Module Architecture

### Core Trading Modules

| Module | Purpose | Lines |
|--------|---------|-------|
| `strategies/strategy.py` | HighWinRateStrategy - signal generation | ~1300 |
| `trading/paper_trader.py` | Virtual money simulation | ~270 |
| `trading/signal_executor.py` | Signal processing & routing | ~350 |
| `engines/global_trader.py` | Position enforcement (one at a time) | ~180 |
| `engines/live_engine.py` | Real broker order execution | ~420 |

### Data Pipeline

```
Angel One WebSocket → Redis Tick Buffer → Strategy Processing → Signal Generation
                   ↓
              QuestDB (OHLC) → Frontend Charts
```

### Signal Flow

```
1. Market tick received via WebSocket
2. Strategy calculates indicators (EMA, RSI, MACD, ATR, VWAP)
3. generate_signals() evaluates entry/exit conditions
4. Signal passes through gates (trading time, data ready)
5. SignalExecutor routes to LiveEngine or PaperTrader
6. Order placed via Broker
7. Position tracked in GlobalTradingManager
```

## Refactoring Summary

### Phase 1: Route Extraction (~323 lines from mcx.py)
- `legacy_views.py` - Dashboard, trade, paper_trade pages
- `strategy.py` - Strategy params endpoints
- `ohlc.py` - OHLC data endpoints
- `signals.py` - Signal monitoring endpoints

### Phase 2: Utility Extraction (~450 lines from mcx.py)
- `timezone_helpers.py` - IST timezone functions
- `indicators.py` - Technical indicator calculations
- `instrument_service.py` - Symbol resolution functions

### Observability Stack (New)
- `structured_logging.py` - JSON structured logging
- `metrics.py` - Prometheus metrics
- `health_check.py` - Health check endpoints
- `middleware.py` - Request logging middleware

### Results
- **Original mcx.py**: ~5600 lines
- **Current mcx.py**: ~5100 lines
- **Total extracted**: ~500 lines (9% reduction)
- **Test coverage**: 113 tests (85 unit + 28 integration)

## Key Components

### Strategy (HighWinRateStrategy)

**Technical Indicators:**
- Fast/Slow EMA (5/21)
- RSI (9 period)
- MACD (12/26/9)
- ATR (14 period)
- VWAP (20 period)

**Risk Management:**
- 20% Stop Loss
- 40% Take Profit
- Trailing stops
- Partial exits
- Daily loss cap

### Trading Engines

| Engine | Purpose |
|--------|---------|
| `GlobalTradingManager` | Enforces ONE position at a time (CE or PE) |
| `LiveTradingEngine` | Real money execution with Angel One |
| `PaperTrader` | Virtual money simulation (₹5,00,000) |

### Symbol Management (SolidSymbolManager)
- **Multi-exchange support**: MCX, NFO (NSE), BFO (BSE)
- Config-driven via `instruments.json`
- NO FALLBACKS philosophy - fails fast if PostgreSQL unavailable
- Dynamically resolves ATM CE/PE options for any instrument
- Gets live underlying price from Redis WebSocket streams
- Supports both futures-based (MCX) and spot-based (NSE indices) pricing

## API Structure

### Backend Routes

| Type | Routes | Purpose |
|------|--------|---------|
| Legacy (HTML) | `/dashboard`, `/trade`, `/paper_trade` | Jinja2 templates |
| Modern API | `/api/*` | JSON for React frontend |
| Monitoring | `/metrics`, `/api/v2/health` | Prometheus & health |
| WebSocket | Socket.IO | Real-time data |

### Key Endpoints

```
Health & Monitoring:
  GET /api/health
  GET /api/v2/health
  GET /metrics

Paper Trading:
  GET /api/paper_trade/stats
  GET /api/paper_trade/positions
  GET /api/paper_trade/orders
  POST /api/paper_trade/reset

Strategy:
  GET /api/strategy_params
  POST /api/strategy_params
  GET /api/signals/monitor

Market Data:
  GET /api/ohlc_data
  WebSocket: Real-time ticks
```

## Frontend Pages

| Route | Purpose |
|-------|---------|
| `/dashboard` | Main trading dashboard with charts |
| `/live-trade` | Live trading controls |
| `/paper-trade` | Paper trading simulation |
| `/signals` | Signal monitoring |
| `/option-chain` | Options data viewer |
| `/strategy` | Strategy configuration |
| `/system-health` | System status |
| `/settings` | User settings |

## Running the System

### Quick Start
```powershell
.\setup.ps1    # First time only
.\start.ps1    # Launch menu
```

### Manual Start
```powershell
# Docker infrastructure
cd docker && docker-compose up -d postgres redis questdb

# Backend
cd backend && python -m uvicorn mcx:socket_app --host 0.0.0.0 --port 8000 --reload

# Frontend
cd frontend && npm run dev
```

### URLs
| Service | URL |
|---------|-----|
| Frontend | http://localhost:5173 |
| Backend | http://localhost:8000 |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3001 |

## Testing

```powershell
cd backend
python -m pytest tests/ -v           # All tests
python -m pytest tests/unit -v       # Unit tests (85)
python -m pytest tests/integration -v # Integration tests (28)
```

## Benefits of Current Architecture

1. **Separation of Concerns** - Trading logic isolated from API
2. **Testability** - 113 automated tests
3. **Maintainability** - Modular structure, clear boundaries
4. **Observability** - Prometheus metrics, structured logging
5. **Safety** - Paper trading default, rate limiting, daily limits
