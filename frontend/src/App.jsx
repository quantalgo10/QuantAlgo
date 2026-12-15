import { BrowserRouter, Routes, Route, Navigate, useNavigate, useLocation } from 'react-router-dom'
import { Toaster } from 'react-hot-toast'
import { useLivePrice } from './hooks/useLivePrice'
import { useOnlineStatus } from './hooks/useOnlineStatus'
import { useEffect, useCallback, useRef, Suspense } from 'react'
import ErrorBoundary from './components/ErrorBoundary'
import { useSessionStore } from './stores/sessionStore'
import { useTradingModeStore } from './stores/tradingModeStore'
import { useThemeStore } from './stores/themeStore'
import { useMarketStore } from './stores/marketStore'
import Layout from './components/layout/Layout'
import { lazyWithReload, clearChunkReloadFlag } from './utils/lazyWithReload'

// 🚀 Lazy-loaded pages — reload once if deploy invalidated old chunk hashes
const Dashboard = lazyWithReload(() => import('./pages/Dashboard'))
const OptionChain = lazyWithReload(() => import('./pages/OptionChain'))
const LiveTrade = lazyWithReload(() => import('./pages/LiveTrade'))
const PaperTrade = lazyWithReload(() => import('./pages/Trading'))
const Performance = lazyWithReload(() => import('./pages/Performance'))
const Signals = lazyWithReload(() => import('./pages/Signals'))
const SystemHealth = lazyWithReload(() => import('./pages/SystemHealth'))
const Strategy = lazyWithReload(() => import('./pages/Strategy'))
const Login = lazyWithReload(() => import('./pages/Login'))
const Signup = lazyWithReload(() => import('./pages/Signup'))
const ForgotPassword = lazyWithReload(() => import('./pages/ForgotPassword'))
const BrokerLogin = lazyWithReload(() => import('./pages/BrokerLogin'))
const BrokerSuccess = lazyWithReload(() => import('./pages/BrokerSuccess'))
const Settings = lazyWithReload(() => import('./pages/Settings'))
const ChartPopout = lazyWithReload(() => import('./pages/ChartPopout'))
const Welcome = lazyWithReload(() => import('./pages/Welcome'))
const Admin = lazyWithReload(() => import('./pages/Admin'))
const AdminLogin = lazyWithReload(() => import('./pages/AdminLogin'))

const SignalAnalysis = lazyWithReload(() => import('./pages/SignalAnalysis'))
const TradeAnalytics = lazyWithReload(() => import('./pages/TradeAnalytics'))
const ManualTrade = lazyWithReload(() => import('./pages/ManualTrade'))

// Auth components (kept sync for fast auth checks)
import ProtectedRoute from './components/auth/ProtectedRoute'
import TradingModeGuard from './components/auth/TradingModeGuard'
import AdminProtectedRoute from './components/AdminProtectedRoute'
import { AuthProvider } from './contexts/AuthContext'
import { AnalyticsProvider } from './contexts/AnalyticsContext'
import OfflineBanner from './components/ui/OfflineBanner'
import FloatingBlockAlert from './components/FloatingBlockAlert'

// 🎨 Loading fallback component
const PageLoader = () => (
  <div className="flex items-center justify-center h-screen bg-surface">
    <div className="flex flex-col items-center gap-4">
      <div className="w-12 h-12 border-4 border-accent/30 border-t-accent rounded-full animate-spin" />
      <span className="text-text-muted text-sm">Loading...</span>
    </div>
  </div>
)

// Root redirect component - always go to welcome after login
const RootRedirect = () => {
  const navigate = useNavigate()

  useEffect(() => {
    // Always show welcome page for trading configuration
    navigate('/welcome', { replace: true })
  }, [navigate])

  return null
}

/** Clears sticky ErrorBoundary screens when the route changes */
const RouteAwareErrorBoundary = ({ children }) => {
  const location = useLocation()
  return <ErrorBoundary resetKey={location.pathname}>{children}</ErrorBoundary>
}

