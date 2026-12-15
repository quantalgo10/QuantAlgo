import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  TrendingUp,
  Activity,
  Zap,
  BarChart2,
  Cpu,
  ArrowUpRight,
  ArrowDownRight,
  Target,
  Clock,
  Unlock,
  Lock
} from 'lucide-react'
import { buildApiUrl } from '../utils/env'
import { formatCurrency, safeFixed } from '../utils/formatters'
import ControlBar from '../components/widgets/ControlBar'
import { useSessionInfo } from '../hooks/useSessionInfo'
import { useSignalStore, selectMonitorPayload } from '../stores/signalStore'
import { usePerformanceStore } from '../stores/performanceStore'

// --- Constants & Helpers ---

const REFRESH_PRESETS = [
  { label: '0.5s', value: 500 },
  { label: '1s', value: 1000 },
  { label: '2s', value: 2000 },
  { label: '5s', value: 5000 },
]

const toNumber = (value) => {
  if (value === null || value === undefined || value === '') return null
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric : null
}

const normaliseText = (value) => (value || '').toString().trim().toLowerCase()

const deriveLegState = (type, payload, stratInfo) => {
  if (!payload) return null

  const latest = payload.latest || null
  const snapshot = latest?.snapshot || payload.snapshot || {}
  const diagnostics = latest?.diagnostics || {}
  const pricing = payload.pricing || {}
  const health = diagnostics.health || {}
  const healthGreeks = health.greeks || {}
  // 🔧 FIX: Also check payload.indicators for strategy_update events
  const baseIndicators = snapshot.indicators || payload.indicators || {}
  const strategyIndicators = stratInfo?.indicators || {}
  const indicators = { ...baseIndicators, ...strategyIndicators }
  const greeks = snapshot.greeks || {}
  const gates = snapshot.gates || {}

  const fastEma = toNumber(indicators.fast_ema)
  const slowEma = toNumber(indicators.slow_ema)
  const sma18 = toNumber(indicators.sma_18 ?? indicators.sma18)
  const macd = toNumber(indicators.macd)
  const macdSignal = toNumber(indicators.macd_signal)
  const volume = toNumber(indicators.volume)
  const volumeMA = toNumber(indicators.volume_ma)
  const rsi = toNumber(indicators.rsi)
  const delta = toNumber(greeks.delta ?? greeks.Delta ?? healthGreeks.delta)
  const theta = toNumber(greeks.theta ?? greeks.Theta ?? healthGreeks.theta)
  // Live tick LTP first — snapshot indicators.ltp was candle-bar and froze the UI
  const optionLtp = toNumber(payload?.ltp ?? pricing.price ?? stratInfo?.ltp ?? indicators.ltp)
  const ivValue = toNumber(health.iv ?? snapshot.iv)
  const volumeRatio = toNumber(health.volume_ratio)
  const oiRatio = toNumber(health.oi_ratio)
  const vix = toNumber(health.vix)

  const signal = snapshot.signal ?? latest?.final_signal ?? stratInfo?.signal ?? null
  const accepted = snapshot.accepted ?? (signal !== null && signal === stratInfo?.signal)
  const reason = snapshot.reason ?? latest?.blocked_reason ?? stratInfo?.blocked_reason ?? null
  const diagSummary = diagnostics.summary ?? diagnostics.reason ?? diagnostics.block_reason ?? health.summary ?? null

  // Align with strategy scoring: long-option → rising option EMA/MACD supportive
  const emaPass = fastEma !== null && slowEma !== null && fastEma > slowEma
  const directionGateRaw = gates.direction
  // Only show pass/fail when backend sent the gate — never infer from EMA
  const directionGate = directionGateRaw
    ? !normaliseText(directionGateRaw).startsWith('blocked')
    : null
  // MACD is a real score component (macd_confirmation) — pass when line > signal
  const macdPass = macd !== null && macdSignal !== null && macd > macdSignal
  const volumePass = typeof health.volume_ok === 'boolean'
    ? health.volume_ok
    : volume !== null && volumeMA !== null && volumeMA > 0 && volume > volumeMA * 1.8
  const greeksPass = typeof health.greeks_ok === 'boolean'
    ? health.greeks_ok
    : delta !== null && (type === 'ce' ? delta > 0 : delta < 0)
  // Match strategy RSI strong band (50–72), not mean-reversion 35/65 UI theater
  const rsiPass = rsi !== null && rsi >= 50 && rsi <= 72

  const indicatorStates = { emaPass, directionGate, macdPass, volumePass, greeksPass, rsiPass }

  const scores = snapshot.scores || {}
  const signalScore = toNumber(
    scores.signal_score
    ?? stratInfo?.latest_eval?.signal_score
    ?? diagnostics.signal_score
  )
  const threshold = toNumber(
    scores.threshold
    ?? stratInfo?.latest_eval?.threshold
    ?? diagnostics.threshold
  )
  // Gauge mirrors backend score vs entry threshold (100% = at threshold). No fake 0.5.
  const percentage = signalScore !== null && threshold != null && threshold > 0
    ? Math.min(100, (signalScore / threshold) * 100)
    : 0

  const strengthInfo = diagnostics.strength || {}
  const normalized = toNumber(strengthInfo.normalized ?? diagnostics.normalized ?? health.quality_score ?? signalScore)
  const notes = Array.isArray(strengthInfo.notes) ? strengthInfo.notes : []
  const isExitSignal = normaliseText(signal) === 'exit'
  const reasonNorm = normaliseText(reason)
  // Match Strategy page: trade_state OPEN → position_already_open (not "awaiting ticks")
  const positionOpen = reasonNorm === 'position_already_open'
    || normaliseText(gates.position_check) === 'already_open'
    || normaliseText(snapshot?.adaptive?.threshold_mode) === 'position_open'
  const blocked = (signal !== null && !accepted) || isExitSignal || positionOpen
  const prettyReason = (value) => {
    const text = (value || '').toString().trim()
    return text ? text.replace(/_/g, ' ') : ''
  }
  let reasonText = ''
  if (isExitSignal) {
    reasonText = 'Exit signal (no fresh entries)'
  } else if (positionOpen) {
    reasonText = 'Position already open'
  } else if (blocked) {
    reasonText = prettyReason(reason) || prettyReason(diagSummary) || 'Awaiting confirmation'
  } else if (reason) {
    reasonText = prettyReason(reason)
  } else if (optionLtp != null) {
    reasonText = signalScore != null ? 'Monitoring score' : 'Live · monitoring'
  } else {
    reasonText = 'Awaiting live ticks...'
  }

  // Soft EQ evidence only — not a Strategy Gate. Green when LTP above SMA18.
  const smaPass = sma18 !== null && optionLtp !== null && optionLtp >= sma18

  const metrics = {
    ema: {
      value: fastEma !== null && slowEma !== null ? `${fastEma.toFixed(2)} / ${slowEma.toFixed(2)}` : '--',
      className: emaPass ? 'text-profit' : 'text-dark-muted',
    },
    sma18: {
      value: sma18 !== null ? sma18.toFixed(2) : '--',
      className: smaPass ? 'text-profit' : sma18 !== null ? 'text-warning' : 'text-dark-muted',
    },
    macd: {
      value: macd !== null && macdSignal !== null ? `${macd.toFixed(2)}/${macdSignal.toFixed(2)}` : '--',
      className: macdPass ? 'text-profit' : 'text-warning',
    },
    iv: {
      value: ivValue !== null ? `${(ivValue * 100).toFixed(1)}%` : '--',
      className: health.iv_ok === false ? 'text-warning' : ivValue !== null ? 'text-profit' : 'text-dark-muted',
    },
    volumeRatio: {
      value: volumeRatio !== null ? `${volumeRatio.toFixed(1)}x` : '--',
      className: volumePass ? 'text-profit' : 'text-warning',
    },
    oiRatio: {
      value: oiRatio !== null ? `${oiRatio.toFixed(1)}x` : '--',
      className: health.oi_ok === false ? 'text-warning' : oiRatio !== null ? 'text-profit' : 'text-dark-muted',
    },
    greeks: {
      value: [
        delta !== null ? `δ ${delta.toFixed(2)}` : null,
        theta !== null ? `θ ${theta.toFixed(1)}` : null,
      ].filter(Boolean).join('  '),
      className: greeksPass ? 'text-profit' : 'text-warning',
    },
    rsi: {
      value: rsi !== null ? rsi.toFixed(0) : '--',
      className: rsiPass ? 'text-profit' : 'text-dark-muted',
    },
  }

  const rawAdaptive = snapshot.adaptive || {}
  const persist = rawAdaptive.persistence_progress || {}
  const adaptive = {
    ...rawAdaptive,
    dynamic_threshold: rawAdaptive.dynamic_threshold ?? rawAdaptive.threshold ?? scores.threshold ?? null,
    persistence_pct: persist.percent ?? rawAdaptive.persistence_pct ?? null,
    persistence_elapsed: persist.elapsed_seconds ?? rawAdaptive.persistence_elapsed ?? null,
    persistence_required: persist.required_seconds ?? rawAdaptive.persistence_required ?? null,
  }

  return {
    type,
    indicatorStates,
    metrics,
    ltp: optionLtp,
    signal,
    score: {
      title: signal || 'No Signal',
      className: signal ? (blocked ? 'text-warning' : (type === 'ce' ? 'text-profit' : 'text-loss')) : 'text-dark-muted',
    },
    strength: {
      signalScore,
      threshold,
      percentage,
      blocked,
      holding: positionOpen,
      reasonText,
      normalized,
      notes,
    },
    adaptive,
    timestamp: latest?.emitted_at || snapshot.timestamp,
    underlyingCandidates: [snapshot.market, diagnostics.ltp, payload.pricing],
    health,
  }
}

