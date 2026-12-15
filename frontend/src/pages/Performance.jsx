import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, Clock, Target, TrendingUp, Activity, Zap, BarChart2, Gauge } from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import ControlBar from '../components/widgets/ControlBar'
import { formatCurrency } from '../utils/formatters'
import { useSessionInfo } from '../hooks/useSessionInfo'
import { usePerformanceStore } from '../stores/performanceStore'
import { useSignalStore } from '../stores/signalStore'

const STATUS_LABELS = {
  STRONG_BULLISH: 'Strong Bullish',
  STRONG_BEARISH: 'Strong Bearish',
  NEUTRAL: 'Neutral',
}

const BIAS_LABELS = {
  CALLS: 'Calls Only',
  PUTS: 'Puts Only',
  BOTH: 'Calls & Puts',
}

// Reusable Glass Card Component with stronger glass effect
const GlassCard = ({ children, className = '' }) => (
  <div className={`glass-card p-5 relative overflow-hidden backdrop-blur-xl bg-dark-card/40 border border-white/5 ${className}`}>
    <div className="absolute top-0 right-0 w-32 h-32 bg-white/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />
    <div className="relative z-10 h-full">{children}</div>
  </div>
)

// Enhanced Stat Box with Glow
const StatBox = ({ icon: Icon, label, value, subtext, colorClass = 'text-white', iconColor = 'text-primary', glowColor = 'primary' }) => (
  <div className={`glass-panel p-5 rounded-2xl relative overflow-hidden group hover:border-${glowColor}/30 transition-all duration-300`}>
    <div className={`absolute inset-0 bg-${glowColor}/5 opacity-0 group-hover:opacity-100 transition-opacity duration-300`} />
    <div className="relative z-10">
      <div className="flex items-center gap-3 mb-4">
        <div className={`w-10 h-10 rounded-xl bg-${glowColor}/10 flex items-center justify-center border border-${glowColor}/20 shadow-[0_0_10px_rgba(0,0,0,0.2)]`}>
          <Icon size={20} className={iconColor} />
        </div>
        <span className="text-xs text-dark-muted font-bold uppercase tracking-wider">{label}</span>
      </div>
      <div className={`text-2xl font-bold tracking-tight ${colorClass} drop-shadow-sm`}>{value}</div>
      {subtext && <div className="text-xs text-dark-muted mt-1 font-medium">{subtext}</div>}
    </div>
  </div>
)

