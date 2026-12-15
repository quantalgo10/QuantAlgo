import { Component, useEffect, useState } from 'react'
import { XCircle, AlertTriangle, ExternalLink, X, Settings } from 'lucide-react'
import { Link } from 'react-router-dom'
import { buildApiUrl } from '../utils/env'
import { safeFixed } from '../utils/formatters'

/** Isolate alert widget failures so they never blank /signals or the shell. */
class AlertErrorBoundary extends Component {
  state = { hasError: false }

  static getDerivedStateFromError() {
    return { hasError: true }
  }

  componentDidCatch(error) {
    console.error('FloatingBlockAlert suppressed:', error)
  }

  render() {
    if (this.state.hasError) return null
    return this.props.children
  }
}

const FloatingBlockAlertInner = () => {
  const [blockedSignals, setBlockedSignals] = useState([])
  const [dismissed, setDismissed] = useState(new Set())

  const fetchRecentBlocks = async () => {
    try {
      const response = await fetch(buildApiUrl('/api/signals/recent-blocks?limit=5'))
      const data = await response.json().catch(() => null)
      if (!data?.success || !Array.isArray(data.blocked_signals)) return

      const twoMinutesAgo = Date.now() - 2 * 60 * 1000
      const recentBlocks = data.blocked_signals.filter((signal) => {
        const ts = Date.parse(signal?.timestamp)
        return Number.isFinite(ts) && ts > twoMinutesAgo
      })
      setBlockedSignals(recentBlocks)
    } catch (error) {
      console.error('Failed to fetch blocked signals:', error)
    }
  }

  useEffect(() => {
    fetchRecentBlocks()
    const interval = setInterval(fetchRecentBlocks, 5000)
    return () => clearInterval(interval)
  }, [])

  const handleDismiss = (timestamp) => {
    setDismissed((prev) => new Set([...prev, timestamp]))
  }

  const visibleBlocks = blockedSignals.filter(
    (signal) => signal?.timestamp != null && !dismissed.has(signal.timestamp)
  )

  if (visibleBlocks.length === 0) return null

  return (
    <div className="fixed top-20 right-6 z-50 space-y-3 max-w-md">
      {visibleBlocks.map((signal) => {
        const scoreNum = Number(signal?.score)
        const scoreLabel = Number.isFinite(scoreNum) ? safeFixed(scoreNum, 3, null) : null
        const key = String(signal.timestamp)

        return (
          <div
            key={key}
            className="bg-dark-card border border-danger/30 rounded-lg shadow-lg p-4 animate-slide-in-right"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-start gap-3 flex-1">
                <div className="flex-shrink-0 mt-1">
                  <XCircle className="w-5 h-5 text-danger" />
                </div>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 mb-1">
                    <h4 className="font-semibold text-dark-text">Signal Blocked!</h4>
                    <span className="text-xs text-dark-muted font-mono">
                      {(() => {
                        const ts = Date.parse(signal.timestamp)
                        if (!Number.isFinite(ts)) return '--'
                        return new Date(ts).toLocaleTimeString('en-IN', {
                          hour: '2-digit',
                          minute: '2-digit',
                          second: '2-digit',
                        })
                      })()}
                    </span>
                  </div>

                  <div className="space-y-1 text-sm">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="text-dark-muted">Signal:</span>
                      <span className="font-medium text-dark-text">
                        {signal.symbol || '—'} {signal.option_type || ''} {signal.action || ''}
                      </span>
                      {scoreLabel != null && (
                        <span
                          className={`font-mono text-xs ${
                            scoreNum > 0.6 ? 'text-success' : 'text-warning'
                          }`}
                        >
                          ({scoreLabel})
                        </span>
                      )}
                    </div>

                    <div className="flex items-start gap-2">
                      <AlertTriangle className="w-4 h-4 text-warning flex-shrink-0 mt-0.5" />
                      <div className="flex-1">
                        <span className="text-dark-muted">Reason:</span>
                        <p className="text-warning font-medium">
                          {signal.blocking_filter || 'Blocked'}
                        </p>
                        {signal.reason && (
                          <p className="text-dark-muted text-xs mt-1">{String(signal.reason)}</p>
                        )}
                        {signal.context && typeof signal.context === 'object' && (
                          <div className="text-xs text-dark-muted mt-1 font-mono">
                            {Object.entries(signal.context).map(([ctxKey, value]) => (
                              <span key={ctxKey} className="mr-3">
                                {ctxKey}: {JSON.stringify(value)}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 mt-3">
                    {signal.blocking_filter === 'Profit Bias Filter' && (
                      <Link
                        to="/settings"
                        className="text-xs flex items-center gap-1 px-2 py-1 bg-primary/10 text-primary border border-primary/20 rounded hover:bg-primary/20 transition-colors"
                      >
                        <Settings className="w-3 h-3" />
                        Disable Filter
                      </Link>
                    )}
                    <Link
                      to="/signal-analysis"
                      className="text-xs flex items-center gap-1 px-2 py-1 bg-dark-bg border border-dark-border rounded hover:bg-dark-hover transition-colors text-dark-text"
                    >
                      <ExternalLink className="w-3 h-3" />
                      View Details
                    </Link>
                  </div>
                </div>
              </div>

              <button
                onClick={() => handleDismiss(signal.timestamp)}
                className="flex-shrink-0 text-dark-muted hover:text-dark-text transition-colors"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          </div>
        )
      })}
    </div>
  )
}

const FloatingBlockAlert = () => (
  <AlertErrorBoundary>
    <FloatingBlockAlertInner />
  </AlertErrorBoundary>
)

export default FloatingBlockAlert
