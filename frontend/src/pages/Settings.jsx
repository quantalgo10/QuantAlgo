import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../contexts/AuthContext'
import { buildApiUrl } from '../utils/env'
import { useTradingModeStore } from '../stores/tradingModeStore'
import { useManualTradingStore } from '../stores/manualTradingStore'
import toast from 'react-hot-toast'
import { useThemeStore } from '../stores/themeStore'
import { Shield, Bell, Zap, AlertTriangle, DollarSign, Send, RefreshCw, Settings2, Clock, Calendar, Palette, Hand, Download, Database, FileText, Filter } from 'lucide-react'
import StrategyConfigTabs from '../components/StrategyConfigTabs'

const adminFetch = (path, options = {}) =>
  fetch(buildApiUrl(path), { ...options, credentials: 'include' })


const Toggle = ({ id, label, checked, onChange, description, disabled = false }) => (
  <label htmlFor={id} className={`flex items-center justify-between gap-4 py-3 ${disabled ? 'opacity-60' : ''}`}>
    <div>
      <p className="font-medium text-dark-text">{label}</p>
      {description && <p className="text-sm text-dark-muted">{description}</p>}
    </div>
    <input
      id={id}
      type="checkbox"
      className="h-5 w-9 cursor-pointer appearance-none rounded-full bg-dark-bg transition-all checked:bg-primary disabled:cursor-wait"
      checked={checked}
      onChange={onChange}
      disabled={disabled}
    />
  </label>
)

// Manual Trading Toggle Component
const ManualTradingToggle = () => {
  const enabled = useManualTradingStore(state => state.enabled)
  const toggle = useManualTradingStore(state => state.toggle)
  
  return (
    <button
      onClick={() => {
        toggle()
        toast.success(enabled ? 'Manual trading disabled' : 'Manual trading enabled')
      }}
      className={`relative w-14 h-7 rounded-full transition-colors ${
        enabled ? 'bg-warning' : 'bg-dark-bg border border-dark-border'
      }`}
    >
      <div className={`absolute top-1 w-5 h-5 rounded-full bg-white shadow-md transition-all ${
        enabled ? 'left-8' : 'left-1'
      }`} />
    </button>
  )
}

const THEMES = [
  { id: 'neo-fintech', name: 'Neo-FinTech', primary: '#7C3AED', secondary: '#2DD4BF' },
  { id: 'ocean', name: 'Oceanic', primary: '#3B82F6', secondary: '#06B6D4' },
  { id: 'sunset', name: 'Sunset', primary: '#F97316', secondary: '#A855F7' },
  { id: 'forest', name: 'Forest', primary: '#10B981', secondary: '#84CC16' },
  { id: 'midnight', name: 'Midnight', primary: '#FFFFFF', secondary: '#F59E0B' },
]

