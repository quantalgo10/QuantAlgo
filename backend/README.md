# Backend - MCX Crude Oil Trading System

FastAPI-based backend server for real-time options trading.

---

## 🔍 **NEW: Signal Generation Diagnostics**

**If trade signals are not being generated**, run the comprehensive diagnostic tool:

```bash
# Windows - Quick run
.\run_diagnostics.bat

# PowerShell
.\scripts\run_diagnostics.ps1

# Python directly
python test_signal_diagnostics.py

# With auto-fix
python test_signal_diagnostics.py --fix-config
```

**What it checks:**
- ✅ Backend server status
- ✅ Trading session active
- ✅ Market data flowing
- ✅ Option chain loading
- ✅ Strategy configuration
- ✅ Signal thresholds and persistence
- ✅ Recent signal attempts and rejection reasons

See **[README_DIAGNOSTICS.md](README_DIAGNOSTICS.md)** for complete documentation.

---

## Directory Structure

```
backend/
├── mcx.py                      # Main FastAPI application
├── requirements.txt            # Python dependencies
├── .env                        # Environment variables (not in git)
│
├── src/                        # Source modules
│   ├── api/                    # API routes
│   │   └── routes/             # Modular endpoint routers
│   ├── core/                   # Core functionality
│   ├── trading/                # Trading execution
│   ├── strategies/             # Trading strategies
│   ├── data/                   # Data management
│   ├── brokers/                # Broker integrations
│   ├── utils/                  # Utility functions
│   └── tools/                  # Helper tools
│
├── engines/                    # Trading engines
│   ├── global_trader.py        # Position manager
│   └── live_engine.py          # Live trading engine
│
├── ws/                         # WebSocket handlers
│   └── crude_websocket.py      # Main WebSocket client
│
├── mcxlib/                     # MCX market data library
├── config/                     # Configuration files
├── templates/                  # HTML templates
├── static/                     # Static assets
└── logs/                       # Log files

```

## Quick Start

### 1. Install Dependencies
```bash
cd backend
pip install -r requirements.txt
```

### 2. Configure Environment
```bash
cp .env.example .env
# Edit .env with your credentials
```

### 3. Start Server
```bash
python mcx.py
```

Server runs on: http://localhost:8000

## API Endpoints

### Paper Trading
- `GET /api/paper_trade/stats` - Trading statistics
- `GET /api/paper_trade/orders` - Order history
- `GET /api/paper_trade/positions` - Current positions
- `POST /api/paper_trade/reset` - Reset account
- `POST /api/paper_trade/toggle` - Enable/disable trading

### System Health
- `GET /api/system_health` - System status
- `GET /api/debug/trading_state` - Debug info
- `GET /api/signals_monitor` - Signal monitoring

### Market Data
- `GET /api/ohlc/{interval}` - OHLC data
- `GET /api/market_watch` - Live market data

## Development

### Adding New Endpoints
Create router in `src/api/routes/` and register in `mcx.py`:
```python
from src.api.routes import my_router
app.include_router(my_router.router)
```

### Running Tests
```bash
pytest tests/
```

### Code Structure
- **Modular routers** for API endpoints
- **Separation of concerns** across modules
- **Type hints** for better IDE support
- **Async/await** for high performance

## Configuration

Key environment variables:
- `ANGEL_ONE_API_KEY` - Angel One API key
- `ANGEL_ONE_CLIENT_CODE` - Client code
- `ANGEL_ONE_PASSWORD` - Password
- `ANGEL_ONE_TOTP_SECRET` - TOTP secret
- `DB_HOST` - PostgreSQL host
- `REDIS_URL` - Redis connection URL

## Architecture

### Trading Flow
1. **WebSocket** receives market data ticks
2. **Strategy** analyzes and generates signals
3. **Signal Executor** validates and routes signals
4. **Trading Engine** executes orders (live/paper)
5. **Position Manager** tracks active positions

### Data Flow
1. **SmartAPI WebSocket** → Market data
2. **Redis Tick Buffer** → Ultra-fast caching
3. **QuestDB** → Time-series storage
4. **PostgreSQL** → Persistent storage

## Performance

- **Redis caching** for microsecond latency
- **Async batch processing** for high throughput
- **WebSocket** for real-time updates
- **Numba JIT compilation** for indicators

## Monitoring

- Health checks at `/api/system_health`
- Logs in `logs/` directory
- Real-time metrics via WebSocket

## Support

See main project documentation in `/docs`
