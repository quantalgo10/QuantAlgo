/**
 * 🚀 Global Paper Trade Store - Real-time updates via SocketIO
 * 
 * This store receives paper_trade_update events pushed from backend,
 * eliminating the need for polling. Tab switching is instant.
 */

import { create } from 'zustand'

// Backend is SSOT for paper balance — do not invent ₹5L in the UI
const DEFAULT_BALANCE = null

/**
 * Wins/losses are only meaningful for closing (SELL) orders.
 * BUY orders carry pnl = 0 and must never be counted as losses.
 */
export const computeWinLoss = (orders = []) => {
  // REJECTED audit rows are not trades — wins/losses only from FILLED SELL closes
  const closing = orders.filter((o) =>
    o &&
    String(o.status || '').toUpperCase() === 'FILLED' &&
    String(o.side || '').toUpperCase() === 'SELL' &&
    o.pnl !== undefined &&
    o.pnl !== null
  )
  const pnlOf = (o) => Number(o.net_pnl ?? o.pnl ?? 0)
  const wins = closing.filter((o) => pnlOf(o) > 0).length
  const losses = closing.filter((o) => pnlOf(o) <= 0).length
  const winRate = closing.length > 0 ? (wins / closing.length) * 100 : 0
  return { wins, losses, winRate, closedCount: closing.length }
}

/** Same order => same id. Fall back to timestamp+symbol+side only when id is missing. */
export const isSameOrder = (a, b) => {
  if (a?.order_id && b?.order_id) return a.order_id === b.order_id
  return (
    a?.timestamp === b?.timestamp &&
    a?.symbol === b?.symbol &&
    a?.side === b?.side &&
    a?.qty === b?.qty &&
    a?.price === b?.price
  )
}

export const usePaperTradeStore = create((set, get) => ({
  // Paper trade data
  orders: [],
  positions: [],
  balance: DEFAULT_BALANCE,
  
  // Stats
  stats: {
    totalPnl: 0,
    realizedPnl: 0,
    unrealizedPnl: 0,
    grossPnl: 0,
    netPnl: 0,
    totalCharges: 0,
    openPositions: 0,
    todaysOrders: 0,
    winRate: 0,
    wins: 0,
    losses: 0,
    maxDrawdown: 0,
  },
  
  // Connection status
  lastUpdate: null,
  isLive: false,
  isLoading: false,
  error: null,
  
  // Set full paper trade snapshot
  setSnapshot: (data) => {
    if (!data) return
    
    const orders = data.orders || []
    const positions = data.positions || []
    const balance = data.balance != null ? data.balance : null
    const prev = get().stats
    const backendStats = data.stats || {}
    
    // Calculate derived stats (closing SELL orders only)
    const { wins, losses, winRate } = computeWinLoss(orders)
    
    set({
      orders,
      positions,
      balance,
      stats: {
        totalPnl: backendStats.realized_pnl ?? backendStats.total_pnl ?? prev.totalPnl,
        realizedPnl: backendStats.realized_pnl ?? backendStats.total_pnl ?? prev.realizedPnl ?? prev.totalPnl,
        unrealizedPnl: backendStats.unrealized_pnl ?? prev.unrealizedPnl ?? 0,
        grossPnl: backendStats.gross_pnl ?? prev.grossPnl,
        netPnl: backendStats.net_pnl ?? backendStats.total_pnl ?? prev.netPnl,
        totalCharges: backendStats.total_charges ?? prev.totalCharges,
        openPositions: positions.length,
        todaysOrders: orders.length,
        winRate: backendStats.win_rate ?? winRate,
        wins,
        losses,
        maxDrawdown: backendStats.max_drawdown ?? prev.maxDrawdown,
      },
      lastUpdate: new Date(),
      isLive: true,
      isLoading: false,
      error: null,
    })
  },
  
  // Add single order (from order_update event)
  addOrder: (order) => {
    if (!order) return
    
    set((state) => {
      // Dedupe by order_id (two fills in the same second must both be kept)
      if (state.orders.some((o) => isSameOrder(o, order))) return state
      
      const newOrders = [order, ...state.orders].slice(0, 100) // Keep last 100
      
      // Recalculate stats
      const { wins, losses, winRate } = computeWinLoss(newOrders)
      
      return {
        orders: newOrders,
        stats: {
          ...state.stats,
          todaysOrders: newOrders.length,
          wins,
          losses,
          winRate,
        },
        lastUpdate: new Date(),
        isLive: true,
      }
    })
  },
  
  // Update positions
  setPositions: (positions) => {
    set((state) => ({
      positions: positions || [],
      stats: {
        ...state.stats,
        openPositions: (positions || []).length,
      },
      lastUpdate: new Date(),
    }))
  },
  
  // Update balance
  setBalance: (balance) => {
    set({ balance: balance ?? DEFAULT_BALANCE })
  },
  
  // Set loading state
  setLoading: (isLoading) => {
    set({ isLoading })
  },
  
  // Set error
  setError: (error) => {
    set({ error, isLoading: false })
  },
  
  // Set update from WebSocket (alias for setSnapshot)
  setUpdate: (data) => {
    get().setSnapshot(data)
  },
  
  // Clear data (on reset)
  reset: () => {
    set({
      orders: [],
      positions: [],
      balance: DEFAULT_BALANCE,
      stats: {
        totalPnl: 0,
        grossPnl: 0,
        netPnl: 0,
        totalCharges: 0,
        openPositions: 0,
        todaysOrders: 0,
        winRate: 0,
        wins: 0,
        losses: 0,
        maxDrawdown: 0,
      },
      lastUpdate: null,
      isLive: false,
      isLoading: false,
      error: null,
    })
  },
}))
