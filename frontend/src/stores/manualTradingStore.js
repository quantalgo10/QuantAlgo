import { create } from 'zustand'
import { persist } from 'zustand/middleware'

/**
 * Manual Trading Mode Store
 * Controls whether manual trading is enabled in the UI
 * Default: OFF for safety - user must explicitly enable via Settings
 */
export const useManualTradingStore = create(
  persist(
    (set) => ({
      enabled: false, // Manual trading DISABLED by default for safety
      
      setEnabled: (enabled) => set({ enabled }),
      toggle: () => set((state) => ({ enabled: !state.enabled })),
    }),
    {
      name: 'qa_manual_trading',
    }
  )
)
