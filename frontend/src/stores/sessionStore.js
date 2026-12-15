import { create } from 'zustand'
import { buildApiUrl } from '../utils/env'

/**
 * 🎯 SINGLE SOURCE OF TRUTH for Session State
 * 
 * All components should read session state from this store.
 * Only App.jsx or Layout.jsx should call syncFromBackend() on mount.
 * WebSocket updates are handled via setSession().
 */
export const useSessionStore = create((set, get) => ({
    active: false,
    instrument: null,
    exchange: null,
    startedAt: null,
    sessionInfo: null,

    // Sync state
    synced: false,
    loading: false,
    lastUpdate: 0,

    /**
     * 🔄 Sync session from backend (call once on app load or on reconnect)
     * @param {boolean} force - Force sync even if already synced
     * Returns the session data or null on error
     */
    syncFromBackend: async (force = false) => {
        // Skip if already synced and active (unless forced)
        if (!force && get().synced && get().active) {
            return get()
        }

        set({ loading: true })

        try {
            const response = await fetch(buildApiUrl('/api/session/status'))
            if (!response.ok) {
                throw new Error('Failed to fetch session status')
            }

            const data = await response.json()

            set({
                active: data.active ?? false,
                instrument: data.instrument ?? null,
                exchange: data.exchange ?? null,
                startedAt: data.started_at ?? null,
                sessionInfo: data.session_info ?? data,
                synced: true,
                loading: false,
                lastUpdate: Date.now()
            })

            // Update localStorage for fallback
            if (data.active && data.instrument) {
                localStorage.setItem('qa_last_instrument', data.instrument)
            }

            console.log(`🔄 Session synced: ${data.active ? `${data.instrument} on ${data.exchange}` : 'No active session'}`)

            return get()
        } catch (err) {
            console.warn('Session sync failed:', err)
            set({ synced: true, loading: false })
            return null
        }
    },

    /**
     * Set session from WebSocket update or API response
     */
    setSession: (data) => set({
        active: data.active ?? false,
        instrument: data.instrument ?? null,
        exchange: data.exchange ?? null,
        startedAt: data.started_at ?? null,
        sessionInfo: data.session_info ?? data,
        synced: true,
        lastUpdate: Date.now()
    }),

    /**
     * Check if session is active (helper)
     */
    isActive: () => get().active,

    /**
     * Get current instrument (with localStorage fallback)
     */
    getInstrument: () => get().instrument || localStorage.getItem('qa_last_instrument') || 'CRUDEOIL',

    logout: () => set({
        active: false,
        instrument: null,
        exchange: null,
        startedAt: null,
        sessionInfo: null,
        synced: true,
        lastUpdate: Date.now()
    }),

    reset: () => set({
        active: false,
        instrument: null,
        exchange: null,
        startedAt: null,
        sessionInfo: null,
        synced: false,
        loading: false,
        lastUpdate: Date.now()
    })
}))
