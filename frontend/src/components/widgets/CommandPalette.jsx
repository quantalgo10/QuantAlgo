import { useState, useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuth } from '../../contexts/AuthContext'
import {
    Search,
    LayoutDashboard,
    TrendingUp,
    Activity,
    BarChart3,
    Zap,
    Server,
    LineChart,
    LogOut,
    Settings,
    X
} from 'lucide-react'

const CommandPalette = () => {
    const [isOpen, setIsOpen] = useState(false)
    const [query, setQuery] = useState('')
    const [selectedIndex, setSelectedIndex] = useState(0)
    const inputRef = useRef(null)
    const navigate = useNavigate()
    const { logout } = useAuth()

    const commands = [
        { name: 'Dashboard', icon: LayoutDashboard, href: '/dashboard', section: 'Navigation' },
        { name: 'Live Trade', icon: Activity, href: '/live-trade', section: 'Navigation' },
        { name: 'Option Chain', icon: TrendingUp, href: '/option-chain', section: 'Navigation' },
        { name: 'Strategy', icon: LineChart, href: '/strategy', section: 'Navigation' },
        { name: 'Signals', icon: Zap, href: '/signals', section: 'Navigation' },
        { name: 'Performance', icon: BarChart3, href: '/performance', section: 'Navigation' },
        { name: 'System Health', icon: Server, href: '/system-health', section: 'Navigation' },
        { name: 'Settings', icon: Settings, href: '/settings', section: 'General' },
        { name: 'Logout', icon: LogOut, action: 'logout', section: 'General' },
    ]

    const filteredCommands = commands.filter((cmd) =>
        cmd.name.toLowerCase().includes(query.toLowerCase())
    )

    useEffect(() => {
        const handleKeyDown = (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
                e.preventDefault()
                setIsOpen((prev) => !prev)
            }
            if (e.key === 'Escape') {
                setIsOpen(false)
            }
        }

        window.addEventListener('keydown', handleKeyDown)
        return () => window.removeEventListener('keydown', handleKeyDown)
    }, [])

    useEffect(() => {
        if (isOpen) {
            setTimeout(() => inputRef.current?.focus(), 50)
            setQuery('')
            setSelectedIndex(0)
        }
    }, [isOpen])

    const handleSelect = (index) => {
        const cmd = filteredCommands[index]
        if (!cmd) return

        setIsOpen(false)
        if (cmd.action === 'logout') {
            logout()
            navigate('/login', { replace: true })
        } else if (cmd.href) {
            navigate(cmd.href)
        }
    }

    const handleNavigation = (e) => {
        if (e.key === 'ArrowDown') {
            e.preventDefault()
            setSelectedIndex((prev) => (prev + 1) % filteredCommands.length)
        } else if (e.key === 'ArrowUp') {
            e.preventDefault()
            setSelectedIndex((prev) => (prev - 1 + filteredCommands.length) % filteredCommands.length)
        } else if (e.key === 'Enter') {
            e.preventDefault()
            handleSelect(selectedIndex)
        }
    }

    if (!isOpen) return null

    return (
        <div className="fixed inset-0 z-[100] flex items-start justify-center pt-[20vh] px-4">
            {/* Backdrop */}
            <div
                className="fixed inset-0 bg-black/60 backdrop-blur-sm transition-opacity"
                onClick={() => setIsOpen(false)}
            />

            {/* Modal */}
            <div className="w-full max-w-lg bg-dark-card border border-dark-border rounded-xl shadow-2xl relative overflow-hidden animate-in fade-in zoom-in-95 duration-200">
                <div className="flex items-center border-b border-dark-border px-4 py-3 gap-3">
                    <Search className="w-5 h-5 text-dark-muted" />
                    <input
                        ref={inputRef}
                        type="text"
                        className="flex-1 bg-transparent text-white placeholder-dark-muted focus:outline-none text-base"
                        placeholder="Type a command or search..."
                        value={query}
                        onChange={(e) => {
                            setQuery(e.target.value)
                            setSelectedIndex(0)
                        }}
                        onKeyDown={handleNavigation}
                    />
                    <button onClick={() => setIsOpen(false)} className="p-1 rounded hover:bg-white/10 text-dark-muted">
                        <X className="w-4 h-4" />
                    </button>
                </div>

                <div className="max-h-[300px] overflow-y-auto p-2">
                    {filteredCommands.length === 0 ? (
                        <div className="p-4 text-center text-sm text-dark-muted">
                            No results found.
                        </div>
                    ) : (
                        <div className="space-y-1">
                            {filteredCommands.map((cmd, idx) => {
                                const Icon = cmd.icon
                                const isActive = idx === selectedIndex
                                return (
                                    <button
                                        key={cmd.name}
                                        onClick={() => handleSelect(idx)}
                                        onMouseEnter={() => setSelectedIndex(idx)}
                                        className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm transition-colors ${isActive
                                            ? 'bg-primary/10 text-white shadow-glow-primary'
                                            : 'text-dark-muted hover:text-white'
                                            }`}
                                    >
                                        <Icon size={16} className={isActive ? 'text-primary' : ''} />
                                        <span className="flex-1 text-left font-medium">{cmd.name}</span>
                                        {isActive && (
                                            <span className="text-[10px] uppercase tracking-wider opacity-50">Jump to</span>
                                        )}
                                    </button>
                                )
                            })}
                        </div>
                    )}
                </div>

                <div className="px-4 py-2 bg-dark-surface/50 border-t border-dark-border flex justify-between items-center text-[10px] text-dark-muted">
                    <div className="flex gap-2">
                        <span>↑↓ to navigate</span>
                        <span>↵ to select</span>
                    </div>
                    <span>esc to close</span>
                </div>
            </div>
        </div>
    )
}

export default CommandPalette
