import React, { useEffect, useRef, useState } from 'react'
import { Skeleton } from '../components/ui/Skeleton'
import { Activity, AlertCircle, RefreshCw, Server, Cpu, HardDrive, Radio, CheckCircle2, XCircle, TrendingUp, AlertTriangle, DollarSign, Zap } from 'lucide-react'
import { buildApiUrl } from '../utils/env'

// Long enough for a slow backend to answer; the poll guard below stops requests from piling up.
const REQUEST_TIMEOUT_MS = 15000
const POLL_INTERVAL_MS = 5000

const SystemHealth = () => {
  const [health, setHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [partialFailures, setPartialFailures] = useState([])
  const inFlightRef = useRef(false)
  const [streamingStatus, setStreamingStatus] = useState(null)
  const [tradingStats, setTradingStats] = useState(null)
  const [apiLimits, setApiLimits] = useState(null)
  const [healthAlerts, setHealthAlerts] = useState(null)

  const COMPONENT_LABELS = {
    trading_engine: 'Trading Engine',
    websocket: 'WebSocket',
    market_data: 'Market Data',
    live_trading: 'Live Trading',
    postgresql: 'PostgreSQL',
    questdb: 'QuestDB',
    redis: 'Redis'
  }

  // One request with a hard timeout. Throws on HTTP errors so the caller keeps the last good value.
  const fetchJson = async (path) => {
    const controller = new AbortController()
    const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)
    try {
      const response = await fetch(buildApiUrl(path), { signal: controller.signal })
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`)
      }
      return await response.json()
    } finally {
      clearTimeout(timer)
    }
  }

  // Secondary panels. Each one loads on its own, so a slow endpoint cannot blank the others.
  const PANELS = [
    { label: 'WebSocket Streaming', path: '/api/streaming/status', apply: (d) => setStreamingStatus(d) },
    { label: 'Trading Analytics', path: '/api/health/trading-stats', apply: (d) => setTradingStats(d.stats) },
    { label: 'API Limits', path: '/api/health/api-limits', apply: (d) => setApiLimits(d.limits) },
    { label: 'Health Alerts', path: '/api/health/alerts', apply: (d) => setHealthAlerts(d.alerts) },
  ]

  const fetchHealth = async () => {
    // Skip this poll if the previous one is still running, so slow responses cannot pile up
    if (inFlightRef.current) return
    inFlightRef.current = true

    const panelsDone = Promise.allSettled(
      PANELS.map(({ path, apply }) => fetchJson(path).then(apply))
    ).then((settled) => {
      setPartialFailures(settled.flatMap((r, i) => (r.status === 'rejected' ? [PANELS[i].label] : [])))
    })

    try {
      const data = await fetchJson('/api/system_health')

      // Basic shape validation so we don't silently render zeros
      if (!data || typeof data !== 'object') {
        throw new Error('Invalid health payload')
      }

      // In dev, log the raw payload so differences vs Flask are visible
      if (import.meta.env.DEV) {
        console.log('SystemHealth payload:', data)
      }

      setHealth(data)
      setError(null)
    } catch (err) {
      console.error('Failed to fetch system health:', err)
      setError(err.name === 'AbortError' ? 'Backend did not respond in time' : (err.message || 'Failed to fetch system health'))
      setHealth(null)
    } finally {
      setLoading(false)
    }

    await panelsDone
    inFlightRef.current = false
  }

  useEffect(() => {
    fetchHealth()
    const interval = setInterval(fetchHealth, POLL_INTERVAL_MS)
    return () => clearInterval(interval)
  }, [])

  // Icons matched from HUD (start.ps1)
  const SVG_ICONS = {
    db: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"></path><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"></path></svg>,
    server: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><rect x="2" y="2" width="20" height="8" rx="2" ry="2"></rect><rect x="2" y="14" width="20" height="8" rx="2" ry="2"></rect><line x1="6" y1="6" x2="6.01" y2="6"></line><line x1="6" y1="18" x2="6.01" y2="18"></line></svg>,
    cache: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><path d="M12 2.69l5.74 5.88-5.74 5.88-5.74-5.88z"></path><path d="M2 13v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6"></path><path d="M12 21.31l5.74-5.88-5.74-5.88-5.74 5.88z"></path></svg>,
    box: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"></path><polyline points="3.27 6.96 12 12.01 20.73 6.96"></polyline><line x1="12" y1="22.08" x2="12" y2="12"></line></svg>,
    web: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><line x1="3" y1="9" x2="21" y2="9"></line><line x1="9" y1="21" x2="9" y2="9"></line></svg>,
    cloud: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><path d="M18 10h-1.26A8 8 0 1 0 9 20h9a5 5 0 0 0 0-10z"></path></svg>,
    chart: (props) => <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><path d="M3 3v18h18"></path><path d="M18.7 8l-5.1 5.2-2.8-2.7L7 14.3"></path></svg>
  }

  const COMPONENT_ICONS = {
    trading_engine: SVG_ICONS.server,
    websocket: SVG_ICONS.web,
    market_data: SVG_ICONS.chart,
    live_trading: Activity, // Keep existing Activity icon for live trading concept
    postgresql: SVG_ICONS.db,
    questdb: SVG_ICONS.db,
    redis: SVG_ICONS.cache
  }

  const getStatusIcon = (status, componentKey) => {
    const IconComponent = COMPONENT_ICONS[componentKey] || AlertCircle

    // Special case: Live Trading shows "disabled" when in paper mode (not an error)
    if (componentKey === 'live_trading') {
      if (status === 'operational') {
        return <IconComponent size={24} className="text-loss drop-shadow-[0_0_8px_rgba(255,23,68,0.5)]" /> // Red = LIVE (danger)
      }
      // Paper mode - show neutral/info icon
      return <IconComponent size={24} className="text-info drop-shadow-[0_0_8px_rgba(96,165,250,0.3)]" />
    }

    if (status === 'operational') {
      return <IconComponent size={24} className="text-profit drop-shadow-[0_0_8px_rgba(0,230,118,0.5)]" />
    }
    if (status === 'down') {
      return <IconComponent size={24} className="text-loss drop-shadow-[0_0_8px_rgba(255,23,68,0.5)]" />
    }

    // Treat unknown / undefined as neutral instead of warning
    if (status == null) {
      return <IconComponent size={24} className="text-dark-muted" />
    }

    return <IconComponent size={24} className="text-warning drop-shadow-[0_0_8px_rgba(255,215,0,0.5)]" />
  }

  const formatNumber = (num) => {
    if (num >= 1000000) return `${(num / 1000000).toFixed(2)}M`
    if (num >= 1000) return `${(num / 1000).toFixed(1)}K`
    return num.toFixed(0)
  }

  const METRIC_CARDS = [
    {
      key: 'ticks_processed',
      label: 'Ticks Processed',
      color: 'text-info',
      formatter: (value) => formatNumber(value ?? 0)
    },
    {
      key: 'ticks_per_second',
      label: 'Ticks/Second',
      color: 'text-profit',
      formatter: (value) => (value ?? 0).toFixed(2)
    },
    {
      key: 'latency_ms',
      label: 'Latency (ms)',
      color: 'text-primary',
      formatter: (value) => (value ?? 0).toFixed(1)
    }
  ]

  const components = health?.components || {}
  const metrics = health?.metrics || {}

  // Unknown (not loaded yet, or the request failed) reads as neutral, never as a red failure
  const boolTone = (value) => (value == null ? 'text-dark-muted' : value ? 'text-profit' : 'text-loss')
  const boolIcon = (value) => {
    if (value == null) return <span className="text-lg">--</span>
    return value ? <CheckCircle2 className="w-8 h-8 mx-auto" /> : <XCircle className="w-8 h-8 mx-auto" />
  }

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold text-transparent bg-clip-text bg-gradient-to-r from-warning to-orange-500">System Performance</h2>
          <p className="text-sm text-dark-muted">Real-time system monitoring and health status</p>
        </div>
        <div className="flex items-center gap-3">
          {health && !error ? (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-profit/10 border border-profit/20 rounded-lg">
              <div className="w-2 h-2 bg-profit rounded-full"></div>
              <span className="text-sm font-semibold text-profit">Polled</span>
            </div>
          ) : error ? (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-loss/10 border border-loss/20 rounded-lg">
              <div className="w-2 h-2 bg-loss rounded-full"></div>
              <span className="text-sm font-semibold text-loss">Unreachable</span>
            </div>
          ) : (
            <div className="flex items-center gap-2 px-3 py-1.5 bg-dark-bg border border-dark-border rounded-lg">
              <div className="w-2 h-2 bg-dark-muted rounded-full animate-pulse"></div>
              <span className="text-sm font-semibold text-dark-muted">Loading</span>
            </div>
          )}
          <button
            onClick={fetchHealth}
            disabled={loading}
            className="btn btn-primary flex items-center gap-2 py-1.5 text-sm"
          >
            <RefreshCw size={16} className={loading ? 'animate-spin' : ''} />
            Refresh
          </button>
        </div>
      </div>

      {/* Error Alert */}
      {error && (
        <div className="glass-panel border-loss/40 p-4 bg-loss/5">
          <div className="flex items-start gap-3 text-loss">
            <AlertCircle size={20} />
            <div>
              <p className="font-semibold">Failed to load system health</p>
              <p className="text-sm text-loss/80">{error}</p>
            </div>
          </div>
        </div>
      )}

      {partialFailures.length > 0 && (
        <div className="text-xs text-warning border border-warning/30 bg-warning/5 rounded-lg px-4 py-2">
          Could not refresh {partialFailures.join(', ')}. Showing last known values.
        </div>
      )}

      {/* In case of hard error, avoid rendering misleading zeros */}
      {!health && error && (
        <div className="text-center text-sm text-dark-muted p-8 glass-panel rounded-xl">
          Unable to load live metrics from backend.
        </div>
      )}

      {/* System Status */}
      <div className="glass-panel p-6 rounded-2xl relative overflow-hidden">
        <div className="absolute top-0 right-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />

        <div className="flex items-center justify-between mb-6 relative z-10">
          <h3 className="text-lg font-bold text-white flex items-center gap-2">
            <Server size={20} className="text-primary" />
            System Status
          </h3>
          {health?.overall_status && (
            <span className="text-xs uppercase tracking-widest text-dark-muted border border-dark-border px-3 py-1 rounded-full bg-dark-surface/50">
              Overall: <span className="font-bold text-profit ml-1 drop-shadow-[0_0_5px_rgba(0,230,118,0.5)]">{health.overall_status}</span>
            </span>
          )}
        </div>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 relative z-10">
          {Object.entries(COMPONENT_LABELS).map(([key, label]) => {
            // Use trading_engine.live_trading as single source of truth
            const isLiveMode = components['trading_engine']?.live_trading === true

            return (
              <div key={key} className="flex flex-col items-center p-4 bg-dark-surface/40 border border-dark-border/50 rounded-xl hover:bg-dark-surface/60 transition-colors group">
                <div className="group-hover:scale-110 transition-transform duration-300">
                  {getStatusIcon(key === 'live_trading' ? (isLiveMode ? 'operational' : 'down') : components[key]?.status, key)}
                </div>
                <span className="mt-3 text-xs font-medium text-dark-text/80 text-center">{label}</span>
                {/* Show LIVE badge on Trading Engine when live trading is active */}
                {key === 'trading_engine' && isLiveMode && (
                  <span className="mt-1 text-[10px] text-loss font-bold border border-loss/30 px-1.5 rounded bg-loss/10 animate-pulse">LIVE</span>
                )}
                {/* Show PAPER badge on Live Trading when in paper mode */}
                {key === 'live_trading' && !isLiveMode && (
                  <span className="mt-1 text-[10px] text-info font-medium border border-info/30 px-1.5 rounded bg-info/10">PAPER</span>
                )}
              </div>
            )
          })}
        </div>
      </div>

      {/* Performance Metrics */}
      <div className="glass-panel p-6 rounded-2xl">
        <h3 className="text-lg font-bold text-white mb-6 flex items-center gap-2">
          <Activity size={20} className="text-secondary" />
          Performance Metrics
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
          {loading ? (
            // Skeleton for metrics
            [1, 2, 3].map((i) => (
              <div key={i} className="flex flex-col items-center p-6 bg-dark-surface/40 border border-dark-border/50 rounded-xl">
                <Skeleton className="h-10 w-24 mb-2" />
                <Skeleton className="h-4 w-20" />
              </div>
            ))
          ) : (
            METRIC_CARDS.map(({ key, label, color, formatter }) => (
              <div key={key} className="flex flex-col items-center p-6 bg-dark-surface/40 border border-dark-border/50 rounded-xl relative overflow-hidden group hover:border-dark-border transition-colors">
                <div className={`absolute inset-0 opacity-0 group-hover:opacity-10 transition-opacity duration-500 bg-gradient-to-br from-transparent to-white`} />
                <div className={`text-4xl font-bold ${color} drop-shadow-lg`}>
                  {formatter(metrics[key])}
                </div>
                <div className="mt-2 text-xs font-medium uppercase tracking-wider text-dark-muted">{label}</div>
              </div>
            ))
          )}
        </div>
      </div>

      {/* Trading Analytics Section */}
      <div className="glass-panel p-6 rounded-2xl">
        <h3 className="text-lg font-bold text-white mb-6 flex items-center gap-2">
          <TrendingUp size={20} className="text-profit" />
          Trading Analytics
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="flex flex-col items-center p-5 bg-dark-surface/40 border border-dark-border/50 rounded-xl hover:bg-dark-surface/60 transition-colors group">
            <div className="text-3xl font-bold text-info drop-shadow-lg">
              {tradingStats ? (tradingStats.trades_today ?? 0) : '--'}
            </div>
            <div className="mt-2 text-xs font-medium uppercase tracking-wider text-dark-muted">Trades Today</div>
          </div>
          <div className="flex flex-col items-center p-5 bg-dark-surface/40 border border-dark-border/50 rounded-xl hover:bg-dark-surface/60 transition-colors group">
            <div className={`text-3xl font-bold drop-shadow-lg ${(tradingStats?.win_rate || 0) >= 50 ? 'text-profit' : 'text-warning'}`}>
              {tradingStats ? `${(tradingStats.win_rate ?? 0).toFixed(1)}%` : '--'}
            </div>
            <div className="mt-2 text-xs font-medium uppercase tracking-wider text-dark-muted">Win Rate</div>
          </div>
          <div className="flex flex-col items-center p-5 bg-dark-surface/40 border border-dark-border/50 rounded-xl hover:bg-dark-surface/60 transition-colors group">
            <div className={`text-3xl font-bold drop-shadow-lg ${(tradingStats?.pnl_today || 0) >= 0 ? 'text-profit' : 'text-loss'}`}>
              {tradingStats ? `₹${Math.abs(tradingStats.pnl_today ?? 0).toLocaleString()}` : '--'}
            </div>
            <div className="mt-2 text-xs font-medium uppercase tracking-wider text-dark-muted">P&L Today</div>
          </div>
          <div className="flex flex-col items-center p-5 bg-dark-surface/40 border border-dark-border/50 rounded-xl hover:bg-dark-surface/60 transition-colors group">
            <div className="text-3xl font-bold text-secondary drop-shadow-lg">
              {tradingStats ? (tradingStats.signals_total ?? 0) : '--'}
            </div>
            <div className="mt-2 text-xs font-medium uppercase tracking-wider text-dark-muted">Signals</div>
            {tradingStats && (
              <div className="mt-1 text-[10px] text-dark-muted">
                ✓ {tradingStats.signals_accepted || 0} / ✗ {tradingStats.signals_rejected || 0}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* API Rate Limits & Error Monitoring */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* API Rate Limits */}
        <div className="glass-panel p-6 rounded-2xl">
          <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2">
            <Zap size={20} className="text-warning" />
            API Rate Limits
          </h3>
          <div className="space-y-4">
            {/* Angel API Usage */}
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50">
              <div className="flex justify-between mb-2 items-center">
                <span className="text-sm font-medium text-dark-text">Angel API Today</span>
                <span className="text-sm font-mono text-warning font-bold">
                  {apiLimits?.angel_api?.percentage_used?.toFixed(1) || 0}%
                </span>
              </div>
              <div className="w-full bg-dark-bg/80 rounded-full h-2.5 overflow-hidden border border-dark-border/30">
                <div
                  className={`h-full rounded-full transition-all duration-500 ${
                    (apiLimits?.angel_api?.percentage_used || 0) > 80
                      ? 'bg-gradient-to-r from-loss to-red-400 shadow-[0_0_10px_rgba(255,23,68,0.3)]'
                      : (apiLimits?.angel_api?.percentage_used || 0) > 60
                      ? 'bg-gradient-to-r from-warning to-yellow-400 shadow-[0_0_10px_rgba(255,215,0,0.3)]'
                      : 'bg-gradient-to-r from-profit to-green-400 shadow-[0_0_10px_rgba(0,230,118,0.3)]'
                  }`}
                  style={{ width: `${Math.min(apiLimits?.angel_api?.percentage_used || 0, 100)}%` }}
                />
              </div>
              <div className="mt-2 text-xs text-dark-muted text-center">
                {(apiLimits?.angel_api?.calls_today || 0).toLocaleString()} / {(apiLimits?.angel_api?.daily_limit || 100000).toLocaleString()} calls
              </div>
            </div>

            {/* WebSocket Stats */}
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50">
              <div className="flex justify-between items-center">
                <span className="text-sm font-medium text-dark-text">WebSocket Messages</span>
                <span className="text-sm font-mono text-info font-bold">
                  {apiLimits?.websocket?.messages_per_second || 0} msg/s
                </span>
              </div>
              {apiLimits?.websocket?.reconnections_today > 0 && (
                <div className="mt-2 text-xs text-warning">
                  ⚠ {apiLimits.websocket.reconnections_today} reconnection(s) today
                </div>
              )}
            </div>

            {/* Disk Usage */}
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50">
              <div className="flex justify-between mb-2 items-center">
                <span className="text-sm font-medium text-dark-text">Disk Space</span>
                <span className="text-sm font-mono text-info font-bold">
                  {apiLimits?.disk_usage?.percentage?.toFixed(1) || 0}%
                </span>
              </div>
              <div className="w-full bg-dark-bg/80 rounded-full h-2.5 overflow-hidden border border-dark-border/30">
                <div
                  className={`h-full rounded-full transition-all duration-500 ${
                    (apiLimits?.disk_usage?.percentage || 0) > 90
                      ? 'bg-gradient-to-r from-loss to-red-400 shadow-[0_0_10px_rgba(255,23,68,0.3)]'
                      : 'bg-gradient-to-r from-info to-blue-400 shadow-[0_0_10px_rgba(14,165,233,0.3)]'
                  }`}
                  style={{ width: `${Math.min(apiLimits?.disk_usage?.percentage || 0, 100)}%` }}
                />
              </div>
              <div className="mt-2 text-xs text-dark-muted text-center">
                {apiLimits?.disk_usage?.used_gb || 0} GB / {apiLimits?.disk_usage?.total_gb || 0} GB
              </div>
            </div>
          </div>
        </div>

        {/* System Health Alerts */}
        <div className="glass-panel p-6 rounded-2xl">
          <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2">
            <AlertTriangle size={20} className="text-loss" />
            Health Alerts
          </h3>
          <div className="space-y-3">
            {/* Error Counts */}
            <div className="grid grid-cols-3 gap-3">
              <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
                <div className={`text-2xl font-bold ${(healthAlerts?.errors_last_hour || 0) > 0 ? 'text-warning' : 'text-dark-muted'}`}>
                  {healthAlerts?.errors_last_hour || 0}
                </div>
                <div className="text-xs text-dark-muted mt-1">Last Hour</div>
              </div>
              <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
                <div className={`text-2xl font-bold ${(healthAlerts?.errors_last_24h || 0) > 10 ? 'text-warning' : 'text-dark-muted'}`}>
                  {healthAlerts?.errors_last_24h || 0}
                </div>
                <div className="text-xs text-dark-muted mt-1">Last 24h</div>
              </div>
              <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
                <div className={`text-2xl font-bold ${(healthAlerts?.critical_errors || 0) > 0 ? 'text-loss' : 'text-dark-muted'}`}>
                  {healthAlerts?.critical_errors || 0}
                </div>
                <div className="text-xs text-dark-muted mt-1">Critical</div>
              </div>
            </div>

            {/* Alert Messages */}
            <div className="space-y-2 max-h-40 overflow-y-auto">
              {healthAlerts?.warnings?.map((alert, idx) => (
                <div
                  key={idx}
                  className={`p-3 rounded-lg border text-xs ${
                    alert.severity === 'critical'
                      ? 'bg-loss/10 border-loss/30 text-loss'
                      : alert.severity === 'warning'
                      ? 'bg-warning/10 border-warning/30 text-warning'
                      : 'bg-info/10 border-info/30 text-info'
                  }`}
                >
                  {alert.message}
                </div>
              ))}
              {healthAlerts?.info?.map((alert, idx) => (
                <div
                  key={`info-${idx}`}
                  className="p-3 rounded-lg border bg-profit/10 border-profit/30 text-profit text-xs"
                >
                  ✓ {alert.message}
                </div>
              ))}
              {(!healthAlerts?.warnings || healthAlerts.warnings.length === 0) &&
               (!healthAlerts?.info || healthAlerts.info.length === 0) && (
                <div className="p-3 rounded-lg border bg-dark-surface/30 border-dark-border/50 text-dark-muted text-xs text-center">
                  No active alerts
                </div>
              )}
            </div>
          </div>
        </div>
      </div>

      {/* System Resources */}
      <div className="glass-panel p-6 rounded-2xl">
        <h3 className="text-lg font-bold text-white mb-6 flex items-center gap-2">
          <Cpu size={20} className="text-info" />
          System Resources
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-8">
          <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
            <div className="flex justify-between mb-3 items-center">
              <span className="text-sm font-medium text-dark-text flex items-center gap-2">
                <Cpu size={16} className="text-dark-muted" /> CPU Usage
              </span>
              <span className="text-sm font-mono text-info font-bold">{(metrics.cpu_percent || 0).toFixed(1)}%</span>
            </div>
            <div className="w-full bg-dark-bg/80 rounded-full h-2.5 overflow-hidden border border-dark-border/30">
              <div
                className="bg-gradient-to-r from-info to-blue-400 h-full rounded-full transition-all duration-500 shadow-[0_0_10px_rgba(14,165,233,0.3)]"
                style={{ width: `${Math.min(metrics.cpu_percent || 0, 100)}%` }}
              />
            </div>
          </div>

          <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
            <div className="flex justify-between mb-3 items-center">
              <span className="text-sm font-medium text-dark-text flex items-center gap-2">
                <HardDrive size={16} className="text-dark-muted" /> Memory Usage
              </span>
              <span className="text-sm font-mono text-profit font-bold">{(metrics.memory_percent || 0).toFixed(1)}%</span>
            </div>
            <div className="w-full bg-dark-bg/80 rounded-full h-2.5 overflow-hidden border border-dark-border/30">
              <div
                className="bg-gradient-to-r from-profit to-green-400 h-full rounded-full transition-all duration-500 shadow-[0_0_10px_rgba(0,230,118,0.3)]"
                style={{ width: `${Math.min(metrics.memory_percent || 0, 100)}%` }}
              />
            </div>
          </div>
        </div>
      </div>

      {/* Last Update */}
      <div className="text-center text-xs text-dark-muted/60 font-mono">
        Last updated: {health?.timestamp ? new Date(health.timestamp).toLocaleString() : 'Never'}
      </div>

      {/* Streaming Status */}
      <div className="glass-panel p-6 rounded-2xl">
        <h3 className="text-lg font-bold text-white mb-4 flex items-center gap-2">
          <Radio size={20} className="text-info" />
          WebSocket Streaming
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
          <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
            <div className={`text-2xl font-bold ${boolTone(streamingStatus?.connected)}`}>
              {boolIcon(streamingStatus?.connected)}
            </div>
            <div className="text-xs text-dark-muted mt-1">Connection</div>
          </div>
          <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
            <div className="text-2xl font-bold text-primary">{streamingStatus?.symbols_subscribed?.length || 0}</div>
            <div className="text-xs text-dark-muted mt-1">Symbols</div>
          </div>
          <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
            <div className="text-2xl font-bold text-info">{streamingStatus?.ticks_per_second?.toFixed(1) || 0}</div>
            <div className="text-xs text-dark-muted mt-1">Ticks/sec</div>
          </div>
          <div className="text-center p-3 rounded-xl bg-dark-surface/40 border border-dark-border/50">
            <div className="text-2xl font-bold text-white">{(streamingStatus?.total_ticks || 0).toLocaleString()}</div>
            <div className="text-xs text-dark-muted mt-1">Total Ticks</div>
          </div>
        </div>
        {streamingStatus?.symbols_subscribed && streamingStatus.symbols_subscribed.length > 0 && (
          <div className="mt-4 flex flex-wrap gap-2 justify-center">
            {streamingStatus.symbols_subscribed.map((sym, idx) => (
              <span key={idx} className="px-3 py-1 rounded-full bg-info/10 text-info text-xs font-medium border border-info/20">
                {sym}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Debug payload */}

    </div>
  )
}

export default SystemHealth