const INDICATOR_CONFIG = {
  ce: [
    { key: 'emaPass', label: 'EMA Trend' },
    { key: 'directionGate', label: 'Direction Gate' },
    { key: 'macdPass', label: 'MACD' },
    { key: 'volumePass', label: 'Volume' },
    { key: 'greeksPass', label: 'Greeks' },
    { key: 'rsiPass', label: 'RSI 50-72' },
  ],
  pe: [
    { key: 'emaPass', label: 'EMA Trend' },
    { key: 'directionGate', label: 'Direction Gate' },
    { key: 'macdPass', label: 'MACD' },
    { key: 'volumePass', label: 'Volume' },
    { key: 'greeksPass', label: 'Greeks' },
    { key: 'rsiPass', label: 'RSI 50-72' },
  ],
}

const METRIC_CONFIG = {
  ce: [
    { key: 'ema', label: 'EMA 5/21' },
    { key: 'sma18', label: 'SMA 18' },
    { key: 'macd', label: 'MACD' },
    { key: 'iv', label: 'Im Vol' },
    { key: 'volumeRatio', label: 'Vol Ratio' },
    { key: 'oiRatio', label: 'OI Ratio' },
    { key: 'greeks', label: 'Greeks' },
    { key: 'rsi', label: 'RSI' },
  ],
  pe: [
    { key: 'ema', label: 'EMA 5/21' },
    { key: 'sma18', label: 'SMA 18' },
    { key: 'macd', label: 'MACD' },
    { key: 'iv', label: 'Im Vol' },
    { key: 'volumeRatio', label: 'Vol Ratio' },
    { key: 'oiRatio', label: 'OI Ratio' },
    { key: 'greeks', label: 'Greeks' },
    { key: 'rsi', label: 'RSI' },
  ],
}