function App() {
  // Track online status
  const isOnline = useOnlineStatus()

  // 🎯 Theme Initialization
  const themeInit = useThemeStore(state => state.initTheme)
  useEffect(() => {
    themeInit()
    // Successful boot after a chunk-reload recovery — allow future deploys to recover again
    clearChunkReloadFlag()
  }, [themeInit])

  // 🎯 Use global session store (single source of truth)
  const sessionInstrument = useSessionStore(state => state.instrument)
  const sessionSynced = useSessionStore(state => state.synced)
  const syncSession = useSessionStore(state => state.syncFromBackend)

  // 🎯 Use global trading mode store
  const tradingModeSynced = useTradingModeStore(state => state.synced)
  const syncTradingMode = useTradingModeStore(state => state.syncFromBackend)

  // Track current session instrument - ONLY fallback after sync is complete
  const currentInstrument = sessionInstrument || (sessionSynced ? 'CRUDEOIL' : null)

  // Instrument fence: hard-reset live UI caches when session instrument changes
  const prevInstrumentRef = useRef(sessionInstrument)
  useEffect(() => {
    const prev = (prevInstrumentRef.current || '').toUpperCase()
    const next = (sessionInstrument || '').toUpperCase()
    prevInstrumentRef.current = sessionInstrument
    if (!next || !prev || prev === next) return
    console.log(`🧹 Instrument fence reset: ${prev} → ${next}`)
    // Chart OHLC lived across NIFTY→CRUDE and painted mixed candles — clear first.
    import('./stores/marketStore').then(({ useMarketStore }) => {
      useMarketStore.getState().clearInstrumentData()
    })
    import('./stores/optionChainStore').then(({ useOptionChainStore }) => {
      useOptionChainStore.getState().reset()
    })
    import('./stores/signalStore').then(({ useSignalStore }) => {
      useSignalStore.getState().reset()
    })
    import('./stores/performanceStore').then(({ usePerformanceStore }) => {
      usePerformanceStore.getState().reset()
    })
  }, [sessionInstrument])

  // ATM fence: CE/PE strike roll must drop old option candles (same NIFTY, different premium scale)
  const atmStrike = useMarketStore((s) => s.atmStrike)
  const prevAtmRef = useRef(atmStrike)
  useEffect(() => {
    const prev = prevAtmRef.current
    prevAtmRef.current = atmStrike
    if (prev == null || atmStrike == null) return
    if (Number(prev) === Number(atmStrike)) return
    console.log(`🧹 ATM fence reset: ${prev} → ${atmStrike}`)
    useMarketStore.getState().clearInstrumentData()
  }, [atmStrike])

  // Handle session updates pushed from server via WebSocket
  const handleSessionUpdate = useCallback((data) => {
    if (data.active && data.instrument) {
      console.log(`🔔 Session update received: ${data.instrument} on ${data.exchange}`)
      // Update the store directly
      useSessionStore.getState().setSession(data)
      localStorage.setItem('qa_last_instrument', data.instrument)
    }
  }, [])

  // 🎯 Sync session from backend on app load (ONCE - single source of truth)
  useEffect(() => {
    if (!sessionSynced) {
      syncSession()
    }
  }, [sessionSynced, syncSession])

  // 🎯 Sync trading mode from backend on app load
  useEffect(() => {
    if (!tradingModeSynced) {
      syncTradingMode()
    }
  }, [tradingModeSynced, syncTradingMode])

  // Initialize WebSocket at app level - only if we have a valid instrument after sync
  // Pass handleSessionUpdate to receive real-time session changes
  useLivePrice(currentInstrument ? [currentInstrument] : [], { onSessionUpdate: handleSessionUpdate, localState: false })

  return (
    <AuthProvider>
      <AnalyticsProvider>
        {/* Offline Banner - shows when no internet */}
        {!isOnline && <OfflineBanner />}

        <BrowserRouter
          future={{
            v7_startTransition: true,
            v7_relativeSplatPath: true
          }}
        >
          <RouteAwareErrorBoundary>
            {/* 🚀 Floating Block Alert - Real-time signal blocking notifications */}
            <FloatingBlockAlert />

            <Suspense fallback={<PageLoader />}>
            <Routes>
            <Route
              path="/welcome"
              element={(
                <ProtectedRoute>
                  <Welcome />
                </ProtectedRoute>
              )}
            />
            <Route path="/login" element={<Login />} />
            <Route path="/signup" element={<Signup />} />
            <Route path="/forgot-password" element={<ForgotPassword />} />
            <Route path="/auth/angel/callback" element={<BrokerSuccess />} />

            <Route path="/chart-popout" element={<ChartPopout />} />
            <Route path="/admin/login" element={<AdminLogin />} />
            <Route
              path="/admin"
              element={
                <AdminProtectedRoute>
                  <Admin />
                </AdminProtectedRoute>
              }
            />
            <Route
              path="/broker-login"
              element={(
                <ProtectedRoute>
                  <BrokerLogin />
                </ProtectedRoute>
              )}
            />
            <Route
              path="/broker-success"
              element={(
                <ProtectedRoute>
                  <BrokerSuccess />
                </ProtectedRoute>
              )}
            />
            <Route
              element={(
                <ProtectedRoute>
                  <Layout />
                </ProtectedRoute>
              )}
            >
              <Route path="/" element={<RootRedirect />} />
              <Route path="/dashboard" element={<Dashboard />} />
              <Route path="/strategy" element={<Strategy />} />
              <Route path="/signals" element={<Signals />} />
              <Route path="/option-chain" element={<OptionChain />} />

              <Route
                path="/live-trade"
                element={
                  <TradingModeGuard requiredMode="live">
                    <LiveTrade />
                  </TradingModeGuard>
                }
              />
              <Route
                path="/paper-trade"
                element={
                  <TradingModeGuard requiredMode="paper">
                    <PaperTrade />
                  </TradingModeGuard>
                }
              />
              <Route path="/trading" element={<Navigate to="/live-trade" replace />} />
              <Route path="/performance" element={<Performance />} />
              <Route path="/system-health" element={<SystemHealth />} />
              <Route path="/signal-analysis" element={<SignalAnalysis />} />
              <Route path="/trade-analytics" element={<TradeAnalytics />} />
              <Route path="/manual-trade" element={<ManualTrade />} />
              <Route path="/settings" element={<Settings />} />
            </Route>
            </Routes>
          </Suspense>

          {/* Toast notifications for signals/orders */}
          <Toaster
            position="top-right"
            toastOptions={{
              duration: 4000,
              style: {
                background: 'rgb(var(--color-surface))',
                color: 'rgb(var(--color-text))',
                border: '1px solid rgb(var(--color-border) / 0.1)'
              },
              success: {
                iconTheme: {
                  primary: 'rgb(var(--color-profit))',
                  secondary: 'rgb(var(--color-surface))'
                }
              },
              error: {
                iconTheme: {
                  primary: 'rgb(var(--color-loss))',
                  secondary: 'rgb(var(--color-surface))'
                }
              }
            }}
          />
          </RouteAwareErrorBoundary>
        </BrowserRouter>
      </AnalyticsProvider>
    </AuthProvider>
  )
}

export default App
