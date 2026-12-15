import { useState, useEffect, useCallback, useRef } from 'react'
import { useMarketStore } from '../stores/marketStore'
import { useSessionStore } from '../stores/sessionStore'

/**
 * 🚀 WebSocket-First OHLC Data Hook
 * 
 * Pure WebSocket implementation - NO POLLING!
 * Subscribes to OHLC updates via Socket.IO and receives:
 * 1. initial_candles - Historical data on subscribe
 * 2. ohlc_update - Real-time candle updates
 * 
 * @param {string} type - 'fut', 'ce', or 'pe'
 * @param {string} interval - '1s', '5s', '30s', '1min', etc.
 */
export const useOhlcData = (type = 'fut', interval = '1s') => {
  const [data, setData] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  
  const lastUpdateRef = useRef(0)
  const subscribedIntervalRef = useRef(null)
  
  // Get connection status and OHLC data from store
  const isConnected = useMarketStore((state) => state.isConnected)
  const ohlcData = useMarketStore((state) => state.ohlcData)
  // Re-subscribe when session instrument changes so initial_candles replace NIFTY leftovers
  const sessionInstrument = useSessionStore((state) => state.instrument)

  // Get data for this type from store
  const getTypeData = useCallback(() => {
    // Interval bucket is an object { fut, ce, pe } after initial_candles.
    // clearInstrumentData used to set '1min': [] — empty arrays must NOT win here
    // or history is invisible and the chart only shows live bars.
    const intervalData = ohlcData[interval]
    if (intervalData && !Array.isArray(intervalData) && Array.isArray(intervalData[type])) {
      return intervalData[type]
    }
    if (Array.isArray(intervalData) && intervalData.length > 0) {
      return intervalData
    }
    // Fallback to type-level data (also written by handleInitialCandles)
    return ohlcData[type] || []
  }, [ohlcData, interval, type])

  // Subscribe to OHLC updates when connected, interval, or instrument changes
  useEffect(() => {
    if (!isConnected) {
      setLoading(true)
      return
    }

    // Get socket from window (set by useLivePrice)
    const socketInstance = window.__quantalgo_socket
    if (!socketInstance) {
      console.warn('Socket not available yet')
      return
    }

    // Instrument switch: drop local series immediately (store already cleared by App fence)
    setData([])
    setLoading(true)

    // Unsubscribe from previous interval if different
    if (subscribedIntervalRef.current && subscribedIntervalRef.current !== interval) {
      console.log(`📊 Unsubscribing from ${subscribedIntervalRef.current}`)
      socketInstance.emit('unsubscribe_ohlc', { interval: subscribedIntervalRef.current })
    }

    // Subscribe to new interval (also re-pulls initial_candles after instrument fence)
    console.log(`📊 Subscribing to OHLC interval: ${interval} (${sessionInstrument || 'no-instrument'})`)
    socketInstance.emit('subscribe_ohlc', { interval })
    subscribedIntervalRef.current = interval

    // Cleanup on unmount
    return () => {
      if (subscribedIntervalRef.current) {
        console.log(`📊 Cleanup: Unsubscribing from ${subscribedIntervalRef.current}`)
        socketInstance.emit('unsubscribe_ohlc', { interval: subscribedIntervalRef.current })
        subscribedIntervalRef.current = null
      }
    }
  }, [isConnected, interval, sessionInstrument])

  // Update local data when store changes
  useEffect(() => {
    const typeData = getTypeData()
    if (typeData && typeData.length > 0) {
      setData(typeData)
      setLoading(false)
      lastUpdateRef.current = Date.now()
      setError(null)
    } else {
      setData([])
    }
  }, [getTypeData])

  // Force refresh - re-subscribe to get fresh initial data
  const refresh = useCallback(() => {
    setLoading(true)
    const socketInstance = window.__quantalgo_socket
    if (socketInstance && isConnected) {
      socketInstance.emit('subscribe_ohlc', { interval })
    }
  }, [interval, isConnected])

  return {
    data,
    loading,
    error,
    source: isConnected ? 'websocket' : 'disconnected',
    isRealtime: isConnected,
    refresh,
    lastUpdate: lastUpdateRef.current
  }
}

export default useOhlcData
