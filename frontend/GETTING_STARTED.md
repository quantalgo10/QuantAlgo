# 🚀 Quick Start Guide - React Frontend Setup

## 📦 Step 1: Install Node.js

**Download Node.js LTS (v20.x recommended):**
https://nodejs.org/

**Verify installation:**
```powershell
node --version  # Should show v20.x.x
npm --version   # Should show 10.x.x
```

## ⚡ Step 2: Install Dependencies

```powershell
# Navigate to frontend directory
cd D:\QuantAlgo_CrudeOil-FastUvi\frontend

# Install all dependencies (takes 2-3 minutes)
npm install
```

This will install:
- React 18.2
- Vite 5.0
- TailwindCSS 3.3
- TradingView Lightweight Charts 4.1
- Zustand 4.4
- And 20+ other packages

## 🔥 Step 3: Start Development Server

```powershell
# Start Vite dev server (hot reload enabled)
npm run dev
```

Expected output:
```
  VITE v5.0.8  ready in 234 ms

  ➜  Local:   http://localhost:5173/
  ➜  Network: use --host to expose
  ➜  press h + enter to show help
```

## 🌐 Step 4: Open in Browser

Visit: **http://localhost:5173**

You should see the modern dark-themed trading dashboard!

## 🔌 Step 5: Ensure Backend is Running

In another terminal:
```powershell
# Start FastAPI backend (must be running!)
python -m uvicorn mcx:socket_app --host 0.0.0.0 --port 8000 --reload
```

## ✅ Verify Everything Works

1. **Frontend**: http://localhost:5173 (React dashboard)
2. **Backend**: http://localhost:8000/docs (FastAPI docs)
3. **WebSocket**: Should auto-connect (green dot in header)

## 🎨 Development Workflow

### Frontend Changes (Hot Reload)
1. Edit any `.jsx` file in `src/`
2. Save file
3. Browser auto-updates in < 50ms

### Backend Changes
1. Edit `mcx.py`
2. Uvicorn auto-reloads
3. Frontend reconnects automatically

## 📊 Available Scripts

```powershell
# Development server (hot reload)
npm run dev

# Production build
npm run build

# Preview production build
npm run preview

# Lint code
npm run lint
```

## 🏗️ Build for Production

```powershell
# Create optimized build
npm run build

# Output: frontend/dist/
# Deploy to: Vercel, Netlify, Cloudflare Pages, S3
```

## 🔧 Troubleshooting

### "npm not found"
- Install Node.js from https://nodejs.org/
- Restart PowerShell after installation

### "Cannot find module"
- Run `npm install` again
- Delete `node_modules` and `package-lock.json`, then `npm install`

### "Port 5173 already in use"
- Stop other Vite servers
- Or change port in `vite.config.js`

### "Backend not connecting"
- Ensure FastAPI is running on port 8000
- Check `http://localhost:8000/docs` loads
- CORS is already configured in `mcx.py`

### "Chart not rendering"
- Check browser console for errors
- Verify data format in Network tab
- Ensure `lightweight-charts` installed

## 🎯 Next Steps

1. ✅ Install Node.js
2. ✅ Run `npm install`
3. ✅ Start dev server: `npm run dev`
4. 🔨 Build out components (widgets, charts)
5. 🎨 Customize theme colors
6. 🚀 Deploy to production

## 📚 Helpful Resources

- **Vite Docs**: https://vitejs.dev/
- **React Docs**: https://react.dev/
- **TailwindCSS**: https://tailwindcss.com/
- **Lightweight Charts**: https://tradingview.github.io/lightweight-charts/

## 🚀 Performance Tips

- Use `useMemo` for expensive calculations
- Use `useCallback` for event handlers
- Debounce WebSocket updates if needed
- Use `React.memo` for chart components
- Keep state updates minimal

---

**Ready to build the future of trading UIs!** 🎯📈

Need help? Check the main README.md or console logs!
