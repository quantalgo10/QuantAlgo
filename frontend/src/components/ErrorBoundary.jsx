import { Component } from 'react'
import { AlertTriangle, RefreshCw, Home } from 'lucide-react'
import { isChunkLoadError, CHUNK_RELOAD_KEY } from '../utils/lazyWithReload'

/**
 * App-level Error Boundary — catches render errors and shows recovery UI
 * instead of a white screen. resetKey (e.g. pathname) clears sticky errors on nav.
 * Chunk/deploy 404s auto-reload once so users are not stuck on stale hashes.
 */
class ErrorBoundary extends Component {
  constructor(props) {
    super(props)
    this.state = {
      hasError: false,
      error: null,
      errorInfo: null
    }
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error }
  }

  componentDidUpdate(prevProps) {
    if (this.state.hasError && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ hasError: false, error: null, errorInfo: null })
    }
  }

  componentDidCatch(error, errorInfo) {
    console.error('🔴 ErrorBoundary caught an error:', error, errorInfo)
    this.setState({ errorInfo })

    if (typeof window !== 'undefined' && isChunkLoadError(error)) {
      try {
        const already = sessionStorage.getItem(CHUNK_RELOAD_KEY)
        if (!already) {
          sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()))
          window.location.reload()
        }
      } catch {
        /* ignore */
      }
    }
  }

  handleReload = () => {
    window.location.reload()
  }

  handleGoHome = () => {
    window.location.href = '/welcome'
  }

  handleReset = () => {
    this.setState({ hasError: false, error: null, errorInfo: null })
  }

  render() {
    if (this.state.hasError) {
      const message =
        this.state.error?.message ||
        (typeof this.state.error === 'string' ? this.state.error : null) ||
        this.state.error?.toString?.() ||
        'Unknown render error'

      return (
        <div className="min-h-screen bg-dark-bg flex items-center justify-center p-4">
          <div className="max-w-lg w-full bg-dark-card border border-dark-border rounded-2xl p-8 text-center">
            <div className="mx-auto w-16 h-16 bg-loss/20 rounded-full flex items-center justify-center mb-6">
              <AlertTriangle className="w-8 h-8 text-loss" />
            </div>

            <h1 className="text-2xl font-bold text-white mb-2">
              Something went wrong
            </h1>

            <p className="text-dark-muted mb-3">
              An unexpected error occurred. Your data is safe — try again or refresh.
            </p>

            {/* Always show the real message (not buried under a collapsed stack) */}
            <div className="mb-6 p-3 bg-dark-bg rounded-lg text-left border border-loss/20">
              <p className="text-sm text-loss font-mono break-words">{message}</p>
            </div>

            {import.meta.env.DEV && this.state.errorInfo?.componentStack && (
              <details className="mb-6 text-left">
                <summary className="text-sm text-dark-muted cursor-pointer hover:text-white">
                  Show component stack (dev only)
                </summary>
                <div className="mt-2 p-3 bg-dark-bg rounded-lg overflow-auto max-h-56">
                  <pre className="text-xs text-loss whitespace-pre-wrap">
                    {this.state.errorInfo.componentStack}
                  </pre>
                </div>
              </details>
            )}

            <div className="flex gap-3">
              <button
                onClick={this.handleGoHome}
                className="flex-1 flex items-center justify-center gap-2 py-3 px-4 rounded-xl bg-dark-surface border border-dark-border text-gray-300 font-medium hover:bg-dark-border transition-colors"
              >
                <Home className="w-4 h-4" />
                Go Home
              </button>
              <button
                onClick={this.handleReset}
                className="flex-1 flex items-center justify-center gap-2 py-3 px-4 rounded-xl bg-dark-surface border border-dark-border text-gray-300 font-medium hover:bg-dark-border transition-colors"
              >
                Try Again
              </button>
              <button
                onClick={this.handleReload}
                className="flex-1 flex items-center justify-center gap-2 py-3 px-4 rounded-xl bg-primary text-primary-foreground font-medium hover:bg-primary-dark transition-colors"
              >
                <RefreshCw className="w-4 h-4" />
                Refresh
              </button>
            </div>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}

export default ErrorBoundary
