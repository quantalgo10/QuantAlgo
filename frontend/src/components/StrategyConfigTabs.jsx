/**
 * StrategyConfigTabs - PostgreSQL-based Strategy Configuration UI
 * 
 * Tabs: [Basic] [Risk] [Adaptive] [Entry Quality] [Instruments] [History]
 * Uses /api/config/* endpoints for CRUD operations
 * Persists to Postgres; live CE/PE strategies reload on session restart
 */
import { useState, useEffect, useCallback } from 'react'
import { buildApiUrl } from '../utils/env'
import toast from 'react-hot-toast'
import { 
  Settings2, Shield, TrendingUp, Layers, History, 
  RefreshCw, RotateCcw, ChevronDown, ChevronUp,
  AlertTriangle, Sparkles, Save
} from 'lucide-react'

// Tab definitions
const TABS = [
  { id: 'basic', label: 'Basic', icon: Settings2, color: 'primary' },
  { id: 'risk', label: 'Risk', icon: Shield, color: 'warning' },
  { id: 'adaptive', label: 'Adaptive', icon: TrendingUp, color: 'secondary' },
  { id: 'quality', label: 'Entry Quality', icon: Sparkles, color: 'emerald-400' },
  { id: 'instruments', label: 'Instruments', icon: Layers, color: 'info' },
  { id: 'history', label: 'History', icon: History, color: 'purple-400' },
]

const DEFAULT_ENTRY_QUALITY = {
  enabled: true,
  bands: { reject_below: 60, caution: 60, good: 70, excellent: 80 },
  caution: { threshold_boost: 0.05, persistence_mult: 1.25 },
  confidence: { min_for_full_trust: 0.55, reject_below: 0.30 },
  auto_calibrate: false,
  auto_calibrate_min_samples: 80,
  separate_ce_pe_history: false,
  allow_single_leg_warm: false,
}

// Field type definitions for rendering
const FIELD_TYPES = {
  // Basic tab
  signal_thresholds: {
    base_threshold: { type: 'range', min: 0.3, max: 0.8, step: 0.01, label: 'Base Threshold' },
    min_threshold: { type: 'range', min: 0.2, max: 0.6, step: 0.01, label: 'Min Threshold' },
    max_threshold: { type: 'range', min: 0.5, max: 0.9, step: 0.01, label: 'Max Threshold' },
    rsi_oversold: { type: 'number', min: 10, max: 40, label: 'RSI Oversold' },
    rsi_overbought: { type: 'number', min: 60, max: 90, label: 'RSI Overbought' },
    volume_surge_factor: { type: 'number', min: 1, max: 5, step: 0.1, label: 'Volume Surge Factor' },
    min_volume_increase: { type: 'range', min: 0.1, max: 1, step: 0.05, label: 'Min Volume Increase' },
    min_oi_increase: { type: 'range', min: 0.1, max: 1, step: 0.05, label: 'Min OI Increase' },
  },
  adaptive_persistence: {
    base_seconds: { type: 'number', min: 5, max: 60, label: 'Base Persistence (s)' },
    min_seconds: { type: 'number', min: 3, max: 30, label: 'Min Persistence (s)' },
    max_seconds: { type: 'number', min: 30, max: 180, label: 'Max Persistence (s)' },
  },
  // Risk tab — per-trade SL/TP only.
  // Day gates (max trades / daily loss / profit target) live in Settings → Risk (live_engine SSOT).
  risk_management: {
    stop_loss_percentage: { type: 'percent', min: 0.05, max: 0.5, step: 0.01, label: 'Stop Loss %' },
    target_percentage: { type: 'percent', min: 0.1, max: 1, step: 0.01, label: 'Target %' },
    trailing_sl_percentage: { type: 'percent', min: 0.05, max: 0.4, step: 0.01, label: 'Trailing SL %' },
  },
  // Entry Quality — top-level scalar fields (nested bands/caution/confidence saved via saveCategory)
  entry_quality: {
    enabled: { type: 'boolean', label: 'Enabled' },
    auto_calibrate: { type: 'boolean', label: 'Auto-calibrate' },
    auto_calibrate_min_samples: { type: 'number', min: 20, max: 500, label: 'Min Samples' },
    separate_ce_pe_history: { type: 'boolean', label: 'Separate CE/PE History' },
    allow_single_leg_warm: { type: 'boolean', label: 'Allow Single-Leg Warm' },
  },
}

