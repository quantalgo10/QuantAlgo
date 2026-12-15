import React, { useEffect, useState, useMemo } from 'react'
import { TrendingUp, Wifi, WifiOff, Activity, BarChart2, Zap } from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import ControlBar from '../components/widgets/ControlBar'
import { useSessionInfo } from '../hooks/useSessionInfo'
import { useTradingModeStore } from '../stores/tradingModeStore'
import { useSignalStore } from '../stores/signalStore'
import { usePaperTradeStore } from '../stores/paperTradeStore'
const API_KEY = import.meta.env?.VITE_BACKEND_API_KEY || import.meta.env?.VITE_API_KEY || ''

const Strategy = () => {
  const sessionInfo = useSessionInfo()

  // 🚀 WebSocket-first: Read signal data from global store (pushed via Socket.IO)
  const ce = useSignalStore(state => state.ce)
  const pe = useSignalStore(state => state.pe)
  const global = useSignalStore(state => state.global)
  const isLive = useSignalStore(state => state.isLive)
  const lastUpdate = useSignalStore(state => state.lastUpdate)
  const setSignalData = useSignalStore(state => state.setSignalData)

  // Performance from paperTradeStore (socket SSOT) — no invented Sharpe / fake zeros
  const paperPositions = usePaperTradeStore(state => state.positions)
  const paperStats = usePaperTradeStore(state => state.stats)
  const closedCount = Number(paperStats?.wins || 0) + Number(paperStats?.losses || 0)
  const hasSessionStats = closedCount > 0 || Number(paperStats?.todaysOrders || 0) > 0
  const performance = useMemo(() => ({
    net_pnl: hasSessionStats ? (paperStats?.netPnl ?? paperStats?.totalPnl ?? null) : null,
    win_rate: closedCount > 0 ? (paperStats?.winRate ?? null) : null,
    total_signals: paperStats?.todaysOrders ?? null,
    avg_hold_time: null,
    max_drawdown: closedCount > 0 && paperStats?.maxDrawdown != null
      ? paperStats.maxDrawdown
      : null,
    sharpe_ratio: null, // not computed in paper stats yet
  }), [paperStats, hasSessionStats, closedCount])

  // Get trading mode from global store
  const tradingMode = useTradingModeStore(state => state.mode)
  const isLiveTrading = tradingMode === 'live'

  const authHeaders = useMemo(() => (API_KEY ? { 'X-API-Key': API_KEY } : {}), [])

  // Fallback: if Socket.IO snapshots aren't arriving, poll the monitor endpoint
  useEffect(() => {
    let intervalId = null
    let cancelled = false

    const fetchMonitor = async () => {
      try {
        const response = await fetch(buildApiUrl('/api/signals/monitor'), {
          headers: { 'Content-Type': 'application/json', ...authHeaders }
        })

        if (!response.ok) {
          return
        }

        const payload = await response.json()
        if (!cancelled && payload) {
          setSignalData(payload)
        }
      } catch {
        // Silent: this is a best-effort fallback; WebSocket is the primary path.
      }
    }

    fetchMonitor()
    intervalId = setInterval(fetchMonitor, isLive ? 10000 : 3000)

    return () => {
      cancelled = true
      if (intervalId) {
        clearInterval(intervalId)
      }
    }
  }, [authHeaders, isLive, setSignalData])

  // Derive market status from signal data — do not invent MEDIUM volatility
  const trend = ce?.indicators?.market_regime || pe?.indicators?.market_regime || null
  const volatility = trend === 'VOLATILE'
    ? 'HIGH'
    : (trend === 'UPTREND' || trend === 'DOWNTREND' || trend === 'TRENDING')
      ? 'LOW'
      : trend
        ? 'UNKNOWN'
        : null

  // Get current positions
  // 🔧 FIX: Check paper positions first, then global trade status from signalStore
  let position = 'No Active Position'
  if (paperPositions && paperPositions.length > 0) {
    // Paper trade positions from usePaperTradeStore
    position = paperPositions.map(p => `${p.symbol} (${p.qty})`).join(', ')
  } else if (global?.active_trade) {
    // Global trader status from signalStore (backend sends active_trade, not position)
    const qty = global.trade_quantity
    position = qty != null
      ? `${global.trade_symbol || global.active_trade} (${qty})`
      : `${global.trade_symbol || global.active_trade}`
  }

  // Time since last update
  const timeSinceUpdate = lastUpdate
    ? Math.round((Date.now() - lastUpdate.getTime()) / 1000)
    : null

  return (
    <div className="space-y-8 pb-10">
      <ControlBar
        title="Strategy Command"
        subtitle={sessionInfo.active
          ? `${sessionInfo.instrument} • ${sessionInfo.exchange}`
          : 'System Idle'
        }
        loading={false}
        showStartStop={false}
        statusBadges={(
          <div className="flex items-center gap-3">
            {isLive && timeSinceUpdate !== null && timeSinceUpdate < 30 ? (
              <span className="badge-glass text-profit border-profit/30 shadow-glow-profit/20">
                <Wifi size={14} />
                Feed live
                <span className="text-white/50 ml-1">({timeSinceUpdate}s)</span>
              </span>
            ) : isLive ? (
              <span className="badge-glass text-warning border-warning/30">
                <WifiOff size={14} />
                Feed stale
                {timeSinceUpdate !== null && (
                  <span className="text-white/50 ml-1">({timeSinceUpdate}s)</span>
                )}
              </span>
            ) : (
              <span className="badge-glass text-warning border-warning/30 animate-pulse">
                <WifiOff size={14} />
                Waiting for feed
              </span>
            )}
          </div>
        )}
      />

      {/* Market Context Grid */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
        <GlassCard>
          <div className="text-sm text-dark-muted font-medium uppercase tracking-wider mb-2">Market Trend</div>
          <div className={`text-3xl font-bold tracking-tight ${trend === 'UPTREND' || trend === 'BULLISH' ? 'text-profit drop-shadow-[0_0_8px_rgba(16,185,129,0.5)]' :
            trend === 'DOWNTREND' || trend === 'BEARISH' ? 'text-loss drop-shadow-[0_0_8px_rgba(239,68,68,0.5)]' :
              trend === 'VOLATILE' ? 'text-qa-gold drop-shadow-[0_0_8px_rgba(251,191,36,0.5)]' :
                'text-dark-muted'
            }`}>
            {trend || '—'}
          </div>
          <div className="h-1 w-full bg-dark-bg mt-3 rounded-full overflow-hidden">
            <div className={`h-full w-full opacity-50 ${trend === 'UPTREND' || trend === 'BULLISH' ? 'bg-profit' :
              trend === 'DOWNTREND' || trend === 'BEARISH' ? 'bg-loss' : 'bg-gray-600'
              }`} />
          </div>
        </GlassCard>

        <GlassCard>
          <div className="text-sm text-dark-muted font-medium uppercase tracking-wider mb-2">Volatility</div>
          <div className={`text-3xl font-bold tracking-tight ${volatility === 'HIGH' ? 'text-loss neon-text-loss' :
            volatility === 'LOW' ? 'text-profit' :
              'text-dark-muted'
            }`}>
            {volatility || '—'}
          </div>
          <div className="flex gap-1 mt-3">
            {[1, 2, 3].map(i => (
              <div key={i} className={`h-1 flex-1 rounded-full ${(volatility === 'HIGH' && i <= 3) || (volatility === 'LOW' && i <= 1)
                ? 'bg-primary' : 'bg-dark-bg'
                }`} />
            ))}
          </div>
        </GlassCard>

        <GlassCard>
          <div className="text-sm text-dark-muted font-medium uppercase tracking-wider mb-2">Trading Mode</div>
          <div className="flex items-center gap-4 mt-1">
            <div className={`flex flex-col ${isLiveTrading ? 'opacity-100' : 'opacity-40 grayscale'}`}>
              <div className="flex items-center gap-2">
                <div className="w-2 h-2 rounded-full bg-loss shadow-[0_0_8px_#ef4444]" />
                <span className="font-bold">LIVE</span>
              </div>
            </div>
            <div className="h-8 w-px bg-dark-border" />
            <div className={`flex flex-col ${!isLiveTrading ? 'opacity-100' : 'opacity-40 grayscale'}`}>
              <div className="flex items-center gap-2">
                <div className="w-2 h-2 rounded-full bg-profit shadow-[0_0_8px_#10b981]" />
                <span className="font-bold">PAPER</span>
              </div>
            </div>
          </div>
        </GlassCard>

        <GlassCard>
          <div className="text-sm text-dark-muted font-medium uppercase tracking-wider mb-2">Active Position</div>
          <div className="text-xl font-bold text-white truncate" title={position}>
            {position !== 'No Active Position' ? (
              <span className="text-primary drop-shadow-[0_0_8px_rgba(59,130,246,0.5)]">{position}</span>
            ) : (
              <span className="text-dark-muted/50">--</span>
            )}
          </div>
          <div className="text-xs text-dark-muted mt-1">Real-time tracking</div>
        </GlassCard>
      </div>

      {/* Main Signal Dashboard - Split View */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
        {/* CE Panel */}
        <div className="glass-panel rounded-2xl overflow-hidden group hover:border-profit/30 transition-all duration-300">
          <div className="p-4 bg-gradient-to-r from-dark-card to-dark-bg border-b border-dark-border flex justify-between items-center group-hover:bg-dark-surface transition-colors">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-profit/10 flex items-center justify-center border border-profit/20 shadow-glow-profit/10">
                <TrendingUp className="text-profit" />
              </div>
              <div>
                <h3 className="font-bold text-lg text-white">CALL (CE)</h3>
                <div className="text-xs font-mono text-profit/80">{ce?.info?.symbol || 'LOADING...'}</div>
              </div>
            </div>
            <div className="px-3 py-1 bg-dark-bg rounded border border-dark-border text-xs font-mono">
              CE
            </div>
          </div>
          <div className="p-6 relative">
            <div className="absolute inset-0 bg-profit/5 opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none" />
            <SignalCard type="CE" data={ce} colorClass="profit" />
          </div>
        </div>

        {/* PE Panel */}
        <div className="glass-panel rounded-2xl overflow-hidden group hover:border-loss/30 transition-all duration-300">
          <div className="p-4 bg-gradient-to-r from-dark-card to-dark-bg border-b border-dark-border flex justify-between items-center group-hover:bg-dark-surface transition-colors">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-loss/10 flex items-center justify-center border border-loss/20 shadow-glow-loss/10">
                <TrendingUp className="text-loss rotate-180" />
              </div>
              <div>
                <h3 className="font-bold text-lg text-white">PUT (PE)</h3>
                <div className="text-xs font-mono text-loss/80">{pe?.info?.symbol || 'LOADING...'}</div>
              </div>
            </div>
            <div className="px-3 py-1 bg-dark-bg rounded border border-dark-border text-xs font-mono">
              PE
            </div>
          </div>
          <div className="p-6 relative">
            <div className="absolute inset-0 bg-loss/5 opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none" />
            <SignalCard type="PE" data={pe} colorClass="loss" />
          </div>
        </div>
      </div>

      {/* Strategy Performance */}
      <div className="glass-panel rounded-2xl p-6">
        <h3 className="text-lg font-bold text-white mb-6 flex items-center gap-3">
          <BarChart2 className="text-primary" />
          Session Performance Metrics
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
          <StatBox
            label="Net P&L"
            value={performance?.net_pnl != null ? `₹${Number(performance.net_pnl).toFixed(2)}` : '—'}
            valueClass={
              performance?.net_pnl == null
                ? undefined
                : performance.net_pnl >= 0
                  ? 'text-profit neon-text-profit'
                  : 'text-loss neon-text-loss'
            }
          />
          <StatBox
            label="Win Rate"
            value={performance?.win_rate != null ? `${Number(performance.win_rate).toFixed(1)}%` : '—'}
          />
          <StatBox
            label="Orders Today"
            value={performance?.total_signals != null ? performance.total_signals : '—'}
          />
          <StatBox label="Avg Hold Time" value="—" />
          <StatBox
            label="Max Drawdown"
            value={performance?.max_drawdown != null ? `${Number(performance.max_drawdown).toFixed(1)}%` : '—'}
            valueClass={performance?.max_drawdown != null ? 'text-loss' : undefined}
          />
          <StatBox label="Sharpe Ratio" value="—" />
        </div>
      </div>
    </div>
  )
}

// Reusable Glass Card
const GlassCard = ({ children, className = '' }) => (
  <div className={`glass-card p-5 flex flex-col justify-center relative overflow-hidden ${className}`}>
    <div className="absolute top-0 right-0 w-20 h-20 bg-white/5 rounded-full blur-2xl -translate-y-1/2 translate-x-1/2" />
    <div className="relative z-10">{children}</div>
  </div>
)

// Helper for Stats
const StatBox = ({ label, value, valueClass = 'text-white' }) => (
  <div className="p-4 bg-dark-bg/40 rounded-xl border border-dark-border/50 text-center hover:bg-dark-bg/60 transition-colors group">
    <div className="text-xs text-dark-muted mb-2 uppercase tracking-wide group-hover:text-white transition-colors">{label}</div>
    <div className={`text-2xl font-bold ${valueClass}`}>{value}</div>
  </div>
)

// Enhanced Signal Card Component
// eslint-disable-next-line no-unused-vars
const SignalCard = ({ type, data, colorClass }) => {
  const latestEval = data?.latest_eval
  const isBuilding = latestEval?.reason === 'persistence_building'
  const isGenerated = latestEval?.status === 'generated'
  const isFiltered = latestEval?.status === 'filtered'

  // Status Badge Logic
  let statusText = 'WAITING FOR SIGNAL'
  let statusBg = 'bg-dark-surface text-dark-muted border-dark-border'
  let glowEffect = ''

  if (isGenerated) {
    statusText = 'SIGNAL GENERATED'
    statusBg = `bg-${colorClass}/10 text-${colorClass} border-${colorClass}/30`
    glowEffect = `shadow-[0_0_15px_rgba(var(--color-${colorClass}),0.3)]`
  } else if (isBuilding) {
    statusText = 'ANALYZING MARKET...'
    statusBg = 'bg-info/10 text-info border-info/30'
    glowEffect = 'animate-pulse'
  } else if (isFiltered) {
    statusText = 'FILTERED'
    statusBg = 'bg-warning/10 text-warning border-warning/30'
  }

  return (
    <div className="space-y-8">
      {/* Top Status Bar */}
      <div className="flex items-center justify-between">
        <div className={`px-4 py-2 rounded-lg border text-sm font-bold tracking-wider flex items-center gap-2 transition-all duration-300 ${statusBg} ${glowEffect}`}>
          {isGenerated && <Zap className="w-4 h-4 fill-current animate-bounce" />}
          {isBuilding && <Activity className="w-4 h-4 animate-spin" />}
          {statusText}
        </div>
        {data?.ltp && (
          <div className="text-right">
            <div className="text-[10px] text-dark-muted uppercase tracking-widest mb-1">Last Traded Price</div>
            <div className={`text-2xl font-mono font-bold text-${colorClass} drop-shadow-[0_0_8px_rgba(0,0,0,0.5)]`}>
              ₹{Number(data.ltp).toFixed(2)}
            </div>
          </div>
        )}
      </div>

      {/* Main Score Display (Gauge Style) */}
      <div className="flex items-center justify-center py-6 relative">
        <div className="relative z-10 text-center">
          <div className="text-xs text-dark-muted uppercase tracking-[0.2em] mb-2">Signal Strength</div>
          <div className={`text-7xl font-bold tracking-tighter transition-all duration-500 ${(latestEval?.signal_score != null && latestEval?.threshold != null && latestEval.signal_score > latestEval.threshold)
            ? `text-${colorClass} drop-shadow-[0_0_20px_rgba(var(--color-${colorClass}),0.4)]`
            : 'text-dark-muted/40'
            }`}>
            {latestEval?.signal_score != null ? latestEval.signal_score.toFixed(3) : '—'}
          </div>
          <div className="inline-flex items-center gap-2 mt-4 px-3 py-1 rounded-full bg-dark-bg border border-dark-border">
            <span className="text-xs text-dark-muted">DYNAMIC THR</span>
            <span className="text-xs font-mono font-bold text-white">
              {latestEval?.threshold != null ? Number(latestEval.threshold).toFixed(3) : '—'}
            </span>
          </div>
        </div>

        {/* Background Radial Glow */}
        <div className={`absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-40 h-40 bg-${colorClass}/5 rounded-full blur-3xl`} />
      </div>

      {/* Details Grid */}
      <div className="grid grid-cols-2 gap-4">
        <div className="p-4 bg-dark-bg/50 rounded-xl border border-dark-border/50 backdrop-blur-sm">
          <div className="text-xs text-dark-muted mb-2 uppercase tracking-wide">Analysis</div>
          <div className={`text-sm font-medium leading-tight ${latestEval?.reason === 'position_already_open' ? 'text-info' :
            latestEval?.reason === 'persistence_building' ? 'text-info' :
              latestEval?.reason === 'trend_misaligned' ? 'text-warning' :
                'text-white'
            }`}>
            {latestEval?.reason?.replace(/_/g, ' ') || 'Waiting for trigger...'}
          </div>
        </div>
        <div className="p-4 bg-dark-bg/50 rounded-xl border border-dark-border/50 backdrop-blur-sm">
          <div className="text-xs text-dark-muted mb-2 uppercase tracking-wide">Raw Signal</div>
          <div className={`text-sm font-mono font-bold ${latestEval?.raw_signal?.includes('BUY') ? `text-${colorClass}` : 'text-dark-muted'
            }`}>
            {latestEval?.raw_signal || 'NONE'}
          </div>
        </div>
      </div>

      {/* Persistence Progress Bar */}
      {isBuilding && latestEval?.persistence_pct !== undefined && (
        <div className="mt-4 p-4 bg-info/5 rounded-xl border border-info/10 animate-fade-in">
          <div className="flex items-center justify-between text-xs mb-3">
            <span className="text-info font-bold flex items-center gap-2">
              <Activity size={12} className="animate-spin" />
              CONFIRMING SIGNAL STABILITY
            </span>
            <span className="font-mono text-info">
              {latestEval.persistence_elapsed?.toFixed(1)}s / {latestEval.persistence_required}s
            </span>
          </div>
          <div className="h-2 bg-dark-bg rounded-full overflow-hidden border border-dark-border/50">
            <div
              className={`h-full bg-gradient-to-r from-info to-${colorClass} rounded-full transition-all duration-300 ease-out shadow-[0_0_10px_rgba(6,182,212,0.5)]`}
              style={{ width: `${Math.min(100, latestEval.persistence_pct || 0)}%` }}
            />
          </div>
        </div>
      )}
    </div>
  )
}

export default Strategy