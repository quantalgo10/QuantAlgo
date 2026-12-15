import { create } from 'zustand'
import { buildApiUrl } from '../utils/env'
import toast from 'react-hot-toast'

/**
 * 🎯 SINGLE SOURCE OF TRUTH for Trading Mode
 * 
 * This store manages the trading mode (paper/live) globally.
 * All pages (Welcome, Settings, Dashboard, etc.) should use this store
 * instead of local state or localStorage for trading mode.
 * 
 * Backend source of truth: live_engine.is_live_trading
 */
export const useTradingModeStore = create((set, get) => ({
  // ========== State ==========
  mode: localStorage.getItem('qa_mode') || 'paper',  // Initialize from storage to prevent flicker
  brokerConnected: false,     // Is broker connected?
  loading: false,             // Is a mode change in progress?
  synced: false,              // Has initial sync completed?
  lastSyncAt: null,           // Last sync timestamp
  error: null,                // Last error message

  // ========== Computed Helpers ==========
  isPaper: () => get().mode === 'paper',
  isLive: () => get().mode === 'live',
  canGoLive: () => get().brokerConnected,

  // ========== Actions ==========

  /**
   * 🔄 Sync mode from backend (call on app load)
   * This fetches the REAL trading mode from the server
   */
  syncFromBackend: async () => {
    try {
      const response = await fetch(buildApiUrl('/api/trading/mode'))
      if (!response.ok) throw new Error('Failed to fetch trading mode')

      const data = await response.json()

      // Backend returns: { mode, is_live_trading, broker_connected, ... }
      const backendMode = data.mode || (data.is_live_trading ? 'live' : 'paper')
      const brokerConnected = data.broker_connected ?? false

      set({
        mode: backendMode,
        brokerConnected,
        synced: true,
        lastSyncAt: Date.now(),
        error: null
      })

      // Also update localStorage for consistency
      localStorage.setItem('qa_mode', backendMode)

      console.log(`🔄 Trading mode synced: ${backendMode} (broker: ${brokerConnected ? 'connected' : 'disconnected'})`)

      return { mode: backendMode, brokerConnected }
    } catch (err) {
      console.error('Failed to sync trading mode:', err)
      set({ error: err.message, synced: true })
      return null
    }
  },

  /**
   * 🎯 Set trading mode (paper/live)
   * Calls backend with validation, handles errors gracefully
   * 
   * @param {string} newMode - 'paper' or 'live'
   * @param {object} options - { showToast: bool, confirmLive: bool }
   * @returns {Promise<boolean>} - true if mode was set successfully
   */
  setMode: async (newMode, options = {}) => {
    const { showToast = true } = options
    const currentMode = get().mode

    // No change needed
    if (newMode === currentMode) return true

    set({ loading: true, error: null })

    try {
      const response = await fetch(buildApiUrl('/api/trading/mode'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: newMode })
      })

      const result = await response.json()

      // 🛡️ Handle broker validation failures
      if (!result.success) {
        const errorMsg = result.error || 'Failed to change trading mode'
        set({
          loading: false,
          error: errorMsg,
          // Revert to what backend says
          mode: result.mode || currentMode,
          brokerConnected: result.broker_connected ?? get().brokerConnected
        })

        if (showToast) {
          toast.error(errorMsg)
        }

        return false
      }

      // ✅ Success! Update state
      const confirmedMode = result.mode || (result.is_live_trading ? 'live' : 'paper')
      const squaredOff = result.squared_off ?? false

      set({
        mode: confirmedMode,
        brokerConnected: result.broker_connected ?? true,
        loading: false,
        error: null,
        lastSyncAt: Date.now()
      })

      // Update localStorage for consistency
      localStorage.setItem('qa_mode', confirmedMode)

      if (showToast) {
        const squareOffMsg = squaredOff ? ' (positions squared off)' : ''
        if (confirmedMode === 'live') {
          toast(`🚀 LIVE trading mode enabled${squareOffMsg}`, {
            duration: 4000,
            icon: '⚠️'
          })
        } else {
          toast.success(`📊 Paper trading mode enabled${squareOffMsg}`)
        }
      }

      console.log(`✅ Trading mode changed: ${currentMode} → ${confirmedMode}${squaredOff ? ' (squared off)' : ''}`)

      return true
    } catch (err) {
      console.error('Failed to set trading mode:', err)
      set({ loading: false, error: err.message })

      if (showToast) {
        toast.error('Failed to change trading mode. Check connection.')
      }

      return false
    }
  },

  /**
   * 🔄 Quick toggle between paper and live
   */
  toggleMode: async (options = {}) => {
    const currentMode = get().mode
    const newMode = currentMode === 'paper' ? 'live' : 'paper'
    return get().setMode(newMode, options)
  },

  /**
   * Reset store (for logout/cleanup)
   */
  reset: () => set({
    mode: 'paper',
    brokerConnected: false,
    loading: false,
    synced: false,
    lastSyncAt: null,
    error: null
  })
}))
