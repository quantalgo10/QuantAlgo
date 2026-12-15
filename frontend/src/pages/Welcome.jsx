import { useState, useEffect, useMemo } from 'react'
import { useNavigate } from 'react-router-dom'
import { TrendingUp, Zap, Play, BarChart3, Activity, Lock, Shield, ChevronRight, AlertTriangle, LogOut } from 'lucide-react'
import toast from 'react-hot-toast'
import { buildApiUrl } from '../utils/env'
import { useAuth } from '../contexts/AuthContext'

// Icons mapping for exchanges
const EXCHANGE_ICONS = {
  NSE: TrendingUp,
  NFO: TrendingUp,
  MCX: Zap,
  BSE: BarChart3,
  BFO: BarChart3,
}

// Emoji icons for instruments
const INSTRUMENT_ICONS = {
  NIFTY: '🇮🇳',
  BANKNIFTY: '🏦',
  FINNIFTY: '💰',
  MIDCPNIFTY: '📊',
  SENSEX: '🐂',
  BANKEX: '🏛️',
  CRUDEOIL: '🛢️',
  NATURALGAS: '🔥',
  GOLD: '🪙',
  SILVER: '🥈',
  CRUDEOILM: '🛢️',
}

import { useSessionStore } from '../stores/sessionStore'
import { useTradingModeStore } from '../stores/tradingModeStore'

