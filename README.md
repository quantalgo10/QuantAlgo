# QuantAlgo

**Automated options trading brain** for Indian markets — real-time data, signal scoring, risk gates, and paper/live execution in one stack.

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)](./backend)
[![React](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](./frontend)
[![FastAPI](https://img.shields.io/badge/FastAPI-Async-009688?logo=fastapi&logoColor=white)](./backend)
[![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)](./docker)
[![License](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

> Live app: [quantalgo.rudrapriyam.in](https://quantalgo.rudrapriyam.in) · API: [quantalgo-api.rudrapriyam.in](https://quantalgo-api.rudrapriyam.in)

---

## What it does

QuantAlgo doesn’t just chart — it **decides**:

1. **Sees** — live FUT / CE / PE / SPOT via Angel One SmartAPI + Socket.IO  
2. **Scores** — multi-factor signal score + entry quality  
3. **Gates** — trend alignment, position limits, spread/liquidity, risk caps  
4. **Acts** — paper trading by default; live path when enabled  
5. **Manages** — stop-loss, targets, trailing, flip / EOD square-off  

Built for **MCX Crude Oil** and **NFO Nifty** options workflows.

---

## Stack

| Layer | Tech |
|-------|------|
| Frontend | React 18 · Vite · Tailwind · Lightweight Charts |
| Backend | FastAPI · Socket.IO · Python |
| Data | PostgreSQL · Redis · QuestDB |
| Broker | Angel One SmartAPI |
| Ops | Docker Compose · Prometheus · Grafana · Cloudflare |

---

## Repo layout

```
QuantAlgo/
├── backend/          # FastAPI app, strategy engine, WS handlers
├── frontend/         # Trading dashboard (React)
├── docker/           # VPS / local Compose + monitoring
├── scripts/          # Backup, deploy, health, tooling
├── docs/             # Architecture, runbooks, research
└── requirements.txt
```

---

## Quick start (dev)

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env   # or configure app/.env
uvicorn mcx:socket_app --host 0.0.0.0 --port 8000 --reload

# Frontend
cd frontend
npm install
npm run dev
```

**VPS / production:** see `docker/docker-compose.vps.yml` and `docs/`.

---

## Features

- Live candlestick charts (multi-timeframe) with IST session awareness  
- Signal journey / filter audit (why a trade fired or blocked)  
- Paper trade book + analytics (P&amp;L, exits, drawdown)  
- Strategy config UI (risk, thresholds, instruments)  
- Admin error tracker &amp; system health  
- Instrument fence (clean chart/state on ATM / symbol change)  
- GitHub backup script (`scripts/backup_to_github.ps1`)

---

## Safety

- Default mode: **paper trading** (`FEATURE_LIVE_TRADING=false`)  
- Never commit `.env` or broker secrets  
- Dual-login on Angel (local + VPS) can break sessions — one primary IP per app  

---

## Docs

| Doc | Topic |
|-----|--------|
| [docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md) | System design |
| [docs/PAPER_TO_LIVE_CHECKLIST.md](./docs/PAPER_TO_LIVE_CHECKLIST.md) | Go-live gates |
| [docs/INSTRUMENT_FENCE.md](./docs/INSTRUMENT_FENCE.md) | Chart / ATM safety |
| [docs/NORTH_STAR_CHECKLIST.md](./docs/NORTH_STAR_CHECKLIST.md) | Product north star |

---

## Disclaimer

This software is for **research and paper trading**. Options trading involves substantial risk of loss. Use live trading only after your own validation. Not financial advice.

---

## License

[MIT](./LICENSE) © QuantAlgo
