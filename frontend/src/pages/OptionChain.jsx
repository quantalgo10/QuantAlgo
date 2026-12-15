import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  BarChart2,
  TrendingUp,
  Zap,
  ChevronDown,
  ChevronUp,
  Activity,
  Target
} from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import ControlBar from '../components/widgets/ControlBar'
import { formatCurrency, formatNumber } from '../utils/formatters'
import { useSessionStore } from '../stores/sessionStore'
import { useOptionChainStore, selectSnapshot } from '../stores/optionChainStore'

// 📱 Mobile breakpoint
const MOBILE_BREAKPOINT = 768
const INITIAL_MOBILE_ROWS = 20

// Reusable Glass Card Component
const GlassCard = ({ children, className = '' }) => (
  <div className={`glass-card p-5 relative overflow-hidden backdrop-blur-xl bg-dark-card/40 border border-white/5 ${className}`}>
    <div className="absolute top-0 right-0 w-32 h-32 bg-white/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />
    <div className="relative z-10 h-full">{children}</div>
  </div>
)

// Enhanced Stat Box with Glow
const StatBox = ({ icon: Icon, label, value, subtext, colorClass = 'text-white', iconColor = 'text-primary', glowColor = 'primary' }) => (
  <div className={`glass-panel p-4 rounded-2xl relative overflow-hidden group hover:border-${glowColor}/30 transition-all duration-300`}>
    <div className={`absolute inset-0 bg-${glowColor}/5 opacity-0 group-hover:opacity-100 transition-opacity duration-300`} />
    <div className="relative z-10 flex items-start justify-between">
      <div>
        <div className="flex items-center gap-2 mb-2">
          <Icon size={16} className={iconColor} />
          <span className="text-xs text-dark-muted font-bold uppercase tracking-wider">{label}</span>
        </div>
        <div className={`text-2xl font-bold tracking-tight ${colorClass} drop-shadow-sm`}>{value}</div>
        {subtext && <div className="text-xs text-dark-muted mt-1 font-medium italic">{subtext}</div>}
      </div>
    </div>
  </div>
)

const CE_COLUMNS = [
  { key: 'CE OI', label: 'OI', type: 'bar', side: 'ce' },
  { key: 'CE Vol', label: 'Vol', type: 'bar', side: 'ce' },
  { key: 'CE LTP', label: 'LTP', formatter: 'currency' },
  { key: 'CE IV%', label: 'IV%' },
  { key: 'CE Δ', label: 'Δ', formatter: 'decimal' },
  { key: 'CE Γ', label: 'Γ', formatter: 'decimal' },
  { key: 'CE Vega', label: 'Vega', formatter: 'decimal' },
  { key: 'CE Θ', label: 'Θ', formatter: 'decimal' },
]

const PE_COLUMNS = [
  { key: 'PE Δ', label: 'Δ', formatter: 'decimal' },
  { key: 'PE Γ', label: 'Γ', formatter: 'decimal' },
  { key: 'PE Vega', label: 'Vega', formatter: 'decimal' },
  { key: 'PE Θ', label: 'Θ', formatter: 'decimal' },
  { key: 'PE IV%', label: 'IV%' },
  { key: 'PE LTP', label: 'LTP', formatter: 'currency' },
  { key: 'PE Vol', label: 'Vol', type: 'bar', side: 'pe' },
  { key: 'PE OI', label: 'OI', type: 'bar', side: 'pe' },
]

const BUFFER_SIZE = 10
const REFRESH_SECONDS_MCX = 8      // MCX uses 8 second polling (mcxlib) - no WebSocket yet

// NSE/BSE instruments get real-time WebSocket updates (no polling needed)
const DEFAULT_LIVE_INSTRUMENTS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX', 'MIDCPNIFTY']

const formatStrike = (value) => {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return typeof value === 'string' ? value : '--'
  }
  return numeric.toFixed(0) // Always show full strike price
}

const formatDecimal = (value) => {
  const numeric = Number(value)
  if (!Number.isFinite(numeric)) {
    return typeof value === 'string' ? value : '--'
  }
  return numeric.toFixed(3)
}

const getCellDisplay = (value, formatter) => {
  switch (formatter) {
    case 'currency':
      return <span className="font-bold text-white tracking-tight">{formatCurrency(value)}</span>
    case 'number':
      return formatNumber(value)
    case 'decimal':
      return formatDecimal(value)
    default:
      return value ?? '--'
  }
}

