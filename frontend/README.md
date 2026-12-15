# 🚀 QuantAlgo Frontend - Modern React Trading Dashboard

Professional trading interface built with **React + Vite + TailwindCSS + TradingView Charts**

## 🎯 Features

- ⚡ **Lightning-fast** Vite dev server (< 1s startup)
- 📊 **TradingView charts** with 60 FPS performance
- 🔄 **Real-time WebSocket** updates (sub-10ms latency)
- 📱 **Mobile-first responsive** design
- 🌙 **Dark mode** optimized for trading
- 🎨 **Tailwind CSS** for rapid UI development
- 🧠 **Zustand** for lightweight state management

## 📦 Installation

### Prerequisites
- Node.js 18+ (LTS recommended)
- npm or yarn

### Quick Start

```bash
# 1. Navigate to frontend directory
cd frontend

# 2. Install dependencies
npm install

# 3. Start development server
npm run dev

# 4. Open browser to http://localhost:5173
```

The app will hot-reload when you make changes!

## 🏗️ Project Structure

```
frontend/
├── src/
│   ├── components/
│   │   ├── charts/
│   │   │   └── CandlestickChart.jsx  ← TradingView chart
│   │   └── layout/
│   │       └── Layout.jsx
│   ├── hooks/
│   │   ├── useWebSocket.js     ← Real-time connection
│   │   ├── useLivePrice.js     ← Live price updates
│   │   └── useOrderBook.js
│   ├── stores/
│   │   ├── marketStore.js      ← Tick data, OHLC
│   │   ├── positionStore.js    ← Positions, P&L
│   │   └── strategyStore.js    ← Strategy params, signals
│   ├── pages/
│   │   ├── Dashboard.jsx
│   │   ├── OptionChain.jsx
│   │   ├── Trading.jsx
│   │   └── Performance.jsx
│   ├── utils/
│   │   └── env.js              ← Centralised API/WebSocket URL helpers
│   └── App.jsx
├── package.json
├── vite.config.js
├── tailwind.config.js
└── README.md
```

## 🔌 Backend Connection

The frontend connects to your FastAPI backend at `http://localhost:8000`

**Vite Proxy Configuration (dev server):**
- API calls: `/api/*` → `http://localhost:8000/*`
- WebSocket: `/ws` → `ws://localhost:8000/ws`
- Socket.IO: `/socket.io` → `http://localhost:8000/socket.io`

The React code now resolves endpoints through `src/utils/env.js`, so set the environment variables below when deploying without the Vite proxy.

## 🛠️ Development

```bash
# Start dev server (with hot reload)
npm run dev

# Build for production
npm run build

# Preview production build
npm run preview

# Run linter
npm run lint
```

## 📊 Key Components

### 1. **CandlestickChart**
Professional TradingView-style chart with:
- 60 FPS rendering
- Volume histogram
- Zoom & pan
- Crosshair with price/time

### 2. **WebSocket Hooks**
Real-time data streaming:
```javascript
const { isConnected, lastMessage } = useWebSocket('ws://localhost:8000/ws')
const { prices, getPrice } = useLivePrice(['CRUDEOIL'])
```

### 3. **Zustand Stores**
Lightweight state management:
```javascript
const totalPnL = usePositionStore((state) => state.totalPnL)
const updateTick = useMarketStore((state) => state.updateTick)
```

## 🎨 Styling

**Tailwind CSS** with custom trading theme:
- Profit green: `text-profit`, `bg-profit`
- Loss red: `text-loss`, `bg-loss`
- Dark theme: `bg-dark-bg`, `text-dark-text`
- Custom components: `card`, `badge`, `btn`

## 🔥 Performance

- **Dev server**: < 1s startup
- **HMR**: < 50ms hot updates
- **Build size**: ~150KB gzipped
- **Chart FPS**: 60 FPS with 100k+ candles

## 📱 Responsive Design

- **Desktop**: Full multi-column layout
- **Tablet**: Responsive grid
- **Mobile**: Single column, optimized

## 🚀 Production Deployment

```bash
# Build for production
npm run build

# Output directory: dist/
# Serve with: nginx, Cloudflare Pages, Vercel, Netlify
```

## 🔧 Environment Variables

Copy `.env.example` to `.env` in `frontend/` and adjust if you are not using the Vite proxy:

```env
VITE_API_URL=http://localhost:8000
VITE_WS_URL=ws://localhost:8000
```

## 📚 Tech Stack

| Library | Version | Purpose |
|---------|---------|---------|
| React | 18.2 | UI framework |
| Vite | 5.0 | Build tool |
| TailwindCSS | 3.3 | Styling |
| lightweight-charts | 4.1 | TradingView charts |
| Zustand | 4.4 | State management |
| React Router | 6.20 | Routing |
| axios | 1.6 | HTTP client |
| react-hot-toast | 2.4 | Notifications |

## 🎯 Next Steps

1. ✅ **Install dependencies**: `npm install`
2. ✅ **Start dev server**: `npm run dev`
3. 🔨 **Build components**: Add widgets & pages
4. 🎨 **Customize theme**: Edit `tailwind.config.js`
5. 🚀 **Deploy**: Build & deploy to production

## 📖 Documentation

- [React Docs](https://react.dev/)
- [Vite Guide](https://vitejs.dev/guide/)
- [TailwindCSS](https://tailwindcss.com/docs)
- [TradingView Charts](https://tradingview.github.io/lightweight-charts/)
- [Zustand](https://github.com/pmndrs/zustand)

## 🐛 Troubleshooting

**Backend not connecting?**
- Ensure FastAPI is running on port 8000
- Check CORS is enabled in `mcx.py`
- Verify proxy settings in `vite.config.js`

**Charts not rendering?**
- Check console for errors
- Ensure data format matches lightweight-charts API
- Verify chart container has height

**Hot reload not working?**
- Restart dev server: `npm run dev`
- Clear browser cache
- Check file permissions

---

**Built with ❤️ for high-performance trading**
