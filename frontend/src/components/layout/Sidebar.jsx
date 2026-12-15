import { useState, useEffect } from 'react'
import { Link, useLocation } from 'react-router-dom'
import {
    LayoutDashboard,
    TrendingUp,
    Activity,
    BarChart3,
    Zap,
    Server,
    LineChart,
    LogOut,
    ChevronLeft,
    ChevronRight,
    Menu,
    Settings,
    User,
    FileText,
    PieChart,
    AlertTriangle,
    Hand,
    Shield
} from 'lucide-react'
import { useTradingModeStore } from '../../stores/tradingModeStore'
import { useManualTradingStore } from '../../stores/manualTradingStore'

const Sidebar = ({ isMobile, isOpen, onClose, onToggleCollapse, isCollapsed, onLogout, user }) => {
    const location = useLocation()
    const tradingMode = useTradingModeStore(state => state.mode)
    const manualTradingEnabled = useManualTradingStore(state => state.enabled)

    const navigation = [
        { name: 'Dashboard', href: '/dashboard', icon: LayoutDashboard },
        { name: 'Strategy', href: '/strategy', icon: LineChart },
        { name: 'Signals', href: '/signals', icon: Zap },
        { name: 'Option Chain', href: '/option-chain', icon: TrendingUp },
        { name: 'Live Trade', href: '/live-trade', icon: Activity },
        { name: 'Manual Trade', href: '/manual-trade', icon: Hand },
        { name: 'Paper Trade', href: '/paper-trade', icon: FileText },
        { name: 'Performance', href: '/performance', icon: BarChart3 },
        { name: 'Signal Analysis', href: '/signal-analysis', icon: AlertTriangle },
        { name: 'Trade Analytics', href: '/trade-analytics', icon: PieChart },
        { name: 'System Health', href: '/system-health', icon: Server },
    ]

    // Filter navigation based on trading mode and manual trading setting
    const filteredNavigation = navigation.filter(item => {
        if (item.name === 'Live Trade' && tradingMode !== 'live') return false
        if (item.name === 'Paper Trade' && tradingMode !== 'paper') return false
        if (item.name === 'Manual Trade' && !manualTradingEnabled) return false
        return true
    })

    // Base classes for the sidebar container
    const sidebarClasses = `
    fixed inset-y-0 left-0 z-50 flex flex-col bg-dark-card/95 backdrop-blur-xl border-r border-dark-border transition-all duration-300 ease-in-out
    ${isMobile
            ? (isOpen ? 'translate-x-0 w-64' : '-translate-x-full w-64')
            : (isCollapsed ? 'w-20' : 'w-64')
        }
  `

    return (
        <>
            {/* Mobile Overlay */}
            {isMobile && isOpen && (
                <div
                    className="fixed inset-0 bg-black/60 backdrop-blur-sm z-40 md:hidden"
                    onClick={onClose}
                />
            )}

            <aside className={sidebarClasses}>
                {/* Header / Logo Area */}
                <div className={`flex items-center h-16 px-4 border-b border-dark-border/50 ${isCollapsed && !isMobile ? 'justify-center' : 'justify-between'}`}>
                    {!isCollapsed || isMobile ? (
                        <Link to="/dashboard" className="flex items-center gap-3 group">
                            <div className="relative">
                                <div className="absolute inset-0 bg-primary/20 blur-lg rounded-full opacity-0 group-hover:opacity-100 transition-opacity duration-500" />
                                <img
                                    src="/QA_Logo_PNG.png"
                                    alt="QuantAlgo"
                                    className="h-8 w-auto relative z-10"
                                />
                            </div>
                            <span className="text-xl font-bold tracking-tight">
                                <span className="text-transparent bg-clip-text bg-gradient-to-r from-cyan-400 to-blue-500">Quant</span>
                                <span className="text-transparent bg-clip-text bg-gradient-to-r from-violet-500 to-fuchsia-500">Algo</span>
                            </span>
                        </Link>
                    ) : (
                        <img src="/QA_Logo_PNG.png" alt="QA" className="h-8 w-8" />
                    )}

                    {/* Collapse Toggle (Desktop Only) */}
                    {!isMobile && (
                        <button
                            onClick={onToggleCollapse}
                            aria-label={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
                            className="p-1.5 rounded-lg text-dark-muted hover:bg-white/5 hover:text-white transition-colors"
                        >
                            {isCollapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
                        </button>
                    )}
                </div>

                {/* Navigation Items */}
                <div className="flex-1 overflow-y-auto py-6 px-3 space-y-1 custom-scrollbar">
                    {filteredNavigation.map((item) => {
                        const Icon = item.icon
                        const isActive = location.pathname === item.href

                        return (
                            <Link
                                key={item.name}
                                to={item.href}
                                onClick={isMobile ? onClose : undefined}
                                className={`
                  flex items-center gap-3 px-3 py-3 rounded-xl transition-all duration-200 group relative
                  ${isActive
                                        ? 'bg-primary/10 text-white shadow-glow-primary'
                                        : 'text-dark-muted hover:text-white hover:bg-white/5'
                                    }
                  ${isCollapsed && !isMobile ? 'justify-center' : ''}
                `}
                                title={isCollapsed ? item.name : undefined}
                            >
                                <Icon
                                    size={20}
                                    className={`
                    transition-colors duration-200 
                    ${isActive ? 'text-primary' : 'group-hover:text-white'}
                  `}
                                />

                                {(!isCollapsed || isMobile) && (
                                    <span className="font-medium tracking-wide text-sm">{item.name}</span>
                                )}

                                {/* Active Indicator Bar (Left) */}
                                {isActive && (
                                    <div className="absolute left-0 top-1/2 -translate-y-1/2 w-1 h-8 bg-primary rounded-r-full" />
                                )}
                            </Link>
                        )
                    })}
                </div>

                {/* Footer / User Profile */}
                <div className="p-3 border-t border-dark-border/50 flex flex-col gap-2">
                    {/* User Info (Desktop only or expanded) */}
                    {(!isCollapsed || isMobile) && (
                        <div className="flex items-center gap-3 px-3 py-2 rounded-lg bg-white/5 mb-2">
                            <div className="p-1.5 rounded-full bg-dark-bg border border-dark-border">
                                <User size={16} className="text-primary" />
                            </div>
                            <div className="flex flex-col min-w-0">
                                <span className="text-xs font-bold text-white leading-none truncate block">
                                    {user?.full_name || 'Trader'}
                                </span>
                                <span className="text-[10px] text-dark-muted font-mono leading-none mt-1 truncate block">
                                    {user?.username || 'GUEST'}
                                </span>
                            </div>
                        </div>
                    )}

                    <Link
                        to="/settings"
                        onClick={isMobile ? onClose : undefined}
                        className={`
              flex items-center gap-3 px-3 py-2.5 rounded-xl text-dark-muted hover:text-white hover:bg-white/5 transition-all
              ${isCollapsed && !isMobile ? 'justify-center' : ''}
            `}
                        title="Settings"
                    >
                        <Settings size={20} />
                        {(!isCollapsed || isMobile) && (
                            <span className="font-medium text-sm">Settings</span>
                        )}
                    </Link>

                    <Link
                        to="/admin"
                        onClick={isMobile ? onClose : undefined}
                        className={`
              flex items-center gap-3 px-3 py-2.5 rounded-xl text-dark-muted hover:text-white hover:bg-white/5 transition-all
              ${location.pathname === '/admin' ? 'bg-primary/10 text-white' : ''}
              ${isCollapsed && !isMobile ? 'justify-center' : ''}
            `}
                        title="Admin Dashboard"
                    >
                        <Shield size={20} className={location.pathname === '/admin' ? 'text-primary' : ''} />
                        {(!isCollapsed || isMobile) && (
                            <span className="font-medium text-sm">Admin</span>
                        )}
                    </Link>

                    <button
                        onClick={onLogout}
                        className={`
              flex items-center gap-3 px-3 py-2.5 rounded-xl text-loss hover:bg-loss/10 hover:shadow-glow-loss transition-all duration-200
              ${isCollapsed && !isMobile ? 'justify-center' : ''}
            `}
                        title="Sign Out"
                    >
                        <LogOut size={20} />
                        {(!isCollapsed || isMobile) && (
                            <span className="font-bold text-sm uppercase tracking-wide">Sign Out</span>
                        )}
                    </button>
                </div>
            </aside>
        </>
    )
}

export default Sidebar