const OptionChain = () => {
  // 🚀 Get session from global Zustand store FIRST (already synced via Socket.IO)
  const globalSession = useSessionStore()

  // 🚀 Get option chain from global store (real-time via SocketIO)
  const storeSnapshot = useOptionChainStore(selectSnapshot)
  const storeLastUpdate = useOptionChainStore((s) => s.lastUpdate)
  const setStoreSnapshot = useOptionChainStore((s) => s.setSnapshot)
  const setStoreSkeleton = useOptionChainStore((s) => s.setSkeleton)

  // Local state for fallback (when store is empty)
  const [localSnapshot, setLocalSnapshot] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [lastUpdated, setLastUpdated] = useState(null)
  const [, setTrendHistory] = useState([])
  const [sessionInfo, setSessionInfo] = useState(null)
  // 🚀 Start with false if global store already has session data (instant!)
  const [sessionLoading, setSessionLoading] = useState(!globalSession.active && !globalSession.instrument)
  const [liveInstruments, setLiveInstruments] = useState(DEFAULT_LIVE_INSTRUMENTS)

  // 🚀 WebSocket-first: Use store data (pushed via Socket.IO), REST as fallback
  // NEVER show another instrument's cached chain (e.g. NIFTY while session is CRUDEOIL)
  const sessionInstrument = (globalSession.instrument || sessionInfo?.instrument || '').toUpperCase()
  const storeInstrument = (
    storeSnapshot?.instrument || storeSnapshot?.stats?.instrument || ''
  ).toUpperCase()
  const storeMatchesSession = Boolean(
    storeSnapshot?.rows?.length > 0
    && (
      !sessionInstrument
        ? true
        : Boolean(storeInstrument) && storeInstrument === sessionInstrument
    )
  )
  const snapshot = storeMatchesSession ? storeSnapshot : localSnapshot
  const isMountedRef = useRef(true)

  // Track if we're receiving WebSocket updates
  const lastStoreUpdateRef = useRef(storeLastUpdate)
  const [isReceivingWebSocket, setIsReceivingWebSocket] = useState(false)

  // Detect WebSocket updates
  useEffect(() => {
    if (storeLastUpdate && storeLastUpdate !== lastStoreUpdateRef.current) {
      lastStoreUpdateRef.current = storeLastUpdate
      setIsReceivingWebSocket(true)
      setLastUpdated(storeLastUpdate)
      setLoading(false)
      setError(null)
    }
  }, [storeLastUpdate])

  // 🚀 Sync local state from global store on mount (instant, no API call needed)
  useEffect(() => {
    if (globalSession.active || globalSession.instrument) {
      setSessionInfo({
        active: globalSession.active,
        instrument: globalSession.instrument,
        exchange: globalSession.exchange,
        started_at: globalSession.startedAt
      })
      setSessionLoading(false)
    }
  }, [globalSession.active, globalSession.instrument, globalSession.exchange, globalSession.startedAt])

  // Drop stale chain when session instrument changes (NIFTY store must not paint over CRUDE)
  useEffect(() => {
    const next = (globalSession.instrument || '').toUpperCase()
    if (!next) return
    const prev = (useOptionChainStore.getState().instrument || '').toUpperCase()
    if (prev && prev !== next) {
      useOptionChainStore.getState().reset()
      setLocalSnapshot(null)
      setError(null)
    }
  }, [globalSession.instrument])

  // Determine if this is a WebSocket instrument (NSE/BSE) or polling instrument (MCX)
  const currentInstrument = sessionInfo?.instrument?.toUpperCase() || snapshot?.stats?.instrument?.toUpperCase() || ''
  const isLiveInstrument = liveInstruments.includes(currentInstrument)

  // MCX still needs polling countdown
  const [countdown, setCountdown] = useState(REFRESH_SECONDS_MCX)
  const countdownRef = useRef(REFRESH_SECONDS_MCX)

  // 🎯 Session is now managed by global store (synced in App.jsx)
  // Just sync local sessionInfo state from the global store for display purposes
  useEffect(() => {
    // Keep local sessionInfo in sync with global store for legacy compatibility
    if (globalSession.active || globalSession.instrument) {
      setSessionInfo({
        active: globalSession.active,
        instrument: globalSession.instrument,
        exchange: globalSession.exchange,
        started_at: globalSession.startedAt
      })
    }
  }, [globalSession.active, globalSession.instrument, globalSession.exchange, globalSession.startedAt])

  useEffect(() => {
    const fetchLiveInstruments = async () => {
      try {
        // Fetch instruments from NFO (NSE) and BFO (BSE) exchanges
        const response = await fetch(buildApiUrl('/api/admin/config/exchanges'))
        if (response.ok) {
          const data = await response.json()
          const instruments = []
          // Collect enabled instruments from NFO and BFO (index options)
          data.exchanges?.forEach(ex => {
            if (['NFO', 'BFO'].includes(ex.code)) {
              ex.instruments?.forEach(inst => {
                if (inst.enabled) {
                  instruments.push(inst.id)
                }
              })
            }
          })
          if (instruments.length > 0) {
            setLiveInstruments(instruments)
          }
        }
      } catch (err) {
        console.warn('Failed to fetch live instruments config:', err)
      }
    }

    fetchLiveInstruments()

    // Re-sync from store when tab becomes visible
    const handleVisibilityChange = () => {
      if (document.visibilityState === 'visible') {
        // Trigger a re-render by updating from store
        const storeState = useSessionStore.getState()
        if (storeState.active) {
          setSessionInfo({
            active: storeState.active,
            instrument: storeState.instrument,
            exchange: storeState.exchange,
            started_at: storeState.startedAt
          })
        }
      }
    }
    document.addEventListener('visibilitychange', handleVisibilityChange)
    return () => document.removeEventListener('visibilitychange', handleVisibilityChange)
  }, [])

  useEffect(() => {
    isMountedRef.current = true
    return () => {
      isMountedRef.current = false
    }
  }, [])

  // 🚀 Check if session is active - MUST be defined before useEffects that use it
  const isSessionActive = useMemo(() => {
    return sessionInfo?.active === true
  }, [sessionInfo])

  // 🚫 Track session state for polling control
  const isSessionActiveRef = useRef(isSessionActive)
  useEffect(() => {
    isSessionActiveRef.current = isSessionActive
  }, [isSessionActive])

  const pushTrendSample = useCallback((rows = []) => {
    const ceTotal = rows.reduce((acc, row) => acc + (Number(row['CE OI']) || 0), 0)
    const peTotal = rows.reduce((acc, row) => acc + (Number(row['PE OI']) || 0), 0)
    setTrendHistory((prev) => {
      const next = [...prev, { id: Date.now(), ceTotal, peTotal }]
      if (next.length > BUFFER_SIZE) {
        next.shift()
      }
      return next
    })
  }, [])

  // 🚀 PHASE 1: Fetch skeleton from PostgreSQL (INSTANT - ~50ms)
  const fetchSkeleton = useCallback(async () => {
    const instrument = sessionInfo?.instrument?.toUpperCase() || ''
    if (!instrument) return null

    const NSE_BSE_INSTRUMENTS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX', 'MIDCPNIFTY']
    if (!NSE_BSE_INSTRUMENTS.includes(instrument)) return null  // Only for NSE

    try {
      console.log(`📊 Fetching skeleton from PostgreSQL for ${instrument}...`)
      const response = await fetch(buildApiUrl(`/api/option_chain/skeleton?instrument=${instrument}`))
      if (response.ok) {
        const data = await response.json()
        console.log(`✅ Skeleton loaded: ${data.rows?.length} strikes in ~50ms`)
        return data
      }
    } catch (err) {
      console.warn('Skeleton fetch failed, will use live data only:', err)
    }
    return null
  }, [sessionInfo])

  // 🚫 Track snapshot for fetch logic without infinite loop
  const snapshotRef = useRef(snapshot)
  useEffect(() => {
    snapshotRef.current = snapshot
  }, [snapshot])

  const fetchSnapshot = useCallback(async (showSpinner = false, useSkeleton = false) => {
    if (showSpinner && isMountedRef.current) {
      setLoading(true)
    }

    try {
      // 🚀 PHASE 1: Load skeleton first (instant) for NSE instruments
      const NSE_BSE_INSTRUMENTS = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX', 'MIDCPNIFTY']
      const instrument = sessionInfo?.instrument?.toUpperCase() || ''
      const exchange = sessionInfo?.exchange?.toUpperCase() || ''

      const isNseInstrument = NSE_BSE_INSTRUMENTS.includes(instrument) ||
        ['NFO', 'NSE', 'BFO', 'BSE'].includes(exchange)

      // For initial load, show skeleton immediately while fetching live data
      // Use ref to check existence without triggering this effect when snapshot updates
      if (useSkeleton && isNseInstrument && !snapshotRef.current) {
        const skeleton = await fetchSkeleton()
        if (skeleton && skeleton.rows?.length > 0 && isMountedRef.current) {
          setLocalSnapshot(skeleton)
          setStoreSkeleton(skeleton)  // 🚀 Also update global store
          setLastUpdated(new Date())  // 🔧 FIX: Set lastUpdated so UI shows "Loading live data..."
          setLoading(false)  // Stop spinner - skeleton is showing
          setError(null)
          console.log('📊 Skeleton displayed, fetching live data in background...')
        }
      }

      // Always hit main backend (8000). It proxies NSE/BSE → 8081 and returns clear errors if offline.
      const apiUrl = buildApiUrl('/api/option_chain')
      console.log(`Fetching live option chain via main backend (${isNseInstrument ? 'NSE/BFO proxy' : 'MCX'})...`)
      const response = await fetch(apiUrl)

      if (!response.ok) {
        let message = `Server responded with ${response.status}`
        try {
          const body = await response.json()
          if (body?.message) {
            message = body.message
          } else if (body?.error) {
            message = body.error
          }
        } catch (err) {
          // ignore JSON parse errors
        }
        throw new Error(message)
      }

      const data = await response.json()

      if (!isMountedRef.current) {
        return
      }

      if (!data.rows || data.rows.length === 0) {
        console.warn('No rows in option chain data')
      }

      // Reject cross-instrument payloads (session CRUDE must never adopt NIFTY rows)
      const payloadInst = (data.instrument || data.stats?.instrument || '').toUpperCase()
      const expectInst = (sessionInfo?.instrument || '').toUpperCase()
      if (expectInst && payloadInst && payloadInst !== expectInst) {
        console.warn(`Ignoring option chain for ${payloadInst}; session is ${expectInst}`)
        return
      }

      setLocalSnapshot(data)
      setStoreSnapshot(data)  // 🚀 Update global store for instant tab switching
      setError(null)
      setLastUpdated(new Date())
      pushTrendSample(data.rows)
    } catch (err) {
      console.error('Option chain fetch error:', err)
      if (!isMountedRef.current) {
        return
      }
      setError(err.message || 'Failed to load option chain snapshot')
    } finally {
      if (isMountedRef.current) {
        setLoading(false)
        countdownRef.current = REFRESH_SECONDS_MCX
        setCountdown(REFRESH_SECONDS_MCX)
      }
    }
  }, [pushTrendSample, sessionInfo, fetchSkeleton, setStoreSnapshot, setStoreSkeleton])

  // 🚫 Only fetch if session is active
  useEffect(() => {
    if (!isSessionActive) {
      setLoading(false)
      return
    }
    // 🚀 Initial load: use skeleton for instant display
    fetchSnapshot(true, true)  // showSpinner=true, useSkeleton=true
  }, [fetchSnapshot, isSessionActive])

  // 🚀 Polling for MCX only (NSE uses pure WebSocket)
  useEffect(() => {
    if (!isSessionActive) return

    // NSE instruments: Pure WebSocket, no polling
    const instrument = sessionInfo?.instrument?.toUpperCase() || ''
    const isNseInstrument = DEFAULT_LIVE_INSTRUMENTS.includes(instrument)
    if (isNseInstrument) return  // No polling for NSE

    // MCX instruments: REST polling every 8s
    const timer = setInterval(() => {
      if (!isMountedRef.current || !isSessionActiveRef.current) return

      countdownRef.current -= 1
      if (countdownRef.current <= 0) {
        fetchSnapshot(false)
        countdownRef.current = REFRESH_SECONDS_MCX
      }
      setCountdown(countdownRef.current)
    }, 1000)

    return () => clearInterval(timer)
  }, [fetchSnapshot, isSessionActive, sessionInfo])

  const rows = useMemo(() => snapshot?.rows || [], [snapshot])
  const stats = snapshot?.stats || {}

  const maxOi = useMemo(() => {
    if (!rows.length) {
      return 0
    }
    return rows.reduce((max, row) => {
      const ceOi = Number(row['CE OI']) || 0
      const peOi = Number(row['PE OI']) || 0
      return Math.max(max, ceOi, peOi)
    }, 0)
  }, [rows])

  const maxVol = useMemo(() => {
    if (!rows.length) return 0
    return rows.reduce((max, row) => {
      const ceVol = Number(row['CE Vol']) || 0
      const peVol = Number(row['PE Vol']) || 0
      return Math.max(max, ceVol, peVol)
    }, 0)
  }, [rows])

  const atmStrike = useMemo(() => {
    if (!rows.length) {
      return null
    }
    // Prefer server ATM (tracks live Redis spot). Never fall back to strike-average —
    // that pins the gold row to the window midpoint and looks "stuck".
    const serverAtm = Number(stats?.atm ?? stats?.atm_strike)
    if (Number.isFinite(serverAtm) && serverAtm > 0) {
      const exact = rows.find((row) => Number(row.Strike) === serverAtm)
      if (exact) return serverAtm
    }
    const reference = Number(
      snapshot?.underlying_price ?? snapshot?.fut_ltp ?? stats?.underlying_price
    )
    if (!Number.isFinite(reference) || reference <= 0) {
      return serverAtm > 0 ? serverAtm : (rows[0]?.Strike ?? null)
    }

    let best = rows[0]?.Strike || null
    let bestDiff = Math.abs((Number(rows[0]?.Strike) || 0) - reference)
    rows.forEach((row) => {
      const strike = Number(row.Strike)
      if (!Number.isFinite(strike)) {
        return
      }
      const diff = Math.abs(strike - reference)
      if (diff < bestDiff) {
        best = strike
        bestDiff = diff
      }
    })
    return best
  }, [rows, snapshot?.fut_ltp, snapshot?.underlying_price, stats?.atm, stats?.atm_strike, stats?.underlying_price])

  const handleManualRefresh = () => {
    fetchSnapshot(true)
  }

  const renderCell = (row, column) => {
    const value = row[column.key]
    const display = getCellDisplay(value, column.formatter)

    if (column.type === 'bar') {
      const numericVal = Number(value) || 0
      const max = column.key.includes('Vol') ? maxVol : maxOi
      const percent = max > 0 ? Math.min(100, (numericVal / max) * 100) : 0
      const barColor = column.side === 'ce'
        ? 'bg-gradient-to-l from-profit/40 to-profit/5'
        : 'bg-gradient-to-r from-loss/40 to-loss/5'
      const barDirection = column.side === 'ce' ? 'right-0' : 'left-0'

      return (
        <td key={column.key} className="relative px-2 py-1.5 text-xs md:text-sm h-9 border-b border-white/5">
          {/* Background Bar */}
          <div
            className={`absolute top-1 bottom-1 ${barDirection} ${barColor} transition-all duration-300 rounded-sm opacity-50`}
            style={{ width: `${percent}%` }}
          />
          {/* Content */}
          <span className="relative z-10 font-mono text-xs font-medium text-dark-text/90">
            {display}
          </span>
        </td>
      )
    }

    return (
      <td key={column.key} className="px-2 py-1.5 text-xs md:text-sm border-b border-white/5 font-mono text-dark-text/80">
        {display}
      </td>
    )
  }

  // Session wins — never title the page from a mismatched cached snapshot
  const instrumentName = useMemo(() => {
    return sessionInfo?.instrument || snapshot?.instrument || snapshot?.stats?.instrument || 'Option'
  }, [snapshot, sessionInfo])

  // Check if this is a live streaming instrument (NSE/BSE) vs polling (MCX)
  const isLiveStreaming = useMemo(() => {
    const instrument = instrumentName?.toUpperCase() || ''
    return liveInstruments.includes(instrument)
  }, [instrumentName, liveInstruments])

  // Mobile optimization: Toggle Greeks
  const [showGreeks, setShowGreeks] = useState(true)

  // 📱 Mobile responsive state
  const [isMobile, setIsMobile] = useState(false)
  const [visibleRowCount, setVisibleRowCount] = useState(INITIAL_MOBILE_ROWS)
  const containerRef = useRef(null)

  // Detect mobile viewport
  useEffect(() => {
    const checkMobile = () => {
      setIsMobile(window.innerWidth < MOBILE_BREAKPOINT)
    }
    checkMobile()
    window.addEventListener('resize', checkMobile)
    return () => window.removeEventListener('resize', checkMobile)
  }, [])

  // Filter columns based on visibility
  const visibleCeCols = useMemo(() => {
    return showGreeks ? CE_COLUMNS : CE_COLUMNS.filter(c => ['LTP', 'IV%', 'OI'].some(k => c.key.includes(k)))
  }, [showGreeks])

  const visiblePeCols = useMemo(() => {
    return showGreeks ? PE_COLUMNS : PE_COLUMNS.filter(c => ['LTP', 'IV%', 'OI'].some(k => c.key.includes(k)))
  }, [showGreeks])

  // 🚀 Show loading spinner while fetching session status (prevents flash of "no session" warning)
  if (sessionLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-center">
          <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-primary mx-auto mb-4 shadow-glow-primary"></div>
          <p className="text-dark-muted font-mono animate-pulse">Initializing Data Stream...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6 pb-20">
      <ControlBar
        title={`${instrumentName} Option Chain`}
        subtitle={isLiveStreaming
          ? 'Real-time WebSocket Data Stream • Greeks @ 1s • Ticks @ Real-time'
          : `Live Polling Mode (${REFRESH_SECONDS_MCX}s) • Heatmap Activated`}
        loading={loading}
        onRefresh={handleManualRefresh}
        showStartStop={false}
        statusBadges={(
          <span className="text-dark-muted text-xs font-mono flex items-center gap-2">
            {!isSessionActive
              ? <span className="text-warning flex items-center gap-1"><AlertTriangle size={12} /> Select Instrument</span>
              : lastUpdated
                ? isLiveStreaming
                  ? snapshot?.source === 'postgresql'
                    ? <><span className="text-info animate-pulse">● Loading</span> Striking...</>
                    : <span className="flex items-center gap-2"><div className="w-2 h-2 rounded-full bg-profit animate-pulse" /><span className="text-profit font-bold">LIVE FEED</span> {lastUpdated.toLocaleTimeString()}</span>
                  : <>
                      <span>Last: {lastUpdated.toLocaleTimeString()}</span>
                      <span>• Next: {countdown}s</span>
                      {snapshot?.ts && (
                        <span className="text-info ml-2" title="Data timestamp from Redis/Worker">
                          • Data: {new Date(snapshot.ts * 1000).toLocaleTimeString()}
                          {(() => {
                            const dataAge = Math.round((Date.now() / 1000) - snapshot.ts);
                            return dataAge > 10 
                              ? <span className="text-warning ml-1">({dataAge}s old ⚠️)</span>
                              : <span className="text-profit ml-1">({dataAge}s ago ✓)</span>;
                          })()}
                        </span>
                      )}
                    </>
                : 'Waiting for snapshot...'}
          </span>
        )}
        actions={(
          <button
            onClick={() => setShowGreeks(!showGreeks)}
            className={`px-4 py-2 rounded-xl text-xs font-bold border transition-all ${showGreeks
              ? 'bg-primary/20 text-primary border-primary/30 shadow-glow-primary/20'
              : 'bg-dark-surface text-dark-muted border-dark-border hover:text-white'
              }`}
          >
            {showGreeks ? 'Hide Greeks' : 'Show Greeks'}
          </button>
        )}
      />

      {/* Warning Cards */}
      {!isSessionActive && (
        <GlassCard className="border-warning/30 bg-warning/5">
          <div className="flex items-start gap-4 text-warning">
            <AlertTriangle size={24} className="animate-bounce" />
            <div>
              <h3 className="font-bold text-lg">No Active Session</h3>
              <p className="text-warning/80">Please select a trading instrument from the Dashboard to view live option chain data.</p>
            </div>
          </div>
        </GlassCard>
      )}

      {error && isSessionActive && (
        <GlassCard className="border-loss/30 bg-loss/5">
          <div className="flex items-start gap-4 text-loss">
            <AlertTriangle size={24} />
            <div>
              <h3 className="font-bold text-lg">Connection Error</h3>
              <p className="text-loss/80 font-mono text-sm mb-2">{error}</p>
              {(error.includes('nse_server_offline') || error.includes('option_chain_nse') || error.includes('not running')) && (
                <div className="text-xs bg-black/20 p-2 rounded border border-loss/20">
                  Start NSE/BSE chain server: <code className="text-white">python option_chain_nse.py</code> (port 8081), or use Local Dev which now starts it automatically.
                </div>
              )}
            </div>
          </div>
        </GlassCard>
      )}

      {snapshot?.worker_status === 'error' && (
        <GlassCard className="border-loss/40 bg-loss/5">
          <div className="flex items-start gap-3 text-loss">
            <AlertTriangle size={20} />
            <div>
              <p className="font-semibold">Worker Error</p>
              <p className="text-sm text-dark-muted">
                {snapshot?.error_details || 'Check option chain worker logs for more information.'}
              </p>
            </div>
          </div>
        </GlassCard>
      )}

      {/* Summary Stats Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        <StatBox
          icon={Zap}
          label="Expiry"
          value={snapshot?.expiry || 'N/A'}
          subtext={`ATM Strike: ${stats?.atm || '--'}`}
          colorClass="text-qa-gold"
          iconColor="text-qa-gold"
          glowColor="warning"
        />
        <StatBox
          icon={Target}
          label="PCR Value"
          value={stats?.pcr ? stats.pcr.toFixed(2) : 'N/A'}
          subtext={`ATM PCR: ${stats?.atm_pcr ? stats.atm_pcr.toFixed(2) : '--'}`}
          colorClass={stats?.pcr > 1 ? 'text-profit' : stats?.pcr < 0.7 ? 'text-loss' : 'text-white'}
          iconColor="text-info"
          glowColor="info"
        />
        <StatBox
          icon={BarChart2}
          label="Major Support"
          value={formatCurrency(stats?.support)}
          subtext={`Resistance: ${formatCurrency(stats?.resistance)}`}
          colorClass="text-profit"
          iconColor="text-profit"
          glowColor="profit"
        />
        <StatBox
          icon={TrendingUp}
          label="Market Trend"
          value={stats?.trend || 'N/A'}
          subtext={`Futures: ${formatCurrency(snapshot?.fut_ltp)}`}
          colorClass={stats?.trend === 'BEARISH' ? 'text-loss' : stats?.trend === 'BULLISH' ? 'text-profit' : 'text-white'}
          iconColor="text-primary"
          glowColor="primary"
        />
      </div>

      {/* Option Chain Table Container */}
      <div className="glass-panel rounded-2xl overflow-hidden border-dark-border/50 flex flex-col min-h-[600px] shadow-2xl">

        {/* Mobile View */}
        {isMobile ? (
          <div className="flex-1 overflow-auto p-4 space-y-3">
            {loading && !rows.length && (
              Array.from({ length: 8 }).map((_, i) => (
                <div key={i} className="p-3 bg-dark-surface rounded-lg animate-pulse h-24" />
              ))
            )}

            {!loading && !rows.length && <div className="text-center py-10 opacity-50">No Data</div>}

            {rows.slice(0, visibleRowCount).map((row) => {
              const strike = row.Strike
              const isAtm = Number(strike) === atmStrike
              return (
                <div key={strike} className={`p-4 rounded-xl border ${isAtm ? 'bg-qa-gold/10 border-qa-gold/30 shadow-glow-warning/10' : 'bg-dark-card border-white/5'}`}>
                  <div className="flex justify-between items-center mb-3">
                    <span className={`text-lg font-bold font-mono ${isAtm ? 'text-qa-gold' : 'text-white'}`}>{formatStrike(strike)}</span>
                    {isAtm && <span className="text-[10px] font-bold bg-qa-gold text-black px-2 py-0.5 rounded">ATM</span>}
                  </div>
                  <div className="grid grid-cols-2 gap-4">
                    <div className="p-2 rounded bg-profit/5 border border-profit/10">
                      <div className="text-xs text-profit font-bold mb-1">CALL</div>
                      <div className="flex justify-between text-sm"><span className="text-dark-muted">LTP</span> <span className="font-mono">{formatCurrency(row['CE LTP'])}</span></div>
                      <div className="flex justify-between text-sm"><span className="text-dark-muted">OI</span> <span className="font-mono">{formatNumber(row['CE OI'])}</span></div>
                    </div>
                    <div className="p-2 rounded bg-loss/5 border border-loss/10">
                      <div className="text-xs text-loss font-bold mb-1">PUT</div>
                      <div className="flex justify-between text-sm"><span className="text-dark-muted">LTP</span> <span className="font-mono">{formatCurrency(row['PE LTP'])}</span></div>
                      <div className="flex justify-between text-sm"><span className="text-dark-muted">OI</span> <span className="font-mono">{formatNumber(row['PE OI'])}</span></div>
                    </div>
                  </div>
                </div>
              )
            })}

            {/* Load More button */}
            {rows.length > visibleRowCount && (
              <button
                onClick={() => setVisibleRowCount(prev => prev + 20)}
                className="w-full py-3 text-sm text-primary hover:bg-primary/10 rounded-lg border border-primary/20 flex items-center justify-center gap-2"
              >
                <ChevronDown size={16} />
                Load More ({rows.length - visibleRowCount} remaining)
              </button>
            )}

            {visibleRowCount > INITIAL_MOBILE_ROWS && (
              <button
                onClick={() => setVisibleRowCount(INITIAL_MOBILE_ROWS)}
                className="w-full py-2 text-xs text-dark-muted hover:text-white flex items-center justify-center gap-1"
              >
                <ChevronUp size={14} />
                Collapse
              </button>
            )}
          </div>
        ) : (
          /* Desktop Table */
          <div ref={containerRef} className="overflow-auto flex-1 scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
            <table className="w-full relative border-collapse">
              <thead className="sticky top-0 z-20 shadow-lg">
                <tr>
                  <th className="bg-gradient-to-b from-profit/20 to-dark-card border-b border-profit/30 text-profit py-3 text-sm font-bold tracking-widest backdrop-blur-md" colSpan={visibleCeCols.length}>CALLS (Bullish)</th>
                  <th className="bg-dark-surface/95 border-b border-dark-border min-w-[100px] relative sticky-col z-30" rowSpan={2}>
                    <div className="absolute inset-0 bg-qa-gold/5" />
                    <div className="relative z-10 flex items-center justify-center h-full text-qa-gold font-bold tracking-widest text-sm shadow-[0_0_15px_rgba(234,179,8,0.1)]">STRIKE</div>
                  </th>
                  <th className="bg-gradient-to-b from-loss/20 to-dark-card border-b border-loss/30 text-loss py-3 text-sm font-bold tracking-widest backdrop-blur-md" colSpan={visiblePeCols.length}>PUTS (Bearish)</th>
                </tr>
                <tr>
                  {visibleCeCols.map((col) => (
                    <th key={col.key} className="bg-dark-card/90 backdrop-blur-md border-b border-white/10 py-2 text-[10px] font-bold text-dark-muted uppercase tracking-wider">{col.label}</th>
                  ))}
                  {visiblePeCols.map((col) => (
                    <th key={col.key} className="bg-dark-card/90 backdrop-blur-md border-b border-white/10 py-2 text-[10px] font-bold text-dark-muted uppercase tracking-wider">{col.label}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="bg-dark-bg/30">
                {loading && !rows.length && (
                  <tr><td colSpan="100" className="py-20 text-center"><div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary mx-auto"></div></td></tr>
                )}
                {rows.map((row) => {
                  const strike = row.Strike
                  const isAtm = Number(strike) === atmStrike
                  return (
                    <tr key={strike} className={`hover:bg-white/[0.02] transition-colors group ${isAtm ? 'bg-qa-gold/5' : ''}`}>
                      {visibleCeCols.map(col => renderCell(row, col))}
                      <td className={`font-mono text-sm px-4 py-1.5 font-bold sticky-col text-center border-x border-white/5 relative z-10 ${isAtm ? 'text-qa-gold bg-qa-gold/10' : 'text-white bg-dark-surface'}`}>
                        {isAtm && <div className="absolute inset-x-0 inset-y-1 bg-qa-gold/20 blur-md -z-10" />}
                        {formatStrike(strike)}
                      </td>
                      {visiblePeCols.map(col => renderCell(row, col))}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  )
}

export default OptionChain
