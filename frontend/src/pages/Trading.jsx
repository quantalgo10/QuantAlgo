import React, { useState, useEffect, useCallback, useMemo } from 'react'
import { Activity, Package, RotateCcw, Info } from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import toast from 'react-hot-toast'
import ControlBar from '../components/widgets/ControlBar'
import SessionSummary from '../components/widgets/SessionSummary'
import { useSessionInfo } from '../hooks/useSessionInfo'
import { usePaperTradeStore } from '../stores/paperTradeStore'
import { useSignalStore } from '../stores/signalStore'
import { priceForPosition } from '../utils/positionPricing'

const API_KEY = import.meta.env?.VITE_BACKEND_API_KEY || import.meta.env?.VITE_API_KEY || ''

const Trading = () => {
  const sessionInfo = useSessionInfo()
  const [isAutoTrading, setIsAutoTrading] = useState(true)
  const [loading, setLoading] = useState(true)
  const [lifecycleEvents, setLifecycleEvents] = useState([])

  const authHeaders = useMemo(() => (API_KEY ? { 'X-API-Key': API_KEY } : {}), [])

  // 🚀 Get data from global store (real-time via SocketIO)
  const orders = usePaperTradeStore((s) => s.orders)
  const positions = usePaperTradeStore((s) => s.positions)
  const balance = usePaperTradeStore((s) => s.balance)
  const stats = usePaperTradeStore((s) => s.stats)
  const storeLastUpdate = usePaperTradeStore((s) => s.lastUpdate)
  const setSnapshot = usePaperTradeStore((s) => s.setSnapshot)
  const resetStore = usePaperTradeStore((s) => s.reset)

  // 🚀 Get LIVE CE/PE prices from signal store (tick-by-tick updates)
  const ceLeg = useSignalStore((s) => s.ce)
  const peLeg = useSignalStore((s) => s.pe)

  // 🚀 Compute positions with LIVE prices (recalculates on every tick)
  const livePositions = useMemo(() => {
    return positions.map(pos => {
      // Price the position from its OWN contract only. The signal store tracks the
      // current ATM CE/PE; if ATM has moved since entry, that price belongs to a
      // different strike and must not mark this position.
      const livePrice = priceForPosition(pos, ceLeg, peLeg)

      const qty = pos.qty || pos.quantity || 0
      const livePnl = (livePrice - pos.avg_price) * qty

      return {
        ...pos,
        current_price: livePrice,
        pnl: livePnl
      }
    })
  }, [positions, ceLeg, peLeg])

  // Today's total = realized (closed) + unrealized (open). Prefer explicit realizedPnl when present
  // so we never double-count if an API temporarily stuffed unrealized into total_pnl.
  const liveTotalPnl = useMemo(() => {
    const unrealizedPnl = livePositions.reduce((sum, pos) => sum + (pos.pnl || 0), 0)
    const realizedPnl = (stats.realizedPnl != null ? stats.realizedPnl : stats.totalPnl) || 0
    return realizedPnl + unrealizedPnl
  }, [livePositions, stats.totalPnl, stats.realizedPnl])

  const PAPER_TRADE_API = '/api/v2/paper_trade'

  // Sync current auto-trading enabled state from backend (do NOT force-enable on every visit)
  useEffect(() => {
    const fetchTradingState = async () => {
      try {
        const res = await fetch(buildApiUrl(`${PAPER_TRADE_API}/stats`), {
          headers: { ...authHeaders }
        })
        if (res.ok) {
          const data = await res.json()
          if (typeof data.enabled === 'boolean') {
            setIsAutoTrading(data.enabled)
          }
        }
      } catch (err) {
        console.error('Failed to fetch paper trading status:', err)
      }
    }
    fetchTradingState()
  }, [authHeaders])

  // Order Lifecycle Audit V1 timeline (append-only decision history)
  const refreshLifecycle = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/v2/lifecycle/events?limit=40'))
      if (!res.ok) return
      const data = await res.json()
      if (data.success) setLifecycleEvents(data.events || [])
    } catch (err) {
      console.debug('Lifecycle fetch skipped', err)
    }
  }, [])

  useEffect(() => {
    refreshLifecycle()
    const t = setInterval(refreshLifecycle, 15000)
    return () => clearInterval(t)
  }, [refreshLifecycle, storeLastUpdate])

  // Detect WebSocket updates - clear loading when data arrives
  useEffect(() => {
    if (storeLastUpdate) setLoading(false)
  }, [storeLastUpdate])

  // REST fetch for initial load and manual refresh only
  const refreshData = useCallback(async () => {
    setLoading(true)
    try {
      const [ordersRes, positionsRes] = await Promise.all([
        fetch(buildApiUrl(`${PAPER_TRADE_API}/orders`)),
        fetch(buildApiUrl(`${PAPER_TRADE_API}/positions`))
      ])

      const ordersData = await ordersRes.json()
      const positionsData = await positionsRes.json()

      if (ordersRes.ok && positionsRes.ok) {
        setSnapshot({
          orders: ordersData.orders || [],
          positions: positionsData.positions || [],
          balance: positionsData.balance ?? ordersData.balance ?? null,
          stats: {
            total_pnl: positionsData.stats?.total_pnl ?? 0,
            win_rate: ordersData.stats?.win_rate ?? 0,
          }
        })
      }
    } catch (err) {
      console.error('Failed to refresh data:', err)
    } finally {
      setLoading(false)
    }
  }, [setSnapshot])

  // Initial load only
  useEffect(() => {
    refreshData()
  }, [refreshData])

  const closePosition = async position => {
    const qty = position.qty || position.quantity || 0
    if (!qty || !confirm(`Close position: ${position.symbol} (${qty} qty)?`)) return

    try {
      const payload = {
        symbol: position.symbol,
        trading_symbol: position.symbol,
        side: 'SELL',
        qty,
        price: position.current_price || position.avg_price,
        order_type: 'MARKET'
      }

      const res = await fetch(buildApiUrl(`${PAPER_TRADE_API}/manual_order`), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })

      if (res.ok) {
        toast.success(`✅ Position closed: ${position.symbol}`)
      } else {
        const data = await res.json()
        toast.error(`❌ Close failed: ${data.error}`)
      }
    } catch (err) {
      toast.error(`❌ Network error: ${err.message}`)
    }
  }

  const resetAccount = async () => {
    if (!confirm('Reset paper trading account? This will clear all positions and reset balance to ₹5,00,000.')) return

    try {
      const res = await fetch(buildApiUrl(`${PAPER_TRADE_API}/reset`), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' }
      })

      if (res.ok) {
        toast.success('✅ Account reset successfully!')
        resetStore()
        refreshData()
      } else {
        const data = await res.json()
        toast.error(`❌ Reset failed: ${data.error}`)
      }
    } catch (err) {
      toast.error(`❌ Network error: ${err.message}`)
    }
  }

  return (
    <div className="space-y-6">
      <ControlBar
        title="Paper Trading"
        subtitle={sessionInfo.active
          ? `${sessionInfo.instrument} on ${sessionInfo.exchange} • Virtual trading`
          : 'Risk-free virtual trading environment'
        }
        isRunning={isAutoTrading}
        showStartStop={false}
        onRefresh={refreshData}
        loading={loading}
        statusBadges={(
          <span className="text-dark-muted text-xs">
            {storeLastUpdate
              ? <><span className="text-profit">● Live</span> — real-time via WebSocket</>
              : 'Waiting for data...'
            }
          </span>
        )}
        extraActions={(
          <button
            onClick={resetAccount}
            className="btn btn-ghost p-2 text-loss hover:bg-loss/10 rounded-md transition-all"
            title="Reset Account"
          >
            <RotateCcw className="w-4 h-4" />
          </button>
        )}
      />

      <SessionSummary
        pnl={liveTotalPnl}
        activity={{
          orders: stats.todaysOrders,
          open: livePositions.length
        }}
        slot2={(
          <>
            <span className="text-xs text-dark-muted uppercase tracking-wider mb-1 font-medium">Win / Loss</span>
            <div className="flex items-baseline gap-2">
              <span className="text-2xl font-bold text-white">{stats.wins}W</span>
              <span className="text-lg text-dark-muted">/</span>
              <span className="text-2xl font-bold text-dark-muted">{stats.losses}L</span>
              {(stats.wins + stats.losses > 0) && (
                <span className="text-xs font-medium text-profit bg-profit/10 px-1.5 py-0.5 rounded ml-2">
                  {stats.winRate.toFixed(0)}%
                </span>
              )}
            </div>
          </>
        )}
        slot3={(
          <>
            <span className="text-xs text-dark-muted uppercase tracking-wider mb-1 font-medium">Account Balance</span>
            <div className="text-2xl font-mono font-bold text-info tracking-tight">
              {balance != null
                    ? `₹${Number(balance).toLocaleString('en-IN', { maximumFractionDigits: 0 })}`
                    : '—'}
            </div>
          </>
        )}
      />

      <div className="space-y-6">
        {/* Open Positions */}
        <div className="card p-0 overflow-hidden border border-dark-border/50">
          <div className="p-6 border-b border-dark-border/50 flex items-center justify-between bg-dark-card/50">
            <h3 className="text-lg font-bold flex items-center gap-2">
              <Package className="w-5 h-5 text-warning" />
              Open Positions
            </h3>
            <span className="text-xs font-mono bg-dark-bg px-2 py-1 rounded text-dark-muted">{livePositions.length} ACTIVE</span>
          </div>

          {livePositions.length === 0 ? (
            <div className="text-center py-12 text-dark-muted bg-dark-bg/20">
              <Package className="w-12 h-12 mx-auto mb-3 opacity-20" />
              <p>No open positions</p>
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[400px] scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
              <table className="w-full text-sm">
                <thead className="bg-dark-card sticky top-0 z-10 shadow-sm">
                  <tr className="text-left text-xs uppercase tracking-wider text-dark-muted">
                    <th className="px-6 py-3 font-medium">Symbol</th>
                    <th className="px-6 py-3 font-medium text-right">Qty</th>
                    <th className="px-6 py-3 font-medium text-right">Avg Price</th>
                    <th className="px-6 py-3 font-medium text-right">Current</th>
                    <th className="px-6 py-3 font-medium text-right">P&L</th>
                    <th className="px-6 py-3 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dark-border/30">
                  {livePositions.map((pos, idx) => {
                    const currentPrice = pos.current_price
                    const entryQty = pos.qty || pos.quantity || 0
                    const pnl = pos.pnl

                    return (
                      <tr key={idx} className="hover:bg-white/5 transition-colors group">
                        <td className="px-6 py-3 font-medium text-white">{pos.symbol}</td>
                        <td className="px-6 py-3 text-right font-mono text-dark-muted group-hover:text-white">{entryQty}</td>
                        <td className="px-6 py-3 text-right font-mono text-dark-muted">₹{pos.avg_price?.toFixed(2)}</td>
                        <td className="px-6 py-3 text-right font-mono text-white">₹{currentPrice?.toFixed(2)}</td>
                        <td className={`px-6 py-3 text-right font-mono font-medium ${pnl >= 0 ? 'text-profit' : 'text-loss'}`}>
                          {pnl >= 0 ? '+' : ''}₹{pnl.toFixed(2)}
                        </td>
                        <td className="px-6 py-3 text-right">
                          <button
                            onClick={() => closePosition(pos)}
                            className="text-xs px-3 py-1.5 bg-loss/10 text-loss hover:bg-loss/20 border border-loss/20 rounded transition-all"
                          >
                            Close
                          </button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Recent Orders */}
        <div className="card p-0 overflow-hidden border border-dark-border/50">
          <div className="p-6 border-b border-dark-border/50 flex items-center justify-between bg-dark-card/50">
            <h3 className="text-lg font-bold flex items-center gap-2">
              <Activity className="w-5 h-5 text-primary" />
              Recent Orders
            </h3>
            <span className="text-xs font-mono bg-dark-bg px-2 py-1 rounded text-dark-muted">LAST 24H</span>
          </div>

          {orders.length === 0 ? (
            <div className="text-center py-12 text-dark-muted bg-dark-bg/20">
              <Activity className="w-12 h-12 mx-auto mb-3 opacity-20" />
              <p>No orders yet</p>
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[500px] scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
              <table className="w-full text-sm">
                <thead className="bg-dark-card sticky top-0 z-10 shadow-sm">
                  <tr className="text-left text-xs uppercase tracking-wider text-dark-muted">
                    <th className="px-6 py-3 font-medium">Time</th>
                    <th className="px-6 py-3 font-medium">Symbol</th>
                    <th className="px-6 py-3 font-medium">Reason</th>
                    <th className="px-6 py-3 font-medium">Side</th>
                    <th className="px-6 py-3 font-medium text-right">Qty</th>
                    <th className="px-6 py-3 font-medium text-right">Price</th>
                    <th className="px-6 py-3 font-medium">Status</th>
                    <th className="px-6 py-3 font-medium text-right">P&L</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dark-border/30">
                  {orders.slice(0, 20).map((order, idx) => (
                    <tr key={idx} className="hover:bg-white/5 transition-colors">
                      <td className="px-6 py-3 text-dark-muted font-mono text-xs">{order.timestamp?.split('T')[1]?.split('.')[0] || order.timestamp}</td>
                      <td className="px-6 py-3 font-medium text-white">{order.symbol}</td>
                      <td className="px-6 py-3">
                        <div className="flex flex-col gap-0.5 text-xs text-dark-muted">
                          <div className="flex items-center gap-1.5">
                            <Info className="w-3 h-3" />
                            {order.reason || 'Signal'}
                          </div>
                          {order.event_phase && (
                            <span className="text-[10px] uppercase tracking-wide text-dark-muted/70">
                              {order.event_phase}
                              {order.detail ? ` · ${order.detail}` : ''}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="px-6 py-3">
                        <span className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wide ${order.side === 'BUY' ? 'bg-profit/10 text-profit border border-profit/20' : 'bg-loss/10 text-loss border border-loss/20'
                          }`}>
                          {order.side}
                        </span>
                      </td>
                      <td className="px-6 py-3 text-right font-mono text-dark-muted">{order.qty}</td>
                      <td className="px-6 py-3 text-right font-mono text-white">₹{order.price ? order.price.toFixed(2) : '--'}</td>
                      <td className="px-6 py-3">
                        <span className={`text-xs font-medium ${
                            String(order.status || '').includes('FILLED') ? 'text-profit' :
                            String(order.status || '').includes('REJECT') ? 'text-loss' : 'text-warning'
                          }`}>
                          {order.status}
                        </span>
                      </td>
                      <td className={`px-6 py-3 text-right font-mono font-medium ${
                          String(order.status || '').includes('REJECT') ? 'text-dark-muted' :
                          order.pnl > 0 ? 'text-profit' : order.pnl < 0 ? 'text-loss' : 'text-dark-muted'
                        }`}>
                        {String(order.status || '').includes('REJECT')
                          ? '—'
                          : (order.pnl ? `₹${order.pnl.toFixed(2)}` : '--')}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>

        {/* Order Lifecycle Audit V1 */}
        <div className="card p-0 overflow-hidden border border-dark-border/50">
          <div className="p-6 border-b border-dark-border/50 flex items-center justify-between bg-dark-card/50">
            <h3 className="text-lg font-bold flex items-center gap-2">
              <Activity className="w-5 h-5 text-primary" />
              Order Lifecycle
            </h3>
            <button
              type="button"
              onClick={refreshLifecycle}
              className="text-xs font-mono bg-dark-bg px-2 py-1 rounded text-dark-muted hover:text-white"
            >
              Refresh
            </button>
          </div>
          {lifecycleEvents.length === 0 ? (
            <div className="text-center py-10 text-dark-muted bg-dark-bg/20 text-sm">
              No lifecycle events yet — SIGNAL → QUALITY → RISK → ORDER → FILLED will appear here.
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[360px] scrollbar-thin">
              <table className="w-full text-sm">
                <thead className="bg-dark-card sticky top-0 z-10">
                  <tr className="text-left text-xs uppercase tracking-wider text-dark-muted">
                    <th className="px-4 py-3 font-medium">Time</th>
                    <th className="px-4 py-3 font-medium">Instrument</th>
                    <th className="px-4 py-3 font-medium">Event</th>
                    <th className="px-4 py-3 font-medium">Status</th>
                    <th className="px-4 py-3 font-medium">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-dark-border/30">
                  {lifecycleEvents.map((ev) => {
                    const ts = String(ev.timestamp || '')
                    const timeBit = ts.includes('T') ? ts.split('T')[1]?.slice(0, 8) : ts.slice(-8)
                    const status = ev.ui_status || ''
                    const statusClass =
                      status === 'FILLED' || status === 'ACCEPTED' || status === 'APPROVED'
                        ? 'text-profit'
                        : status === 'REJECTED' || status === 'BLOCKED' || status === 'FAILED'
                          ? 'text-loss'
                          : 'text-warning'
                    return (
                      <tr key={ev.event_id} className="hover:bg-white/5">
                        <td className="px-4 py-2 font-mono text-xs text-dark-muted">{timeBit}</td>
                        <td className="px-4 py-2 text-white text-xs">{ev.instrument || '—'}</td>
                        <td className="px-4 py-2 text-xs text-dark-muted">{ev.ui_event || ev.event_type}</td>
                        <td className={`px-4 py-2 text-xs font-medium ${statusClass}`}>{status}</td>
                        <td className="px-4 py-2 text-xs text-dark-muted">{ev.reason_code || '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  )
}

export default Trading
