import { useState, useEffect, useRef, useCallback } from 'react'
import useSocketIO from './useSocketIO'
import { useMarketStore } from '../stores/marketStore'
import { useSessionStore } from '../stores/sessionStore'
import { mergeOhlcCandle, INTERVAL_SECONDS } from '../utils/ohlcMerge'
import { getSocketIOUrl } from '../utils/env'

/**
 * Hook for live price updates from Socket.IO
 * Automatically updates market store with latest tick data
 * 🚀 Receives real-time OHLC updates via Socket.IO (no REST polling needed)
 * 🔔 Supports session_update events for real-time instrument switching
 */
export const useLivePrice = (symbols = [], options = {}) => {
  // localState=false: only feed the global stores. Use this when mounted at app root,
  // otherwise every tick re-renders the whole component tree.
  const { onSessionUpdate, localState = true } = options
  const [prices, setPrices] = useState({})
  const [priceChanges, setPriceChanges] = useState({}) // Track price movements
  const [ohlcData, setOhlcData] = useState({ fut: [], ce: [], pe: [] }) // Real-time OHLC
  const lastPricesRef = useRef({})   // last LTP per symbol (for up/down direction)
  const flashTimersRef = useRef({})  // per-symbol flash reset timers
  const lastWsStatusRef = useRef(null)
  const lastWsStatusLogAtRef = useRef(0)
  const lastSocketConnRef = useRef(null)
  const updateTick = useMarketStore((state) => state.updateTick)
  const updateOHLC = useMarketStore((state) => state.updateOHLC)
  const setFuturesData = useMarketStore((state) => state.setFuturesData)
  const setConnected = useMarketStore((state) => state.setConnected)
  const addSystemLog = useMarketStore((state) => state.addSystemLog)

  const handlePriceUpdate = useCallback((symbol, ltp, { volume = 0, timestamp = new Date().toISOString(), raw = null } = {}) => {
    if (typeof ltp !== 'number' || Number.isNaN(ltp)) {
      return
    }

    // Compute direction OUTSIDE the state updater (updaters must be pure; StrictMode runs them twice)
    const prevPrice = lastPricesRef.current[symbol]
    const direction = !prevPrice
      ? 'neutral'
      : ltp > prevPrice
        ? 'up'
        : ltp < prevPrice
          ? 'down'
          : 'neutral'
    lastPricesRef.current[symbol] = ltp

    if (localState) {
      setPriceChanges((prevChanges) => (
        prevChanges[symbol] === direction ? prevChanges : { ...prevChanges, [symbol]: direction }
      ))

      // Reset flash after 1s - one timer per symbol, cleared on unmount
      if (flashTimersRef.current[symbol]) clearTimeout(flashTimersRef.current[symbol])
      flashTimersRef.current[symbol] = setTimeout(() => {
        delete flashTimersRef.current[symbol]
        setPriceChanges((prevChanges) => ({ ...prevChanges, [symbol]: 'neutral' }))
      }, 1000)

      setPrices((prev) => ({
        ...prev,
        [symbol]: {
          ltp,
          volume,
          timestamp,
          change: prevPrice ? ltp - prevPrice : 0,
          changePercent: prevPrice ? ((ltp - prevPrice) / prevPrice) * 100 : 0
        }
      }))
    }

    updateTick({
      symbol,
      ltp,
      volume,
      timestamp,
      type: raw?.type
    })
  }, [updateTick, localState])

  // Clear pending flash timers on unmount
  useEffect(() => () => {
    Object.values(flashTimersRef.current).forEach(clearTimeout)
    flashTimersRef.current = {}
  }, [])

  // Handle tick events
  const handleTick = useCallback((data) => {
    const { symbol, ltp, volume, timestamp } = data
    handlePriceUpdate(symbol, ltp, { volume, timestamp, raw: data })
  }, [handlePriceUpdate])

  // Handle market update events
  const handleMarketUpdate = useCallback((data) => {
    const { futures, ce, pe, timestamp, atm_strike: atmStrike, instrument } = data
    const updateTs = timestamp || new Date().toISOString()
    // Dynamic prefix from payload / active session (NIFTY, BANKNIFTY, CRUDEOIL, ...)
    const prefix = String(instrument || useSessionStore.getState().getInstrument() || 'CRUDEOIL').toUpperCase()

    const currentAtm = useMarketStore.getState().atmStrike

    if (typeof futures === 'number' && !Number.isNaN(futures)) {
      handlePriceUpdate(`${prefix}_FUT`, futures, { timestamp: updateTs, volume: 0, raw: { type: 'FUT' } })
      const strikeToPersist = atmStrike ?? currentAtm ?? null
      setFuturesData(futures, strikeToPersist)
    }

    if (typeof ce === 'number' && !Number.isNaN(ce)) {
      handlePriceUpdate(`${prefix}_CE`, ce, { timestamp: updateTs, volume: 0, raw: { type: 'CE' } })
    }

    if (typeof pe === 'number' && !Number.isNaN(pe)) {
      handlePriceUpdate(`${prefix}_PE`, pe, { timestamp: updateTs, volume: 0, raw: { type: 'PE' } })
    }
  }, [handlePriceUpdate, setFuturesData])

  // 🚀 Handle OHLC update events - real-time candles via Socket.IO!
  // Supports both closed candles and in-progress candles for longer intervals
  const handleOhlcUpdate = useCallback((data) => {
    const { type: ohlcType, interval, candle, closed, instrument } = data
    if (!candle || !ohlcType || !interval) return

    // Drop cross-instrument ticks that arrive during/after NIFTY→CRUDE switch
    const sessionInst = String(useSessionStore.getState().getInstrument?.() || useSessionStore.getState().instrument || '').toUpperCase()
    const tickInst = String(instrument || '').toUpperCase()
    if (tickInst && sessionInst && tickInst !== sessionInst) {
      return
    }

    const key = ohlcType.toLowerCase() // 'fut', 'ce', 'pe'
    const stored = useMarketStore.getState().ohlcData[interval]
    const current = stored && !Array.isArray(stored) ? stored : {}
    const prevCandles = Array.isArray(current[key]) ? current[key] : []
    // Same bucket -> replace in place; new bucket -> append (never overwrite the previous closed candle)
    const updated = mergeOhlcCandle(prevCandles, candle, closed, INTERVAL_SECONDS[interval] || 0)
    if (updated === prevCandles) return

    updateOHLC(interval, { ...current, [key]: updated })
    if (localState) setOhlcData((prev) => ({ ...prev, [key]: updated }))
  }, [updateOHLC, localState])

  // 🚀 Handle initial candles from subscribe_ohlc
  const handleInitialCandles = useCallback((data) => {
    const { interval, fut, ce, pe, spot, count } = data || {}
    const futN = (fut || []).length
    const ceN = (ce || []).length
    const peN = (pe || []).length
    console.log(
      `📊 Processing initial candles for ${interval}: ` +
      `FUT=${futN}, CE=${ceN}, PE=${peN}`,
      count || ''
    )

    // Never replace a rich series with an empty/thin late payload (race after Angel seed)
    const prevIv = useMarketStore.getState().ohlcData?.[interval]
    const prevPe = (!Array.isArray(prevIv) && Array.isArray(prevIv?.pe)) ? prevIv.pe.length : 0
    const prevFut = (!Array.isArray(prevIv) && Array.isArray(prevIv?.fut)) ? prevIv.fut.length : 0
    const incomingMax = Math.max(futN, ceN, peN)
    const prevMax = Math.max(prevFut, prevPe)
    if (prevMax > 50 && incomingMax > 0 && incomingMax < Math.floor(prevMax * 0.25)) {
      console.warn(
        `📊 Ignoring thin initial_candles (${incomingMax}) over richer cache (${prevMax})`
      )
      return
    }

    const initialData = {
      fut: fut || [],
      ce: ce || [],
      pe: pe || [],
      spot: spot || [],
    }

    // Always write interval + type keys (App mounts useLivePrice with localState=false)
    updateOHLC(interval || '1min', initialData)

    if (localState) {
      setOhlcData((prev) => ({
        ...prev,
        fut: fut || prev.fut || [],
        ce: ce || prev.ce || [],
        pe: pe || prev.pe || [],
      }))
    }
  }, [updateOHLC, localState])

  // 🔌 Use Socket.IO instead of raw WebSocket
  const { isConnected, connectionQuality, socket } = useSocketIO(
    getSocketIOUrl(),
    {
      onTick: handleTick,
      onMarketUpdate: handleMarketUpdate,
      onOhlcUpdate: handleOhlcUpdate,
      onInitialCandles: handleInitialCandles,  // 🚀 New handler
      onSessionUpdate: onSessionUpdate,        // 🔔 Session state changes
      onWebsocketStatus: (data) => {
        const status = data?.status
        if (!status || status === lastWsStatusRef.current) return
        // Debounce Angel reconnect flap (disconnected ↔ connected spam in Logs)
        const now = Date.now()
        const prev = lastWsStatusRef.current
        const flapPair = (
          prev === 'disconnected' || prev === 'connected' || prev === 'fully_operational'
        ) && (
          status === 'disconnected' || status === 'connected' || status === 'fully_operational'
        )
        if (flapPair && now - lastWsStatusLogAtRef.current < 15000) {
          lastWsStatusRef.current = status
          return
        }
        lastWsStatusRef.current = status
        lastWsStatusLogAtRef.current = now
        if (status !== 'fully_operational' && status !== 'connected') {
          addSystemLog({
            type: 'warning',
            message: `System Status: ${status}`,
            details: data.message
          })
        } else if (status === 'connected' || status === 'fully_operational') {
           addSystemLog({
            type: 'success',
            message: 'System Connected',
            details: status === 'fully_operational'
              ? 'Market data fully operational'
              : 'WebSocket connection established'
          })
        }
      },
      onLatencyUpdate: (data) => {
        const total = Number(data?.total_latency)
        if (Number.isFinite(total) && total > 1000) { // Log high latency > 1s
          const internal = Number(data?.internal_lag)
          const network = Number(data?.network_lag)
          addSystemLog({
            type: 'warning',
            message: `High Latency: ${total.toFixed(0)}ms`,
            details: `Internal: ${Number.isFinite(internal) ? internal.toFixed(0) : '—'}ms, Network: ${Number.isFinite(network) ? network.toFixed(0) : '—'}ms`
          })
        }
      },
      onConnect: () => {
        console.log('✅ Socket.IO connected - updating store')
        setConnected(true)
        // Avoid reconnect spam in Market Overview logs
        if (lastSocketConnRef.current !== 'connected') {
          lastSocketConnRef.current = 'connected'
          addSystemLog({ type: 'success', message: 'Socket.IO Connected' })
        }
      },
      onDisconnect: () => {
        console.log('🔴 Socket.IO disconnected - updating store')
        setConnected(false)
        // Clear global socket reference
        window.__quantalgo_socket = null
        if (lastSocketConnRef.current !== 'disconnected') {
          lastSocketConnRef.current = 'disconnected'
          addSystemLog({ type: 'error', message: 'Socket.IO Disconnected' })
        }
      },
      enabled: true
    }
  )
  
  // 🚀 Expose socket globally for useOhlcData to use
  useEffect(() => {
    if (socket) {
      window.__quantalgo_socket = socket
    }
  }, [socket])

  // Use ref to track if already subscribed to prevent loop
  const subscribedRef = useRef(false)
  const symbolsRef = useRef(symbols)
  
  useEffect(() => {
    symbolsRef.current = symbols
  }, [symbols])

  useEffect(() => {
    // Subscribe to symbols when connected - only once
    if (isConnected && symbols.length > 0 && !subscribedRef.current) {
      subscribedRef.current = true
      console.log('Subscribing to symbols:', symbols)
    }
    
    // Reset subscription flag when disconnected
    if (!isConnected) {
      subscribedRef.current = false
    }
  }, [isConnected, symbols])

  const getPrice = (symbol) => prices[symbol] || null
  const getPriceDirection = (symbol) => priceChanges[symbol] || 'neutral'
  const getOhlcData = useCallback((type) => ohlcData[type] || [], [ohlcData])

  return {
    prices,
    getPrice,
    getPriceDirection,
    isConnected,
    connectionQuality,
    // 🚀 Real-time OHLC data from WebSocket
    ohlcData,
    getOhlcData
  }
}

export default useLivePrice
