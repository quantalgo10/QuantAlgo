import { create } from 'zustand'

/**
 * Market data store - Real-time tick data, OHLC, indicators
 */
export const useMarketStore = create((set, get) => ({
  // Tick data
  ticks: {},
  tickHistory: [],
  
  // OHLC data for charts - keys match Dashboard tabs (fut, ce, pe)
  // Interval buckets MUST be objects {fut,ce,pe}, never [] (breaks useOhlcData).
  ohlcData: {
    fut: [],
    ce: [],
    pe: [],
    spot: [],
    '1min': { fut: [], ce: [], pe: [], spot: [] },
    '5min': { fut: [], ce: [], pe: [], spot: [] },
  },

  // Market status
  marketStatus: 'closed', // open, closed, pre-open
  lastUpdate: null,
  isConnected: false, // WebSocket connection status

  // Futures data
  futuresPrice: null,
  atmStrike: null,

  // System Logs
  systemLogs: [],

  // Actions
  setConnected: (connected) => set({ isConnected: connected }),
  
  addSystemLog: (log) => set((state) => ({
    systemLogs: [
      { id: Date.now(), timestamp: new Date(), ...log },
      ...state.systemLogs
    ].slice(0, 50) // Keep last 50 logs
  })),
  
  updateTick: (tick) => set((state) => {
    const { symbol, ltp, volume, timestamp } = tick
    
    return {
      ticks: {
        ...state.ticks,
        [symbol]: { ltp, volume, timestamp }
      },
      lastUpdate: new Date()
    }
  }),

  updateOHLC: (interval, data) => set((state) => {
    // initial_candles sends { fut, ce, pe, spot } — also mirror to type keys so
    // useOhlcData('pe') works even if interval bucket was left as [] after clear.
    const next = {
      ...state.ohlcData,
      [interval]: data,
    }
    if (data && !Array.isArray(data) && typeof data === 'object') {
      if (Array.isArray(data.fut)) next.fut = data.fut
      if (Array.isArray(data.ce)) next.ce = data.ce
      if (Array.isArray(data.pe)) next.pe = data.pe
      if (Array.isArray(data.spot)) next.spot = data.spot
    }
    return { ohlcData: next }
  }),

  setMarketStatus: (status) => set({ marketStatus: status }),

  setFuturesData: (price, atmStrike) => set({
    futuresPrice: price,
    atmStrike: atmStrike
  }),

  // Get specific tick
  getTick: (symbol) => {
    const state = get()
    return state.ticks[symbol] || null
  },

  // Get OHLC for specific interval
  getOHLC: (interval) => {
    const state = get()
    return state.ohlcData[interval] || []
  },

  // Clear old data
  clearOldTicks: () => set((state) => ({
    tickHistory: state.tickHistory.slice(-1000)
  })),

  // Drop ticks/OHLC/ATM on instrument switch — keep socket + logs so chart does not
  // keep appending CRUDE candles onto leftover NIFTY history (vertical spike).
  clearInstrumentData: () => set((state) => ({
    ticks: {},
    tickHistory: [],
    ohlcData: {
      fut: [],
      ce: [],
      pe: [],
      spot: [],
      '1min': { fut: [], ce: [], pe: [], spot: [] },
      '5min': { fut: [], ce: [], pe: [], spot: [] },
    },
    lastUpdate: null,
    futuresPrice: null,
    atmStrike: null,
    isConnected: state.isConnected,
    marketStatus: state.marketStatus,
    systemLogs: state.systemLogs
  })),

  reset: () => set(() => ({
    ticks: {},
    tickHistory: [],
    ohlcData: {
      fut: [],
      ce: [],
      pe: [],
      spot: [],
      '1min': { fut: [], ce: [], pe: [], spot: [] },
      '5min': { fut: [], ce: [], pe: [], spot: [] },
    },
    marketStatus: 'closed',
    lastUpdate: null,
    isConnected: false,
    futuresPrice: null,
    atmStrike: null
  }))
}))

export default useMarketStore
