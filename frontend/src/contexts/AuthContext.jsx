import { createContext, useContext, useEffect, useMemo, useState, useCallback } from 'react'
import { buildApiUrl } from '../utils/env'

const STORAGE_KEY = 'qa-auth'
// Survives browser restarts so a re-login can end the old server session
const LAST_SESSION_KEY = 'qa-last-session'
const HEARTBEAT_INTERVAL_MS = 60000

export const readLastSessionId = () => {
  if (!hasWindow) return null
  try {
    return window.localStorage.getItem(LAST_SESSION_KEY)
  } catch {
    return null
  }
}

/** Soft defaults — HMR/partial trees must never hard-crash the shell via useAuth. */
const defaultAuth = {
  user: null,
  sessionId: null,
  isBootstrapping: true,
  isAuthenticated: false,
  setAuth: () => {},
  logout: async () => {},
}

const AuthContext = createContext(defaultAuth)

const hasWindow = typeof window !== 'undefined'

const readStoredSession = () => {
  if (!hasWindow) {
    return null
  }
  try {
    const fromLocal = window.localStorage.getItem(STORAGE_KEY)
    if (fromLocal) {
      return JSON.parse(fromLocal)
    }
    const fromSession = window.sessionStorage.getItem(STORAGE_KEY)
    if (fromSession) {
      return JSON.parse(fromSession)
    }
  } catch (error) {
    console.warn('Unable to load auth cache', error)
  }
  return null
}

const writeStorage = (payload, remember) => {
  if (!hasWindow) {
    return
  }
  const data = JSON.stringify(payload)
  const primary = remember ? window.localStorage : window.sessionStorage
  const secondary = remember ? window.sessionStorage : window.localStorage

  primary.setItem(STORAGE_KEY, data)
  secondary.removeItem(STORAGE_KEY)
}

const clearAuthStorage = () => {
  if (!hasWindow) {
    return
  }
  window.localStorage.removeItem(STORAGE_KEY)
  window.sessionStorage.removeItem(STORAGE_KEY)
}

const clearLastSessionPointer = (endedSessionId) => {
  if (!hasWindow || !endedSessionId) {
    return
  }
  try {
    // Only clear the pointer when it matches the session we just ended.
    // A stale tab must not wipe another live tab's previous-session id.
    if (window.localStorage.getItem(LAST_SESSION_KEY) === endedSessionId) {
      window.localStorage.removeItem(LAST_SESSION_KEY)
    }
  } catch {
    // ignore storage errors
  }
}

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null)
  const [sessionId, setSessionId] = useState(null)
  const [isBootstrapping, setBootstrapping] = useState(true)

  useEffect(() => {
    const cached = readStoredSession()
    if (cached?.user && cached.sessionId) {
      setUser(cached.user)
      setSessionId(cached.sessionId)
    } else if (cached?.user && !cached.sessionId) {
      // Login from before session tracking: force a fresh sign-in
      clearAuthStorage()
    }
    setBootstrapping(false)
  }, [])

  const setAuth = (userPayload, remember, newSessionId = null) => {
    if (!userPayload) {
      clearAuthStorage()
      setUser(null)
      setSessionId(null)
      return
    }
    writeStorage({ user: userPayload, sessionId: newSessionId }, Boolean(remember))
    if (hasWindow && newSessionId) {
      window.localStorage.setItem(LAST_SESSION_KEY, newSessionId)
    }
    setUser(userPayload)
    setSessionId(newSessionId)
  }

  // Heartbeat: keeps last_activity fresh and signs out when the server ended the session.
  // Network errors never sign out.
  useEffect(() => {
    if (!user || !sessionId || !hasWindow) return undefined

    let cancelled = false
    const beat = async () => {
      try {
        const res = await fetch(buildApiUrl('/api/auth/session/heartbeat'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sessionId }),
        })
        if (!cancelled && res.status === 401) {
          clearLastSessionPointer(sessionId)
          clearAuthStorage()
          setUser(null)
          setSessionId(null)
        }
      } catch {
        // backend unreachable - keep the session, try again next beat
      }
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') beat()
    }

    beat()
    const timer = window.setInterval(beat, HEARTBEAT_INTERVAL_MS)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [user, sessionId])

  const logout = useCallback(async () => {
    const endingId = sessionId
    if (endingId) {
      // Stop trading WS FIRST (while session auth still valid), then end login.
      // keepalive so both finish even if we navigate to /login immediately.
      const headers = {
        'Content-Type': 'application/json',
        'X-Session-Id': endingId,
      }
      fetch(buildApiUrl('/api/session/stop'), {
        method: 'POST',
        headers,
        body: JSON.stringify({
          reason: 'auth_logout',
          force: true,
          square_off_first: true,
        }),
        keepalive: true,
      }).catch(() => {})
      fetch(buildApiUrl('/api/auth/logout'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session_id: endingId, username: user?.username || null }),
        keepalive: true,
      }).catch(() => {})
    }
    try {
      const { useSessionStore } = await import('../stores/sessionStore')
      useSessionStore.getState().logout?.()
    } catch {
      /* store optional during HMR */
    }
    clearLastSessionPointer(endingId)
    clearAuthStorage()
    setUser(null)
    setSessionId(null)
  }, [user, sessionId])

  const value = useMemo(
    () => ({
      user,
      sessionId,
      isBootstrapping,
      isAuthenticated: Boolean(user),
      setAuth,
      logout,
    }),
    [user, sessionId, isBootstrapping, logout]
  )

  return (
    <AuthContext.Provider value={value}>
      {isBootstrapping ? (
        <div className="min-h-screen bg-dark-bg flex items-center justify-center">
          <div className="flex flex-col items-center gap-4">
            <div className="h-8 w-8 rounded-full border-2 border-primary/30 border-t-primary animate-spin" />
            <p className="text-sm text-dark-muted font-medium">Initializing Secure Environment...</p>
          </div>
        </div>
      ) : (
        children
      )}
    </AuthContext.Provider>
  )
}

export const useAuth = () => {
  try {
    return useContext(AuthContext) || defaultAuth
  } catch {
    return defaultAuth
  }
}