export default function Welcome() {
  const navigate = useNavigate()
  const { user, logout, sessionId } = useAuth()
  const API_KEY = import.meta.env?.VITE_BACKEND_API_KEY || import.meta.env?.VITE_API_KEY || ''
  const sessionAuthHeaders = () => ({
    'Content-Type': 'application/json',
    ...(sessionId ? { 'X-Session-Id': sessionId } : {}),
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  })

  // Use global session store - subscribe to active state changes
  const sessionActive = useSessionStore(state => state.active)
  const sessionInstrument = useSessionStore(state => state.instrument)
  const sessionExchange = useSessionStore(state => state.exchange)
  const sessionStartedAt = useSessionStore(state => state.startedAt)

  const existingSession = sessionActive ? {
    active: sessionActive,
    instrument: sessionInstrument,
    exchange: sessionExchange,
    startedAt: sessionStartedAt
  } : null

  // 🎯 Use global trading mode store (single source of truth)
  const tradingMode = useTradingModeStore(state => state.mode)
  const setTradingMode = useTradingModeStore(state => state.setMode)
  const modeLoading = useTradingModeStore(state => state.loading)

  // Local state for mode selection (don't commit to backend until session starts)
  const [localMode, setLocalMode] = useState(tradingMode)
  const syncTradingMode = useTradingModeStore(state => state.syncFromBackend)
  const modeSynced = useTradingModeStore(state => state.synced)

  // Setup state
  const [selectedMarket, setSelectedMarket] = useState('MCX')
  const [selectedAsset, setSelectedAsset] = useState('CRUDEOIL')
  const [selectedExpiry, setSelectedExpiry] = useState('current')
  const [loading, setLoading] = useState(false)
  const [marketsConfig, setMarketsConfig] = useState(null)
  const [configLoading, setConfigLoading] = useState(true)

  // Session stopping state
  const [stoppingSession, setStoppingSession] = useState(false)

  // Live mode confirmation modal
  const [showLiveConfirm, setShowLiveConfirm] = useState(false)

  // Ops resume offer after backend restart (GET /api/session/last)
  const [lastSessionOffer, setLastSessionOffer] = useState(null)
  const [resumingLast, setResumingLast] = useState(false)

  // Fetch instrument configuration
  // Note: Session state is managed globally via sessionStore (synced in App.jsx)
  useEffect(() => {
    const fetchConfig = async () => {
      setConfigLoading(true)
      try {
        // 🎯 Session is already synced in App.jsx - no need to fetch here
        // Just read from the global store if needed

        // Fetch instruments config
        const configRes = await fetch(buildApiUrl('/api/admin/config/exchanges'))
        if (configRes.ok) {
          const configData = await configRes.json()
          setMarketsConfig(configData.exchanges || [])
        }

        // Offer resume of last session after backend restart (endpoint may be new)
        try {
          const lastRes = await fetch(buildApiUrl('/api/session/last'), {
            headers: sessionAuthHeaders(),
          })
          if (lastRes.ok) {
            const lastData = await lastRes.json()
            if (lastData?.offer_resume && lastData?.instrument) {
              setLastSessionOffer({
                instrument: lastData.instrument,
                exchange: lastData.exchange || 'MCX',
              })
            }
          }
        } catch (e) {
          // Endpoint may not exist yet — ignore
        }

        // 🎯 Sync trading mode from backend via Zustand store
        if (!modeSynced) {
          await syncTradingMode()
        }
      } catch (err) {
        console.warn('Failed to fetch config:', err)
      } finally {
        setConfigLoading(false)
      }
    }
    fetchConfig()
  }, [])

  // Transform API config to UI-friendly format
  const markets = useMemo(() => {
    if (!marketsConfig) {
      // Fallback to static config if API fails
      return {
        MCX: {
          id: 'MCX',
          name: 'MCX',
          fullName: 'Multi Commodity Exchange',
          icon: Zap,
          assets: [
            { id: 'CRUDEOIL', name: 'Crude Oil', icon: '🛢️', status: 'active', lotSize: 100 },
            { id: 'NATURALGAS', name: 'Natural Gas', icon: '🔥', status: 'active', lotSize: 1250 },
          ]
        },
        NFO: {
          id: 'NFO',
          name: 'NSE',
          fullName: 'National Stock Exchange',
          icon: TrendingUp,
          assets: [
            { id: 'NIFTY', name: 'Nifty 50', icon: '🇮🇳', status: 'active', lotSize: 75 },
            { id: 'BANKNIFTY', name: 'Bank Nifty', icon: '🏦', status: 'active', lotSize: 15 },
          ]
        }
      }
    }

    // Transform API response to UI format
    const result = {}
    marketsConfig.forEach(exchange => {
      result[exchange.code] = {
        id: exchange.code,
        name: exchange.code === 'NFO' ? 'NSE' : (exchange.code === 'BFO' ? 'BSE' : exchange.code),
        fullName: exchange.name,
        icon: EXCHANGE_ICONS[exchange.code] || Activity,
        assets: exchange.instruments.map(inst => ({
          id: inst.id,
          name: inst.name,
          icon: INSTRUMENT_ICONS[inst.id] || '📈',
          status: inst.enabled ? 'active' : 'coming_soon',
          lotSize: inst.lot_size
        }))
      }
    })
    return result
  }, [marketsConfig])

  const handleAssetSelect = (asset) => {
    if (asset.status === 'coming_soon') {
      toast(`${asset.name} - Coming Soon`, { icon: '🚧' })
      return
    }
    setSelectedAsset(asset.id)
  }

  // Handle mode change with confirmation for Live
  const handleModeChange = (mode) => {
    if (mode === 'live') {
      setShowLiveConfirm(true)
    } else {
      setLocalMode('paper')
    }
  }

  const confirmLiveMode = () => {
    setShowLiveConfirm(false)
    setLocalMode('live')
  }

  // Resume existing (already-active) session
  const handleResumeSession = () => {
    if (existingSession) {
      toast.success(`Resuming ${existingSession.instrument} on ${existingSession.exchange}`)
      navigate('/dashboard')
    }
  }

  // Start last session after backend restart (offer_resume from /api/session/last)
  const handleResumeLastSession = async () => {
    if (!lastSessionOffer?.instrument) return
    setResumingLast(true)
    try {
      const sessionResponse = await fetch(buildApiUrl('/api/session/start'), {
        method: 'POST',
        headers: sessionAuthHeaders(),
        body: JSON.stringify({
          exchange: lastSessionOffer.exchange,
          instrument: lastSessionOffer.instrument,
        }),
      })
      const sessionData = await sessionResponse.json()
      if (!sessionData.success && sessionResponse.status !== 200) {
        throw new Error(sessionData.error || 'Failed to resume session')
      }
      setLastSessionOffer(null)
      toast.success(`Resumed ${lastSessionOffer.instrument} on ${lastSessionOffer.exchange}`)
      navigate('/dashboard')
    } catch (err) {
      toast.error(err.message || 'Failed to resume last session')
    } finally {
      setResumingLast(false)
    }
  }

  // Stop existing session to start fresh
  const handleStopSession = async () => {
    setStoppingSession(true)
    try {
      const callStop = (body) => fetch(buildApiUrl('/api/session/stop'), {
        method: 'POST',
        headers: sessionAuthHeaders(),
        body: JSON.stringify(body)
      })

      let res = await callStop({})

      // Backend refuses to orphan open positions (409) - offer safe square-off first
      if (res.status === 409) {
        const detail = await res.json().catch(() => ({}))
        const open = detail.open_positions || []
        const list = open.map((p) => `${p.symbol}${p.qty ? ` x${p.qty}` : ''}`).join(', ')
        const ok = window.confirm(
          `Open position(s): ${list || 'unknown'}\n\n` +
          'Stopping now would disable stop-loss/target monitoring.\n' +
          'Square off all positions first, then stop the session?'
        )
        if (!ok) {
          toast.error('Session NOT stopped - open positions remain')
          return
        }
        res = await callStop({ square_off_first: true })
        if (res.status === 409) {
          const d2 = await res.json().catch(() => ({}))
          const open2 = d2.open_positions || []
          const importedGhost = open2.length > 0 && open2.every((p) =>
            String(p.symbol || '').includes('IMPORTED') || p.source === 'live'
          )
          // Angel/web already flat but engine still holds BROKER_SYNC ghost → allow force stop
          const forceOk = window.confirm(
            (d2.error || 'Square-off did not fully close all positions.') +
            '\n\nIf you already closed these on Angel/broker, Force Stop the session now?\n' +
            '(This clears QuantAlgo tracking only — it will not place new broker orders.)'
          )
          if (!forceOk) {
            throw new Error(d2.error || 'Square-off incomplete - session not stopped')
          }
          res = await callStop({ force: true, reason: importedGhost ? 'force_clear_imported_ghost' : 'force_stop_after_square_off_incomplete' })
          if (!res.ok) {
            const d3 = await res.json().catch(() => ({}))
            throw new Error(d3.error || 'Force stop failed')
          }
        }
      }

      if (res.ok) {
        useSessionStore.getState().logout() // Clear global store
        toast.success('Session stopped. Select a new instrument.')
      } else {
        throw new Error('Failed to stop session')
      }
    } catch (err) {
      toast.error(err.message || 'Failed to stop session')
    } finally {
      setStoppingSession(false)
    }
  }

  const handleStartTrading = async () => {
    setLoading(true)

    try {
      // 1. Start trading session first (initializes backend engine/socket)
      const sessionResponse = await fetch(buildApiUrl('/api/session/start'), {
        method: 'POST',
        headers: sessionAuthHeaders(),
        body: JSON.stringify({
          exchange: selectedMarket,
          instrument: selectedAsset
        })
      })

      const sessionData = await sessionResponse.json()

      if (!sessionData.success && sessionResponse.status !== 200) {
        throw new Error(sessionData.error || 'Failed to start trading session')
      }

      // 2. NOW apply the selected trading mode (requires active socket)
      // Only call if different from default/current to avoid redundant calls
      if (localMode !== tradingMode) {
        let attempts = 0
        let success = false
        while (attempts < 3 && !success) {
          success = await setTradingMode(localMode, { showToast: false })
          if (!success) {
            console.log(`Mode switch attempt ${attempts + 1} failed, retrying...`)
            await new Promise(r => setTimeout(r, 1000))
            attempts++
          }
        }

        if (!success && localMode === 'live') {
          toast.error("Failed to enable Live Mode (Connection not ready). Reverting to Paper.")
          setLocalMode('paper')
        }
      }

      // Store selected preferences locally for future use
      localStorage.setItem('qa_market', selectedMarket)
      localStorage.setItem('qa_asset', selectedAsset)
      localStorage.setItem('qa_expiry', selectedExpiry)

      // Show session details in toast
      if (sessionData.session) {
        const { atm_strike, expiry, futures } = sessionData.session
        toast.success(
          `Trading ${selectedAsset} on ${selectedMarket}\nATM: ${atm_strike} | Expiry: ${expiry}`,
          { duration: 4000 }
        )
      } else {
        toast.success(`${localMode === 'paper' ? 'Paper' : 'Live'} trading activated`)
      }

      navigate('/dashboard')

    } catch (err) {
      console.error('Session start error:', err)
      toast.error(err.message || 'Failed to start session')
      setLoading(false)
    }
  }

  return (
    <div className="relative min-h-screen flex items-center justify-center p-4 overflow-hidden">
      {/* Dynamic Background Elements */}
      <div className="absolute top-0 left-0 w-full h-full overflow-hidden pointer-events-none z-0">
        <div className="absolute top-[-10%] left-[-10%] w-[40%] h-[40%] bg-primary/20 rounded-full blur-[120px] animate-pulse-slow" />
        <div className="absolute bottom-[-10%] right-[-10%] w-[40%] h-[40%] bg-secondary/20 rounded-full blur-[120px] animate-pulse-slow delay-1000" />
      </div>

      {/* Live Mode Confirmation Modal */}
      {showLiveConfirm && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="glass-panel border-loss/50 rounded-2xl p-6 max-w-md w-full shadow-glow-loss">
            <div className="flex items-center gap-3 mb-4">
              <div className="p-3 bg-loss/20 rounded-xl">
                <AlertTriangle className="w-6 h-6 text-loss" />
              </div>
              <h3 className="text-xl font-bold text-white">Enable Live Trading?</h3>
            </div>
            <p className="text-dark-muted mb-6">
              You are about to enable <span className="text-loss font-semibold">LIVE TRADING MODE</span>.
              This will execute real orders with real money. Make sure you understand the risks involved.
            </p>
            <div className="bg-loss/10 border border-loss/30 rounded-lg p-4 mb-6">
              <ul className="text-sm text-gray-300 space-y-2">
                <li>• Real money will be used for trades</li>
                <li>• Orders will be placed on Angel One</li>
                <li>• Losses are real and irreversible</li>
              </ul>
            </div>
            <div className="flex gap-3">
              <button
                onClick={() => setShowLiveConfirm(false)}
                className="flex-1 py-3 rounded-xl bg-dark-surface border border-dark-border text-gray-300 font-semibold hover:bg-dark-border transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={confirmLiveMode}
                className="flex-1 py-3 rounded-xl bg-loss text-white font-semibold hover:bg-loss-dark shadow-lg shadow-loss/20 transition-colors"
              >
                I Understand, Enable
              </button>
            </div>
          </div>
        </div>
      )}

      <main className="relative z-10 w-full max-w-6xl">
        <section className="glass-panel rounded-[32px] p-8 md:p-10 lg:p-12 animate-fade-in">
          {/* Header with User Welcome */}
          <div className="text-center mb-10">
            <div className="inline-flex items-center justify-center mb-6 animate-float">
              <img src="/QA_Logo_PNG.png" alt="QuantAlgo" className="h-24 w-auto drop-shadow-[0_0_15px_rgba(124,58,237,0.5)]" />
            </div>
            <h1 className="text-4xl font-bold tracking-tight mb-2 drop-shadow-[0_0_25px_rgba(139,92,246,0.5)]">
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-cyan-400 to-blue-500">QUANT</span>
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-violet-500 to-fuchsia-500">ALGO</span>
            </h1>
            <p className="text-sm font-medium tracking-[0.3em] text-dark-muted uppercase mb-6">Strategy • Signals • Execution</p>

            <div className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-dark-surface/50 border border-dark-border/50 backdrop-blur-md">
              <span className="text-dark-muted">Welcome back,</span>
              <span className="text-primary font-semibold">{user?.name || user?.username || 'Trader'}</span>
              <span className="animate-pulse">👋</span>
              <button
                onClick={logout}
                className="ml-2 p-1 hover:bg-white/10 rounded-full text-dark-muted hover:text-loss transition-colors"
                title="Sign Out"
              >
                <LogOut className="w-4 h-4" />
              </button>
            </div>

            {/* Existing Session Banner */}
            {existingSession && (
              <div className="mt-6 p-4 rounded-2xl bg-profit/10 border border-profit/30 backdrop-blur-sm">
                <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="p-2 bg-profit/20 rounded-lg">
                      <Activity className="w-5 h-5 text-profit" />
                    </div>
                    <div className="text-left">
                      <p className="text-sm text-profit font-semibold">Active Session Found</p>
                      <p className="text-xs text-dark-muted">
                        {existingSession.instrument} on {existingSession.exchange} • Started {existingSession.startedAt ? new Date(existingSession.startedAt).toLocaleTimeString() : 'earlier'}
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={handleStopSession}
                      disabled={stoppingSession}
                      className="px-4 py-2 rounded-lg bg-dark-surface border border-dark-border text-dark-muted hover:text-white hover:border-loss/50 transition-colors text-sm font-medium"
                    >
                      {stoppingSession ? 'Stopping...' : 'Stop & Start Fresh'}
                    </button>
                    <button
                      onClick={handleResumeSession}
                      className="px-4 py-2 rounded-lg bg-profit text-white font-semibold text-sm hover:bg-profit/80 transition-colors shadow-lg shadow-profit/20"
                    >
                      Resume Session →
                    </button>
                  </div>
                </div>
              </div>
            )}

            {/* Last session resume offer (backend restart / no active session) */}
            {!existingSession && lastSessionOffer && (
              <div className="mt-6 p-4 rounded-2xl bg-cyan-400/10 border border-cyan-400/30 backdrop-blur-sm">
                <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
                  <div className="flex items-center gap-3">
                    <div className="p-2 bg-cyan-400/20 rounded-lg">
                      <Play className="w-5 h-5 text-cyan-400" />
                    </div>
                    <div className="text-left">
                      <p className="text-sm text-cyan-400 font-semibold">
                        Resume {lastSessionOffer.instrument}?
                      </p>
                      <p className="text-xs text-dark-muted">
                        Last session on {lastSessionOffer.exchange} — start it again after backend restart
                      </p>
                    </div>
                  </div>
                  <div className="flex gap-2">
                    <button
                      onClick={() => setLastSessionOffer(null)}
                      className="px-4 py-2 rounded-lg bg-dark-surface border border-dark-border text-dark-muted hover:text-white transition-colors text-sm font-medium"
                    >
                      Dismiss
                    </button>
                    <button
                      onClick={handleResumeLastSession}
                      disabled={resumingLast}
                      className="px-4 py-2 rounded-lg bg-cyan-400 text-dark-bg font-semibold text-sm hover:bg-cyan-300 transition-colors shadow-lg shadow-cyan-400/20 disabled:opacity-50"
                    >
                      {resumingLast ? 'Starting…' : `Resume ${lastSessionOffer.instrument} →`}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Main Card */}
          <div className="grid gap-8 lg:grid-cols-[280px_1fr]">
            {/* Sidebar: Market Selection */}
            <aside className="space-y-4">
              <p className="text-xs font-bold uppercase tracking-wider text-dark-muted ml-1">
                Select Market
              </p>
              <div className="space-y-3">
                {Object.values(markets).map((market) => {
                  const Icon = market.icon
                  const isSelected = selectedMarket === market.id
                  return (
                    <button
                      key={market.id}
                      onClick={() => setSelectedMarket(market.id)}
                      className={`w-full flex items-center gap-4 rounded-xl border px-4 py-4 text-left transition-all duration-300 group ${isSelected
                        ? 'border-primary/50 bg-primary/10 text-white shadow-glow-primary'
                        : 'border-transparent bg-dark-surface/50 text-dark-muted hover:bg-dark-surface hover:text-white'
                        }`}
                    >
                      <div className={`p-2 rounded-lg ${isSelected ? 'bg-primary/20 text-primary' : 'bg-dark-bg text-dark-muted group-hover:text-white'} transition-colors`}>
                        <Icon className="h-5 w-5" />
                      </div>
                      <div>
                        <p className={`font-semibold text-sm ${isSelected ? 'text-white' : 'text-gray-400 group-hover:text-white'}`}>{market.name}</p>
                        <p className="text-[10px] text-dark-muted">{market.fullName}</p>
                      </div>
                      {isSelected && <ChevronRight className="ml-auto h-4 w-4 text-primary animate-pulse" />}
                    </button>
                  )
                })}
              </div>
            </aside>

            {/* Main Content */}
            <div className="bg-dark-surface/30 rounded-3xl border border-dark-border p-6 lg:p-8 backdrop-blur-sm">
              <div className="space-y-8">
                {/* Asset Selection */}
                <div>
                  <h3 className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-dark-muted mb-4">
                    <Activity className="h-4 w-4 text-secondary" /> Available Assets
                  </h3>
                  <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
                    {markets[selectedMarket].assets.map((asset) => {
                      const isSelected = selectedAsset === asset.id && asset.status === 'active'
                      const isDisabled = asset.status !== 'active'
                      return (
                        <button
                          key={asset.id}
                          onClick={() => handleAssetSelect(asset)}
                          disabled={isDisabled}
                          className={`relative rounded-2xl border px-4 py-5 text-left transition-all duration-300 ${isSelected
                            ? 'bg-secondary/10 border-secondary/50 text-white shadow-glow-secondary scale-[1.02]'
                            : isDisabled
                              ? 'border-dark-border/30 bg-dark-bg/30 text-dark-muted/50 cursor-not-allowed'
                              : 'border-dark-border bg-dark-surface text-dark-muted hover:border-dark-border/80 hover:text-white hover:bg-dark-surface/80'
                            }`}
                        >
                          <div className="text-3xl mb-3 filter drop-shadow-lg">{asset.icon}</div>
                          <p className="font-semibold text-sm">{asset.name}</p>
                          {asset.status === 'active' && (
                            <p className="text-[11px] text-dark-muted mt-1">Lot: {asset.lotSize}</p>
                          )}
                          {isDisabled && (
                            <div className="absolute inset-0 flex items-center justify-center rounded-2xl bg-dark-bg/60 backdrop-blur-[1px]">
                              <span className="flex items-center gap-1 text-[10px] font-bold text-dark-muted border border-dark-border/50 bg-dark-surface/80 rounded-full px-2 py-1">
                                <Lock className="h-3 w-3" /> SOON
                              </span>
                            </div>
                          )}
                        </button>
                      )
                    })}
                  </div>
                </div>

                {/* Configuration */}
                <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                  <div className="bg-dark-bg/50 rounded-2xl border border-dark-border p-5">
                    <h3 className="mb-4 text-xs font-bold uppercase tracking-wider text-dark-muted flex items-center gap-2">
                      <Shield className="h-4 w-4 text-primary" /> Trading Mode
                    </h3>
                    <div className="flex rounded-xl bg-dark-surface p-1.5 border border-dark-border">
                      <button
                        onClick={() => handleModeChange('paper')}
                        disabled={modeLoading}
                        className={`flex-1 rounded-lg py-2.5 text-sm font-semibold transition-all duration-300 ${localMode === 'paper'
                          ? 'bg-primary/10 text-primary shadow-sm'
                          : 'text-dark-muted hover:text-white'
                          } ${modeLoading ? 'opacity-50 cursor-wait' : ''}`}
                      >
                        {modeLoading && localMode !== 'paper' ? '...' : 'Paper'}
                      </button>
                      <button
                        onClick={() => handleModeChange('live')}
                        disabled={modeLoading}
                        className={`flex-1 rounded-lg py-2.5 text-sm font-semibold transition-all duration-300 ${localMode === 'live'
                          ? 'bg-loss/10 text-loss shadow-sm'
                          : 'text-dark-muted hover:text-white'
                          } ${modeLoading ? 'opacity-50 cursor-wait' : ''}`}
                      >
                        {modeLoading && localMode !== 'live' ? '...' : 'Live'}
                      </button>
                    </div>
                  </div>

                  <div className="bg-dark-bg/50 rounded-2xl border border-dark-border p-5">
                    <h3 className="mb-4 text-xs font-bold uppercase tracking-wider text-dark-muted flex items-center gap-2">
                      <BarChart3 className="h-4 w-4 text-warning" /> Contract Expiry
                    </h3>
                    <div className="flex rounded-xl bg-dark-surface p-1.5 border border-dark-border">
                      <button
                        onClick={() => setSelectedExpiry('current')}
                        className={`flex-1 rounded-lg py-2.5 text-sm font-semibold transition-all duration-300 ${selectedExpiry === 'current'
                          ? 'bg-warning/10 text-warning shadow-sm'
                          : 'text-dark-muted hover:text-white'
                          }`}
                      >
                        Current
                      </button>
                      <button
                        onClick={() => setSelectedExpiry('next')}
                        className={`flex-1 rounded-lg py-2.5 text-sm font-semibold transition-all duration-300 ${selectedExpiry === 'next'
                          ? 'bg-warning/10 text-warning shadow-sm'
                          : 'text-dark-muted hover:text-white'
                          }`}
                      >
                        Next
                      </button>
                    </div>
                  </div>
                </div>

                {/* Launch Button */}
                <div className="pt-4">
                  <button
                    onClick={handleStartTrading}
                    disabled={loading}
                    className={`w-full btn-primary py-4 text-lg rounded-2xl group ${loading ? 'opacity-70 cursor-wait' : ''}`}
                  >
                    {loading ? (
                      <>
                        <div className="h-5 w-5 rounded-full border-2 border-white/30 border-t-white animate-spin" />
                        Initializing Terminal...
                      </>
                    ) : (
                      <>
                        <Play className="h-5 w-5 fill-current group-hover:scale-110 transition-transform" />
                        Launch Terminal
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>

          {/* Footer Info */}
          <div className="mt-8 text-center">
            <p className="text-[10px] uppercase tracking-[0.3em] text-dark-muted/60">
              Powered by Angel One SmartAPI • Real-time Greeks • Low Latency Execution
            </p>
          </div>
        </section>
      </main>
    </div>
  )
}