const StrategyConfigTabs = () => {
  const [activeTab, setActiveTab] = useState('basic')
  const [config, setConfig] = useState({})
  const [history, setHistory] = useState([])
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState({})
  const [expandedInstruments, setExpandedInstruments] = useState({})
  const [stats, setStats] = useState(null)
  const [qualityDraft, setQualityDraft] = useState(DEFAULT_ENTRY_QUALITY)

  // Fetch full config
  const fetchConfig = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/config'))
      const data = await res.json()
      if (data.success) {
        setConfig(data.config)
        const eq = data.config?.entry_quality
        if (eq && typeof eq === 'object') {
          setQualityDraft({
            ...DEFAULT_ENTRY_QUALITY,
            ...eq,
            bands: { ...DEFAULT_ENTRY_QUALITY.bands, ...(eq.bands || {}) },
            caution: { ...DEFAULT_ENTRY_QUALITY.caution, ...(eq.caution || {}) },
            confidence: { ...DEFAULT_ENTRY_QUALITY.confidence, ...(eq.confidence || {}) },
          })
        }
      }
    } catch (e) {
      console.error('Failed to fetch config:', e)
      toast.error('Failed to load strategy config')
    } finally {
      setLoading(false)
    }
  }, [])

  // Fetch history
  const fetchHistory = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/config/history?limit=50'))
      const data = await res.json()
      if (data.success) {
        setHistory(data.history)
      }
    } catch (e) {
      console.error('Failed to fetch history:', e)
    }
  }, [])

  // Fetch stats
  const fetchStats = useCallback(async () => {
    try {
      const res = await fetch(buildApiUrl('/api/config/stats'))
      const data = await res.json()
      if (data.success) {
        setStats(data.stats)
      }
    } catch (e) {
      console.error('Failed to fetch stats:', e)
    }
  }, [])

  useEffect(() => {
    fetchConfig()
    fetchStats()
  }, [fetchConfig, fetchStats])

  useEffect(() => {
    if (activeTab === 'history') {
      fetchHistory()
    }
  }, [activeTab, fetchHistory])

  // Update single field
  const updateField = async (category, field, value) => {
    const key = `${category}.${field}`
    setSaving(prev => ({ ...prev, [key]: true }))
    
    try {
      const res = await fetch(buildApiUrl(`/api/config/category/${category}/${field}`), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ value })
      })
      const data = await res.json()
      
      if (data.success) {
        // Update local state
        setConfig(prev => ({
          ...prev,
          [category]: { ...prev[category], [field]: value }
        }))
        const reloaded = data.strategies_reloaded || []
        if (reloaded.length) {
          toast.success(`Updated ${field} · reloaded ${reloaded.join(', ')}`, { duration: 2500 })
        } else if (data.restart_required) {
          toast.success(`Saved ${field} · start a session to apply to live CE/PE`, { duration: 3500 })
        } else {
          toast.success(`Updated ${field}`, { duration: 2000 })
        }
      } else {
        toast.error('Failed to update')
      }
    } catch (e) {
      toast.error('Failed to update field')
    } finally {
      setSaving(prev => ({ ...prev, [key]: false }))
    }
  }

  // PUT entire category — body shape: { config: {...} }
  const saveCategory = async (category, categoryConfig) => {
    const key = `${category}._full`
    setSaving(prev => ({ ...prev, [key]: true }))
    try {
      const res = await fetch(buildApiUrl(`/api/config/category/${category}`), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ config: categoryConfig })
      })
      const data = await res.json()
      if (data.success) {
        setConfig(prev => ({ ...prev, [category]: categoryConfig }))
        const reloaded = data.strategies_reloaded || []
        if (reloaded.length) {
          toast.success(`Saved ${category} · reloaded ${reloaded.join(', ')}`, { duration: 2500 })
        } else if (data.restart_required) {
          toast.success(`Saved ${category} · start a session to apply to live CE/PE`, { duration: 3500 })
        } else {
          toast.success(`Saved ${category}`, { duration: 2000 })
        }
      } else {
        toast.error(data.error || `Failed to save ${category}`)
      }
    } catch (e) {
      toast.error(`Failed to save ${category}`)
    } finally {
      setSaving(prev => ({ ...prev, [key]: false }))
    }
  }

  // Rollback
  const handleRollback = async (category, version) => {
    try {
      const res = await fetch(buildApiUrl('/api/config/rollback'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ category, version })
      })
      const data = await res.json()
      
      if (data.success) {
        toast.success(`Rolled back ${category} to v${version}`)
        fetchConfig()
        fetchHistory()
      } else {
        toast.error('Rollback failed')
      }
    } catch (e) {
      toast.error('Rollback failed')
    }
  }

  // Render field input based on type
  const renderField = (category, field, fieldConfig, value) => {
    const key = `${category}.${field}`
    const isSaving = saving[key]
    
    const handleChange = (newValue) => {
      updateField(category, field, newValue)
    }

    if (fieldConfig.type === 'range' || fieldConfig.type === 'percent') {
      const safeValue = Number.isFinite(Number(value)) ? Number(value) : (fieldConfig.min ?? 0)
      const displayValue = fieldConfig.type === 'percent' ? (safeValue * 100).toFixed(0) : safeValue
      const suffix = fieldConfig.type === 'percent' ? '%' : ''
      
      return (
        <div key={field} className="space-y-2">
          <div className="flex justify-between items-center">
            <label className="text-sm text-dark-muted">{fieldConfig.label}</label>
            <span className="text-sm font-bold text-primary">{displayValue}{suffix}</span>
          </div>
          <input
            type="range"
            min={fieldConfig.min}
            max={fieldConfig.max}
            step={fieldConfig.step || 0.01}
            value={safeValue}
            onChange={(e) => handleChange(parseFloat(e.target.value))}
            disabled={isSaving}
            className="w-full h-2 bg-dark-bg rounded-lg appearance-none cursor-pointer accent-primary disabled:opacity-50"
          />
          <div className="flex justify-between text-xs text-dark-muted">
            <span>{fieldConfig.type === 'percent' ? `${(fieldConfig.min * 100).toFixed(0)}%` : fieldConfig.min}</span>
            <span>{fieldConfig.type === 'percent' ? `${(fieldConfig.max * 100).toFixed(0)}%` : fieldConfig.max}</span>
          </div>
        </div>
      )
    }

    if (fieldConfig.type === 'number') {
      const safeValue = Number.isFinite(Number(value)) ? Number(value) : (fieldConfig.min ?? 0)
      return (
        <div key={field} className="space-y-2">
          <label className="text-sm text-dark-muted block">{fieldConfig.label}</label>
          <input
            type="number"
            min={fieldConfig.min}
            max={fieldConfig.max}
            step={fieldConfig.step || 1}
            value={safeValue}
            onChange={(e) => handleChange(parseFloat(e.target.value))}
            disabled={isSaving}
            className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none disabled:opacity-50"
          />
        </div>
      )
    }

    if (fieldConfig.type === 'boolean') {
      return (
        <div key={field} className="flex items-center justify-between py-2">
          <label className="text-sm text-dark-muted">{fieldConfig.label}</label>
          <button
            onClick={() => handleChange(!value)}
            disabled={isSaving}
            className={`relative w-12 h-6 rounded-full transition-colors ${
              value ? 'bg-primary' : 'bg-dark-bg border border-dark-border'
            } disabled:opacity-50`}
          >
            <div className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow-md transition-all ${
              value ? 'left-7' : 'left-1'
            }`} />
          </button>
        </div>
      )
    }

    return null
  }

  // Render Basic tab
  const renderBasicTab = () => {
    const signalThresholds = config.signal_thresholds || {}
    const persistence = config.adaptive_persistence || {}
    const timeframe = config.timeframe || {}

    return (
      <div className="space-y-6">
        {/* Signal Thresholds */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4 flex items-center gap-2">
            <TrendingUp className="w-4 h-4 text-primary" />
            Signal Thresholds
          </h3>
          <div className="grid gap-6 md:grid-cols-2">
            {Object.entries(FIELD_TYPES.signal_thresholds).map(([field, fieldConfig]) => (
              renderField('signal_thresholds', field, fieldConfig, signalThresholds[field])
            ))}
          </div>
        </div>

        {/* Persistence Settings */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4 flex items-center gap-2">
            <RefreshCw className="w-4 h-4 text-secondary" />
            Signal Persistence
          </h3>
          <div className="grid gap-6 md:grid-cols-3">
            {Object.entries(FIELD_TYPES.adaptive_persistence).map(([field, fieldConfig]) => (
              renderField('adaptive_persistence', field, fieldConfig, persistence[field])
            ))}
          </div>
        </div>

        {/* Timeframe */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Strategy Interval</h3>
          <select
            value={timeframe.strategy_interval || '1min'}
            onChange={(e) => updateField('timeframe', 'strategy_interval', e.target.value)}
            className="w-full max-w-xs rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
          >
            <option value="1s">1 second</option>
            <option value="5s">5 seconds</option>
            <option value="10s">10 seconds</option>
            <option value="30s">30 seconds</option>
            <option value="1min">1 minute</option>
            <option value="5min">5 minutes</option>
          </select>
        </div>
      </div>
    )
  }

  // Render Risk tab
  const renderRiskTab = () => {
    const risk = config.risk_management || {}
    const greeks = config.greeks_filters || {}

    return (
      <div className="space-y-6">
        <div className="rounded-xl border border-warning/30 bg-warning/10 p-4 text-sm text-dark-muted">
          <p className="font-semibold text-warning mb-1">Day limits live in Settings → Risk</p>
          <p>
            Max trades / day, daily loss limit, and profit target are enforced by the trading engine.
            This tab only controls <strong className="text-dark-text">per-trade</strong> stop loss, target, and trailing SL.
          </p>
        </div>

        {/* Core Risk Settings — per-trade only */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4 flex items-center gap-2">
            <Shield className="w-4 h-4 text-warning" />
            Per-Trade Risk Parameters
          </h3>
          <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-3">
            {Object.entries(FIELD_TYPES.risk_management).map(([field, fieldConfig]) => (
              renderField('risk_management', field, fieldConfig, risk[field])
            ))}
          </div>
        </div>

        {/* Greeks Filters */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Greeks Filters</h3>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="text-sm text-dark-muted block mb-2">Max Delta</label>
              <input
                type="number"
                step="0.05"
                min="0.3"
                max="0.9"
                value={greeks.max_delta || 0.7}
                onChange={(e) => updateField('greeks_filters', 'max_delta', parseFloat(e.target.value))}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Min Delta</label>
              <input
                type="number"
                step="0.05"
                min="0.05"
                max="0.5"
                value={greeks.min_delta || 0.15}
                onChange={(e) => updateField('greeks_filters', 'min_delta', parseFloat(e.target.value))}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Max IV</label>
              <input
                type="number"
                step="0.05"
                min="0.2"
                max="1"
                value={greeks.max_iv || 0.7}
                onChange={(e) => updateField('greeks_filters', 'max_iv', parseFloat(e.target.value))}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Min IV</label>
              <input
                type="number"
                step="0.01"
                min="0.01"
                max="0.3"
                value={greeks.min_iv || 0.05}
                onChange={(e) => updateField('greeks_filters', 'min_iv', parseFloat(e.target.value))}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Reversal Flip */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Reversal Flip Settings</h3>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            <div className="flex items-center justify-between">
              <label className="text-sm text-dark-muted">Enabled</label>
              <button
                onClick={() => updateField('risk_management', 'reversal_flip', {
                  ...risk.reversal_flip,
                  enabled: !risk.reversal_flip?.enabled
                })}
                className={`relative w-12 h-6 rounded-full transition-colors ${
                  risk.reversal_flip?.enabled ? 'bg-primary' : 'bg-dark-bg border border-dark-border'
                }`}
              >
                <div className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow-md transition-all ${
                  risk.reversal_flip?.enabled ? 'left-7' : 'left-1'
                }`} />
              </button>
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Flip Threshold</label>
              <input
                type="number"
                step="0.05"
                min="0.5"
                max="0.9"
                value={risk.reversal_flip?.flip_threshold || 0.7}
                onChange={(e) => updateField('risk_management', 'reversal_flip', {
                  ...risk.reversal_flip,
                  flip_threshold: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Max Flips/Day</label>
              <input
                type="number"
                min="1"
                max="10"
                value={risk.reversal_flip?.max_flips_per_day || 3}
                onChange={(e) => updateField('risk_management', 'reversal_flip', {
                  ...risk.reversal_flip,
                  max_flips_per_day: parseInt(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>
      </div>
    )
  }

  // Render Adaptive tab
  const renderAdaptiveTab = () => {
    const threshold = config.adaptive_threshold || {}
    const persistence = config.adaptive_persistence || {}

    return (
      <div className="space-y-6">
        {/* IV Adjustments */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">IV-Based Threshold Adjustments</h3>
          <div className="grid gap-4 md:grid-cols-3">
            <div>
              <label className="text-sm text-dark-muted block mb-2">High IV Penalty</label>
              <input
                type="number"
                step="0.01"
                value={threshold.iv_adjustments?.high_iv_penalty || 0.1}
                onChange={(e) => updateField('adaptive_threshold', 'iv_adjustments', {
                  ...threshold.iv_adjustments,
                  high_iv_penalty: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Medium IV Penalty</label>
              <input
                type="number"
                step="0.01"
                value={threshold.iv_adjustments?.medium_iv_penalty || 0.05}
                onChange={(e) => updateField('adaptive_threshold', 'iv_adjustments', {
                  ...threshold.iv_adjustments,
                  medium_iv_penalty: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Low IV Bonus</label>
              <input
                type="number"
                step="0.01"
                value={threshold.iv_adjustments?.low_iv_bonus || -0.05}
                onChange={(e) => updateField('adaptive_threshold', 'iv_adjustments', {
                  ...threshold.iv_adjustments,
                  low_iv_bonus: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Regime Adjustments */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Market Regime Adjustments</h3>
          <div className="grid gap-4 md:grid-cols-3">
            <div>
              <label className="text-sm text-dark-muted block mb-2">Trending Bonus</label>
              <input
                type="number"
                step="0.01"
                value={threshold.regime_adjustments?.trending_bonus || -0.03}
                onChange={(e) => updateField('adaptive_threshold', 'regime_adjustments', {
                  ...threshold.regime_adjustments,
                  trending_bonus: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Volatile Penalty</label>
              <input
                type="number"
                step="0.01"
                value={threshold.regime_adjustments?.volatile_penalty || 0.08}
                onChange={(e) => updateField('adaptive_threshold', 'regime_adjustments', {
                  ...threshold.regime_adjustments,
                  volatile_penalty: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Ranging Penalty</label>
              <input
                type="number"
                step="0.01"
                value={threshold.regime_adjustments?.ranging_penalty || 0.05}
                onChange={(e) => updateField('adaptive_threshold', 'regime_adjustments', {
                  ...threshold.regime_adjustments,
                  ranging_penalty: parseFloat(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Persistence IV Adjustments */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Persistence IV Adjustments (seconds)</h3>
          <div className="grid gap-4 md:grid-cols-3">
            <div>
              <label className="text-sm text-dark-muted block mb-2">High IV Add</label>
              <input
                type="number"
                value={persistence.iv_adjustments?.high_iv_add || 20}
                onChange={(e) => updateField('adaptive_persistence', 'iv_adjustments', {
                  ...persistence.iv_adjustments,
                  high_iv_add: parseInt(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Medium IV Add</label>
              <input
                type="number"
                value={persistence.iv_adjustments?.medium_iv_add || 10}
                onChange={(e) => updateField('adaptive_persistence', 'iv_adjustments', {
                  ...persistence.iv_adjustments,
                  medium_iv_add: parseInt(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Low IV Subtract</label>
              <input
                type="number"
                value={persistence.iv_adjustments?.low_iv_subtract || 8}
                onChange={(e) => updateField('adaptive_persistence', 'iv_adjustments', {
                  ...persistence.iv_adjustments,
                  low_iv_subtract: parseInt(e.target.value)
                })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>
      </div>
    )
  }

  // Render Entry Quality tab — local draft + Save puts full category
  const renderQualityTab = () => {
    const eq = qualityDraft || DEFAULT_ENTRY_QUALITY
    const bands = eq.bands || DEFAULT_ENTRY_QUALITY.bands
    const caution = eq.caution || DEFAULT_ENTRY_QUALITY.caution
    const confidence = eq.confidence || DEFAULT_ENTRY_QUALITY.confidence
    const isSaving = saving['entry_quality._full']

    const patchDraft = (patch) => setQualityDraft(prev => ({ ...prev, ...patch }))
    const patchNested = (key, nestedPatch) =>
      setQualityDraft(prev => ({
        ...prev,
        [key]: { ...(prev[key] || {}), ...nestedPatch }
      }))

    const bandFields = [
      { key: 'reject_below', label: 'Reject Below' },
      { key: 'caution', label: 'Caution' },
      { key: 'good', label: 'Good' },
      { key: 'excellent', label: 'Excellent' },
    ]

    return (
      <div className="space-y-6">
        <div className="bg-emerald-400/10 border border-emerald-400/30 rounded-lg p-3 flex items-start gap-2">
          <Sparkles className="w-4 h-4 text-emerald-400 flex-shrink-0 mt-0.5" />
          <p className="text-xs text-emerald-400/90">
            Soft gate on dual-engine quality (0–100) and confidence (0–1). Changes are local until you Save.
          </p>
        </div>

        {/* Enabled */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <div className="flex items-center justify-between">
            <div>
              <h3 className="text-sm font-semibold text-dark-text flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-emerald-400" />
                Entry Quality Gate
              </h3>
              <p className="text-xs text-dark-muted mt-1">Enable soft quality/confidence filtering</p>
            </div>
            <button
              onClick={() => patchDraft({ enabled: !eq.enabled })}
              className={`relative w-12 h-6 rounded-full transition-colors ${
                eq.enabled ? 'bg-emerald-400' : 'bg-dark-bg border border-dark-border'
              }`}
            >
              <div className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow-md transition-all ${
                eq.enabled ? 'left-7' : 'left-1'
              }`} />
            </button>
          </div>
        </div>

        {/* Quality Bands */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Quality Bands (40–95)</h3>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            {bandFields.map(({ key, label }) => (
              <div key={key}>
                <label className="text-sm text-dark-muted block mb-2">{label}</label>
                <input
                  type="number"
                  min={40}
                  max={95}
                  step={1}
                  value={bands[key] ?? ''}
                  onChange={(e) => patchNested('bands', { [key]: parseFloat(e.target.value) })}
                  className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
                />
              </div>
            ))}
          </div>
        </div>

        {/* Caution adjustments */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Caution Adjustments</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="text-sm text-dark-muted block mb-2">Threshold Boost (0–0.2)</label>
              <input
                type="number"
                min={0}
                max={0.2}
                step={0.01}
                value={caution.threshold_boost ?? 0.05}
                onChange={(e) => patchNested('caution', { threshold_boost: parseFloat(e.target.value) })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Persistence Mult (1–2)</label>
              <input
                type="number"
                min={1}
                max={2}
                step={0.05}
                value={caution.persistence_mult ?? 1.25}
                onChange={(e) => patchNested('caution', { persistence_mult: parseFloat(e.target.value) })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Confidence */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Confidence (0–1)</h3>
          <div className="grid gap-4 md:grid-cols-2">
            <div>
              <label className="text-sm text-dark-muted block mb-2">Min for Full Trust</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.01}
                value={confidence.min_for_full_trust ?? 0.55}
                onChange={(e) => patchNested('confidence', { min_for_full_trust: parseFloat(e.target.value) })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Reject Below</label>
              <input
                type="number"
                min={0}
                max={1}
                step={0.01}
                value={confidence.reject_below ?? 0.30}
                onChange={(e) => patchNested('confidence', { reject_below: parseFloat(e.target.value) })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Auto-calibrate */}
        <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
          <h3 className="text-sm font-semibold text-dark-text mb-4">Auto-calibrate</h3>
          <div className="grid gap-4 md:grid-cols-2 items-end">
            <div className="flex items-center justify-between py-2">
              <label className="text-sm text-dark-muted">Enabled</label>
              <button
                onClick={() => patchDraft({ auto_calibrate: !eq.auto_calibrate })}
                className={`relative w-12 h-6 rounded-full transition-colors ${
                  eq.auto_calibrate ? 'bg-emerald-400' : 'bg-dark-bg border border-dark-border'
                }`}
              >
                <div className={`absolute top-1 w-4 h-4 rounded-full bg-white shadow-md transition-all ${
                  eq.auto_calibrate ? 'left-7' : 'left-1'
                }`} />
              </button>
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">Min Samples</label>
              <input
                type="number"
                min={20}
                max={500}
                step={1}
                value={eq.auto_calibrate_min_samples ?? 80}
                onChange={(e) => patchDraft({ auto_calibrate_min_samples: parseInt(e.target.value, 10) })}
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text"
              />
            </div>
          </div>
        </div>

        {/* Save */}
        <div className="flex justify-end">
          <button
            onClick={() => {
              // Preserve weights / clamps / comments from server config when saving
              const base = config.entry_quality || {}
              saveCategory('entry_quality', {
                ...base,
                ...eq,
                bands: { ...(base.bands || {}), ...bands },
                caution: { ...(base.caution || {}), ...caution },
                confidence: { ...(base.confidence || {}), ...confidence },
              })
            }}
            disabled={isSaving}
            className="px-5 py-2.5 rounded-lg bg-emerald-400/20 text-emerald-400 border border-emerald-400/40 hover:bg-emerald-400/30 transition-colors flex items-center gap-2 font-medium disabled:opacity-50"
          >
            <Save className="w-4 h-4" />
            {isSaving ? 'Saving…' : 'Save Entry Quality'}
          </button>
        </div>
      </div>
    )
  }

  // Render Instruments tab
  const renderInstrumentsTab = () => {
    const overrides = config.instrument_overrides || {}
    const instruments = Object.keys(overrides).filter(k => !k.startsWith('_'))

    const toggleInstrument = (key) => {
      setExpandedInstruments(prev => ({ ...prev, [key]: !prev[key] }))
    }

    const updateInstrumentField = (instrument, field, value) => {
      const current = overrides[instrument] || {}
      updateField('instrument_overrides', instrument, { ...current, [field]: value })
    }

    return (
      <div className="space-y-4">
        <div className="bg-info/10 border border-info/30 rounded-lg p-3 flex items-start gap-2 mb-4">
          <AlertTriangle className="w-4 h-4 text-info flex-shrink-0 mt-0.5" />
          <p className="text-xs text-info">
            Per-instrument overrides. These settings take precedence over base settings for specific instruments.
          </p>
        </div>

        {instruments.map(instrument => {
          const data = overrides[instrument] || {}
          const isExpanded = expandedInstruments[instrument]
          
          return (
            <div key={instrument} className="bg-dark-surface/30 rounded-xl border border-dark-border/50 overflow-hidden">
              <button
                onClick={() => toggleInstrument(instrument)}
                className="w-full px-5 py-4 flex items-center justify-between hover:bg-dark-bg/50 transition-colors"
              >
                <div className="flex items-center gap-3">
                  <span className={`px-2 py-1 rounded text-xs font-mono ${
                    instrument.startsWith('MCX') ? 'bg-orange-500/20 text-orange-400' :
                    instrument.startsWith('NFO') ? 'bg-blue-500/20 text-blue-400' :
                    'bg-gray-500/20 text-gray-400'
                  }`}>
                    {instrument}
                  </span>
                  <span className="text-sm text-dark-muted">{data._comment || ''}</span>
                </div>
                {isExpanded ? <ChevronUp className="w-4 h-4 text-dark-muted" /> : <ChevronDown className="w-4 h-4 text-dark-muted" />}
              </button>
              
              {isExpanded && (
                <div className="px-5 pb-5 border-t border-dark-border/50">
                  <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4 pt-4">
                    <div>
                      <label className="text-xs text-dark-muted block mb-1">CE Threshold</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.3"
                        max="0.9"
                        value={data.entry_threshold_ce || 0.55}
                        onChange={(e) => updateInstrumentField(instrument, 'entry_threshold_ce', parseFloat(e.target.value))}
                        className="w-full rounded-lg border border-dark-border bg-dark-bg px-3 py-2 text-sm text-dark-text"
                      />
                    </div>
                    <div>
                      <label className="text-xs text-dark-muted block mb-1">PE Threshold</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.3"
                        max="0.9"
                        value={data.entry_threshold_pe || 0.55}
                        onChange={(e) => updateInstrumentField(instrument, 'entry_threshold_pe', parseFloat(e.target.value))}
                        className="w-full rounded-lg border border-dark-border bg-dark-bg px-3 py-2 text-sm text-dark-text"
                      />
                    </div>
                    <div>
                      <label className="text-xs text-dark-muted block mb-1">Persistence (s)</label>
                      <input
                        type="number"
                        min="5"
                        max="120"
                        value={data.persistence_seconds || 15}
                        onChange={(e) => updateInstrumentField(instrument, 'persistence_seconds', parseInt(e.target.value))}
                        className="w-full rounded-lg border border-dark-border bg-dark-bg px-3 py-2 text-sm text-dark-text"
                      />
                    </div>
                    <div>
                      <label className="text-xs text-dark-muted block mb-1">Stop Loss %</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.05"
                        max="0.5"
                        value={data.stop_loss_pct || 0.2}
                        onChange={(e) => updateInstrumentField(instrument, 'stop_loss_pct', parseFloat(e.target.value))}
                        className="w-full rounded-lg border border-dark-border bg-dark-bg px-3 py-2 text-sm text-dark-text"
                      />
                    </div>
                    <div>
                      <label className="text-xs text-dark-muted block mb-1">Target %</label>
                      <input
                        type="number"
                        step="0.01"
                        min="0.1"
                        max="1"
                        value={data.target_pct || 0.4}
                        onChange={(e) => updateInstrumentField(instrument, 'target_pct', parseFloat(e.target.value))}
                        className="w-full rounded-lg border border-dark-border bg-dark-bg px-3 py-2 text-sm text-dark-text"
                      />
                    </div>
                  </div>
                </div>
              )}
            </div>
          )
        })}
      </div>
    )
  }

  // Render History tab
  const renderHistoryTab = () => {
    return (
      <div className="space-y-4">
        {/* Stats */}
        {stats && (
          <div className="grid gap-4 md:grid-cols-4 mb-6">
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50 text-center">
              <p className="text-2xl font-bold text-primary">{stats.categories}</p>
              <p className="text-xs text-dark-muted">Categories</p>
            </div>
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50 text-center">
              <p className="text-2xl font-bold text-secondary">{stats.history_records}</p>
              <p className="text-xs text-dark-muted">History Records</p>
            </div>
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50 text-center">
              <p className="text-2xl font-bold text-info">{stats.cache_valid ? 'Yes' : 'No'}</p>
              <p className="text-xs text-dark-muted">Cache Valid</p>
            </div>
            <div className="bg-dark-surface/30 p-4 rounded-xl border border-dark-border/50 text-center">
              <button
                onClick={() => { fetchConfig(); fetchHistory(); fetchStats(); toast.success('Refreshed') }}
                className="px-4 py-2 bg-primary/20 text-primary rounded-lg hover:bg-primary/30 transition-colors flex items-center gap-2 mx-auto"
              >
                <RefreshCw className="w-4 h-4" /> Refresh
              </button>
            </div>
          </div>
        )}

        {/* History List */}
        <div className="bg-dark-surface/30 rounded-xl border border-dark-border/50 overflow-hidden">
          <div className="px-5 py-3 border-b border-dark-border/50 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-dark-text">Change History</h3>
            <span className="text-xs text-dark-muted">{history.length} records</span>
          </div>
          
          {history.length === 0 ? (
            <div className="p-8 text-center text-dark-muted">
              <History className="w-8 h-8 mx-auto mb-2 opacity-50" />
              <p>No changes recorded yet</p>
            </div>
          ) : (
            <div className="divide-y divide-dark-border/30 max-h-96 overflow-y-auto">
              {history.map((record, idx) => (
                <div key={idx} className="px-5 py-3 hover:bg-dark-bg/30 transition-colors">
                  <div className="flex items-start justify-between gap-4">
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2 mb-1">
                        <span className="px-2 py-0.5 rounded text-xs font-mono bg-primary/20 text-primary">
                          {record.category}
                        </span>
                        <span className="text-xs text-dark-muted">v{record.version}</span>
                      </div>
                      <p className="text-sm text-dark-text truncate">
                        {record.field_name}: {JSON.stringify(record.old_value)} → {JSON.stringify(record.new_value)}
                      </p>
                      <p className="text-xs text-dark-muted mt-1">
                        {record.changed_at ? new Date(record.changed_at).toLocaleString() : ''} 
                        {record.changed_by && ` by ${record.changed_by}`}
                      </p>
                    </div>
                    <button
                      onClick={() => handleRollback(record.category, record.version - 1)}
                      className="px-3 py-1 text-xs bg-warning/20 text-warning rounded hover:bg-warning/30 transition-colors flex items-center gap-1"
                      title="Rollback to previous version"
                    >
                      <RotateCcw className="w-3 h-3" /> Rollback
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    )
  }

  // Main render
  if (loading) {
    return (
      <div className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-center py-12">
          <RefreshCw className="w-6 h-6 text-primary animate-spin" />
          <span className="ml-2 text-dark-muted">Loading strategy config...</span>
        </div>
      </div>
    )
  }

  return (
    <div className="rounded-2xl border border-dark-border bg-dark-card p-6">
      {/* Header */}
      <div className="flex items-center justify-between mb-6">
        <div className="flex items-center gap-3">
          <div className="p-2 bg-primary/20 rounded-lg">
            <Settings2 className="w-5 h-5 text-primary" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Strategy Configuration</h2>
            <p className="text-sm text-dark-muted">PostgreSQL-backed • Reloads live CE/PE on save when session is running</p>
          </div>
        </div>
        <button
          onClick={() => { fetchConfig(); toast.success('Config reloaded') }}
          className="px-4 py-2 bg-dark-bg border border-dark-border rounded-lg text-sm text-dark-text hover:bg-dark-border transition-colors flex items-center gap-2"
        >
          <RefreshCw className="w-4 h-4" /> Reload
        </button>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-6 bg-dark-bg rounded-lg p-1 border border-dark-border overflow-x-auto">
        {TABS.map(tab => {
          const Icon = tab.icon
          const isActive = activeTab === tab.id
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-2 px-4 py-2 rounded-md text-sm font-medium transition-all whitespace-nowrap ${
                isActive 
                  ? `bg-${tab.color}/20 text-${tab.color}` 
                  : 'text-dark-muted hover:text-dark-text hover:bg-dark-border/50'
              }`}
              style={isActive ? { backgroundColor: `var(--color-${tab.color}, #7C3AED)20` } : {}}
            >
              <Icon className="w-4 h-4" />
              {tab.label}
            </button>
          )
        })}
      </div>

      {/* Tab Content */}
      <div className="min-h-[400px]">
        {activeTab === 'basic' && renderBasicTab()}
        {activeTab === 'risk' && renderRiskTab()}
        {activeTab === 'adaptive' && renderAdaptiveTab()}
        {activeTab === 'quality' && renderQualityTab()}
        {activeTab === 'instruments' && renderInstrumentsTab()}
        {activeTab === 'history' && renderHistoryTab()}
      </div>
    </div>
  )
}

export default StrategyConfigTabs
