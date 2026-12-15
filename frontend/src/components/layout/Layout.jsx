import { useState, useEffect } from 'react'
import {
  Menu,
  Settings,
  User,
  LogOut,
  Clock
} from 'lucide-react'
import { useAuth } from '../../contexts/AuthContext'
import Sidebar from './Sidebar'
import CommandPalette from '../widgets/CommandPalette'
import Breadcrumbs from '../ui/Breadcrumbs'
import ErrorBoundary from '../ErrorBoundary'

import { Toaster } from 'react-hot-toast'

import { useHotkeys } from '../../hooks/useHotkeys'
import { useLocation, useNavigate, Outlet, Link } from 'react-router-dom'
import { useTradingModeStore } from '../../stores/tradingModeStore'
import { useSessionStore } from '../../stores/sessionStore'

const Layout = () => {
  const navigate = useNavigate()
  const location = useLocation()
  const { user, logout } = useAuth()
  const [isMobile, setIsMobile] = useState(false)
  const [isSidebarOpen, setIsSidebarOpen] = useState(false)
  const [isCollapsed, setIsCollapsed] = useState(false)
  const [sessionChecked, setSessionChecked] = useState(false)

  // 🎯 Global trading mode sync
  const syncTradingMode = useTradingModeStore(state => state.syncFromBackend)
  const modeSynced = useTradingModeStore(state => state.synced)

  // 🎯 Read session from global store (synced in App.jsx)
  const sessionActive = useSessionStore(state => state.active)
  const sessionSynced = useSessionStore(state => state.synced)
  const sessionLoading = useSessionStore(state => state.loading)

  // Initialize Global Hotkeys
  useHotkeys()

  // 🕐 Live IST Clock
  const [istTime, setIstTime] = useState('')
  useEffect(() => {
    const updateClock = () => {
      const now = new Date()
      const ist = new Date(now.toLocaleString('en-US', { timeZone: 'Asia/Kolkata' }))
      setIstTime(ist.toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }))
    }
    updateClock()
    const interval = setInterval(updateClock, 1000)
    return () => clearInterval(interval)
  }, [])

  // 🎯 Sync trading mode from backend on app load (once)
  useEffect(() => {
    if (!modeSynced) {
      syncTradingMode()
    }
  }, [modeSynced, syncTradingMode])

  // 🔥 Check if session is active from store, redirect to Welcome if not
  useEffect(() => {
    // Wait for session to be synced before checking
    if (!sessionSynced || sessionLoading) {
      return
    }

    if (!sessionActive) {
      console.log('📍 No active session (from store), redirecting to Welcome page')
      navigate('/welcome', { replace: true })
      return
    }

    setSessionChecked(true)
  }, [sessionActive, sessionSynced, sessionLoading, navigate])

  // Handle responsive check
  useEffect(() => {
    const checkMobile = () => {
      setIsMobile(window.innerWidth < 1024)
      if (window.innerWidth >= 1024) {
        setIsSidebarOpen(false)
      }
    }
    checkMobile()
    window.addEventListener('resize', checkMobile)
    return () => window.removeEventListener('resize', checkMobile)
  }, [])

  const handleLogout = () => {
    logout()
    navigate('/login', { replace: true })
  }

  const mainContentMargin = isMobile ? 'ml-0' : (isCollapsed ? 'ml-20' : 'ml-64')

  // Custom padding for dashboard to maximize grid space
  const isDashboard = location.pathname === '/dashboard'
  const paddingClass = isDashboard ? 'p-2' : 'p-4 md:p-6'

  // Show loading while checking session
  if (!sessionChecked) {
    return (
      <div className="flex items-center justify-center h-screen bg-dark-bg">
        <div className="text-center">
          <div className="animate-spin rounded-full h-8 w-8 border-b-2 border-primary mx-auto mb-4"></div>
          <p className="text-gray-400">Checking session...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col h-screen bg-dark-bg overflow-hidden relative">
      {/* Command Palette - highest z-index */}
      <CommandPalette />
      
      {/* Toast notifications - z-[60] to be above modals */}
      <Toaster
        position="top-right"
        containerStyle={{ zIndex: 60 }}
        toastOptions={{
          className: 'glass-panel border border-dark-border text-white',
          style: {
            background: 'rgba(20, 20, 30, 0.8)',
            color: '#fff',
            backdropFilter: 'blur(10px)',
            border: '1px solid rgba(255, 255, 255, 0.08)',
          },
          success: {
            iconTheme: {
              primary: '#00E676',
              secondary: '#fff',
            },
          },
          error: {
            iconTheme: {
              primary: '#FF1744',
              secondary: '#fff',
            },
          },
        }}
      />
      
      {/* Background Elements - z-0, behind everything */}
      <div className="absolute inset-0 overflow-hidden pointer-events-none z-0">
        <div className="absolute top-[-10%] left-[10%] w-[40%] h-[40%] bg-primary/3 rounded-full blur-[100px] animate-pulse-slow" />
        <div className="absolute bottom-[-10%] right-[10%] w-[40%] h-[40%] bg-secondary/3 rounded-full blur-[100px] animate-pulse-slow delay-1000" />
      </div>

      {/* Sidebar Component - z-50 */}
      <Sidebar
        isMobile={isMobile}
        isOpen={isSidebarOpen}
        onClose={() => setIsSidebarOpen(false)}
        isCollapsed={isCollapsed}
        onToggleCollapse={() => setIsCollapsed(!isCollapsed)}
        onLogout={handleLogout}
        user={user}
      />

      {/* Main Content Area - z-10 */}
      <div className={`flex-1 flex flex-col h-full transition-all duration-300 ${mainContentMargin} relative z-10`}>

        {/* Desktop IST Clock - Fixed top-right */}
        <div className="hidden lg:flex fixed top-3 right-4 z-30 items-center gap-2 px-3 py-1.5 bg-dark-card/80 backdrop-blur-sm rounded-lg border border-dark-border/50">
          <Clock size={14} className="text-primary" />
          <span className="text-xs font-mono text-white">{istTime}</span>
          <span className="text-[10px] text-dark-muted">IST</span>
        </div>

        {/* Mobile Header - z-20 (below sidebar overlay z-40) */}
        <header className="h-16 lg:hidden border-b border-dark-border/50 bg-dark-card/50 backdrop-blur-sm flex items-center justify-between px-4 sticky top-0 z-20">
          <div className="flex items-center gap-4">
            <button
              onClick={() => setIsSidebarOpen(true)}
              className="p-2 text-dark-muted hover:text-white bg-dark-surface/50 rounded-lg border border-dark-border/50"
            >
              <Menu size={20} />
            </button>
          </div>
          {/* Mobile IST Clock */}
          <div className="flex items-center gap-2 px-2 py-1 bg-dark-surface/50 rounded border border-dark-border/30">
            <Clock size={12} className="text-primary" />
            <span className="text-xs font-mono text-white">{istTime}</span>
            <span className="text-[10px] text-dark-muted">IST</span>
          </div>
        </header>

        {/* Page Content - z-0 within main area */}
        <main className={`flex-1 overflow-auto ${paddingClass} scrollbar-thin scrollbar-thumb-dark-border scrollbar-track-transparent`}>
          {/* Breadcrumb Navigation */}
          <Breadcrumbs className="mb-4 hidden md:flex" />

          {/* Page-level boundary: a Signals/Strategy crash must not wipe the shell */}
          <ErrorBoundary resetKey={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  )
}

export default Layout
