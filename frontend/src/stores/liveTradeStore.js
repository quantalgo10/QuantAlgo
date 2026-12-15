import { create } from 'zustand'

const clampList = (items, limit = 50) => items.slice(0, limit)

/**
 * 🔧 v10.0: Fixed to MERGE orders instead of keeping first.
 * When broker sends actual fill price, it should UPDATE the existing order.
 */
const dedupeByKey = (items, key = 'order_id') => {
  const map = new Map()
  
  // Process in reverse so NEWER items (with actual prices) override OLDER ones
  for (let i = items.length - 1; i >= 0; i--) {
    const item = items[i]
    const identifier = item?.[key]
    const dedupeKey = identifier || `${item?.timestamp}-${i}`
    
    if (map.has(dedupeKey)) {
      // Merge: newer data (actual prices from broker) overwrites older (signal prices)
      const existing = map.get(dedupeKey)
      map.set(dedupeKey, { ...existing, ...item })
    } else {
      map.set(dedupeKey, item)
    }
  }
  
  // Return in original order (newest first)
  return Array.from(map.values()).reverse()
}

export const useLiveTradeStore = create((set) => ({
  status: null,
  riskControls: {},
  meta: {},
  positions: [],
  currentPrices: {},
  orders: [],
  orderStats: { total_live: 0, total_local: 0 },
  systemHealth: null,
  telemetry: {},
  socketConnected: false,
  lastSummaryAt: null,
  signals: [],

  setSummary: (payload = {}) => set(() => ({
    status: payload.status || null,
    riskControls: payload.risk_controls || payload.riskControls || {},
    meta: payload.meta || {},
    positions: payload.positions || [],
    currentPrices: payload.current_prices || payload.currentPrices || {},
    orders: payload.orders || [],
    orderStats: payload.order_stats || payload.orderStats || { total_live: 0, total_local: 0 },
    systemHealth: payload.system_health || payload.systemHealth || null,
    telemetry: payload.telemetry || {},
    lastSummaryAt: payload.timestamp || new Date().toISOString()
  })),

  mergeStatus: (status = {}, riskControls = {}, meta = {}) => set((state) => ({
    status: { ...state.status, ...status },
    riskControls: { ...state.riskControls, ...riskControls },
    meta: { ...state.meta, ...meta }
  })),

  setSocketConnected: (connected) => set({ socketConnected: connected }),

  applyOrderUpdate: (order) => {
    if (!order) return
    set((state) => {
      const merged = dedupeByKey([order, ...state.orders])
      return { 
        orders: clampList(merged, 50),
        lastSummaryAt: new Date().toISOString()  // Track WebSocket activity
      }
    })
  },

  applyPositionUpdate: (update) => set((state) => {
    if (!update) return state

    const statusPatch = {
      current_position: update.current_position ?? update.currentPosition,
      entry_price: update.entry_price ?? update.entryPrice,
      current_price: update.current_price ?? update.currentPrice,
      unrealized_pnl: update.unrealized_pnl ?? update.unrealizedPnl
    }

    // Also keep the positions list in sync when a symbol-level update arrives.
    const symbol = update.symbol || update.tradingsymbol || update.tradingSymbol || statusPatch.current_position
    const qtyRaw = update.quantity ?? update.qty
    const quantity = Number.isFinite(Number(qtyRaw)) ? Number(qtyRaw) : undefined
    const avgPriceRaw = update.avg_price ?? update.avgPrice ?? statusPatch.entry_price
    const currentPriceRaw = update.current_price ?? update.currentPrice ?? statusPatch.current_price
    const avgPrice = Number.isFinite(Number(avgPriceRaw)) ? Number(avgPriceRaw) : undefined
    const currentPrice = Number.isFinite(Number(currentPriceRaw)) ? Number(currentPriceRaw) : undefined
    const status = update.status

    let nextPositions = state.positions
    if (symbol) {
      const shouldRemove = status === 'CLOSED' || quantity === 0
      if (shouldRemove) {
        nextPositions = state.positions.filter((p) => p?.symbol !== symbol)
      } else {
        const idx = state.positions.findIndex((p) => p?.symbol === symbol)
        const merged = {
          ...(idx >= 0 ? state.positions[idx] : {}),
          symbol,
          quantity: quantity ?? (idx >= 0 ? state.positions[idx]?.quantity : undefined),
          avg_price: avgPrice ?? (idx >= 0 ? state.positions[idx]?.avg_price : undefined),
          current_price: currentPrice ?? (idx >= 0 ? state.positions[idx]?.current_price : undefined),
          unrealized_pnl: update.unrealized_pnl ?? (idx >= 0 ? state.positions[idx]?.unrealized_pnl : undefined),
          status: status || (idx >= 0 ? state.positions[idx]?.status : 'OPEN')
        }
        nextPositions = idx >= 0
          ? state.positions.map((p, i) => (i === idx ? merged : p))
          : [merged, ...state.positions]
      }
    }

    return {
      status: { ...state.status, ...statusPatch },
      positions: nextPositions,
      lastSummaryAt: new Date().toISOString(),  // Track WebSocket activity
      telemetry: {
        ...state.telemetry,
        lastPositionEvent: {
          ...update,
          receivedAt: new Date().toISOString()
        }
      }
    }
  }),

  applyPerformanceUpdate: (update) => set((state) => ({
    status: {
      ...state.status,
      total_pnl: update.total_pnl ?? state.status?.total_pnl,
      daily_pnl: update.daily_pnl ?? state.status?.daily_pnl,
      win_rate: update.win_rate ?? state.status?.win_rate,
      total_trades: update.total_trades ?? state.status?.total_trades,
      winning_trades: update.winning_trades ?? state.status?.winning_trades,
      losing_trades: update.losing_trades ?? state.status?.losing_trades,
      current_capital: update.current_capital ?? state.status?.current_capital,
      // 🔥 Streak tracking (v8.0) - for LIVE trading
      current_streak: update.current_streak ?? state.status?.current_streak,
      streak_type: update.streak_type ?? state.status?.streak_type,
      max_win_streak: update.max_win_streak ?? state.status?.max_win_streak,
      max_loss_streak: update.max_loss_streak ?? state.status?.max_loss_streak,
      is_hot: update.is_hot ?? state.status?.is_hot,
      is_cold: update.is_cold ?? state.status?.is_cold
    },
    telemetry: {
      ...state.telemetry,
      lastPerformanceAt: update.timestamp || new Date().toISOString()
    }
  })),

  appendSignal: (signal) => set((state) => ({
    signals: clampList([signal, ...state.signals], 40)
  }))
}))

export default useLiveTradeStore
