/**
 * 🚀 Global Option Chain Store - Real-time data via SocketIO
 * 
 * This store receives option chain updates pushed from the NSE server,
 * eliminating the need for polling. Tab switching is instant.
 */

import { create } from 'zustand'

export const useOptionChainStore = create((set, get) => ({
  // Option chain data
  rows: [],
  stats: null,
  expiry: null,
  instrument: null,
  futLtp: null,
  underlyingPrice: null,
  timestamp: null,
  source: null,  // 'postgresql' (skeleton) or 'live' (NSE server)
  
  // Connection status
  lastUpdate: null,
  isLive: false,
  isLoading: false,
  error: null,
  
  // Set full option chain snapshot
  setSnapshot: (data) => {
    if (!data) return
    set({
      rows: data.rows || [],
      stats: data.stats || null,
      expiry: data.expiry || data.stats?.expiry || null,
      instrument: data.instrument || data.stats?.instrument || null,
      futLtp: data.fut_ltp ?? data.stats?.futures_price ?? data.stats?.underlying_price ?? null,
      underlyingPrice: data.underlying_price ?? data.stats?.underlying_price ?? data.fut_ltp ?? null,
      timestamp: data.timestamp || new Date().toISOString(),
      source: data.source || 'live',
      lastUpdate: new Date(),
      isLive: data.source !== 'postgresql',
      isLoading: false,
      error: null,
    })
  },
  
  // Set skeleton (from PostgreSQL - instant load)
  setSkeleton: (data) => {
    if (!data) return
    const nextInst = (data.instrument || data.stats?.instrument || '').toUpperCase()
    const curInst = (get().instrument || '').toUpperCase()
    
    // Only set skeleton if we don't have live data yet for THIS instrument
    if (get().isLive && get().rows.length > 0 && (!nextInst || !curInst || curInst === nextInst)) {
      console.log('📊 Skipping skeleton - already have live data')
      return
    }
    
    set({
      rows: data.rows || [],
      stats: data.stats || null,
      expiry: data.expiry || data.stats?.expiry || null,
      instrument: data.instrument || data.stats?.instrument || null,
      futLtp: null,  // Skeleton doesn't have live prices
      underlyingPrice: null,
      timestamp: data.timestamp || new Date().toISOString(),
      source: 'postgresql',
      lastUpdate: new Date(),
      isLive: false,
      isLoading: false,
      error: null,
    })
  },
  
  // Update individual row (for streaming updates)
  updateRow: (strike, updates) => {
    const rows = get().rows
    const idx = rows.findIndex(r => r.Strike === strike)
    if (idx === -1) return
    
    const newRows = [...rows]
    newRows[idx] = { ...newRows[idx], ...updates }
    
    set({
      rows: newRows,
      lastUpdate: new Date(),
      isLive: true,
    })
  },
  
  // Update stats (PCR, support, resistance, trend)
  updateStats: (stats) => {
    set({
      stats: { ...get().stats, ...stats },
      lastUpdate: new Date(),
    })
  },
  
  // Update futures/underlying price
  updatePrices: (futLtp, underlyingPrice) => {
    set({
      futLtp: futLtp ?? get().futLtp,
      underlyingPrice: underlyingPrice ?? get().underlyingPrice,
      lastUpdate: new Date(),
    })
  },
  
  // Set loading state
  setLoading: (isLoading) => {
    set({ isLoading })
  },
  
  // Set error
  setError: (error) => {
    set({ error, isLoading: false })
  },
  
  // Clear data (on instrument switch)
  reset: () => {
    set({
      rows: [],
      stats: null,
      expiry: null,
      instrument: null,
      futLtp: null,
      underlyingPrice: null,
      timestamp: null,
      source: null,
      lastUpdate: null,
      isLive: false,
      isLoading: false,
      error: null,
    })
  },
}))

// Selector for full snapshot (compatible with existing OptionChain.jsx)
export const selectSnapshot = (state) => ({
  rows: state.rows,
  stats: state.stats,
  expiry: state.expiry,
  instrument: state.instrument,
  fut_ltp: state.futLtp,
  underlying_price: state.underlyingPrice,
  timestamp: state.timestamp,
  source: state.source,
})