const extractUnderlying = (source, depth = 0) => {
  if (!source || typeof source !== 'object' || depth > 4) return null
  const direct = toNumber(source.underlying ?? source.price ?? source.ltp ?? source.last)
  if (direct !== null) return direct
  if (!source.market || source.market === source) return null
  return extractUnderlying(source.market, depth + 1)
}

const resolveUnderlying = (monitor, ceState, peState) => {
  const candidates = [
    monitor?.underlying,
    ...(ceState?.underlyingCandidates || []),
    ...(peState?.underlyingCandidates || [])
  ].filter(Boolean)

  for (const candidate of candidates) {
    const value = extractUnderlying(candidate)
    if (value !== null) return value
  }
  return null
}

const formatTime = (isoString) => {
  if (!isoString) return null
  const date = new Date(isoString)
  return Number.isNaN(date.getTime()) ? null : date.toLocaleTimeString('en-IN', { hour12: false })
}

// --- New Components ---

const GlassCard = ({ children, className = '' }) => (
  <div className={`glass-card p-5 relative overflow-hidden ${className}`}>
    <div className="absolute top-0 right-0 w-32 h-32 bg-white/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2" />
    <div className="relative z-10 h-full">{children}</div>
  </div>
)

const SignalStatusBadge = ({ signal, blocked, holding }) => {
  if (holding) {
    return (
      <span className="px-2 py-1 bg-info/10 border border-info/20 rounded text-xs text-info font-bold flex items-center gap-1">
        <Lock size={10} /> HOLDING
      </span>
    )
  }

  if (!signal) {
    return <span className="px-2 py-1 bg-dark-bg/50 rounded text-xs text-dark-muted font-mono tracking-wide">WAITING</span>
  }

  if (blocked) {
    return (
      <span className="px-2 py-1 bg-warning/10 border border-warning/20 rounded text-xs text-warning font-bold flex items-center gap-1">
        <Lock size={10} /> BLOCKED
      </span>
    )
  }

  return (
    <span className="px-2 py-1 bg-profit/10 border border-profit/20 rounded text-xs text-profit font-bold flex items-center gap-1 animate-pulse">
      <Zap size={10} className="fill-current" /> ACTIVE
    </span>
  )
}

