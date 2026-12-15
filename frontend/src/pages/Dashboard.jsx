import React, { useEffect, useState, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useMarketStore } from '../stores/marketStore'
import { useSessionStore } from '../stores/sessionStore'
import { usePaperTradeStore } from '../stores/paperTradeStore'
import { buildApiUrl } from '../utils/env'
import useOhlcData from '../hooks/useOhlcData'
import audioAlerts from '../utils/audioAlerts'
import DashboardSkeleton from '../components/ui/DashboardSkeleton'
import DashboardGrid from '../components/dashboard/DashboardGrid'
const Dashboard = () => {
  const navigate = useNavigate()
  const [sessionChecked, setSessionChecked] = useState(false)
  const [contractInfo, setContractInfo] = useState({ fut: {}, ce: {}, pe: {} })
  const [strategyStatus, setStrategyStatus] = useState({ ce: {}, pe: {} })
  const [activeTab, setActiveTab] = useState('fut')
  const [chartInterval, setChartInterval] = useState('1min')

  // 🔔 Audio alerts state
  const [audioEnabled, setAudioEnabled] = useState(() => audioAlerts.enabled)
  const lastSignalRef = useRef({ ce: null, pe: null })

  // 📊 Trading stats — prefer paperTradeStore; hydrate streak once from unified stats API
  const paperStats = usePaperTradeStore((s) => s.stats)
  const [tradingStats, setTradingStats] = useState({
    current_streak: 0,
    streak_type: 'none',
    win_count: 0,
    loss_count: 0,
    total_pnl: 0
  })

  useEffect(() => {
    setTradingStats((prev) => ({
      ...prev,
      win_count: paperStats?.wins ?? prev.win_count,
      loss_count: paperStats?.losses ?? prev.loss_count,
      total_pnl: paperStats?.netPnl ?? paperStats?.totalPnl ?? prev.total_pnl,
    }))
  }, [paperStats])

  // WebSocket now managed at App level - just read connection status from store
  const isConnected = useMarketStore((state) => state.isConnected)
  const systemLogs = useMarketStore((state) => state.systemLogs)

  // 🎯 Read session from global store (synced in App.jsx)
  const sessionActive = useSessionStore(state => state.active)
  const sessionSynced = useSessionStore(state => state.synced)
  const sessionLoading = useSessionStore(state => state.loading)

  // 🔄 Check if session is active from store, redirect to Welcome if not
  useEffect(() => {
    // Wait for session to be synced before checking
    if (!sessionSynced || sessionLoading) {
      return
    }

    if (!sessionActive) {
      console.log('⚠️ No active session (from store), redirecting to Welcome...')
      navigate('/welcome', { replace: true })
      return
    }

    setSessionChecked(true)
  }, [sessionActive, sessionSynced, sessionLoading, navigate])

  // 🚀 WebSocket-First OHLC - No polling, pure real-time!
  const { data: futOhlc, source: futSource } = useOhlcData('fut', chartInterval)
  const { data: ceOhlc, source: ceSource } = useOhlcData('ce', chartInterval)
  const { data: peOhlc, source: peSource } = useOhlcData('pe', chartInterval)

  // Combine OHLC data from hooks
  const ohlcData = { fut: futOhlc, ce: ceOhlc, pe: peOhlc }
  const ohlcSource = activeTab === 'fut' ? futSource : activeTab === 'ce' ? ceSource : peSource

  // 🔄 Sync chart interval with backend streaming interval
  useEffect(() => {
    const syncStreamInterval = async () => {
      try {
        await fetch(buildApiUrl('/api/stream_interval'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ interval: chartInterval })
        })
        console.log(`📊 Backend stream interval set to: ${chartInterval}`)
      } catch (err) {
        console.warn('Failed to sync stream interval:', err)
      }
    }
    syncStreamInterval()
  }, [chartInterval])

  // Fetch contract info
  useEffect(() => {
    const fetchInfo = async () => {
      try {
        // Use API route so it works behind Caddy and Vite dev proxy
        const response = await fetch(buildApiUrl('/api/info'))
        const data = await response.json()

        const normalizeLotSize = (info) => {
          if (!info || typeof info !== 'object') return {}
          const lotsize = info.lotsize ?? info.lot_size ?? info.lotSize ?? null
          return { ...info, lotsize }
        }

        setContractInfo({
          fut: normalizeLotSize(data.fut || data.futures || {}),
          ce: normalizeLotSize(data.ce || {}),
          pe: normalizeLotSize(data.pe || {}),
        })
      } catch (error) {
        console.error('Failed to fetch info:', error)
      }
    }
    fetchInfo()
    const timer = setInterval(fetchInfo, 30000)  // 🚀 OPTIMIZED: 10s → 30s (rarely changes)
    return () => clearInterval(timer)
  }, [])

  // Fetch strategy status
  useEffect(() => {
    const fetchStrategy = async () => {
      try {
        const response = await fetch(buildApiUrl('/api/strategy_status'))
        if (!response.ok) return
        const data = await response.json().catch(() => null)
        if (!data || data.error) return
        setStrategyStatus(data)

        // 🔔 Check for new signals and play audio
        const ceSignal = data.ce?.latest_eval?.status
        const peSignal = data.pe?.latest_eval?.status

        if (ceSignal === 'generated' && lastSignalRef.current.ce !== 'generated') {
          audioAlerts.signalConfirmed('CE')
        }
        if (peSignal === 'generated' && lastSignalRef.current.pe !== 'generated') {
          audioAlerts.signalConfirmed('PE')
        }

        lastSignalRef.current = { ce: ceSignal, pe: peSignal }
      } catch (error) {
        console.error('Failed to fetch strategy:', error)
      }
    }
    fetchStrategy()
    const timer = setInterval(fetchStrategy, 5000)  // 🚀 OPTIMIZED: 2s → 5s
    return () => clearInterval(timer)
  }, [])

  // Streak fields (live override) — single hydrate; socket covers P&L thereafter
  useEffect(() => {
    const fetchStreak = async () => {
      try {
        const response = await fetch(buildApiUrl('/api/paper_stats'))
        const data = await response.json()
        if (data.success && data.stats) {
          setTradingStats((prev) => ({
            ...prev,
            current_streak: data.stats.current_streak ?? prev.current_streak,
            streak_type: data.stats.streak_type ?? prev.streak_type,
            win_count: data.stats.win_count ?? prev.win_count,
            loss_count: data.stats.loss_count ?? prev.loss_count,
            total_pnl: data.stats.total_pnl ?? prev.total_pnl,
          }))
        }
      } catch (error) {
        console.error('Failed to fetch trading streak:', error)
      }
    }
    fetchStreak()
    const timer = setInterval(fetchStreak, 30000)
    return () => clearInterval(timer)
  }, [])

  // 🔔 Toggle audio alerts
  const toggleAudio = () => {
    const newState = !audioEnabled
    setAudioEnabled(newState)
    audioAlerts.setEnabled(newState)
    if (newState) {
      audioAlerts.success() // Play confirmation sound
    }
  }

  const getCurrentData = () => {
    const data = ohlcData[activeTab] || []
    return data[data.length - 1] || {}
  }

  const current = getCurrentData()
  const activeData = ohlcData[activeTab] || []
  const activeSymbol =
    activeTab === 'fut'
      ? contractInfo.fut?.symbol || 'CRUDEOIL-FUT'
      : activeTab === 'ce'
        ? contractInfo.ce?.symbol || 'CRUDEOIL-CE'
        : contractInfo.pe?.symbol || 'CRUDEOIL-PE'

  return (
    <div className="flex h-screen overflow-hidden bg-dark-bg">
      <DashboardGrid
        // Data Props
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        chartInterval={chartInterval}
        setChartInterval={setChartInterval}
        isConnected={isConnected}
        current={current}
        tradingStats={tradingStats}
        audioEnabled={audioEnabled}
        toggleAudio={toggleAudio}
        activeData={activeData}
        activeSymbol={activeSymbol}
        ohlcSource={ohlcSource}
        contractInfo={contractInfo}
        strategyStatus={strategyStatus}
        systemLogs={systemLogs}
      />
    </div>
  )
}

export default Dashboard
