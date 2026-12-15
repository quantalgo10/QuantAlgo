/**
 * 🚀 Global Performance Store - Real-time profit report via SocketIO
 * 
 * This store receives profit_report_update events pushed from backend,
 * eliminating the need for polling. Tab switching is instant.
 */

import { create } from 'zustand'

export const usePerformanceStore = create((set, get) => ({
  // Profit report data
  report: null,
  marketSentiment: null,
  topProfitTrades: [],
  analysisSummary: null,
  totalOpportunities: 0,
  
  // Metadata
  generatedAt: null,
  snapshotTs: null,
  stale: false,
  note: null,
  
  // Connection status
  lastUpdate: null,
  isLive: false,
  isLoading: false,
  isWarming: false,
  error: null,
  
  // Set full profit report
  setReport: (data) => {
    if (!data) return
    
    // No active trading session — not "warming"; show actionable empty state
    if (data.status === 'no_session') {
      set({
        isWarming: false,
        report: data,
        marketSentiment: null,
        topProfitTrades: [],
        analysisSummary: null,
        totalOpportunities: 0,
        generatedAt: null,
        snapshotTs: null,
        stale: false,
        note: data.message || data.summary || 'No active session',
        lastUpdate: new Date(),
        isLive: false,
        isLoading: false,
        error: null,
      })
      return
    }

    // Warming: keep a lightweight report so UI can show progress / instrument
    if (data.status === 'warming_up') {
      set({
        isWarming: true,
        report: data,
        note: data.message || data.summary || data.note || null,
        lastUpdate: new Date(),
        isLoading: false,
        error: null,
      })
      return
    }
    
    set({
      report: data,
      marketSentiment: data.market_sentiment || null,
      topProfitTrades: data.top_profit_trades || data.trades || [],
      analysisSummary: data.analysis_summary || null,
      totalOpportunities: data.total_opportunities || 0,
      generatedAt: data.generated_at || null,
      snapshotTs: data.snapshot_ts || null,
      stale: data.stale || false,
      note: data.note || null,
      lastUpdate: new Date(),
      isLive: true,
      isWarming: false,
      isLoading: false,
      error: null,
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
  
  // Clear data
  reset: () => {
    set({
      report: null,
      marketSentiment: null,
      topProfitTrades: [],
      analysisSummary: null,
      totalOpportunities: 0,
      generatedAt: null,
      snapshotTs: null,
      stale: false,
      note: null,
      lastUpdate: null,
      isLive: false,
      isLoading: false,
      isWarming: false,
      error: null,
    })
  },
}))

// Selector for full report (compatible with existing Performance.jsx)
export const selectReport = (state) => state.report