const Gauge = ({ value, total, colorClass, size = 'md' }) => {
  const percent = Math.min(100, Math.max(0, (value / total) * 100))
  const radius = size === 'lg' ? 40 : 25
  const circumference = 2 * Math.PI * radius
  const strokeDashoffset = circumference - (percent / 100) * circumference

  return (
    <div className="relative flex items-center justify-center">
      <svg className="transform -rotate-90" width={size === 'lg' ? 100 : 60} height={size === 'lg' ? 100 : 60}>
        <circle
          cx={size === 'lg' ? 50 : 30}
          cy={size === 'lg' ? 50 : 30}
          r={radius}
          stroke="currentColor"
          strokeWidth="6"
          fill="transparent"
          className="text-dark-bg"
        />
        <circle
          cx={size === 'lg' ? 50 : 30}
          cy={size === 'lg' ? 50 : 30}
          r={radius}
          stroke="currentColor"
          strokeWidth="6"
          fill="transparent"
          strokeDasharray={circumference}
          strokeDashoffset={strokeDashoffset}
          className={`${colorClass} transition-all duration-1000 ease-out`}
          strokeLinecap="round"
        />
      </svg>
      <div className={`absolute text-center ${size === 'lg' ? 'text-2xl' : 'text-xs'} font-bold ${colorClass}`}>
        {Math.round(percent)}%
      </div>
    </div>
  )
}

const StatRow = ({ label, value, status }) => (
  <div className="flex items-center justify-between text-sm py-1 border-b border-dark-border/40 last:border-0 group">
    <span className="text-dark-muted group-hover:text-white transition-colors text-xs uppercase tracking-wide">{label}</span>
    <div className="flex items-center gap-2">
      <span className={`font-mono font-medium ${status === true ? 'text-profit' :
          status === false ? 'text-loss' : 'text-white'
        }`}>{value}</span>
      {status === true && <div className="w-1.5 h-1.5 rounded-full bg-profit shadow-[0_0_5px_#10b981]" />}
      {status === false && <div className="w-1.5 h-1.5 rounded-full bg-loss shadow-[0_0_5px_#ef4444]" />}
    </div>
  </div>
)

