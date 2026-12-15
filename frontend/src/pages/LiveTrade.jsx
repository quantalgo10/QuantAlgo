import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Package, Info, Signal, Activity, AlertOctagon, Power, ShieldOff, Timer } from 'lucide-react'
import toast from 'react-hot-toast'
import { buildApiUrl } from '../utils/env'
import { useLiveTradeStore } from '../stores/liveTradeStore'
import useLiveTradeSocket from '../hooks/useLiveTradeSocket'
import { useSessionInfo } from '../hooks/useSessionInfo'
import ControlBar from '../components/widgets/ControlBar'
import SessionSummary from '../components/widgets/SessionSummary'
import { formatCurrency } from '../utils/formatters'

const API_KEY = import.meta.env?.VITE_BACKEND_API_KEY || import.meta.env?.VITE_API_KEY || ''

const LiveTrade = () => {
  const sessionInfo = useSessionInfo()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const setSummary = useLiveTradeStore((state) => state.setSummary)
  const status = useLiveTradeStore((state) => state.status)
  const positions = useLiveTradeStore((state) => state.positions)
  const orders = useLiveTradeStore((state) => state.orders)
  const riskControls = useLiveTradeStore((state) => state.riskControls)
  const socketConnected = useLiveTradeStore((state) => state.socketConnected)
  const lastSummaryAt = useLiveTradeStore((state) => state.lastSummaryAt)
  const { latestSignal } = useLiveTradeSocket(true)
  
  const isMountedRef = useRef(true)
  const [killSwitchActive, setKillSwitchActive] = useState(false)
  const [emergencyLoading, setEmergencyLoading] = useState(false)
  const [circuitBreaker, setCircuitBreaker] = useState(null)

  useEffect(() => {
    isMountedRef.current = true
    return () => { isMountedRef.current = false }
  }, [])

  const authHeaders = useMemo(() => (API_KEY ? { 'X-API-Key': API_KEY } : {}), [])

  const fetchJson = useCallback(async (path, init = {}) => {
    const response = await fetch(buildApiUrl(path), {
      ...init,
      credentials: 'include',
      headers: {
        'Content-Type': 'application/json',
        ...(init.headers || {}),
        ...authHeaders,
      }
    })
    const data = await response.json().catch(() => ({}))
    if (!response.ok) {
      throw new Error(data.detail || data.message || data.error || 'Unexpected server error')
    }
    return data
  }, [authHeaders])

  // REST fetch for initial load and manual refresh only
  const refreshData = useCallback(async () => {
    if (!isMountedRef.current) return
    setLoading(true)
    setError(null)
    try {
      const summary = await fetchJson('/api/v2/live_trade/summary')
      if (isMountedRef.current) setSummary(summary)
      
      // Fetch circuit breaker status (v9.2)
      try {
        const cbStatus = await fetchJson('/api/circuit_breaker_status')
        if (isMountedRef.current) setCircuitBreaker(cbStatus)
      } catch {
        // Circuit breaker endpoint may not exist in older versions
      }
    } catch (err) {
      console.error('Live trade refresh failed:', err)
      if (isMountedRef.current) {
        setError(err.message)
        toast.error(`Live trade refresh failed: ${err.message}`)
      }
    } finally {
      if (isMountedRef.current) setLoading(false)
    }
  }, [fetchJson, setSummary])

  // Detect WebSocket updates - clear loading when data arrives
  useEffect(() => {
    if (socketConnected && lastSummaryAt) setLoading(false)
  }, [socketConnected, lastSummaryAt])

  // Initial load only
  useEffect(() => {
    refreshData()
  }, [refreshData])

  // Emergency Exit - Kill Switch
  const handleEmergencyExit = useCallback(async () => {
    if (!window.confirm('🚨 EMERGENCY EXIT\n\nThis will immediately close ALL open positions at market price.\n\nAre you absolutely sure?')) {
      return
    }
    
    setEmergencyLoading(true)
    try {
      const response = await fetch(buildApiUrl('/api/emergency_exit'), {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders,
        }
      })
      const data = await response.json().catch(() => ({}))
      
      if (response.ok && data.success) {
        toast.success('🚨 Emergency exit executed - All positions closed')
        setKillSwitchActive(true)
        refreshData()
      } else {
        toast.error(data.error || data.message || 'Emergency exit failed')
      }
    } catch (err) {
      console.error('Emergency exit error:', err)
      toast.error(`Emergency exit failed: ${err.message}`)
    } finally {
      setEmergencyLoading(false)
    }
  }, [authHeaders, refreshData])

  // Reset trading state
  const handleResetTrader = useCallback(async () => {
    if (!window.confirm('Reset global trader state?\n\nThis clears any stuck positions from the system (does NOT close broker positions).')) {
      return
    }
    
    try {
      const response = await fetch(buildApiUrl('/api/reset_global_trader'), {
        method: 'POST',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          ...authHeaders,
        }
      })
      const data = await response.json().catch(() => ({}))
      
      if (response.ok && data.success) {
        toast.success('Trader state reset successfully')
        setKillSwitchActive(false)
        refreshData()
      } else {
        toast.error(data.error || 'Reset failed')
      }
    } catch (err) {
      toast.error(`Reset failed: ${err.message}`)
    }
  }, [authHeaders, refreshData])

  const tradesToday = riskControls?.trades_today ?? status?.total_trades

  return (
    <div className="space-y-6">
      <ControlBar
        title="Live Trade"
        subtitle={sessionInfo.active 
          ? `${sessionInfo.instrument} on ${sessionInfo.exchange} • Real-account trading`
          : 'Real-account trading controls and monitoring'
        }
        showStartStop={false}
        onRefresh={refreshData}
        statusBadges={(
          <span className="text-dark-muted text-xs flex items-center gap-2">
            <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded ${socketConnected ? 'bg-profit/10 text-profit-light' : 'bg-warning/10 text-warning-light'}`}>
              <Signal className="w-3 h-3" /> {socketConnected ? 'Live' : 'Offline'}
            </span>
            {socketConnected
              ? <span className="text-profit">● Real-time via WebSocket</span>
              : <span className="text-warning">Reconnecting...</span>
            }
          </span>
        )}
      />

      {error && (
        <div className="card p-4 border border-loss/40 text-loss-light text-sm">
          {error}
        </div>
      )}

      {/* Circuit Breaker Status Banner (v9.2) */}
      {circuitBreaker?.active && (
        <div className="card p-4 border-2 border-warning bg-warning/10 animate-pulse">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div className="flex items-center gap-3">
              <ShieldOff className="w-6 h-6 text-warning" />
              <div>
                <h3 className="font-bold text-warning">🛡️ Circuit Breaker Active</h3>
                <p className="text-sm text-warning/80">
                  Trading paused due to {circuitBreaker.threshold || 3} rapid losses. 
                  Auto-resumes in {circuitBreaker.remaining_seconds || 0}s
                </p>
              </div>
            </div>
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2 text-warning font-mono">
                <Timer className="w-4 h-4" />
                <span className="text-lg font-bold">{Math.floor((circuitBreaker.remaining_seconds || 0) / 60)}:{String((circuitBreaker.remaining_seconds || 0) % 60).padStart(2, '0')}</span>
              </div>
              <button
                onClick={async () => {
                  try {
                    await fetchJson('/api/admin/settings/circuit_breaker/reset', { method: 'POST' })
                    toast.success('Circuit breaker reset')
                    refreshData()
                  } catch (err) {
                    toast.error(`Reset failed: ${err.message}`)
                  }
                }}
                className="px-3 py-1.5 text-sm font-medium rounded-lg border border-warning/50 text-warning hover:bg-warning/20 transition-colors"
              >
                Reset Now
              </button>
            </div>
          </div>
        </div>
      )}

      <SessionSummary
        pnl={status?.daily_pnl}
        activity={{
          orders: status?.total_orders ?? orders.length,
          open: positions.length
        }}
        slot2={(
          <>
            <span className="text-xs text-dark-muted uppercase tracking-wider mb-1 font-medium">Available Margin</span>
            <div className="text-2xl font-mono font-bold text-info tracking-tight">
              {formatCurrency(status?.available_margin || status?.current_capital || status?.account_balance || 0)}
            </div>
          </>
        )}
        slot3={(
          <>
            <span className="text-xs text-dark-muted uppercase tracking-wider mb-1 font-medium">Risk Limits</span>
            <div className="flex flex-col gap-1">
              <div className="flex justify-between text-xs">
                <span className="text-dark-muted">Trades:</span>
                <span className="text-white font-mono">{tradesToday || 0}/{riskControls?.max_trades_per_day || '∞'}</span>
              </div>
              <div className="flex justify-between text-xs">
                <span className="text-dark-muted">Limit:</span>
                <span className="text-white font-mono">₹{riskControls?.daily_pnl_limit || '∞'}</span>
              </div>
            </div>
          </>
        )}
      />

      {/* Emergency Controls */}
      <div className="card p-4 border border-dark-border/50 bg-dark-card/30">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
          <div className="flex items-center gap-3">
            <AlertOctagon className={`w-6 h-6 ${killSwitchActive ? 'text-loss animate-pulse' : 'text-warning'}`} />
            <div>
              <h3 className="font-semibold text-sm">Emergency Controls</h3>
              <p className="text-xs text-dark-muted">Kill switch and trader reset</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={handleResetTrader}
              className="px-4 py-2 text-sm font-medium rounded-lg border border-warning/30 text-warning hover:bg-warning/10 transition-colors flex items-center gap-2"
            >
              <Power className="w-4 h-4" />
              Reset Trader
            </button>
            <button
              onClick={handleEmergencyExit}
              disabled={emergencyLoading}
              className={`px-4 py-2 text-sm font-bold rounded-lg transition-all flex items-center gap-2 ${
                emergencyLoading 
                  ? 'bg-dark-surface text-dark-muted cursor-not-allowed'
                  : 'bg-loss/20 border-2 border-loss text-loss hover:bg-loss hover:text-white'
              }`}
            >
              <AlertOctagon className="w-4 h-4" />
              {emergencyLoading ? 'Exiting...' : '🚨 EMERGENCY EXIT'}
            </button>
          </div>
        </div>
        {killSwitchActive && (
          <div className="mt-3 p-3 bg-loss/10 border border-loss/30 rounded-lg">
            <p className="text-sm text-loss font-medium flex items-center gap-2">
              <AlertOctagon className="w-4 h-4" />
              Kill switch activated - Trading halted. Click "Reset Trader" to resume.
            </p>
          </div>
        )}
      </div>

      {latestSignal && (
        <div className="card p-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <p className="text-xs uppercase tracking-widest text-dark-muted">Latest Strategy Event</p>
            <p className="text-lg font-semibold">
              {latestSignal.option_type} {latestSignal.signal} @ ₹{latestSignal.price?.toFixed?.(2) || latestSignal.price}
            </p>
            <p className="text-xs text-dark-muted">{latestSignal.message || latestSignal.status} · {latestSignal.event_type || latestSignal.mode}</p>
          </div>
          <div className="text-xs text-dark-muted">{latestSignal.timestamp || latestSignal.receivedAt}</div>
        </div>
      )}

      <div className="space-y-6">
        <div className="card p-0 overflow-hidden border border-dark-border/50">
          <div className="p-6 border-b border-dark-border/50 flex items-center justify-between bg-dark-card/50">
            <h3 className="text-lg font-bold flex items-center gap-2">
              <Package className="w-5 h-5 text-warning" />
              Live Positions
            </h3>
            <span className="text-xs font-mono bg-dark-bg px-2 py-1 rounded text-dark-muted">{positions.length} ACTIVE</span>
          </div>
          {positions.length === 0 ? (
            <div className="text-center py-12 text-dark-muted bg-dark-bg/20">
              <Package className="w-12 h-12 mx-auto mb-3 opacity-20" />
              <p>No live positions to display</p>
            </div>
          ) : (
            <div className="overflow-auto max-h-[400px] scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
              <table className="w-full relative text-sm">
                <thead className="bg-dark-card sticky top-0 z-10 shadow-sm">
                  <tr className="text-left text-xs uppercase tracking-wider text-dark-muted">
                    <th className="px-6 py-3 font-medium">Symbol</th>
                    <th className="px-6 py-3 font-medium text-right">Qty</th>
                    <th className="px-6 py-3 font-medium text-right">Avg Price</th>
                    <th className="px-6 py-3 font-medium text-right">Current</th>
                    <th className="px-6 py-3 font-medium text-right">P&amp;L</th>
                    <th className="px-6 py-3 font-medium text-right">Duration</th>
                    <th className="px-6 py-3 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dark-border/30">
                  {positions.map((pos, idx) => {
                    const avgPrice = Number(pos.avg_price) || 0
                    const current = Number(pos.current_price ?? avgPrice)
                    const qty = Number(pos.quantity ?? pos.qty ?? 0)
                    const pnl = (current - avgPrice) * qty
                    return (
                      <tr key={`${pos.symbol}-${idx}`} className="group">
                        <td className="px-6 py-3 font-bold text-white tracking-wide">{pos.symbol}</td>
                        <td className="px-6 py-3 text-right font-mono text-dark-muted group-hover:text-white font-medium">{qty || '--'}</td>
                        <td className="px-6 py-3 text-right font-mono text-dark-muted font-medium">{avgPrice ? formatCurrency(avgPrice) : '--'}</td>
                        <td className="px-6 py-3 text-right font-mono text-white font-medium">{current ? formatCurrency(current) : '--'}</td>
                        <td className={`px-6 py-3 text-right font-mono font-bold ${pnl >= 0 ? 'text-profit' : 'text-loss'}`}>
                          {qty ? formatCurrency(pnl) : '--'}
                        </td>
                        <td className="px-6 py-3 text-right text-xs font-mono text-dark-muted">{pos.duration || pos.entry_time || '—'}</td>
                        <td className="px-6 py-3 text-xs font-medium text-white">
                          <span className={`px-2 py-1 rounded-full text-[10px] uppercase font-bold tracking-wider border ${pos.status === 'OPEN' ? 'bg-profit/10 text-profit border-profit/20' : 'bg-dark-surface text-dark-muted border-dark-border'}`}>
                            {pos.status || 'OPEN'}
                          </span>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        <div className="card p-0 overflow-hidden border border-dark-border/50">
          <div className="p-6 border-b border-dark-border/50 flex items-center justify-between bg-dark-card/50">
            <h3 className="text-lg font-bold flex items-center gap-2">
              <Activity className="w-5 h-5 text-primary" />
              Live Order Book
            </h3>
            <span className="text-xs font-mono bg-dark-bg px-2 py-1 rounded text-dark-muted">{orders.length} TODAY</span>
          </div>
          {orders.length === 0 ? (
            <div className="text-center py-12 text-dark-muted bg-dark-bg/20">
              <Activity className="w-12 h-12 mx-auto mb-3 opacity-20" />
              <p>No live orders recorded yet</p>
            </div>
          ) : (
            <div className="overflow-auto max-h-[400px] scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
              <table className="w-full text-sm relative">
                <thead className="bg-dark-card sticky top-0 z-10 shadow-sm">
                  <tr className="text-left text-xs uppercase tracking-wider text-dark-muted">
                    <th className="px-6 py-3 font-medium">Time</th>
                    <th className="px-6 py-3 font-medium">Order ID</th>
                    <th className="px-6 py-3 font-medium">Symbol</th>
                    <th className="px-6 py-3 font-medium">Reason</th>
                    <th className="px-6 py-3 font-medium">Side</th>
                    <th className="px-6 py-3 font-medium text-right">Qty</th>
                    <th className="px-6 py-3 font-medium text-right">Price</th>
                    <th className="px-6 py-3 font-medium">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dark-border/30">
                  {orders.map(order => (
                    <tr key={`${order.order_id}-${order.timestamp}`} className="group">
                      <td className="px-6 py-3 text-dark-muted font-mono text-xs">{order.timestamp?.split('T')[1]?.split('.')[0] || order.timestamp || '—'}</td>
                      <td className="px-6 py-3 font-mono text-xs text-dark-muted group-hover:text-white transition-colors">{order.order_id}</td>
                      <td className="px-6 py-3 font-bold text-white tracking-wide">{order.symbol}</td>
                      <td className="px-6 py-3">
                        <div className="flex items-center gap-1.5 text-xs text-dark-muted">
                          <Info className="w-3 h-3" />
                          {order.reason || 'Signal'}
                        </div>
                      </td>
                      <td className="px-6 py-3">
                        <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wide border ${order.side === 'BUY' ? 'bg-profit/10 text-profit border-profit/20' : 'bg-loss/10 text-loss border-loss/20'
                          }`}>
                          {order.side}
                        </span>
                      </td>
                      <td className="px-6 py-3 text-right font-mono text-dark-muted font-medium">{order.qty}</td>
                      <td className="px-6 py-3 text-right font-mono text-white font-medium">{order.price ? formatCurrency(order.price) : '--'}</td>
                      <td className="px-6 py-3">
                        <span className={`px-2 py-1 rounded text-[10px] font-bold uppercase tracking-wider border ${
                          ['rejected', 'failed', 'cancelled'].includes(String(order.status || '').toLowerCase())
                            ? 'bg-loss/10 text-loss border-loss/20'
                            : ['complete', 'filled', 'executed', 'open'].includes(String(order.status || '').toLowerCase())
                              ? 'bg-profit/10 text-profit border-profit/20'
                              : 'bg-warning/10 text-warning border-warning/20'
                        }`}>
                          {order.status || '—'}
                        </span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default LiveTrade
