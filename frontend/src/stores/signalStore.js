/**
 * 🚀 Global Signal Store - Real-time signal data via SocketIO
 * 
 * This store receives signal snapshots pushed from the backend via SocketIO,
 * eliminating the need for polling. All pages share this data instantly.
 * 
 * Data structure from backend signal_snapshot event:
 * {
 *   type: 'CE' | 'PE',
 *   snapshot: { status, reason, raw_signal, scores, indicators, adaptive, greeks, ... },
 *   final_signal: 'BUY_CE' | 'BUY_PE' | 'EXIT' | null,
 *   blocked_reason: string | null,
 *   global_trade: { position, mode, ... },
 *   emitted_at: ISO string
 * }
 */

import { create } from 'zustand'
import { useSessionStore } from './sessionStore'

export const useSignalStore = create((set, get) => ({
  // Signal data for CE and PE legs
  ce: null,
  pe: null,
  
  // Global trade status (position, mode, etc.)
  global: null,
  
  // Underlying price
  underlying: null,
  
  // Profit analytics
  profit: null,
  
  // Timestamps
  timestamp: null,        // Signal emission time
  lastTickTime: null,     // 🚀 Latest tick timestamp (from tick_heartbeat)
  lastUpdate: null,
  
  // Connection/data status
  isLive: false,
  
  // Signal history (last N signals per leg)
  ceHistory: [],
  peHistory: [],
  
  /**
   * Handle signal_snapshot event from WebSocket
   * Called from useSocketIO.js when 'signal_snapshot' event received
   */
  handleSignalSnapshot: (event) => {
    if (!event) return
    
    const { type, snapshot, final_signal, blocked_reason, global_trade, emitted_at } = event
    const sessionInstrument = (useSessionStore.getState()?.instrument || '').toUpperCase()
    const dataInstrument = (
      event?.instrument || snapshot?.instrument || snapshot?.symbol_instrument || ''
    ).toUpperCase()
    if (sessionInstrument && dataInstrument && dataInstrument !== sessionInstrument) {
      return
    }
    
    // Build the leg data structure that Strategy.jsx expects
    const legData = {
      latest: event,
      snapshot,
      final_signal,
      blocked_reason,
      // Extract key fields for easy access
      signal: final_signal,
      // Prefer live tick LTP already on the leg (strategy_update); snapshot ltp can be candle-stale
      ltp: snapshot?.indicators?.ltp ?? (type === 'CE' ? get().ce?.ltp : get().pe?.ltp),
      indicators: snapshot?.indicators || {},
      greeks: snapshot?.greeks || {},
      adaptive: snapshot?.adaptive || {},
      // Latest evaluation status (for UI display)
      // 🔧 FIX: Use backend's snapshot.status first, fallback to derived status
      latest_eval: {
        status: snapshot?.status || (final_signal ? 'generated' : (blocked_reason ? 'filtered' : 'waiting')),
        reason: blocked_reason || snapshot?.reason || 'awaiting',
        raw_signal: snapshot?.raw_signal || snapshot?.signal,
        signal_score: snapshot?.scores?.signal_score,
        // Only this-tick scores.threshold — do not resurrect stale adaptive.dynamic_threshold
        threshold: snapshot?.scores?.threshold ?? null,
        threshold_mode: snapshot?.scores?.threshold != null ? 'dynamic' : (snapshot?.adaptive?.threshold_mode || null),
        // Persistence progress
        persistence_pct: snapshot?.adaptive?.persistence_progress?.percent,
        persistence_elapsed: snapshot?.adaptive?.persistence_progress?.elapsed_seconds,
        persistence_required: snapshot?.adaptive?.persistence_progress?.required_seconds,
      },
      // Symbol info
      info: {
        symbol: snapshot?.symbol || (type === 'CE' ? 'CE Option' : 'PE Option'),
      },
      emitted_at,
    }
    
    if (type === 'CE') {
      // Update CE data and add to history
      const history = get().ceHistory
      const newHistory = [legData, ...history].slice(0, 50) // Keep last 50
      
      set({
        ce: legData,
        ceHistory: newHistory,
        global: global_trade || get().global,
        timestamp: emitted_at,
        lastUpdate: new Date(),
        isLive: true,
      })
    } else if (type === 'PE') {
      // Update PE data and add to history
      const history = get().peHistory
      const newHistory = [legData, ...history].slice(0, 50)
      
      set({
        pe: legData,
        peHistory: newHistory,
        global: global_trade || get().global,
        timestamp: emitted_at,
        lastUpdate: new Date(),
        isLive: true,
      })
    }
  },
  
  // Legacy: Update signal data from polling /api/signals/monitor
  // Transforms the API response to match the structure expected by Strategy.jsx
  // API returns: { ce: { latest: {...}, history: [...], pricing: {...} }, pe: {...}, ... }
  setSignalData: (data) => {
    if (!data) return
    
    console.log('[signalStore] setSignalData called with:', { hasCe: !!data.ce, hasPe: !!data.pe })
    
    // Transform CE/PE data to include latest_eval
    const transformLeg = (legData, type) => {
      if (!legData) return null
      
      // If already transformed (has latest_eval), return as-is
      if (legData.latest_eval) return legData
      
      // API structure: { latest: { type, snapshot, final_signal, ... }, history: [...], pricing: {...} }
      const latestEvent = legData.latest || legData
      const snapshot = latestEvent?.snapshot || {}
      const finalSignal = latestEvent?.final_signal
      const blockedReason = latestEvent?.blocked_reason || snapshot?.reason
      
      const result = {
        latest: latestEvent,
        snapshot,
        final_signal: finalSignal,
        blocked_reason: blockedReason,
        signal: finalSignal,
        ltp: snapshot?.indicators?.ltp || legData?.pricing?.price,
        indicators: snapshot?.indicators || {},
        greeks: snapshot?.greeks || {},
        adaptive: snapshot?.adaptive || {},
        latest_eval: {
          status: snapshot?.status || (finalSignal ? 'generated' : (blockedReason ? 'filtered' : 'waiting')),
          reason: blockedReason || snapshot?.reason || 'awaiting',
          raw_signal: snapshot?.raw_signal || snapshot?.signal,
          signal_score: snapshot?.scores?.signal_score,
          threshold: snapshot?.scores?.threshold ?? null,
          threshold_mode: snapshot?.scores?.threshold != null ? 'dynamic' : (snapshot?.adaptive?.threshold_mode || null),
          persistence_pct: snapshot?.adaptive?.persistence_progress?.percent,
          persistence_elapsed: snapshot?.adaptive?.persistence_progress?.elapsed_seconds,
          persistence_required: snapshot?.adaptive?.persistence_progress?.required_seconds,
        },
        info: {
          symbol: snapshot?.symbol || (type === 'CE' ? 'CE Option' : 'PE Option'),
        },
        emitted_at: latestEvent?.emitted_at || data.timestamp,
        pricing: legData?.pricing,
        history: legData?.history,
      }
      console.log(`[signalStore] transformLeg ${type}:`, { hasLatestEval: !!result.latest_eval, status: result.latest_eval?.status, reason: result.latest_eval?.reason })
      return result
    }
    
    set({
      ce: transformLeg(data.ce, 'CE') || get().ce,
      pe: transformLeg(data.pe, 'PE') || get().pe,
      underlying: data.underlying || get().underlying,
      global: data.global || get().global,
      profit: data.profit || get().profit,
      timestamp: data.timestamp || new Date().toISOString(),
      lastTickTime: data.timestamp || new Date().toISOString(),  // 🔧 Fix: Update lastTickTime on signal_snapshot
      lastUpdate: new Date(),
      isLive: true,
    })
  },
  
  // Legacy: Update just CE leg
  setCeData: (ceData) => {
    if (!ceData) return
    
    // If it's a signal_snapshot event, use the new handler
    if (ceData.type === 'CE' || ceData.snapshot) {
      get().handleSignalSnapshot({ ...ceData, type: 'CE' })
      return
    }
    
    const underlying = ceData.latest?.snapshot?.market?.underlying
    
    set({ 
      ce: ceData, 
      underlying: underlying ? { underlying, timestamp: new Date().toISOString() } : get().underlying,
      lastUpdate: new Date(),
      isLive: true,
    })
  },
  
  // Legacy: Update just PE leg
  setPeData: (peData) => {
    if (!peData) return
    
    // If it's a signal_snapshot event, use the new handler
    if (peData.type === 'PE' || peData.snapshot) {
      get().handleSignalSnapshot({ ...peData, type: 'PE' })
      return
    }
    
    set({ 
      pe: peData, 
      lastUpdate: new Date(),
      isLive: true,
    })
  },
  
  // Update underlying price
  setUnderlying: (underlying) => {
    set({ underlying, lastUpdate: new Date() })
  },
  
  // Update profit analytics
  setProfit: (profit) => {
    set({ profit, lastUpdate: new Date() })
  },
  
  // Mark as stale (no updates for a while)
  markStale: () => {
    set({ isLive: false })
  },
  
  // 🚀 Handle tick_heartbeat event - updates lastTickTime on every tick
  handleTickHeartbeat: (data) => {
    if (!data?.timestamp) return
    set({
      lastTickTime: data.timestamp,
      underlying: data.ltp ? { price: data.ltp, timestamp: data.timestamp } : get().underlying,
      isLive: true,
    })
  },
  
  // 🚀 Handle strategy_update event - updates CE/PE indicators on every tick
  handleStrategyUpdate: (data) => {
    if (!data?.type || !data?.indicators) return
    // Instrument fence: ignore updates from a non-session instrument
    const sessionInstrument = (useSessionStore.getState()?.instrument || '').toUpperCase()
    const dataInstrument = (data?.instrument || '').toUpperCase()
    if (sessionInstrument && dataInstrument && dataInstrument !== sessionInstrument) {
      return
    }
    const { type, indicators, signal } = data
    const ltp = data?.ltp ?? indicators?.ltp
    const timestamp = data.timestamp || new Date().toISOString()
    const nextLtp = (ltp != null && Number(ltp) > 0) ? Number(ltp) : null
    
    if (type === 'CE') {
      const current = get().ce || {}
      const currentSnapshot = current.snapshot || {}
      const currentIndicators = currentSnapshot.indicators || current.indicators || {}
      
      // Merge ALL indicators from strategy_update (fast_ema, slow_ema, macd, rsi, volume, etc.)
      const mergedIndicators = {
        ...currentIndicators,
        ...indicators,
        ...(nextLtp != null ? { ltp: nextLtp } : {}),
      }
      
      set({
        ce: { 
          ...current, 
          ltp: nextLtp ?? current.ltp,
          signal: signal ?? current.signal,
          indicators: mergedIndicators,
          snapshot: { ...currentSnapshot, indicators: mergedIndicators },
        },
        isLive: true,
        lastTickTime: timestamp,
        lastUpdate: new Date(),
      })
    } else if (type === 'PE') {
      const current = get().pe || {}
      const currentSnapshot = current.snapshot || {}
      const currentIndicators = currentSnapshot.indicators || current.indicators || {}
      
      // Merge ALL indicators from strategy_update (fast_ema, slow_ema, macd, rsi, volume, etc.)
      const mergedIndicators = {
        ...currentIndicators,
        ...indicators,
        ...(nextLtp != null ? { ltp: nextLtp } : {}),
      }
      
      set({
        pe: { 
          ...current, 
          ltp: nextLtp ?? current.ltp,
          signal: signal ?? current.signal,
          indicators: mergedIndicators,
          snapshot: { ...currentSnapshot, indicators: mergedIndicators },
        },
        isLive: true,
        lastTickTime: timestamp,
        lastUpdate: new Date(),
      })
    }
  },
  
  // Clear all data
  reset: () => {
    set({
      ce: null,
      pe: null,
      underlying: null,
      global: null,
      profit: null,
      timestamp: null,
      lastTickTime: null,
      lastUpdate: null,
      isLive: false,
      ceHistory: [],
      peHistory: [],
    })
  },
}))

// Selector for full monitor payload (compatible with existing Signals.jsx)
export const selectMonitorPayload = (state) => ({
  ce: state.ce,
  pe: state.pe,
  underlying: state.underlying,
  global: state.global,
  profit: state.profit,
  timestamp: state.timestamp,
  lastTickTime: state.lastTickTime,  // 🚀 Include lastTickTime for "Last tick" display
})

// Selector for Strategy page - returns data in format Strategy.jsx expects
export const selectStrategyData = (state) => ({
  ce: state.ce,
  pe: state.pe,
  global: state.global,
  isLive: state.isLive,
  lastUpdate: state.lastUpdate,
  // Performance placeholder (will be populated from paper trade store later)
  performance: null,
  positions: [],
})