const Settings = () => {
  const { user } = useAuth()
  const { theme, setTheme } = useThemeStore()

  // 🎯 Use global trading mode store (single source of truth)
  const tradingMode = useTradingModeStore(state => state.mode)
  const setTradingMode = useTradingModeStore(state => state.setMode)
  const modeLoading = useTradingModeStore(state => state.loading)
  const syncTradingMode = useTradingModeStore(state => state.syncFromBackend)
  const modeSynced = useTradingModeStore(state => state.synced)
  const manualTradingEnabled = useManualTradingStore(state => state.enabled)

  // Live mode confirmation modal
  const [showLiveConfirm, setShowLiveConfirm] = useState(false)

  // Settings page tabs
  const [settingsTab, setSettingsTab] = useState('trading')
  const SETTINGS_TABS = [
    { id: 'trading', label: 'Trading' },
    { id: 'risk', label: 'Risk' },
    { id: 'alerts', label: 'Alerts' },
    { id: 'strategy', label: 'Strategy' },
    { id: 'system', label: 'System' },
  ]

  // Notification preferences (local)
  const [notificationPrefs, setNotificationPrefs] = useState({
    email: true,
    audioAlerts: true
  })
  const [refreshInterval, setRefreshInterval] = useState('1 sec')
  const [isSaving, setSaving] = useState(false)

  // 📊 Risk Settings (synced with backend)
  const [riskSettings, setRiskSettings] = useState({
    maxTradesPerDay: 50,
    dailyLossLimit: 25000,
    dailyProfitTarget: 50000,
    maxRiskPerTrade: 0.02,
  })
  const [riskLoading, setRiskLoading] = useState(false)

  // 🛡️ Circuit Breaker Settings (synced with backend)
  const [circuitBreaker, setCircuitBreaker] = useState({
    threshold: 3,
    windowSeconds: 300,
    cooldownSeconds: 600,
    active: false,
    remainingSeconds: 0,
  })
  const [cbLoading, setCbLoading] = useState(false)

  // 📱 Telegram Settings (synced with backend)
  const [telegramSettings, setTelegramSettings] = useState({
    tokenConfigured: false,
    tokenMasked: '',
    chatId: '',
    enabled: false,
  })
  const [telegramToken, setTelegramToken] = useState('')
  const [telegramChatId, setTelegramChatId] = useState('')
  const [telegramLoading, setTelegramLoading] = useState(false)
  const [telegramTesting, setTelegramTesting] = useState(false)

  // 🔔 Alert System Settings (Sentry toggle + internal alerts)
  const [alertSettings, setAlertSettings] = useState({
    sentry_enabled: true,
    sentry_dsn_configured: false,
    telegram_enabled: false,
    telegram_configured: false,
    email_enabled: false,
    email_configured: false,
  })
  const [alertLoading, setAlertLoading] = useState(false)
  const [alertTesting, setAlertTesting] = useState(false)

  // Strategy preferences (loaded/saved via /api/admin/settings/strategy)
  const [strategyPrefs, setStrategyPrefs] = useState({
    signalThreshold: 0.40,
    minPersistence: 8,
    warmupTime: 30,
    ema5Period: 5,
    ema21Period: 21,
    confirmationRequired: true,
    trendAlignment: true,
    useGreeks: true,
    profitBiasEnabled: false  // 🚀 NEW: Profit bias filter toggle (default OFF)
  })

  // Backup & Export state
  const [lastBackupTime, setLastBackupTime] = useState(null)
  const [exportLoading, setExportLoading] = useState(false)
  const [backupLoading, setBackupLoading] = useState(false)

  const [brokerStatus, setBrokerStatus] = useState({
    loading: true,
    linked: false,
    broker: 'angelone',
    error: null,
    linked_at: null,
    expires_at: null,
    has_access_token: false
  })
  const [isDisconnecting, setDisconnecting] = useState(false)

  // 🕐 Scheduler Settings (synced with backend) - v9.3
  const [scheduler, setScheduler] = useState({
    enabled: true,
    running: false,
    autoSquareOffEnabled: true,
    autoDailyResetEnabled: true,
    nseSquareOffTime: '15:25',
    mcxSquareOffTime: '23:25',
    warningMinutes: 5,
    scheduledJobs: [],
  })
  const [schedulerLoading, setSchedulerLoading] = useState(false)

  // ═══════════════════════════════════════════════════════════════════════
  // 📊 FETCH FUNCTIONS
  // ═══════════════════════════════════════════════════════════════════════

  const fetchRiskSettings = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/settings/risk')
      if (res.status === 401) {
        console.warn('Risk settings require admin login')
        return
      }
      const data = await res.json()
      if (data.success && data.settings) {
        setRiskSettings({
          maxTradesPerDay: data.settings.max_trades_per_day ?? 50,
          dailyLossLimit: data.settings.daily_loss_limit ?? 25000,
          dailyProfitTarget: data.settings.daily_profit_target ?? 50000,
          maxRiskPerTrade: data.settings.max_risk_per_trade ?? 0.02,
        })
      }
    } catch (e) {
      console.warn('Failed to fetch risk settings:', e)
    }
  }, [])

  const fetchCircuitBreakerSettings = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/settings/circuit_breaker')
      if (res.status === 401) {
        console.warn('Circuit breaker settings require admin login')
        return
      }
      const data = await res.json()
      if (data.success && data.settings) {
        setCircuitBreaker({
          threshold: data.settings.threshold ?? 3,
          windowSeconds: data.settings.window_seconds ?? 300,
          cooldownSeconds: data.settings.cooldown_seconds ?? 600,
          active: data.settings.active ?? false,
          remainingSeconds: data.settings.remaining_seconds ?? 0,
        })
      }
    } catch (e) {
      console.warn('Failed to fetch circuit breaker settings:', e)
    }
  }, [])

  const fetchTelegramSettings = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/settings/telegram')
      if (res.status === 401) return
      const data = await res.json()
      if (data.success && data.settings) {
        setTelegramSettings({
          tokenConfigured: data.settings.token_configured || false,
          tokenMasked: data.settings.token_masked || '',
          chatId: data.settings.chat_id || '',
          enabled: data.settings.enabled || false,
        })
        setTelegramChatId(data.settings.chat_id || '')
      }
    } catch (e) {
      console.warn('Failed to fetch telegram settings:', e)
    }
  }, [])

  const fetchAlertSettings = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/settings/alerts')
      if (res.status === 401) return
      const data = await res.json()
      if (data.success && data.settings) {
        setAlertSettings(data.settings)
      }
    } catch (e) {
      console.warn('Failed to fetch alert settings:', e)
    }
  }, [])

  const fetchStrategySettings = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/settings/strategy')
      if (res.status === 401) return
      const data = await res.json()
      if (data.success && data.settings) {
        setStrategyPrefs((prev) => ({
          ...prev,
          signalThreshold: data.settings.signal_threshold ?? 0.40,
          minPersistence: data.settings.min_persistence ?? 8,
          warmupTime: data.settings.warmup_time ?? 30,
          ema5Period: data.settings.ema5_period ?? 5,
          ema21Period: data.settings.ema21_period ?? 21,
          confirmationRequired: data.settings.confirmation_required !== false,
          trendAlignment: data.settings.trend_alignment !== false,
          useGreeks: data.settings.use_greeks !== false,
          profitBiasEnabled: data.settings.profit_bias_enabled === true,
        }))
      }
    } catch (e) {
      console.warn('Failed to fetch strategy settings:', e)
    }
  }, [])

  const fetchSchedulerStatus = useCallback(async () => {
    try {
      const res = await adminFetch('/api/admin/scheduler/status')
      if (res.status === 401) return
      const data = await res.json()
      if (data.success && data.scheduler) {
        setScheduler({
          enabled: data.scheduler.enabled ?? true,
          running: data.scheduler.running ?? false,
          autoSquareOffEnabled: data.scheduler.auto_square_off_enabled ?? true,
          autoDailyResetEnabled: data.scheduler.auto_daily_reset_enabled ?? true,
          nseSquareOffTime: data.scheduler.nse_square_off_time || '15:25',
          mcxSquareOffTime: data.scheduler.mcx_square_off_time || '23:25',
          warningMinutes: data.scheduler.warning_minutes ?? 5,
          scheduledJobs: data.scheduler.scheduled_jobs || [],
        })
      }
    } catch (e) {
      console.warn('Failed to fetch scheduler status:', e)
    }
  }, [])

  const fetchBrokerStatus = useCallback(async () => {
    if (!user) {
      setBrokerStatus((prev) => ({ ...prev, loading: false }))
      return
    }
    setBrokerStatus((prev) => ({ ...prev, loading: true, error: null }))
    try {
      // First check actual broker connection status (not database record)
      const debugResponse = await fetch(buildApiUrl('/api/debug_trading_state'))
      const debugData = await debugResponse.json().catch(() => ({}))
      
      // If broker exists in runtime, it's connected!
      if (debugData.broker_exists) {
        setBrokerStatus({
          loading: false,
          linked: true,  // Runtime broker is connected
          broker: 'angelone',
          error: null,
          linked_at: new Date().toISOString(),  // Approximate
          expires_at: null,
          has_access_token: true,
          runtime_connected: true  // Flag to show it's runtime connection
        })
        return
      }
      
      // Fallback to database record check
      const response = await fetch(
        buildApiUrl(`/api/brokers/angel/status?username=${encodeURIComponent(user.username)}`)
      )
      const payload = await response.json().catch(() => ({}))
      if (!response.ok) {
        throw new Error(payload.detail || 'Unable to load broker status')
      }
      setBrokerStatus({
        loading: false,
        linked: Boolean(payload.linked),
        broker: payload.broker || 'angelone',
        error: null,
        linked_at: payload.linked_at,
        expires_at: payload.expires_at,
        has_access_token: Boolean(payload.has_access_token)
      })
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to load broker status'
      setBrokerStatus((prev) => ({ ...prev, loading: false, linked: false, error: message }))
    }
  }, [user])

  // ═══════════════════════════════════════════════════════════════════════
  // 📊 SAVE FUNCTIONS
  // ═══════════════════════════════════════════════════════════════════════

  const saveRiskSettings = async () => {
    setRiskLoading(true)
    try {
      const res = await adminFetch('/api/admin/settings/risk', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          max_trades_per_day: riskSettings.maxTradesPerDay,
          daily_loss_limit: riskSettings.dailyLossLimit,
          daily_profit_target: riskSettings.dailyProfitTarget,
          max_risk_per_trade: riskSettings.maxRiskPerTrade,
        })
      })
      if (res.status === 401) {
        toast.error('Admin login required to save risk settings')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Risk settings saved!')
      } else {
        toast.error('Failed to save risk settings')
      }
    } catch (e) {
      toast.error('Failed to save risk settings')
    } finally {
      setRiskLoading(false)
    }
  }

  const saveCircuitBreakerSettings = async () => {
    setCbLoading(true)
    try {
      const res = await adminFetch('/api/admin/settings/circuit_breaker', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          threshold: circuitBreaker.threshold,
          window_seconds: circuitBreaker.windowSeconds,
          cooldown_seconds: circuitBreaker.cooldownSeconds,
        })
      })
      if (res.status === 401) {
        toast.error('Admin login required to save circuit breaker')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Circuit breaker settings saved!')
      } else {
        toast.error('Failed to save circuit breaker settings')
      }
    } catch (e) {
      toast.error('Failed to save circuit breaker settings')
    } finally {
      setCbLoading(false)
    }
  }

  const resetCircuitBreaker = async () => {
    try {
      const res = await adminFetch('/api/admin/settings/circuit_breaker/reset', {
        method: 'POST',
      })
      if (res.status === 401) {
        toast.error('Admin login required to reset circuit breaker')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Circuit breaker reset!')
        fetchCircuitBreakerSettings()
      } else {
        toast.error(data.message || 'Failed to reset')
      }
    } catch (e) {
      toast.error('Failed to reset circuit breaker')
    }
  }

  const saveTelegramSettings = async () => {
    setTelegramLoading(true)
    try {
      const payload = { chat_id: telegramChatId }
      if (telegramToken) {
        payload.token = telegramToken
      }
      const res = await adminFetch('/api/admin/settings/telegram', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      })
      if (res.status === 401) {
        toast.error('Admin login required to save Telegram settings')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Telegram settings saved!')
        setTelegramToken('') // Clear token input after save
        fetchTelegramSettings()
      } else {
        toast.error('Failed to save telegram settings')
      }
    } catch (e) {
      toast.error('Failed to save telegram settings')
    } finally {
      setTelegramLoading(false)
    }
  }

  const testTelegram = async () => {
    setTelegramTesting(true)
    try {
      const res = await adminFetch('/api/admin/settings/telegram/test', {
        method: 'POST'
      })
      if (res.status === 401) {
        toast.error('Admin login required to test Telegram')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Test notification sent!')
      } else {
        toast.error(data.message || 'Failed to send test notification')
      }
    } catch (e) {
      toast.error('Failed to send test notification')
    } finally {
      setTelegramTesting(false)
    }
  }

  const saveAlertSettings = async () => {
    setAlertLoading(true)
    try {
      const res = await adminFetch('/api/admin/settings/alerts', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sentry_enabled: alertSettings.sentry_enabled,
          telegram_enabled: alertSettings.telegram_enabled,
          email_enabled: alertSettings.email_enabled,
        })
      })
      if (res.status === 401) {
        toast.error('Admin login required to save alert settings')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success(data.message || 'Alert settings saved!')
        fetchAlertSettings()
      } else {
        toast.error('Failed to save alert settings')
      }
    } catch (e) {
      toast.error('Failed to save alert settings')
    } finally {
      setAlertLoading(false)
    }
  }

  const testAlert = async () => {
    setAlertTesting(true)
    try {
      const res = await adminFetch('/api/admin/test-alert', {
        method: 'POST'
      })
      if (res.status === 401) {
        toast.error('Admin login required to send test alert')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success(data.message || 'Test alert sent!')
      } else {
        toast.error('Failed to send test alert')
      }
    } catch (e) {
      toast.error('Failed to send test alert')
    } finally {
      setAlertTesting(false)
    }
  }

  const saveSchedulerSettings = async () => {
    setSchedulerLoading(true)
    try {
      const res = await adminFetch('/api/admin/scheduler/config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          auto_square_off_enabled: scheduler.autoSquareOffEnabled,
          auto_daily_reset_enabled: scheduler.autoDailyResetEnabled,
          nse_square_off_time: scheduler.nseSquareOffTime,
          mcx_square_off_time: scheduler.mcxSquareOffTime,
          warning_minutes: scheduler.warningMinutes,
        })
      })
      if (res.status === 401) {
        toast.error('Admin login required to save scheduler settings')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Scheduler settings saved! Restart scheduler to apply.')
      } else {
        toast.error('Failed to save scheduler settings')
      }
    } catch (e) {
      toast.error('Failed to save scheduler settings')
    } finally {
      setSchedulerLoading(false)
    }
  }

  const restartScheduler = async () => {
    try {
      const res = await adminFetch('/api/admin/scheduler/restart', {
        method: 'POST'
      })
      if (res.status === 401) {
        toast.error('Admin login required to restart scheduler')
        return
      }
      const data = await res.json()
      if (data.success) {
        toast.success('Scheduler restarted!')
        fetchSchedulerStatus()
      } else {
        toast.error('Failed to restart scheduler')
      }
    } catch (e) {
      toast.error('Failed to restart scheduler')
    }
  }

  const handleToggle = (key) => {
    setNotificationPrefs((prev) => ({ ...prev, [key]: !prev[key] }))
  }

  const [analyserSaving, setAnalyserSaving] = useState(null)

  const persistStrategyFlags = async (nextPrefs) => {
    // Analyser toggles only — numeric EMA/threshold live in StrategyConfigTabs (/api/config)
    const res = await adminFetch('/api/admin/settings/strategy', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        confirmation_required: nextPrefs.confirmationRequired,
        trend_alignment: nextPrefs.trendAlignment,
        use_greeks: nextPrefs.useGreeks,
        profit_bias_enabled: nextPrefs.profitBiasEnabled,
      }),
    })
    if (res.status === 401) {
      throw new Error('Admin login required')
    }
    return res.json()
  }

  const toggleAnalyser = async (key) => {
    const labelMap = {
      confirmationRequired: 'Signal Confirmation',
      trendAlignment: 'Trend Alignment',
      useGreeks: 'Greeks Analysis',
      profitBiasEnabled: 'Profit Bias Filter',
    }
    setAnalyserSaving(key)
    try {
      if (key === 'profitBiasEnabled') {
        const next = !strategyPrefs.profitBiasEnabled
        const res = await fetch(buildApiUrl('/api/strategy/profit-bias'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ enabled: next }),
        })
        const data = await res.json()
        if (!res.ok || data.error) throw new Error(data.error || data.message || 'Save failed')
        setStrategyPrefs((prev) => ({ ...prev, profitBiasEnabled: next }))
        toast.success(`${labelMap[key]} ${next ? 'enabled' : 'disabled'}`)
      } else {
        const nextPrefs = { ...strategyPrefs, [key]: !strategyPrefs[key] }
        const data = await persistStrategyFlags(nextPrefs)
        if (!data.success) throw new Error(data.error || 'Save failed')
        setStrategyPrefs(nextPrefs)
        const on = nextPrefs[key]
        toast.success(
          data.restart_required
            ? `${labelMap[key]} ${on ? 'on' : 'off'} (restart session to fully apply)`
            : `${labelMap[key]} ${on ? 'enabled' : 'disabled'}`
        )
      }
    } catch (err) {
      toast.error(err.message || `Failed to update ${labelMap[key] || key}`)
    } finally {
      setAnalyserSaving(null)
    }
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      localStorage.setItem('qa_settings', JSON.stringify({
        notificationPrefs,
        refreshInterval,
      }))
      toast.success('Browser preferences saved')
    } catch (err) {
      toast.error('Failed to save preferences')
      console.error('Save error:', err)
    } finally {
      setSaving(false)
    }
  }

  // Handle mode change with confirmation for Live
  const handleModeChange = async (mode) => {
    if (mode === 'live') {
      setShowLiveConfirm(true)
    } else {
      await setTradingMode('paper', { showToast: true })
    }
  }

  const confirmLiveMode = async () => {
    setShowLiveConfirm(false)
    await setTradingMode('live', { showToast: true })
  }

  const handleDisconnect = async () => {
    if (!user) return
    setDisconnecting(true)
    try {
      const response = await fetch(buildApiUrl('/api/brokers/angel/disconnect'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: user.username })
      })
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}))
        throw new Error(payload.detail || 'Unable to disconnect broker')
      }
      await fetchBrokerStatus()
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Unable to disconnect broker'
      setBrokerStatus((prev) => ({ ...prev, error: message }))
    } finally {
      setDisconnecting(false)
    }
  }

  // Export Trade Journal
  const handleExportJournal = async () => {
    setExportLoading(true)
    try {
      const response = await adminFetch('/api/admin/trades/export')
      if (response.status === 401) {
        toast.error('Admin login required to export trades')
        return
      }
      if (!response.ok) {
        throw new Error('Export failed')
      }
      const blob = await response.blob()
      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `trade_journal_${new Date().toISOString().split('T')[0]}.csv`
      document.body.appendChild(a)
      a.click()
      window.URL.revokeObjectURL(url)
      document.body.removeChild(a)
      toast.success('Trade journal exported successfully!')
    } catch (error) {
      toast.error('Failed to export trade journal')
      console.error('Export error:', error)
    } finally {
      setExportLoading(false)
    }
  }

  // Backup Database
  const handleBackupDatabase = async () => {
    setBackupLoading(true)
    try {
      const response = await adminFetch('/api/admin/backup/database', {
        method: 'POST',
      })
      if (response.status === 401) {
        toast.error('Admin login required for database backup')
        return
      }
      const data = await response.json()
      if (data.success) {
        toast.success('Database backup created successfully!')
        setLastBackupTime(new Date().toISOString())
      } else {
        toast.error(data.error || 'Backup failed')
      }
    } catch (error) {
      toast.error('Failed to create database backup')
      console.error('Backup error:', error)
    } finally {
      setBackupLoading(false)
    }
  }

  // Fetch last backup time
  const fetchLastBackupTime = useCallback(async () => {
    try {
      const response = await adminFetch('/api/admin/backup/last')
      if (response.status === 401) return
      const data = await response.json()
      if (data.success && data.last_backup) {
        setLastBackupTime(data.last_backup)
      }
    } catch (error) {
      console.warn('Failed to fetch last backup time:', error)
    }
  }, [])

  // 🚀 NEW: Fetch profit bias setting
  const fetchProfitBiasSetting = useCallback(async () => {
    try {
      const response = await fetch(buildApiUrl('/api/strategy/profit-bias'))
      const data = await response.json()
      if (data.enabled !== undefined) {
        setStrategyPrefs(prev => ({ ...prev, profitBiasEnabled: data.enabled }))
      }
    } catch (error) {
      console.warn('Failed to fetch profit bias setting:', error)
    }
  }, [])

  // ═══════════════════════════════════════════════════════════════════════
  // 🔄 EFFECTS
  // ═══════════════════════════════════════════════════════════════════════

  useEffect(() => {
    // Load local settings
    const savedSettings = localStorage.getItem('qa_settings')
    if (savedSettings) {
      try {
        const parsed = JSON.parse(savedSettings)
        if (parsed.notificationPrefs) setNotificationPrefs(parsed.notificationPrefs)
        if (parsed.refreshInterval) setRefreshInterval(parsed.refreshInterval)
      } catch (e) {
        console.warn('Failed to load saved settings')
      }
    }

    // Sync trading mode from backend
    if (!modeSynced) {
      syncTradingMode()
    }

    // Fetch backend settings
    fetchRiskSettings()
    fetchCircuitBreakerSettings()
    fetchTelegramSettings()
    fetchAlertSettings()
    fetchSchedulerStatus()
    fetchLastBackupTime()
    fetchStrategySettings()
    fetchProfitBiasSetting()  // 🚀 NEW
  }, [modeSynced, syncTradingMode, fetchRiskSettings, fetchCircuitBreakerSettings, fetchTelegramSettings, fetchAlertSettings, fetchSchedulerStatus, fetchLastBackupTime, fetchStrategySettings, fetchProfitBiasSetting])

  useEffect(() => {
    fetchBrokerStatus()
  }, [fetchBrokerStatus])

  // ═══════════════════════════════════════════════════════════════════════
  // 🎨 RENDER
  // ═══════════════════════════════════════════════════════════════════════

  return (
    <div className="space-y-6">
      <header className="flex items-center justify-between">
        <div>
          <p className="text-sm uppercase tracking-wide text-dark-muted">Control Center</p>
          <h1 className="text-3xl font-bold text-dark-text">Settings</h1>
          <p className="text-dark-muted">Trading, risk, alerts, strategy filters, and system controls.</p>
        </div>
        {(settingsTab === 'alerts' || settingsTab === 'system') && (
          <button
            type="button"
            disabled={isSaving}
            onClick={handleSave}
            className="rounded-lg bg-primary px-6 py-3 text-sm font-bold text-primary-foreground disabled:opacity-60 hover:bg-primary-dark transition-colors"
          >
            {isSaving ? 'Saving…' : 'Save Preferences'}
          </button>
        )}
      </header>

      <nav className="flex flex-wrap gap-2 border-b border-dark-border pb-3">
        {SETTINGS_TABS.map((tab) => (
          <button
            key={tab.id}
            type="button"
            onClick={() => setSettingsTab(tab.id)}
            className={`rounded-lg px-4 py-2 text-sm font-semibold transition-colors ${
              settingsTab === tab.id
                ? 'bg-primary text-primary-foreground'
                : 'bg-dark-bg text-dark-muted hover:text-dark-text border border-dark-border'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </nav>

      {settingsTab === 'trading' && (
      <>
      {/* Trading Mode - Most Important */}
      <section className="rounded-2xl border-2 border-primary/30 bg-dark-card p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="p-2 bg-primary/20 rounded-lg">
            <Shield className="w-5 h-5 text-primary" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Trading Mode</h2>
            <p className="text-sm text-dark-muted">Switch between paper and live trading</p>
          </div>
        </div>

        <div className="flex bg-dark-bg rounded-lg p-1 border border-dark-border max-w-md">
          <button
            onClick={() => handleModeChange('paper')}
            disabled={modeLoading}
            className={`flex-1 py-3 rounded-md text-sm font-semibold transition-all ${tradingMode === 'paper'
              ? 'bg-profit/20 text-profit'
              : 'text-gray-500 hover:text-gray-300'
              } ${modeLoading ? 'opacity-50 cursor-wait' : ''}`}
          >
            {modeLoading && tradingMode !== 'paper' ? '⏳' : '📄'} Paper Trading
          </button>
          <button
            onClick={() => handleModeChange('live')}
            disabled={modeLoading}
            className={`flex-1 py-3 rounded-md text-sm font-semibold transition-all ${tradingMode === 'live'
              ? 'bg-loss/20 text-loss'
              : 'text-gray-500 hover:text-gray-300'
              } ${modeLoading ? 'opacity-50 cursor-wait' : ''}`}
          >
            {modeLoading && tradingMode !== 'live' ? '⏳' : '🔴'} Live Trading
          </button>
        </div>

        {tradingMode === 'live' && (
          <div className="mt-4 p-3 bg-loss/10 border border-loss/30 rounded-lg flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-loss" />
            <span className="text-sm text-loss">Live mode active - Real money will be used for trades</span>
          </div>
        )}
      </section>

      {/* Manual Trading Toggle */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-warning/20 rounded-lg">
              <Hand className="w-5 h-5 text-warning" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Manual Trading</h2>
              <p className="text-sm text-dark-muted">This browser only — shows Manual Trade in the sidebar (not synced to server)</p>
            </div>
          </div>
          <ManualTradingToggle />
        </div>
        {manualTradingEnabled && (
          <div className="mt-4 p-3 bg-warning/10 border border-warning/30 rounded-lg flex items-center gap-2">
            <Zap className="w-4 h-4 text-warning" />
            <span className="text-sm text-dark-muted">
              Manual Trade page is visible in sidebar. Use it to place orders manually.
            </span>
          </div>
        )}
      </section>

      {/* Broker Integrations */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Broker integrations</h2>
            <p className="text-sm text-dark-muted">Link your AngelOne SmartAPI account for live trading.</p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={fetchBrokerStatus}
              className="rounded-lg border border-dark-border px-3 py-2 text-xs font-semibold text-dark-text"
              disabled={brokerStatus.loading}
            >
              {brokerStatus.loading ? 'Refreshing…' : 'Refresh status'}
            </button>
            {brokerStatus.linked ? (
              <button
                type="button"
                onClick={handleDisconnect}
                disabled={isDisconnecting}
                className="rounded-lg bg-loss/20 px-3 py-2 text-xs font-semibold text-loss-light disabled:opacity-60"
              >
                {isDisconnecting ? 'Disconnecting…' : 'Disconnect'}
              </button>
            ) : (
              <Link
                to="/broker-login"
                className="rounded-lg bg-primary px-3 py-2 text-xs font-semibold text-white"
              >
                Connect AngelOne
              </Link>
            )}
          </div>
        </div>

        {brokerStatus.error && (
          <div className="mt-4 rounded-lg border border-loss/40 bg-loss/10 px-4 py-2 text-sm text-loss-light">
            {brokerStatus.error}
          </div>
        )}

        <div className="mt-5 space-y-2 text-sm text-dark-text">
          <div className="flex items-center justify-between">
            <span>AngelOne SmartAPI</span>
            <span className={`rounded-full border px-3 py-1 text-xs uppercase tracking-wide ${brokerStatus.linked ? 'border-profit text-profit' : 'border-dark-border text-dark-muted'
              }`}>
              {brokerStatus.linked 
                ? (brokerStatus.runtime_connected ? 'Connected (Auto)' : 'Linked') 
                : brokerStatus.loading ? 'Checking…' : 'Not connected'}
            </span>
          </div>
          {brokerStatus.runtime_connected && (
            <div className="text-xs text-profit/80 bg-profit/10 rounded px-2 py-1">
              ✅ Broker connected via .env credentials (no manual linking needed)
            </div>
          )}
          {brokerStatus.linked && (
            <dl className="space-y-2 text-xs text-dark-muted">
              <div className="flex items-center justify-between">
                <dt>Linked at</dt>
                <dd>{brokerStatus.linked_at ? new Date(brokerStatus.linked_at).toLocaleString() : '—'}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt>Expires</dt>
                <dd>{brokerStatus.expires_at ? new Date(brokerStatus.expires_at).toLocaleString() : 'Broker managed'}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt>Access token</dt>
                <dd>{brokerStatus.has_access_token ? 'Active' : 'Pending'}</dd>
              </div>
            </dl>
          )}
          {!brokerStatus.linked && !brokerStatus.loading && (
            <p className="text-xs text-dark-muted">Click "Connect AngelOne" to launch the SmartAPI login.</p>
          )}
        </div>
      </section>
      </>
      )}

      {settingsTab === 'risk' && (
      <>
      {/* Risk Management - Synced with Backend */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-warning/20 rounded-lg">
              <DollarSign className="w-5 h-5 text-warning" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Risk Management</h2>
              <p className="text-sm text-dark-muted">Day gates for new entries — SSOT for the trading engine (not Strategy Config SL/TP)</p>
            </div>
          </div>
          <button
            onClick={saveRiskSettings}
            disabled={riskLoading}
            className="rounded-lg bg-warning/20 px-4 py-2 text-sm font-semibold text-warning hover:bg-warning/30 transition-colors disabled:opacity-50"
          >
            {riskLoading ? 'Saving...' : 'Save Risk Settings'}
          </button>
        </div>

        <div className="grid gap-6 md:grid-cols-2 lg:grid-cols-4">
          <div>
            <label className="text-sm text-dark-muted block mb-2">Max Trades Per Day</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={riskSettings.maxTradesPerDay}
              onChange={(e) => setRiskSettings(p => ({ ...p, maxTradesPerDay: parseInt(e.target.value) || 0 }))}
              min={1}
              max={100}
            />
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Daily Loss Limit (₹)</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={riskSettings.dailyLossLimit}
              onChange={(e) => setRiskSettings(p => ({ ...p, dailyLossLimit: parseFloat(e.target.value) || 0 }))}
              min={1000}
              step={1000}
            />
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Daily Profit Target (₹)</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={riskSettings.dailyProfitTarget}
              onChange={(e) => setRiskSettings(p => ({ ...p, dailyProfitTarget: parseFloat(e.target.value) || 0 }))}
              min={1000}
              step={1000}
            />
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Max Risk Per Trade (%)</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={(riskSettings.maxRiskPerTrade * 100).toFixed(1)}
              onChange={(e) => setRiskSettings(p => ({ ...p, maxRiskPerTrade: (parseFloat(e.target.value) || 2) / 100 }))}
              min={0.5}
              max={10}
              step={0.5}
            />
          </div>
        </div>
      </section>

      {/* Circuit Breaker - Synced with Backend */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-loss/20 rounded-lg">
              <Shield className="w-5 h-5 text-loss" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Circuit Breaker</h2>
              <p className="text-sm text-dark-muted">Auto-pause trading after rapid losses</p>
            </div>
          </div>
          <div className="flex gap-2">
            {circuitBreaker.active && (
              <button
                onClick={resetCircuitBreaker}
                className="rounded-lg bg-loss/20 px-4 py-2 text-sm font-semibold text-loss hover:bg-loss/30 transition-colors flex items-center gap-2"
              >
                <RefreshCw className="w-4 h-4" /> Reset
              </button>
            )}
            <button
              onClick={saveCircuitBreakerSettings}
              disabled={cbLoading}
              className="rounded-lg bg-primary/20 px-4 py-2 text-sm font-semibold text-primary hover:bg-primary/30 transition-colors disabled:opacity-50"
            >
              {cbLoading ? 'Saving...' : 'Save'}
            </button>
          </div>
        </div>

        {circuitBreaker.active && (
          <div className="mb-4 p-3 bg-loss/10 border border-loss/30 rounded-lg flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-loss animate-pulse" />
            <span className="text-sm text-loss font-semibold">
              Circuit Breaker ACTIVE - Trading paused for {circuitBreaker.remainingSeconds}s
            </span>
          </div>
        )}

        <div className="grid gap-6 md:grid-cols-3">
          <div>
            <label className="text-sm text-dark-muted block mb-2">Loss Threshold</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={circuitBreaker.threshold}
              onChange={(e) => setCircuitBreaker(p => ({ ...p, threshold: parseInt(e.target.value) || 3 }))}
              min={2}
              max={10}
            />
            <p className="text-xs text-gray-500 mt-1">Consecutive losses to trigger</p>
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Window (seconds)</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={circuitBreaker.windowSeconds}
              onChange={(e) => setCircuitBreaker(p => ({ ...p, windowSeconds: parseInt(e.target.value) || 300 }))}
              min={60}
              max={3600}
              step={60}
            />
            <p className="text-xs text-gray-500 mt-1">Time window for loss count</p>
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Cooldown (seconds)</label>
            <input
              type="number"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={circuitBreaker.cooldownSeconds}
              onChange={(e) => setCircuitBreaker(p => ({ ...p, cooldownSeconds: parseInt(e.target.value) || 600 }))}
              min={60}
              max={3600}
              step={60}
            />
            <p className="text-xs text-gray-500 mt-1">Pause duration when triggered</p>
          </div>
        </div>
      </section>
      </>
      )}

      {settingsTab === 'alerts' && (
      <>
      {/* Telegram Notifications - Synced with Backend */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-info/20 rounded-lg">
              <Send className="w-5 h-5 text-info" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Telegram Notifications</h2>
              <p className="text-sm text-dark-muted">Configure Telegram bot for instant alerts</p>
            </div>
          </div>
          <div className="flex gap-2">
            <button
              onClick={testTelegram}
              disabled={telegramTesting || !telegramSettings.enabled}
              className="rounded-lg bg-info/20 px-4 py-2 text-sm font-semibold text-info hover:bg-info/30 transition-colors disabled:opacity-50 flex items-center gap-2"
            >
              {telegramTesting ? 'Sending...' : '🧪 Test'}
            </button>
            <button
              onClick={saveTelegramSettings}
              disabled={telegramLoading}
              className="rounded-lg bg-primary/20 px-4 py-2 text-sm font-semibold text-primary hover:bg-primary/30 transition-colors disabled:opacity-50"
            >
              {telegramLoading ? 'Saving...' : 'Save'}
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2 mb-4">
          <span className={`inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold ${telegramSettings.enabled ? 'bg-profit/20 text-profit' : 'bg-gray-500/20 text-gray-400'
            }`}>
            {telegramSettings.enabled ? '✅ Connected' : '❌ Not Configured'}
          </span>
          {telegramSettings.tokenConfigured && (
            <span className="text-xs text-dark-muted">Token: {telegramSettings.tokenMasked}</span>
          )}
        </div>

        <div className="grid gap-6 md:grid-cols-2">
          <div>
            <label className="text-sm text-dark-muted block mb-2">Bot Token</label>
            <input
              type="password"
              placeholder={telegramSettings.tokenConfigured ? '••••• (already configured)' : 'Enter bot token from @BotFather'}
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={telegramToken}
              onChange={(e) => setTelegramToken(e.target.value)}
            />
            <p className="text-xs text-gray-500 mt-1">Get from @BotFather on Telegram</p>
          </div>
          <div>
            <label className="text-sm text-dark-muted block mb-2">Chat ID</label>
            <input
              type="text"
              placeholder="Your chat ID (e.g., 123456789)"
              className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={telegramChatId}
              onChange={(e) => setTelegramChatId(e.target.value)}
            />
            <p className="text-xs text-gray-500 mt-1">Get from @userinfobot on Telegram</p>
          </div>
        </div>
      </section>

      {/* Alert System - Sentry Toggle & Internal Alerts */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-orange-500/20 rounded-lg">
              <Bell className="w-5 h-5 text-orange-400" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Alert System</h2>
              <p className="text-sm text-dark-muted">Manage error tracking and critical alerts</p>
            </div>
          </div>
          <div className="flex gap-2">
            <button
              onClick={testAlert}
              disabled={alertTesting}
              className="rounded-lg bg-orange-500/20 px-4 py-2 text-sm font-semibold text-orange-400 hover:bg-orange-500/30 transition-colors disabled:opacity-50 flex items-center gap-2"
            >
              {alertTesting ? 'Sending...' : '🧪 Test Alert'}
            </button>
            <button
              onClick={saveAlertSettings}
              disabled={alertLoading}
              className="rounded-lg bg-primary/20 px-4 py-2 text-sm font-semibold text-primary hover:bg-primary/30 transition-colors disabled:opacity-50"
            >
              {alertLoading ? 'Saving...' : 'Save'}
            </button>
          </div>
        </div>

        <div className="space-y-4">
          {/* Sentry Toggle */}
          <div className="bg-dark-bg rounded-lg p-4 border border-dark-border">
            <div className="flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-medium text-dark-text">Sentry Error Tracking</h3>
                  <span className={`px-2 py-0.5 rounded text-xs font-semibold ${alertSettings.sentry_dsn_configured ? 'bg-profit/20 text-profit' : 'bg-gray-500/20 text-gray-400'}`}>
                    {alertSettings.sentry_dsn_configured ? 'Configured' : 'Not Configured'}
                  </span>
                </div>
                <p className="text-sm text-dark-muted mt-1">
                  External error tracking service (requires restart to apply)
                </p>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={alertSettings.sentry_enabled}
                  onChange={(e) => setAlertSettings(prev => ({ ...prev, sentry_enabled: e.target.checked }))}
                  className="sr-only peer"
                />
                <div className="w-11 h-6 bg-gray-700 peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary"></div>
              </label>
            </div>
          </div>

          {/* Internal Telegram Alerts */}
          <div className="bg-dark-bg rounded-lg p-4 border border-dark-border">
            <div className="flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-medium text-dark-text">Telegram Critical Alerts</h3>
                  <span className={`px-2 py-0.5 rounded text-xs font-semibold ${alertSettings.telegram_configured ? 'bg-profit/20 text-profit' : 'bg-gray-500/20 text-gray-400'}`}>
                    {alertSettings.telegram_configured ? 'Ready' : 'Configure Below'}
                  </span>
                </div>
                <p className="text-sm text-dark-muted mt-1">
                  Internal alerting system for CRITICAL errors only
                </p>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={alertSettings.telegram_enabled}
                  onChange={(e) => setAlertSettings(prev => ({ ...prev, telegram_enabled: e.target.checked }))}
                  className="sr-only peer"
                  disabled={!alertSettings.telegram_configured}
                />
                <div className="w-11 h-6 bg-gray-700 peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary peer-disabled:opacity-50 peer-disabled:cursor-not-allowed"></div>
              </label>
            </div>
          </div>

          {/* Internal Email Alerts */}
          <div className="bg-dark-bg rounded-lg p-4 border border-dark-border">
            <div className="flex items-center justify-between">
              <div>
                <div className="flex items-center gap-2">
                  <h3 className="font-medium text-dark-text">Email Critical Alerts</h3>
                  <span className={`px-2 py-0.5 rounded text-xs font-semibold ${alertSettings.email_configured ? 'bg-profit/20 text-profit' : 'bg-gray-500/20 text-gray-400'}`}>
                    {alertSettings.email_configured ? 'Ready' : 'Not Configured'}
                  </span>
                </div>
                <p className="text-sm text-dark-muted mt-1">
                  Email notifications for CRITICAL errors (configure SMTP in .env)
                </p>
              </div>
              <label className="relative inline-flex items-center cursor-pointer">
                <input
                  type="checkbox"
                  checked={alertSettings.email_enabled}
                  onChange={(e) => setAlertSettings(prev => ({ ...prev, email_enabled: e.target.checked }))}
                  className="sr-only peer"
                  disabled={!alertSettings.email_configured}
                />
                <div className="w-11 h-6 bg-gray-700 peer-focus:outline-none peer-focus:ring-2 peer-focus:ring-primary rounded-full peer peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:rounded-full after:h-5 after:w-5 after:transition-all peer-checked:bg-primary peer-disabled:opacity-50 peer-disabled:cursor-not-allowed"></div>
              </label>
            </div>
          </div>

          {/* Info Box */}
          <div className="bg-blue-900/20 border border-blue-500/30 rounded-lg p-3 flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 text-blue-400 flex-shrink-0 mt-0.5" />
            <div className="text-xs text-blue-400">
              <p className="font-medium mb-1">💡 Built-in vs External</p>
              <ul className="space-y-1 text-blue-300/80">
                <li>• <strong>Built-in Error Viewer:</strong> View all errors in Admin &gt; Error Logs tab (always active)</li>
                <li>• <strong>Sentry:</strong> External service for long-term history and trends</li>
                <li>• <strong>Telegram/Email:</strong> Instant alerts for CRITICAL errors only</li>
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Notifications — browser-local only */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="p-2 bg-secondary/20 rounded-lg">
            <Bell className="w-5 h-5 text-secondary" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Local Preferences</h2>
            <p className="text-sm text-dark-muted">Saved in this browser only — not synced to the server</p>
          </div>
        </div>

        <div className="divide-y divide-dark-border">
          <Toggle
            id="notif-audio"
            label="Audio Alerts (local)"
            description="Browser preference only — does not configure server alerts"
            checked={notificationPrefs.audioAlerts}
            onChange={() => handleToggle('audioAlerts')}
          />
          <Toggle
            id="notif-email"
            label="Email Alerts (local)"
            description="Browser preference only — use Telegram/Alert System on this tab for real alerts"
            checked={notificationPrefs.email}
            onChange={() => handleToggle('email')}
          />
        </div>
      </section>
      </>
      )}

      {settingsTab === 'strategy' && (
      <>
      {/* Signal Analyzers — same filters shown on Signal Analysis page */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center gap-3 mb-2">
          <div className="p-2 bg-primary/20 rounded-lg">
            <Filter className="w-5 h-5 text-primary" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Signal Analyzers</h2>
            <p className="text-sm text-dark-muted">
              On/off controls for filters on the Signal Analysis page. Changes save immediately.
            </p>
          </div>
        </div>

        <div className="mt-4 divide-y divide-dark-border rounded-xl border border-dark-border overflow-hidden">
          <div className="px-4 bg-dark-bg/40">
            <Toggle
              id="analyser-confirmation"
              label="Signal Confirmation"
              description="Require time persistence (score must hold for required seconds) before entry — not a tick count"
              checked={strategyPrefs.confirmationRequired}
              onChange={() => toggleAnalyser('confirmationRequired')}
              disabled={analyserSaving === 'confirmationRequired'}
            />
          </div>
          <div className="px-4 bg-dark-bg/40">
            <Toggle
              id="analyser-trend"
              label="Trend Alignment Filter"
              description="Block trades against underlying EMA trend"
              checked={strategyPrefs.trendAlignment}
              onChange={() => toggleAnalyser('trendAlignment')}
              disabled={analyserSaving === 'trendAlignment'}
            />
          </div>
          <div className="px-4 bg-dark-bg/40">
            <Toggle
              id="analyser-greeks"
              label="Greeks Analysis"
              description="Apply delta / IV quality checks on entries"
              checked={strategyPrefs.useGreeks}
              onChange={() => toggleAnalyser('useGreeks')}
              disabled={analyserSaving === 'useGreeks'}
            />
          </div>
          <div className="px-4 bg-dark-bg/40">
            <Toggle
              id="analyser-profit-bias"
              label="Profit Bias Filter"
              description="Bias CE/PE selection from recent P&L / PCR (off by default)"
              checked={strategyPrefs.profitBiasEnabled}
              onChange={() => toggleAnalyser('profitBiasEnabled')}
              disabled={analyserSaving === 'profitBiasEnabled'}
            />
          </div>
        </div>

        <p className="mt-4 text-xs text-dark-muted">
          <strong className="text-dark-text">Risk Limits</strong> stay on — tune daily loss / trade caps in the Risk tab.
          {' '}<strong className="text-dark-text">WebSocket</strong> is connection status only (not a filter switch).
          Refresh Signal Analysis after toggling to see status update.
        </p>
      </section>

      {/* Strategy Settings - PostgreSQL-backed Tabbed Interface */}
      <StrategyConfigTabs />
      </>
      )}

      {settingsTab === 'system' && (
      <>
      {/* Theme Selection */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center gap-3 mb-6">
          <div className="p-2 bg-primary/20 rounded-lg">
            <Palette className="w-5 h-5 text-primary" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Appearance</h2>
            <p className="text-sm text-dark-muted">Customize the application look and feel</p>
          </div>
        </div>

        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-4">
          {THEMES.map((t) => (
            <button
              key={t.id}
              onClick={() => setTheme(t.id)}
              className={`group relative rounded-xl border-2 p-4 transition-all hover:scale-105 ${theme === t.id
                ? 'border-primary bg-primary/5 shadow-glow-primary'
                : 'border-dark-border bg-dark-bg/50 hover:border-dark-muted'
                }`}
            >
              <div className="flex gap-2 mb-3 justify-center">
                <div
                  className="w-6 h-6 rounded-full shadow-lg"
                  style={{ backgroundColor: t.primary }}
                />
                <div
                  className="w-6 h-6 rounded-full shadow-lg -ml-2"
                  style={{ backgroundColor: t.secondary }}
                />
              </div>
              <p className={`text-sm font-medium text-center ${theme === t.id ? 'text-primary' : 'text-dark-text'
                }`}>
                {t.name}
              </p>
              {theme === t.id && (
                <div className="absolute top-2 right-2 w-2 h-2 rounded-full bg-primary animate-pulse" />
              )}
            </button>
          ))}
        </div>
      </section>

      {/* Scheduler / Auto Operations */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center justify-between mb-4">
          <div className="flex items-center gap-3">
            <div className="p-2 bg-cyan-500/20 rounded-lg">
              <Clock className="w-5 h-5 text-cyan-400" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Auto Operations</h2>
              <p className="text-sm text-dark-muted">Scheduled tasks for hands-free trading</p>
            </div>
          </div>
          <div className="flex gap-2">
            <button
              onClick={restartScheduler}
              className="rounded-lg bg-cyan-500/20 px-4 py-2 text-sm font-semibold text-cyan-400 hover:bg-cyan-500/30 transition-colors flex items-center gap-2"
            >
              <RefreshCw className="w-4 h-4" /> Restart
            </button>
            <button
              onClick={saveSchedulerSettings}
              disabled={schedulerLoading}
              className="rounded-lg bg-primary/20 px-4 py-2 text-sm font-semibold text-primary hover:bg-primary/30 transition-colors disabled:opacity-50"
            >
              {schedulerLoading ? 'Saving...' : 'Save'}
            </button>
          </div>
        </div>

        <div className="flex items-center gap-2 mb-4">
          <span className={`inline-flex items-center gap-1 px-3 py-1 rounded-full text-xs font-semibold ${scheduler.running ? 'bg-profit/20 text-profit' : 'bg-gray-500/20 text-gray-400'
            }`}>
            {scheduler.running ? '✅ Scheduler Running' : '❌ Scheduler Stopped'}
          </span>
          {scheduler.scheduledJobs.length > 0 && (
            <span className="text-xs text-dark-muted">{scheduler.scheduledJobs.length} jobs scheduled</span>
          )}
        </div>

        <div className="space-y-4">
          <div className="grid gap-6 md:grid-cols-2">
            <div>
              <label className="text-sm text-dark-muted block mb-2">NSE Square-Off Time</label>
              <input
                type="time"
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
                value={scheduler.nseSquareOffTime}
                onChange={(e) => setScheduler(p => ({ ...p, nseSquareOffTime: e.target.value }))}
              />
              <p className="text-xs text-gray-500 mt-1">Auto close NSE/NFO positions (Mon-Fri)</p>
            </div>
            <div>
              <label className="text-sm text-dark-muted block mb-2">MCX Square-Off Time</label>
              <input
                type="time"
                className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
                value={scheduler.mcxSquareOffTime}
                onChange={(e) => setScheduler(p => ({ ...p, mcxSquareOffTime: e.target.value }))}
              />
              <p className="text-xs text-gray-500 mt-1">Auto close MCX positions (Mon-Fri)</p>
            </div>
          </div>

          <div>
            <label className="text-sm text-dark-muted block mb-2">Warning Before Square-Off (minutes)</label>
            <input
              type="number"
              className="w-full max-w-xs rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text focus:border-primary focus:ring-1 focus:ring-primary transition-all outline-none"
              value={scheduler.warningMinutes}
              onChange={(e) => setScheduler(p => ({ ...p, warningMinutes: parseInt(e.target.value) || 5 }))}
              min={1}
              max={30}
            />
          </div>

          <div className="divide-y divide-dark-border pt-2">
            <Toggle
              id="auto-square-off"
              label="Auto Square-Off"
              description="Automatically close all positions before market close"
              checked={scheduler.autoSquareOffEnabled}
              onChange={() => setScheduler(p => ({ ...p, autoSquareOffEnabled: !p.autoSquareOffEnabled }))}
            />
            <Toggle
              id="auto-daily-reset"
              label="Auto Daily Reset"
              description="Reset daily limits and counters at midnight IST"
              checked={scheduler.autoDailyResetEnabled}
              onChange={() => setScheduler(p => ({ ...p, autoDailyResetEnabled: !p.autoDailyResetEnabled }))}
            />
          </div>

          {scheduler.scheduledJobs.length > 0 && (
            <div className="mt-4 pt-4 border-t border-dark-border">
              <div className="flex items-center gap-2 mb-2">
                <Calendar className="w-4 h-4 text-dark-muted" />
                <span className="text-sm text-dark-muted font-semibold">Scheduled Jobs</span>
              </div>
              <div className="space-y-1">
                {scheduler.scheduledJobs.map((job) => (
                  <div key={job.id} className="flex items-center justify-between text-xs py-1">
                    <span className="text-dark-text">{job.name || job.id}</span>
                    <span className="text-dark-muted font-mono">
                      {job.next_run ? new Date(job.next_run).toLocaleString('en-IN', {
                        day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit'
                      }) : '--'}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* Backup & Export */}
      <section className="rounded-2xl border border-dark-border bg-dark-card p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="p-2 bg-info/20 rounded-lg">
            <Database className="w-5 h-5 text-info" />
          </div>
          <div>
            <h2 className="text-lg font-semibold text-dark-text">Backup & Export</h2>
            <p className="text-sm text-dark-muted">Export trade data and create database backups</p>
          </div>
        </div>

        <div className="grid gap-4 md:grid-cols-2">
          {/* Export Trade Journal */}
          <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
            <div className="flex items-center gap-3 mb-3">
              <FileText className="w-5 h-5 text-profit" />
              <h3 className="text-sm font-semibold text-dark-text">Trade Journal</h3>
            </div>
            <p className="text-xs text-dark-muted mb-4">Export all trade history to CSV format for analysis in Excel/Google Sheets</p>
            <button
              onClick={handleExportJournal}
              disabled={exportLoading}
              className="w-full px-4 py-2 bg-profit text-white rounded-lg hover:bg-profit/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              <Download className={`w-4 h-4 ${exportLoading ? 'animate-bounce' : ''}`} />
              {exportLoading ? 'Exporting...' : 'Export Trade Journal'}
            </button>
          </div>

          {/* Backup Database */}
          <div className="bg-dark-surface/30 p-5 rounded-xl border border-dark-border/50">
            <div className="flex items-center gap-3 mb-3">
              <Database className="w-5 h-5 text-info" />
              <h3 className="text-sm font-semibold text-dark-text">Database Backup</h3>
            </div>
            <p className="text-xs text-dark-muted mb-4">Create a full backup of PostgreSQL database (settings, trades, sessions)</p>
            <button
              onClick={handleBackupDatabase}
              disabled={backupLoading}
              className="w-full px-4 py-2 bg-info text-white rounded-lg hover:bg-info/90 transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
            >
              <Database className={`w-4 h-4 ${backupLoading ? 'animate-pulse' : ''}`} />
              {backupLoading ? 'Creating Backup...' : 'Backup Database'}
            </button>
            {lastBackupTime && (
              <p className="text-xs text-dark-muted mt-3 text-center">
                Last backup: {new Date(lastBackupTime).toLocaleString()}
              </p>
            )}
          </div>
        </div>

        <div className="mt-4 p-4 bg-warning/10 border border-warning/30 rounded-lg">
          <div className="flex items-start gap-3">
            <AlertTriangle className="w-5 h-5 text-warning flex-shrink-0 mt-0.5" />
            <div>
              <p className="text-sm text-warning font-semibold mb-1">Backup Recommendations</p>
              <ul className="text-xs text-dark-muted space-y-1">
                <li>• Create daily backups before market hours</li>
                <li>• Export trade journal weekly for external analysis</li>
                <li>• Store backups in multiple locations (cloud + local)</li>
                <li>• Test backup restoration quarterly</li>
              </ul>
            </div>
          </div>
        </div>
      </section>

      {/* Account & Workspace */}
      <section className="grid gap-6 lg:grid-cols-2">
        <article className="rounded-2xl border border-dark-border bg-dark-card p-6">
          <h2 className="text-lg font-semibold text-dark-text">Account details</h2>
          <p className="text-sm text-dark-muted">Basic profile information synced from your QuantAlgo account.</p>
          <dl className="mt-6 space-y-4 text-sm text-dark-text">
            <div className="flex items-center justify-between">
              <dt className="text-dark-muted">Full name</dt>
              <dd className="font-medium">{user?.name || user?.full_name || '—'}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-dark-muted">Email / Username</dt>
              <dd className="font-mono">{user?.email || user?.username || '—'}</dd>
            </div>
            <div className="flex items-center justify-between">
              <dt className="text-dark-muted">Login provider</dt>
              <dd className="capitalize">{user?.provider || 'local'}</dd>
            </div>
          </dl>
        </article>

        <article className="rounded-2xl border border-dark-border bg-dark-card p-6">
          <div className="flex items-center gap-3 mb-4">
            <div className="p-2 bg-primary/20 rounded-lg">
              <Settings2 className="w-5 h-5 text-primary" />
            </div>
            <div>
              <h2 className="text-lg font-semibold text-dark-text">Workspace refresh</h2>
              <p className="text-sm text-dark-muted">Browser preference only — dashboard uses live sockets, not this interval</p>
            </div>
          </div>
          <select
            className="w-full rounded-lg border border-dark-border bg-dark-bg px-4 py-2 text-dark-text [&>option]:bg-dark-bg [&>option]:text-dark-text"
            value={refreshInterval}
            onChange={(event) => setRefreshInterval(event.target.value)}
          >
            {['1 sec', '5 sec', '15 sec', '1 min'].map((option) => (
              <option key={option} value={option}>{option}</option>
            ))}
          </select>
        </article>
      </section>
      </>
      )}

      {/* Live Mode Confirmation Modal */}
      {showLiveConfirm && (
        <div className="fixed inset-0 bg-black/80 backdrop-blur-sm z-50 flex items-center justify-center p-4">
          <div className="bg-dark-card border border-loss/50 rounded-2xl p-6 max-w-md w-full shadow-lg">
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
                className="flex-1 py-3 rounded-xl bg-loss text-white font-semibold hover:opacity-90 shadow-lg transition-colors"
              >
                I Understand, Enable
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

export default Settings