const Signals = () => {
  const sessionInfo = useSessionInfo()
  const storeMonitor = useSignalStore(selectMonitorPayload)
  const storeIsLive = useSignalStore((s) => s.isLive)
  const storeProfitReport = usePerformanceStore(state => state.report)

  const [polledMonitor, setPolledMonitor] = useState(null)
  const [strategyStatus, setStrategyStatus] = useState(null)
  const [polledProfitReport, setPolledProfitReport] = useState(null)
  const [error, setError] = useState(null)
  const [refreshMs, setRefreshMs] = useState(5000)
  const [isRunning, setIsRunning] = useState(true)
  const [isManualLoading, setIsManualLoading] = useState(false)
  const isMountedRef = useRef(true)

  const monitor = storeIsLive && storeMonitor?.ce ? storeMonitor : polledMonitor
  // Preference order: Socket Store > Polled Data
  const profitReport = storeProfitReport || polledProfitReport

  const fetchData = useCallback(async (manual = false) => {
    if (manual) setIsManualLoading(true)
    try {
      const [monitorRes, strategyRes, profitRes] = await Promise.all([
        fetch(buildApiUrl('/api/signals/monitor')),
        fetch(buildApiUrl('/api/strategy_status')),
        fetch(buildApiUrl('/api/profit_report')),
      ])

      const mon = await monitorRes.json()
      const strat = strategyRes.ok ? await strategyRes.json() : null
      const prof = profitRes.ok ? await profitRes.json() : null

      if (isMountedRef.current) {
        setPolledMonitor(mon)
        setStrategyStatus(strat)
        setPolledProfitReport(prof)
        setError(null)
      }
    } catch (err) {
      if (isMountedRef.current) setError(err.message)
    } finally {
      if (isMountedRef.current && manual) setIsManualLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchData(true)
    return () => { isMountedRef.current = false }
  }, [fetchData])

  useEffect(() => {
    if (!isRunning) return
    const interval = setInterval(() => fetchData(false), refreshMs)
    return () => clearInterval(interval)
  }, [fetchData, refreshMs, isRunning])

  const ceState = useMemo(() => {
    try {
      return deriveLegState('ce', monitor?.ce, strategyStatus?.ce)
    } catch (err) {
      console.error('CE deriveLegState failed:', err)
      return null
    }
  }, [monitor, strategyStatus])
  const peState = useMemo(() => {
    try {
      return deriveLegState('pe', monitor?.pe, strategyStatus?.pe)
    } catch (err) {
      console.error('PE deriveLegState failed:', err)
      return null
    }
  }, [monitor, strategyStatus])
  const underlyingPrice = useMemo(() => {
    try {
      return resolveUnderlying(monitor, ceState, peState)
    } catch (err) {
      console.error('resolveUnderlying failed:', err)
      return null
    }
  }, [monitor, ceState, peState])

  const lastTickLabel = useMemo(() => {
    // 🔧 FIX: Always prioritize storeMonitor.lastTickTime from tick_heartbeat events
    // This ensures "Last tick" stays fresh even if signal_snapshot data isn't populated yet
    const candidate = storeMonitor?.lastTickTime || monitor?.lastTickTime || monitor?.timestamp || ceState?.timestamp || peState?.timestamp
    return formatTime(candidate)
  }, [storeMonitor?.lastTickTime, monitor, ceState, peState])

  return (
    <div className="space-y-6 pb-20">
      <ControlBar
        title="Live Signal Monitor"
        subtitle={sessionInfo.instrument ? `${sessionInfo.instrument} • ${sessionInfo.exchange}` : 'Detailed Diagnostics'}
        loading={isManualLoading}
        onRefresh={() => fetchData(true)}
        showStartStop={false}
        statusBadges={(
          <div className="flex items-center gap-2">
            <span className="text-xs text-dark-muted font-mono uppercase">Last Tick: {lastTickLabel || '--:--'}</span>
            <div className={`w-2 h-2 rounded-full ${storeIsLive ? 'bg-profit animate-pulse' : 'bg-warning'}`} />
          </div>
        )}
      />

      {error && (
        <div className="p-4 bg-loss/10 border border-loss/30 rounded-lg text-loss flex items-center gap-3">
          <AlertTriangle size={20} />
          <span>{error}</span>
        </div>
      )}

      {/* --- Main Dashboard Grid --- */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">

        {/* Call (CE) Panel */}
        <div className="glass-panel rounded-2xl overflow-hidden group hover:border-profit/30 transition-all duration-300">
          {/* Header */}
          <div className="p-4 bg-gradient-to-r from-dark-card to-dark-bg border-b border-dark-border flex justify-between items-center">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-profit/10 flex items-center justify-center border border-profit/20 shadow-glow-profit/10">
                <TrendingUp className="text-profit" />
              </div>
              <div>
                <h3 className="font-bold text-lg text-white">CALL (CE)</h3>
                <div className="text-xs font-mono text-profit/80">Momentum Long</div>
              </div>
            </div>
            <div className="text-right">
              <div className="text-[10px] text-dark-muted uppercase tracking-widest">LTP</div>
              <div className="text-xl font-mono font-bold text-profit">
                {ceState?.ltp != null ? formatCurrency(ceState.ltp) : '—'}
              </div>
            </div>
          </div>

          <div className="p-6 space-y-6 relative">
            <div className="absolute inset-0 bg-profit/5 opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none" />

            {/* Strength & Signal */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-4">
                <Gauge value={ceState?.strength?.percentage || 0} total={100} colorClass="text-profit" size="lg" />
                <div>
                  <div className="text-sm text-dark-muted uppercase tracking-wider mb-1">Score / Dynamic Thr</div>
                  <div className="text-2xl font-bold text-white">
                    {safeFixed(ceState?.strength?.signalScore, 2)}
                    <span className="text-sm font-normal text-dark-muted">
                      {' '}/ {safeFixed(ceState?.strength?.threshold, 2)}
                    </span>
                  </div>
                </div>
              </div>
              <div className="text-right">
                <SignalStatusBadge
                  signal={ceState?.signal}
                  blocked={ceState?.strength?.blocked}
                  holding={ceState?.strength?.holding}
                />
                <div className="text-xs text-dark-muted mt-2 max-w-[140px] leading-tight">
                  {ceState?.strength?.reasonText ?? 'Awaiting live ticks...'}
                </div>
              </div>
            </div>

            {/* Indicators & Metrics Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <div className="text-xs font-semibold text-profit mb-3 uppercase tracking-wider flex items-center gap-2">
                  <Activity size={12} /> Strategy Gates
                </div>
                <div className="space-y-1">
                  {INDICATOR_CONFIG.ce.map(({ key, label }) => (
                    <div key={key} className="flex items-center justify-between py-1 border-b border-dark-border/30 last:border-0">
                      <span className="text-xs text-dark-muted">{label}</span>
                      {ceState?.indicatorStates?.[key] == null
                        ? <span className="text-dark-muted/50 text-[10px]">—</span>
                        : ceState.indicatorStates[key]
                          ? <span className="text-profit">✔</span>
                          : <span className="text-dark-muted/30">●</span>}
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <div className="text-xs font-semibold text-profit mb-3 uppercase tracking-wider flex items-center gap-2">
                  <Cpu size={12} /> Computed Metrics
                </div>
                <div className="space-y-0">
                  {METRIC_CONFIG.ce.map(({ key, label }) => (
                    <StatRow
                      key={key}
                      label={label}
                      value={ceState?.metrics?.[key]?.value}
                      status={ceState?.metrics?.[key]?.className?.includes('profit')}
                    />
                  ))}
                </div>
              </div>
            </div>

            {/* Adaptive System Footer — only when threshold or persistence is real */}
            {(ceState?.adaptive?.dynamic_threshold != null || ceState?.adaptive?.persistence_pct != null) && (
              <div className="mt-4 p-3 bg-dark-bg/50 rounded-xl border border-dark-border/50 text-xs">
                <div className="flex justify-between items-center mb-1">
                  <span className="text-dark-muted uppercase font-semibold">Adaptive Threshold</span>
                  <span className="text-info font-mono">
                    {ceState.adaptive.dynamic_threshold != null
                      ? `${safeFixed(Number(ceState.adaptive.dynamic_threshold) * 100, 0)}%`
                      : '—'}
                  </span>
                </div>
                {ceState.adaptive.persistence_pct != null && (
                  <>
                    <div className="w-full bg-dark-bg h-1.5 rounded-full overflow-hidden">
                      <div className="h-full bg-info max-w-full" style={{ width: `${Math.min(100, Number(ceState.adaptive.persistence_pct) || 0)}%` }} />
                    </div>
                    <div className="flex justify-between mt-1 text-[10px] text-dark-muted">
                      <span>Persistence</span>
                      <span>
                        {ceState.adaptive.persistence_elapsed != null
                          ? `${safeFixed(ceState.adaptive.persistence_elapsed, 1)}s / ${safeFixed(ceState.adaptive.persistence_required, 0, String(ceState.adaptive.persistence_required ?? '—'))}s`
                          : '—'}
                      </span>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </div>

        {/* Put (PE) Panel */}
        <div className="glass-panel rounded-2xl overflow-hidden group hover:border-loss/30 transition-all duration-300">
          {/* Header */}
          <div className="p-4 bg-gradient-to-r from-dark-card to-dark-bg border-b border-dark-border flex justify-between items-center">
            <div className="flex items-center gap-3">
              <div className="w-10 h-10 rounded-lg bg-loss/10 flex items-center justify-center border border-loss/20 shadow-glow-loss/10">
                <TrendingUp className="text-loss rotate-180" />
              </div>
              <div>
                <h3 className="font-bold text-lg text-white">PUT (PE)</h3>
                <div className="text-xs font-mono text-loss/80">Momentum Short</div>
              </div>
            </div>
            <div className="text-right">
              <div className="text-[10px] text-dark-muted uppercase tracking-widest">LTP</div>
              <div className="text-xl font-mono font-bold text-loss">
                {peState?.ltp != null ? formatCurrency(peState.ltp) : '—'}
              </div>
            </div>
          </div>

          <div className="p-6 space-y-6 relative">
            <div className="absolute inset-0 bg-loss/5 opacity-0 group-hover:opacity-100 transition-opacity duration-500 pointer-events-none" />

            {/* Strength & Signal */}
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-4">
                <Gauge value={peState?.strength?.percentage || 0} total={100} colorClass="text-loss" size="lg" />
                <div>
                  <div className="text-sm text-dark-muted uppercase tracking-wider mb-1">Score / Dynamic Thr</div>
                  <div className="text-2xl font-bold text-white">
                    {safeFixed(peState?.strength?.signalScore, 2)}
                    <span className="text-sm font-normal text-dark-muted">
                      {' '}/ {safeFixed(peState?.strength?.threshold, 2)}
                    </span>
                  </div>
                </div>
              </div>
              <div className="text-right">
                <SignalStatusBadge
                  signal={peState?.signal}
                  blocked={peState?.strength?.blocked}
                  holding={peState?.strength?.holding}
                />
                <div className="text-xs text-dark-muted mt-2 max-w-[140px] leading-tight">
                  {peState?.strength?.reasonText ?? 'Awaiting live ticks...'}
                </div>
              </div>
            </div>

            {/* Indicators & Metrics Grid */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              <div>
                <div className="text-xs font-semibold text-loss mb-3 uppercase tracking-wider flex items-center gap-2">
                  <Activity size={12} /> Strategy Gates
                </div>
                <div className="space-y-1">
                  {INDICATOR_CONFIG.pe.map(({ key, label }) => (
                    <div key={key} className="flex items-center justify-between py-1 border-b border-dark-border/30 last:border-0">
                      <span className="text-xs text-dark-muted">{label}</span>
                      {peState?.indicatorStates?.[key] == null
                        ? <span className="text-dark-muted/50 text-[10px]">—</span>
                        : peState.indicatorStates[key]
                          ? <span className="text-loss">✔</span>
                          : <span className="text-dark-muted/30">●</span>}
                    </div>
                  ))}
                </div>
              </div>
              <div>
                <div className="text-xs font-semibold text-loss mb-3 uppercase tracking-wider flex items-center gap-2">
                  <Cpu size={12} /> Computed Metrics
                </div>
                <div className="space-y-0">
                  {METRIC_CONFIG.pe.map(({ key, label }) => (
                    <StatRow
                      key={key}
                      label={label}
                      value={peState?.metrics?.[key]?.value}
                      status={peState?.metrics?.[key]?.className?.includes('profit')} // Logic might need adjustment for PE (if Red is good?) - keeping consistent with old logic
                    />
                  ))}
                </div>
              </div>
            </div>

            {(peState?.adaptive?.dynamic_threshold != null || peState?.adaptive?.persistence_pct != null) && (
              <div className="mt-4 p-3 bg-dark-bg/50 rounded-xl border border-dark-border/50 text-xs">
                <div className="flex justify-between items-center mb-1">
                  <span className="text-dark-muted uppercase font-semibold">Adaptive Threshold</span>
                  <span className="text-info font-mono">
                    {peState.adaptive.dynamic_threshold != null
                      ? `${safeFixed(Number(peState.adaptive.dynamic_threshold) * 100, 0)}%`
                      : '—'}
                  </span>
                </div>
                {peState.adaptive.persistence_pct != null && (
                  <>
                    <div className="w-full bg-dark-bg h-1.5 rounded-full overflow-hidden">
                      <div className="h-full bg-info max-w-full" style={{ width: `${Math.min(100, Number(peState.adaptive.persistence_pct) || 0)}%` }} />
                    </div>
                    <div className="flex justify-between mt-1 text-[10px] text-dark-muted">
                      <span>Persistence</span>
                      <span>
                        {peState.adaptive.persistence_elapsed != null
                          ? `${safeFixed(peState.adaptive.persistence_elapsed, 1)}s / ${safeFixed(peState.adaptive.persistence_required, 0, String(peState.adaptive.persistence_required ?? '—'))}s`
                          : '—'}
                      </span>
                    </div>
                  </>
                )}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* --- Market Context & Profit Analysis --- */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <GlassCard className="md:col-span-1">
          <div className="text-sm text-dark-muted font-bold uppercase tracking-wider mb-4 flex items-center gap-2">
            <Target size={16} className="text-primary" /> Market Context
          </div>
          <div className="space-y-6">
            <div>
              <div className="text-xs text-dark-muted mb-1">Underlying Futures</div>
              <div className="text-3xl font-bold text-white tracking-tight">
                {underlyingPrice ? formatCurrency(underlyingPrice) : '---'}
              </div>
              <div className="flex items-center gap-2 mt-1">
                <span className="text-[10px] px-2 py-0.5 rounded bg-dark-surface border border-dark-border text-dark-muted">
                  {sessionInfo.instrument || '—'}
                </span>
                <span className="text-[10px] px-2 py-0.5 rounded bg-dark-surface border border-dark-border text-dark-muted">
                  {sessionInfo.exchange || 'FUTURES'}
                </span>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-4">
              <div className="p-3 bg-dark-surface rounded-lg border border-dark-border">
                <div className="text-[10px] text-dark-muted uppercase">VIX</div>
                <div className="text-lg font-mono text-white">{safeFixed(monitor?.ce?.latest?.diagnostics?.health?.vix, 2, '--')}</div>
              </div>
              <div className="p-3 bg-dark-surface rounded-lg border border-dark-border">
                <div className="text-[10px] text-dark-muted uppercase">PCR</div>
                <div className="text-lg font-mono text-white">{safeFixed(monitor?.profit?.market_sentiment?.pcr, 2, '--')}</div>
              </div>
            </div>
          </div>
        </GlassCard>

        <GlassCard className="md:col-span-2">
          <div className="flex justify-between items-start mb-4">
            <div className="text-sm text-dark-muted font-bold uppercase tracking-wider flex items-center gap-2">
              <BarChart2 size={16} className="text-qa-gold" /> Profit Analytics
            </div>
            {profitReport?.generatedLabel && (
              <div className="text-xs text-dark-muted flex items-center gap-1">
                <Clock size={10} /> {profitReport.generatedLabel}
              </div>
            )}
          </div>

          <div className="p-4 bg-dark-surface/50 rounded-xl border border-dark-border/50 mb-4">
            <p className="text-sm text-gray-300 leading-relaxed font-medium">
              {profitReport?.summary || monitor?.profit?.summary || 'No profit summary yet'}
            </p>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {(profitReport?.trades || []).length === 0 ? (
              <div className="text-sm text-dark-muted/50 italic col-span-2 text-center py-4">No high-conviction opportunities detected.</div>
            ) : (
              (profitReport?.trades || []).slice(0, 4).map((trade, i) => (
                <div key={i} className="flex items-center justify-between p-3 rounded-lg bg-dark-bg border border-dark-border hover:border-qa-gold/30 transition-colors group">
                  <div>
                    <div className="font-bold text-white group-hover:text-qa-gold transition-colors">{trade.symbol || trade.type}</div>
                    <div className="text-xs text-dark-muted">Strike {trade.strike}</div>
                  </div>
                  <div className="text-right">
                    <div className="text-sm font-mono text-profit">{trade.profit_score ? `Score ${trade.profit_score}` : ''}</div>
                    <div className="text-xs text-dark-muted">IV {trade.iv}</div>
                  </div>
                </div>
              ))
            )}
          </div>
        </GlassCard>
      </div>
    </div>
  )
}

export default Signals
