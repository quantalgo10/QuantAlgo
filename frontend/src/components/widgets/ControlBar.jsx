import React from 'react'
import { Play, Pause, RefreshCw, Activity } from 'lucide-react'
import { useTradingModeStore } from '../../stores/tradingModeStore'

const ControlBar = ({
  title,
  subtitle,
  isRunning = false,
  loading = false,
  onToggle,
  onRefresh,
  extraActions,
  statusBadges,
  showControls = true,
  showStartStop = true
}) => {
  // Get actual trading mode from global store
  const tradingMode = useTradingModeStore(state => state.mode)
  const isLiveMode = tradingMode === 'live'

  return (
    <div className="glass-panel rounded-xl p-6 relative overflow-hidden">
      {/* Decorative Glow */}
      <div className="absolute top-0 right-0 w-64 h-64 bg-primary/10 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />

      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-6 relative z-10">
        {/* Title Section */}
        <div>
          <h1 className="text-3xl font-bold flex items-center gap-3 tracking-tight">
            <span className="bg-clip-text text-transparent bg-gradient-to-r from-white to-white/70">
              {title}
            </span>

            {/* Trading Mode Badge */}
            <span className={`px-3 py-1 rounded-full text-xs font-bold border backdrop-blur-sm shadow-lg tracking-wider ${isLiveMode
              ? 'bg-loss/10 text-loss border-loss/20 shadow-glow-loss/20'
              : 'bg-primary/10 text-primary border-primary/20 shadow-glow-primary/20'
              }`}>
              {isLiveMode ? 'LIVE TRADING' : 'PAPER TRADING'}
            </span>

            {/* Running Indicator */}
            {showStartStop && isRunning && (
              <span className="flex items-center gap-2 px-3 py-1 rounded-full text-xs font-bold bg-profit/10 text-profit border border-profit/20 shadow-glow-profit/20 animate-pulse-slow">
                <span className="w-2 h-2 rounded-full bg-profit animate-pulse" />
                ACTIVE
              </span>
            )}
          </h1>

          <div className="flex items-center gap-2 mt-2 text-dark-muted font-medium">
            <Activity size={14} className="text-primary" />
            <p>{subtitle}</p>
          </div>

          {statusBadges && (
            <div className="mt-4 flex flex-wrap gap-3">
              {statusBadges}
            </div>
          )}
        </div>

        {/* Controls Section */}
        {showControls && (
          <div className="flex items-center gap-3 bg-dark-bg/50 p-2 rounded-xl border border-dark-border/50 backdrop-blur-sm">
            {showStartStop && (
              <>
                <button
                  onClick={onToggle}
                  disabled={loading}
                  className={`btn min-w-[140px] ${isRunning
                    ? 'bg-warning/10 text-warning hover:bg-warning/20 border border-warning/20 shadow-glow-warning/10'
                    : 'bg-profit/10 text-profit hover:bg-profit/20 border border-profit/20 shadow-glow-profit/10'
                    }`}
                >
                  {isRunning ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                  {isRunning ? 'Stop System' : 'Start System'}
                </button>

                <div className="w-px h-8 bg-dark-border/50 mx-1" />
              </>
            )}

            <button
              onClick={onRefresh}
              disabled={loading}
              className="btn bg-dark-surface hover:bg-dark-border text-dark-text border border-dark-border/50 w-10 h-10 p-0 flex items-center justify-center transition-transform hover:rotate-180"
              title="Refresh Data"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            </button>

            {extraActions}
          </div>
        )}
      </div>
    </div>
  )
}

export default ControlBar
