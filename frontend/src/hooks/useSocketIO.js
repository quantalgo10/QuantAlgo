import { useEffect, useRef, useState, useCallback } from 'react'
import { io } from 'socket.io-client'
import toast from 'react-hot-toast'

// Per-event console logging is expensive with DevTools open (logged objects are retained).
// Enable for debugging with: localStorage.setItem('qa_debug_socket', '1')
const isSocketDebug = () => {
  try {
    return localStorage.getItem('qa_debug_socket') === '1'
  } catch {
    return false
  }
}

/**
 * Custom hook for Socket.IO connection to FastAPI backend
 * Replaces raw WebSocket for full event support (ticks, OHLC, market updates)
 */
export const useSocketIO = (url, options = {}) => {
  const {
    onTick,
    onMarketUpdate,
    onOhlcUpdate,
    onInitialCandles,  // 🚀 New: Handle initial candles on subscribe
    onSessionUpdate,   // 🔔 Session state changes (instrument/exchange switches)
    onWebsocketStatus,
    onLatencyUpdate,
    onConnect,
    onDisconnect,
    enabled = true,
    autoConnect = true,
  } = options

  const [isConnected, setIsConnected] = useState(false)
  const [connectionQuality, setConnectionQuality] = useState('disconnected')

  const socketRef = useRef(null)
  const mountedRef = useRef(true)

  // Stable refs for callbacks
  const onTickRef = useRef(onTick)
  const onMarketUpdateRef = useRef(onMarketUpdate)
  const onOhlcUpdateRef = useRef(onOhlcUpdate)
  const onInitialCandlesRef = useRef(onInitialCandles)  // 🚀 New
  const onSessionUpdateRef = useRef(onSessionUpdate)    // 🔔 New
  const onWebsocketStatusRef = useRef(onWebsocketStatus)
  const onLatencyUpdateRef = useRef(onLatencyUpdate)
  const onConnectRef = useRef(onConnect)
  const onDisconnectRef = useRef(onDisconnect)

  useEffect(() => {
    onTickRef.current = onTick
    onMarketUpdateRef.current = onMarketUpdate
    onOhlcUpdateRef.current = onOhlcUpdate
    onInitialCandlesRef.current = onInitialCandles  // 🚀 New
    onSessionUpdateRef.current = onSessionUpdate    // 🔔 New
    onWebsocketStatusRef.current = onWebsocketStatus
    onLatencyUpdateRef.current = onLatencyUpdate
    onConnectRef.current = onConnect
    onDisconnectRef.current = onDisconnect
  }, [onTick, onMarketUpdate, onOhlcUpdate, onInitialCandles, onSessionUpdate, onWebsocketStatus, onLatencyUpdate, onConnect, onDisconnect])

  const connect = useCallback(() => {
    if (!enabled || !mountedRef.current) return

    // If already connected, skip
    if (socketRef.current?.connected) {
      console.log('⚠️ Socket.IO already connected, skipping duplicate')
      return
    }

    // Tear down a half-open socket before creating another (avoids duplicate listeners)
    if (socketRef.current) {
      try {
        socketRef.current.removeAllListeners()
        socketRef.current.disconnect()
      } catch (_) {
        /* ignore */
      }
      socketRef.current = null
    }

    try {
      console.log('🔌 Creating Socket.IO connection to:', url)

      const socket = io(url, {
        transports: ['websocket', 'polling'],
        reconnection: true,
        reconnectionAttempts: Infinity,
        reconnectionDelay: 1000,
        reconnectionDelayMax: 5000,
        timeout: 60000,        // 60s connection timeout (was 20s)
        pingInterval: 25000,   // Match backend: ping every 25s
        pingTimeout: 60000,    // Match backend: 60s timeout
        autoConnect: autoConnect,
      })

      socketRef.current = socket

      // Connection events
      socket.on('connect', () => {
        if (!mountedRef.current) return
        console.log('✅ Socket.IO CONNECTED:', socket.id, 'to', url)
        setIsConnected(true)
        setConnectionQuality('excellent')
        onConnectRef.current?.()
        // Fixed id dedupes reconnect spam
        toast.success('Connected to market data', { id: 'sio-connected', duration: 2000 })
        
        // Sync connection status to liveTradeStore for LiveTrade page
        import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
          useLiveTradeStore.getState().setSocketConnected(true)
        })
        
        // 🚀 CRITICAL: Sync session state on reconnect (handles backend restart)
        // Backend will also send session_update, but this is a fallback
        import('../stores/sessionStore').then(({ useSessionStore }) => {
          useSessionStore.getState().syncFromBackend(true) // Force sync on reconnect
        })
      })

      if (isSocketDebug()) {
        socket.onAny((eventName, ...args) => {
          if (eventName !== 'market_update' && eventName !== 'tick') {
            console.log('🔔 Socket.IO event:', eventName, args)
          }
        })
      }

      socket.on('disconnect', (reason) => {
        if (!mountedRef.current) return
        console.log('🔴 Socket.IO DISCONNECTED:', reason)
        setIsConnected(false)
        setConnectionQuality('disconnected')
        onDisconnectRef.current?.()
        
        // Sync connection status to liveTradeStore for LiveTrade page
        import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
          useLiveTradeStore.getState().setSocketConnected(false)
        })

        // Feed is no longer live — don't leave sticky Connected badges
        import('../stores/signalStore').then(({ useSignalStore }) => {
          useSignalStore.getState().markStale()
        })

        if (reason === 'io server disconnect') {
          // Server disconnected us, try to reconnect
          socket.connect()
        }
      })

      socket.on('connect_error', (error) => {
        if (isSocketDebug()) {
          console.error('❌ Socket.IO connection error:', error.message)
        }
        setConnectionQuality('disconnected')
      })

      // Market data events
      socket.on('tick', (data) => {
        if (!mountedRef.current) return
        onTickRef.current?.(data)
      })

      socket.on('market_update', (data) => {
        if (!mountedRef.current) return
        onMarketUpdateRef.current?.(data)
      })

      // 🚀 OHLC candle updates - real-time streaming
      socket.on('ohlc_update', (data) => {
        if (!mountedRef.current) return
        onOhlcUpdateRef.current?.(data)
      })

      // 🚀 Initial candles - sent on subscribe_ohlc
      socket.on('initial_candles', (data) => {
        if (!mountedRef.current) return
        console.log('📊 Initial candles received:', data?.interval,
          `FUT=${data?.count?.fut || 0}, CE=${data?.count?.ce || 0}, PE=${data?.count?.pe || 0}`)
        onInitialCandlesRef.current?.(data)
      })

      // System Health Events
      socket.on('websocket_status', (data) => {
        if (!mountedRef.current) return
        onWebsocketStatusRef.current?.(data)
      })

      socket.on('trade_latency_update', (data) => {
        if (!mountedRef.current) return
        onLatencyUpdateRef.current?.(data)
      })

      // 🔔 Session state changes (instrument/exchange switches)
      socket.on('session_update', (data) => {
        if (!mountedRef.current) return
        console.log('🔔 Session update:', data)
        onSessionUpdateRef.current?.(data)

        // 🚀 Sync global store
        import('../stores/sessionStore').then(({ useSessionStore }) => {
          useSessionStore.getState().setSession(data)
        })

        if (data.active && data.instrument) {
          toast.success(`Session: ${data.instrument} on ${data.exchange}`, { id: 'session-update', duration: 3000 })
        } else if (!data.active) {
          toast('Session stopped', { id: 'session-update', duration: 2000 })
        }
      })

      // Strategy signals — live execution honesty (dispatched / executed / rejected)
      socket.on('strategy_signal', (data) => {
        if (!mountedRef.current) return
        Promise.all([
          import('../stores/liveTradeStore'),
          import('../stores/tradingModeStore'),
        ]).then(([{ useLiveTradeStore }, { useTradingModeStore }]) => {
          const status = String(data?.status || '').toLowerCase() || 'unknown'
          const tradingMode = useTradingModeStore.getState().mode
          const mode = data?.mode
            || (tradingMode === 'paper' ? 'PAPER' : tradingMode === 'live' ? 'LIVE' : 'UNKNOWN')
          useLiveTradeStore.getState().appendSignal({
            timestamp: data?.timestamp || new Date().toISOString(),
            signal: data?.signal,
            option_type: data?.option_type,
            symbol: data?.symbol,
            price: data?.price,
            mode,
            event_type: status.toUpperCase(),
            status,
            message: data?.message
              || (status === 'dispatched'
                ? 'Dispatched to broker'
                : status === 'rejected'
                  ? 'Broker rejected'
                  : status === 'executed'
                    ? 'Executed'
                    : status),
            receivedAt: new Date().toISOString(),
          })
        })
      })

      // 🚀 TICK HEARTBEAT - Updates "Last tick" timestamp on every FUT tick
      socket.on('tick_heartbeat', (data) => {
        if (!mountedRef.current) return
        import('../stores/signalStore').then(({ useSignalStore }) => {
          useSignalStore.getState().handleTickHeartbeat(data)
        })
      })

      // 🚀 STRATEGY UPDATE - Live CE/PE LTP updates on every tick
      socket.on('strategy_update', (data) => {
        if (!mountedRef.current) return
        import('../stores/signalStore').then(({ useSignalStore }) => {
          useSignalStore.getState().handleStrategyUpdate(data)
        })
      })

      // 🚀 SIGNAL SNAPSHOT - Real-time push (replaces polling)
      // Backend emits: {type: 'CE'|'PE', snapshot: {...}, final_signal, blocked_reason, global_trade, ...}
      socket.on('signal_snapshot', (data) => {
        if (!mountedRef.current) return
        
        // Sync to global signal store - all pages get instant updates
        import('../stores/signalStore').then(({ useSignalStore }) => {
          const store = useSignalStore.getState()
          store.handleSignalSnapshot(data)
        })

        // Append terminal execution statuses to LiveTrade "Latest Strategy Event"
        const rawMeta = data?.metadata || data?.snapshot?.metadata || data?.meta || {}
        // Unwrap accidental nested metadata.metadata from older emitters
        const metadata = (rawMeta?.metadata && typeof rawMeta.metadata === 'object' && rawMeta.status == null)
          ? { ...rawMeta, ...rawMeta.metadata }
          : rawMeta
        const metaStatus = String(
          metadata?.status || data?.status || ''
        ).toLowerCase()
        const isTerminal = ['executed', 'dispatched', 'rejected', 'simulated'].includes(metaStatus)
        const signal = data?.final_signal || metadata?.signal

        if (isTerminal && signal) {
          Promise.all([
            import('../stores/liveTradeStore'),
            import('../stores/tradingModeStore'),
          ]).then(([{ useLiveTradeStore }, { useTradingModeStore }]) => {
            const snapshot = data?.snapshot || {}
            const indicators = snapshot.indicators || {}
            const price = indicators.ltp ?? indicators.close ?? snapshot.ltp ?? snapshot.price ?? metadata?.price
            const tradingMode = useTradingModeStore.getState().mode
            const modeFromMeta = metadata?.mode || data?.mode
            const mode = modeFromMeta
              || (tradingMode === 'paper' ? 'PAPER' : tradingMode === 'live' ? 'LIVE' : null)
              || 'UNKNOWN'

            useLiveTradeStore.getState().appendSignal({
              timestamp: data.emitted_at || data.timestamp,
              signal,
              option_type: data.type || metadata?.option_type,
              symbol: snapshot.symbol || data.symbol,
              price,
              mode,
              event_type: metaStatus.toUpperCase(),
              status: metaStatus,
              message: data.blocked_reason
                ? `Blocked: ${data.blocked_reason}`
                : (metaStatus === 'dispatched'
                  ? 'Dispatched to broker'
                  : metaStatus === 'rejected'
                    ? 'Broker rejected'
                    : metaStatus === 'simulated'
                      ? 'Paper fill'
                      : 'Executed'),
              receivedAt: new Date().toISOString(),
            })
          })
        }
      })

      // Trade executions
      socket.on('trade_execution', (data) => {
        if (!mountedRef.current) return
        console.log('💰 Trade execution:', data)
        toast.success(`Trade: ${data.action} ${data.symbol}`, { duration: 3000 })
      })

      // 🚀 OPTION CHAIN UPDATE - Real-time push from NSE server (relayed via main backend)
      socket.on('option_chain_update', (data) => {
        if (!mountedRef.current) return
        
        // Verify instrument matches current session (avoid NIFTY paint-over during CRUDE)
        import('../stores/sessionStore').then(({ useSessionStore }) => {
          const session = useSessionStore.getState()
          const dataInstrument = (data?.instrument || data?.stats?.instrument || '').toUpperCase()
          const sessionInstrument = (session?.instrument || '').toUpperCase()
          
          // Require explicit match when a session instrument is active
          if (sessionInstrument && dataInstrument !== sessionInstrument) {
            return
          }
          import('../stores/optionChainStore').then(({ useOptionChainStore }) => {
            useOptionChainStore.getState().setSnapshot(data)
          })
        })
      })

      // 🚀 OPTION CHAIN ROW UPDATE - Individual strike updates
      socket.on('option_chain_row', (data) => {
        if (!mountedRef.current) return
        import('../stores/sessionStore').then(({ useSessionStore }) => {
          const sessionInstrument = (useSessionStore.getState()?.instrument || '').toUpperCase()
          const dataInstrument = (data?.instrument || '').toUpperCase()
          if (sessionInstrument && dataInstrument && dataInstrument !== sessionInstrument) {
            return
          }
          import('../stores/optionChainStore').then(({ useOptionChainStore }) => {
            if (data.strike && data.updates) {
              useOptionChainStore.getState().updateRow(data.strike, data.updates)
            }
          })
        })
      })

      // 🚀 PROFIT REPORT UPDATE - Real-time push from backend
      socket.on('profit_report_update', (data) => {
        if (!mountedRef.current) return
        import('../stores/sessionStore').then(({ useSessionStore }) => {
          const sessionInstrument = (useSessionStore.getState()?.instrument || '').toUpperCase()
          const dataInstrument = (data?.instrument || '').toUpperCase()
          if (sessionInstrument && dataInstrument && dataInstrument !== sessionInstrument) {
            return
          }
          import('../stores/performanceStore').then(({ usePerformanceStore }) => {
            usePerformanceStore.getState().setReport(data)
          })
        })
      })

      // 🚀 PAPER TRADE UPDATE - Real-time push from backend (every 5s + on trade)
      socket.on('paper_trade_update', (data) => {
        if (!mountedRef.current) return
        import('../stores/paperTradeStore').then(({ usePaperTradeStore }) => {
          usePaperTradeStore.getState().setUpdate(data)
        })
      })

      // 🚀 ORDER UPDATE - Individual order updates (paper + live trading)
      socket.on('order_update', (data) => {
        if (!mountedRef.current) return
        
        const source = String(data?.source || '').toUpperCase()
        const mode = String(data?.mode || '').toUpperCase()
        const isLiveOrder = (
          source === 'BROKER_WS'
          || source === 'LIVE_ENGINE'
          || mode === 'LIVE'
          || mode === 'LIVE_TRADING'
        )
        const isPaperOrder = (
          source === 'PAPER'
          || source === 'PAPER_TRADER'
          || mode === 'VIRTUAL'
          || mode === 'PAPER'
          || mode === 'AUTO-EXIT'
        )

        if (isLiveOrder && !isPaperOrder) {
          import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
            useLiveTradeStore.getState().applyOrderUpdate(data)
          })
        } else if (isPaperOrder) {
          import('../stores/paperTradeStore').then(({ usePaperTradeStore }) => {
            usePaperTradeStore.getState().addOrder(data)
          })
        } else {
          // Unknown source — route by current trading mode, not default-to-paper
          import('../stores/tradingModeStore').then(({ useTradingModeStore }) => {
            const tradingMode = useTradingModeStore.getState().mode
            if (tradingMode === 'live') {
              import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
                useLiveTradeStore.getState().applyOrderUpdate(data)
              })
            } else {
              import('../stores/paperTradeStore').then(({ usePaperTradeStore }) => {
                usePaperTradeStore.getState().addOrder(data)
              })
            }
          })
        }
      })

      // 🚀 POSITION UPDATE - Live trading position changes from broker WebSocket
      socket.on('position_update', (data) => {
        if (!mountedRef.current) return
        import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
          useLiveTradeStore.getState().applyPositionUpdate(data)
        })
      })

      // 🚀 PERFORMANCE UPDATE - route by mode so paper P&L does not overwrite live store
      socket.on('performance_update', (data) => {
        if (!mountedRef.current) return
        const mode = String(data?.mode || '').toLowerCase()
        if (mode === 'paper') {
          import('../stores/paperTradeStore').then(({ usePaperTradeStore }) => {
            const store = usePaperTradeStore.getState()
            const prev = store.stats || {}
            usePaperTradeStore.setState({
              stats: {
                ...prev,
                totalPnl: data.daily_pnl ?? data.total_pnl ?? prev.totalPnl,
                realizedPnl: data.daily_pnl ?? data.total_pnl ?? prev.realizedPnl,
                unrealizedPnl: data.unrealized_pnl ?? prev.unrealizedPnl,
                netPnl: (data.daily_pnl ?? data.total_pnl ?? prev.netPnl),
                winRate: typeof data.win_rate === 'string'
                  ? parseFloat(data.win_rate)
                  : (data.win_rate ?? prev.winRate),
                wins: data.winning_trades ?? prev.wins,
                losses: data.losing_trades ?? prev.losses,
              },
              balance: data.current_capital ?? store.balance,
              lastUpdate: new Date(),
              isLive: true,
            })
          })
          return
        }
        import('../stores/liveTradeStore').then(({ useLiveTradeStore }) => {
          useLiveTradeStore.getState().applyPerformanceUpdate(data)
        })
      })

      // Keepalive/pong
      socket.on('pong', () => {
        setConnectionQuality('excellent')
      })

    } catch (error) {
      console.error('❌ Failed to create Socket.IO connection:', error)
      setConnectionQuality('disconnected')
      toast.error('Socket.IO connection failed')
    }
  }, [url, enabled, autoConnect])

  const disconnect = useCallback(() => {
    console.log('🛑 Manually disconnecting Socket.IO')
    if (socketRef.current) {
      socketRef.current.disconnect()
      socketRef.current = null
    }
  }, [])

  const emit = useCallback((event, data) => {
    if (socketRef.current?.connected) {
      socketRef.current.emit(event, data)
      return true
    }
    console.warn('Socket.IO not connected. Event not sent:', event)
    return false
  }, [])

  useEffect(() => {
    mountedRef.current = true

    console.log('🎬 Socket.IO useEffect triggered - enabled:', enabled, 'url:', url)

    if (enabled) {
      connect()
    }

    return () => {
      console.log('🧹 Socket.IO cleanup - component unmounting')
      mountedRef.current = false
      disconnect()
    }
  }, [url, enabled, connect, disconnect])

  return {
    isConnected,
    connectionQuality,
    emit,
    reconnect: connect,
    disconnect,
    socket: socketRef.current,
  }
}

export default useSocketIO