const Performance = () => {
  const session = useSessionInfo()
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [nowMs, setNowMs] = useState(() => Date.now())
  const isMountedRef = useRef(true)

  const report = usePerformanceStore((s) => s.report)
  const marketSentiment = usePerformanceStore((s) => s.marketSentiment)
  const topProfitTrades = usePerformanceStore((s) => s.topProfitTrades)
  const analysisSummary = usePerformanceStore((s) => s.analysisSummary)
  const totalOpportunities = usePerformanceStore((s) => s.totalOpportunities)
  const generatedAt = usePerformanceStore((s) => s.generatedAt)
  const snapshotTs = usePerformanceStore((s) => s.snapshotTs)
  const stale = usePerformanceStore((s) => s.stale)
  const note = usePerformanceStore((s) => s.note)
  const isWarming = usePerformanceStore((s) => s.isWarming)
  const storeLastUpdate = usePerformanceStore((s) => s.lastUpdate)
  const setReport = usePerformanceStore((s) => s.setReport)

  // 🚀 Get live underlying price from signal store (updates on every tick)
  const liveUnderlying = useSignalStore((s) => s.underlying)

  // Resolve Futures Price: Prefer live tick, fallback to report snapshot
  const futuresPrice = useMemo(() => {
    if (liveUnderlying) {
      return typeof liveUnderlying === 'object' ? liveUnderlying.price : liveUnderlying
    }
    return analysisSummary?.futures_price
  }, [liveUnderlying, analysisSummary])

  useEffect(() => {
    isMountedRef.current = true
    return () => { isMountedRef.current = false }
  }, [])

  useEffect(() => {
    if (storeLastUpdate) {
      setLoading(false)
      setError(null)
    }
  }, [storeLastUpdate])

  const fetchProfitReport = useCallback(async (showSpinner = false) => {
    if (!isMountedRef.current) return
    if (showSpinner) setLoading(true)
    try {
      const response = await fetch(buildApiUrl('/api/profit_report'))
      if (!response.ok) throw new Error(`Server responded with ${response.status}`)
      const data = await response.json()
      if (isMountedRef.current) {
        setReport(data)
        setError(null)
      }
    } catch (err) {
      if (err.name === 'AbortError') return
      if (isMountedRef.current) setError(err.message || 'Failed to load performance report')
    } finally {
      if (isMountedRef.current && showSpinner) setLoading(false)
    }
  }, [setReport])

  useEffect(() => {
    fetchProfitReport(true)
    const timer = setInterval(() => fetchProfitReport(false), 5000)
    return () => clearInterval(timer)
  }, [fetchProfitReport])

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [])

  const snapshotAgeLabel = useMemo(() => {
    if (!snapshotTs) return 'N/A'
    const ts = Number(snapshotTs)
    if (!Number.isFinite(ts)) return 'N/A'
    const ageSeconds = Math.max(0, Math.round(nowMs / 1000 - ts))
    if (ageSeconds < 60) return `${ageSeconds}s ago`
    const minutes = Math.floor(ageSeconds / 60)
    if (minutes < 60) return `${minutes}m ago`
    return `${Math.floor(minutes / 60)}h ago`
  }, [snapshotTs, nowMs])

  const formattedGeneratedAt = useMemo(() => {
    if (!generatedAt) return 'N/A'
    try { return new Date(generatedAt).toLocaleString() } catch { return generatedAt }
  }, [generatedAt])

  const handleManualRefresh = () => fetchProfitReport(true)

  // Loading state
  if (loading && !report) {
    return (
      <div className="space-y-6">
        <ControlBar title="Performance Analysis" subtitle="Loading profit report..." showStartStop={false} loading={true} />
        <div className="flex items-center justify-center h-64">
          <div className="animate-spin rounded-full h-10 w-10 border-2 border-primary border-t-transparent shadow-glow-primary"></div>
        </div>
      </div>
    )
  }

  // No trading session — not stuck warming
  if (report?.status === 'no_session') {
    return (
      <div className="space-y-6">
        <ControlBar title="Performance Analysis" subtitle="No active session" showStartStop={false} onRefresh={handleManualRefresh} />
        <GlassCard className="text-center py-16">
          <Target className="w-16 h-16 mx-auto mb-6 text-primary drop-shadow-[0_0_15px_rgba(124,58,237,0.45)]" />
          <h3 className="text-2xl font-bold text-white mb-2">Start a Trading Session</h3>
          <p className="text-dark-muted max-w-md mx-auto mb-6">
            {note || report?.message || 'Performance needs a live instrument session (Welcome → select CRUDEOIL / NIFTY → Start).'}
          </p>
        </GlassCard>
      </div>
    )
  }

  // Warming up state (session active, waiting for option-chain ticks)
  if (isWarming) {
    return (
      <div className="space-y-6">
        <ControlBar title="Performance Analysis" subtitle="System warming up..." showStartStop={false} onRefresh={handleManualRefresh} loading={false} />
        <GlassCard className="text-center py-16">
          <Clock className="w-16 h-16 mx-auto mb-6 text-warning animate-pulse drop-shadow-[0_0_15px_rgba(245,158,11,0.5)]" />
          <h3 className="text-2xl font-bold text-white mb-2">System Warming Up</h3>
          <p className="text-dark-muted max-w-md mx-auto">
            {note || report?.message || 'Collecting initial market data for analysis. Usually 30–90s after session start.'}
          </p>
          {report?.instrument && (
            <p className="text-xs text-dark-muted mt-4 font-mono">Instrument: {report.instrument}</p>
          )}
        </GlassCard>
      </div>
    )
  }

  // Error state
  if (error && !report) {
    return (
      <div className="space-y-6">
        <ControlBar title="Performance Analysis" subtitle="Error loading data" showStartStop={false} onRefresh={handleManualRefresh} />
        <GlassCard className="text-center py-16 border-loss/30">
          <AlertTriangle className="w-16 h-16 mx-auto mb-6 text-loss drop-shadow-[0_0_15px_rgba(239,68,68,0.5)]" />
          <h3 className="text-2xl font-bold text-white mb-2">Failed to Load</h3>
          <p className="text-dark-muted mb-6">{error}</p>
          <button onClick={handleManualRefresh} className="px-6 py-2 bg-dark-surface border border-primary/30 rounded-xl text-primary font-bold hover:bg-primary/10 transition-all shadow-glow-primary/20">
            Retry Connection
          </button>
        </GlassCard>
      </div>
    )
  }

  const sentimentLabel = STATUS_LABELS[marketSentiment?.sentiment] || STATUS_LABELS[marketSentiment?.status] || marketSentiment?.sentiment || 'Neutral'
  const biasLabel = BIAS_LABELS[marketSentiment?.trade_bias] || BIAS_LABELS[marketSentiment?.bias] || marketSentiment?.trade_bias || marketSentiment?.bias

  return (
    <div className="space-y-8 pb-20">
      <ControlBar
        title="Performance Analysis"
        subtitle={session.active
          ? `${session.instrument} on ${session.exchange} • ${totalOpportunities} opportunities analyzed`
          : 'Strategy performance and profit analysis'
        }
        showStartStop={false}
        onRefresh={handleManualRefresh}
        loading={loading}
        statusBadges={(
          <div className="flex items-center gap-3">
            {storeLastUpdate ? (
              <span className="badge-glass text-profit border-profit/30 shadow-glow-profit/20">
                <span className="w-2 h-2 rounded-full bg-profit animate-pulse mr-2" />
                Live Feed
              </span>
            ) : (
              <span className="badge-glass text-dark-muted">Connecting...</span>
            )}
            {stale && <span className="badge-glass text-warning border-warning/30">⚠ Stale Data</span>}
          </div>
        )}
      />

      {/* Summary Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        <StatBox
          icon={TrendingUp}
          label="Market Sentiment"
          value={sentimentLabel}
          subtext={biasLabel ? `Bias: ${biasLabel}` : null}
          colorClass="text-primary neon-text-primary"
          iconColor="text-primary"
          glowColor="primary"
        />
        <StatBox
          icon={Target}
          label="Opportunities"
          value={totalOpportunities}
          subtext="Signals analyzed"
          colorClass="text-info neon-text-info"
          iconColor="text-info"
          glowColor="info"
        />
        <StatBox
          icon={Clock}
          label="Data Age"
          value={snapshotAgeLabel}
          subtext="Last snapshot"
          colorClass="text-warning"
          iconColor="text-warning"
          glowColor="warning"
        />
        <StatBox
          icon={Activity}
          label="Report Time"
          value={formattedGeneratedAt}
          subtext={note}
          colorClass="text-white"
          iconColor="text-profit"
          glowColor="profit"
        />
      </div>

      {/* Analysis Summary */}
      {analysisSummary && (
        <div className="glass-panel rounded-2xl p-8 bg-gradient-to-br from-dark-card/80 to-dark-bg/80 border-dark-border/50 relative overflow-hidden">
          {/* Subtle background glow */}
          <div className="absolute top-0 right-0 w-64 h-64 bg-primary/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />

          <h3 className="text-xl font-bold mb-8 flex items-center gap-3 relative z-10">
            <div className="w-8 h-8 rounded-lg bg-primary/20 flex items-center justify-center">
              <BarChart2 size={18} className="text-primary" />
            </div>
            Analysis Summary
          </h3>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-8 relative z-10">
            <div className="relative group">
              <div className="absolute -inset-2 bg-dark-bg/50 rounded-xl opacity-0 group-hover:opacity-100 transition-opacity" />
              <div className="relative">
                <div className="text-xs text-dark-muted uppercase font-bold tracking-widest mb-2">Futures Price</div>
                <div className="text-4xl font-bold text-white tracking-tight drop-shadow-lg transition-all duration-300">
                  {formatCurrency(futuresPrice)}
                </div>
              </div>
            </div>
            {analysisSummary.avg_iv !== undefined && (
              <div className="relative group">
                <div className="absolute -inset-2 bg-dark-bg/50 rounded-xl opacity-0 group-hover:opacity-100 transition-opacity" />
                <div className="relative">
                  <div className="text-xs text-dark-muted uppercase font-bold tracking-widest mb-2">Avg IV</div>
                  <div className="text-4xl font-bold text-info tracking-tight neon-text-info">{analysisSummary.avg_iv}</div>
                </div>
              </div>
            )}
            {analysisSummary.max_profit_score !== undefined && (
              <div className="relative group">
                <div className="absolute -inset-2 bg-dark-bg/50 rounded-xl opacity-0 group-hover:opacity-100 transition-opacity" />
                <div className="relative">
                  <div className="text-xs text-dark-muted uppercase font-bold tracking-widest mb-2">Max Profit Score</div>
                  <div className="text-4xl font-bold text-profit tracking-tight neon-text-profit">{analysisSummary.max_profit_score}</div>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Top Profit Trades */}
      <div className="glass-panel rounded-2xl overflow-hidden border-dark-border/50">
        <div className="p-6 bg-gradient-to-r from-dark-card to-dark-bg border-b border-dark-border/50 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-qa-gold/10 flex items-center justify-center border border-qa-gold/20 shadow-glow-warning/10">
              <Zap className="text-qa-gold fill-current" />
            </div>
            <div>
              <h3 className="font-bold text-lg text-white">Top Profit Opportunities</h3>
              <div className="text-xs text-dark-muted font-mono">High conviction setups</div>
            </div>
          </div>
          <span className="px-3 py-1 bg-dark-surface rounded-lg border border-dark-border text-xs font-mono text-dark-muted">
            {topProfitTrades.length} TRADES
          </span>
        </div>

        {topProfitTrades.length === 0 ? (
          <div className="text-center py-24 text-dark-muted relative overflow-hidden">
            <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-48 h-48 bg-white/5 rounded-full blur-3xl pointer-events-none" />
            <TrendingUp className="w-16 h-16 mx-auto mb-4 opacity-20 relative z-10" />
            <p className="text-lg font-medium relative z-10">No high-conviction opportunities found yet</p>
          </div>
        ) : (
          <div className="overflow-x-auto max-h-[600px] scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent">
            <table className="w-full text-sm">
              <thead className="bg-dark-surface/50 backdrop-blur-sm sticky top-0 z-20">
                <tr className="text-left text-xs uppercase tracking-wider text-dark-muted border-b border-dark-border/50">
                  <th className="px-6 py-4 font-bold opacity-80">Symbol</th>
                  <th className="px-6 py-4 font-bold opacity-80">Type</th>
                  <th className="px-6 py-4 font-bold opacity-80 text-right">LTP</th>
                  <th className="px-6 py-4 font-bold opacity-80 text-right">IV</th>
                  <th className="px-6 py-4 font-bold opacity-80 text-right">Delta</th>
                  <th className="px-6 py-4 font-bold opacity-80 text-right">Score</th>
                  <th className="px-6 py-4 font-bold opacity-80">Signal</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-dark-border/20">
                {topProfitTrades.map((trade, idx) => (
                  <tr key={idx} className="hover:bg-white/[0.03] transition-colors group relative">
                    <td className="px-6 py-5 font-bold text-white group-hover:text-primary transition-colors font-mono">
                      {trade.symbol || trade.trading_symbol || 'N/A'}
                    </td>
                    <td className="px-6 py-5">
                      <span className={`px-3 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider ${(trade.option_type || trade.type) === 'CE'
                        ? 'bg-profit/10 text-profit border border-profit/20 shadow-[0_0_10px_rgba(16,185,129,0.1)]'
                        : 'bg-loss/10 text-loss border border-loss/20 shadow-[0_0_10px_rgba(239,68,68,0.1)]'
                        }`}>
                        {trade.option_type || trade.type || 'N/A'}
                      </span>
                    </td>
                    <td className="px-6 py-5 text-right font-mono text-white text-base">
                      {formatCurrency(trade.ltp)}
                    </td>
                    <td className="px-6 py-5 text-right font-mono text-info group-hover:text-info-light transition-colors">
                      {trade.iv || 'N/A'}
                    </td>
                    <td className="px-6 py-5 text-right font-mono text-dark-text opacity-80">
                      {trade.delta || 'N/A'}
                    </td>
                    <td className="px-6 py-5 text-right font-mono font-bold text-lg text-profit neon-text-profit">
                      {trade.profit_score || 'N/A'}
                    </td>
                    <td className="px-6 py-5">
                      <span className={`px-3 py-1 rounded-md text-[10px] font-bold uppercase tracking-wider flex w-fit items-center gap-1 ${trade.signal === 'HIGH'
                        ? 'bg-profit/10 text-profit border border-profit/20 shadow-[0_0_12px_rgba(16,185,129,0.3)] animate-pulse'
                        : 'bg-warning/10 text-warning border border-warning/20'
                        }`}>
                        {trade.signal === 'HIGH' && <Zap size={10} className="fill-current" />}
                        {trade.signal || 'N/A'}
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
  )
}

export default Performance
