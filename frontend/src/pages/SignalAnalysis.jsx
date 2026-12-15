import React, { useEffect, useState } from 'react'
import { buildApiUrl } from '../utils/env'
import { Activity, CheckCircle, XCircle, Clock, TrendingUp, Filter, RefreshCw, ChevronDown, ChevronRight } from 'lucide-react'
import toast from 'react-hot-toast'

const SignalAnalysis = () => {
  const [journeys, setJourneys] = useState([])
  const [blockingStats, setBlockingStats] = useState(null)
  const [summary, setSummary] = useState(null)
  const [filterHealth, setFilterHealth] = useState(null)
  const [loading, setLoading] = useState(true)
  const [autoRefresh, setAutoRefresh] = useState(true)
  const [expandedRows, setExpandedRows] = useState({}) // Track expanded rows

  // Toggle row expansion
  const toggleRowExpansion = (journeyId) => {
    setExpandedRows(prev => ({
      ...prev,
      [journeyId]: !prev[journeyId]
    }))
  }

  const fetchData = async () => {
    try {
      const [journeysRes, statsRes, healthRes] = await Promise.all([
        fetch(buildApiUrl('/api/signals/journey?limit=50')),
        fetch(buildApiUrl('/api/signals/blocking-stats')),
        fetch(buildApiUrl('/api/signals/filter-health'))
      ])

      const journeysData = await journeysRes.json()
      const statsData = await statsRes.json()
      const healthData = await healthRes.json()

      if (journeysData.success) {
        setJourneys(journeysData.journeys)
      }

      if (statsData.success) {
        setBlockingStats(statsData.blocking_stats)
        setSummary(statsData.summary)
      }

      if (healthData.success) {
        setFilterHealth(healthData.health)
      }

      setLoading(false)
    } catch (error) {
      console.error('Failed to fetch signal data:', error)
      toast.error('Failed to load signal analysis')
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchData()

    if (autoRefresh) {
      const interval = setInterval(fetchData, 10000) // Refresh every 10s
      return () => clearInterval(interval)
    }
  }, [autoRefresh])

  const getStatusIcon = (status) => {
    switch (status) {
      case 'executed':
        return <CheckCircle className="w-5 h-5 text-success" />
      case 'blocked':
        return <XCircle className="w-5 h-5 text-danger" />
      case 'ignored':
        return <Clock className="w-5 h-5 text-dark-muted" />
      default:
        return <Activity className="w-5 h-5 text-primary" />
    }
  }

  const getStatusBadge = (status) => {
    const styles = {
      executed: 'bg-success/10 text-success border-success/20',
      blocked: 'bg-danger/10 text-danger border-danger/20',
      ignored: 'bg-dark-muted/10 text-dark-muted border-dark-muted/20',
      pending: 'bg-warning/10 text-warning border-warning/20'
    }

    return (
      <span className={`px-2 py-1 rounded-md text-xs font-medium border ${styles[status] || styles.pending}`}>
        {status.toUpperCase()}
      </span>
    )
  }

  const formatTime = (timestamp) => {
    try {
      const date = new Date(timestamp)
      return date.toLocaleTimeString('en-IN', {
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        timeZone: 'Asia/Kolkata',
      })
    } catch {
      return timestamp
    }
  }

  const formatDuration = (ms) => {
    if (!ms) return '--'
    if (ms < 1000) return `${Math.round(ms)}ms`
    return `${(ms / 1000).toFixed(1)}s`
  }

  if (loading) {
    return (
      <div className="flex items-center justify-center h-96">
        <div className="flex items-center gap-3 text-dark-muted">
          <RefreshCw className="w-6 h-6 animate-spin" />
          <span>Loading signal analysis...</span>
        </div>
      </div>
    )
  }

  return (
    <div className="space-y-6 p-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-dark-text flex items-center gap-3">
            <Activity className="w-8 h-8 text-primary" />
            Signal Analysis Dashboard
          </h1>
          <p className="text-dark-muted mt-1">Complete visibility into signal execution pipeline</p>
        </div>
        <button
          onClick={fetchData}
          className="flex items-center gap-2 px-4 py-2 bg-dark-card border border-dark-border rounded-lg hover:bg-dark-hover transition-colors"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Summary Stats */}
      {summary && (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <div className="bg-dark-card border border-dark-border rounded-xl p-6">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-dark-muted text-sm">Signals Generated</p>
                <p className="text-3xl font-bold text-dark-text mt-1">{summary.signals_generated}</p>
              </div>
              <Activity className="w-10 h-10 text-primary opacity-20" />
            </div>
          </div>

          <div className="bg-dark-card border border-dark-border rounded-xl p-6">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-dark-muted text-sm">Trades Executed</p>
                <p className="text-3xl font-bold text-success mt-1">{summary.trades_executed}</p>
                <p className="text-xs text-dark-muted mt-1">Success: {summary.success_rate}%</p>
              </div>
              <CheckCircle className="w-10 h-10 text-success opacity-20" />
            </div>
          </div>

          <div className="bg-dark-card border border-dark-border rounded-xl p-6">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-dark-muted text-sm">Signals Blocked</p>
                <p className="text-3xl font-bold text-danger mt-1">{summary.signals_blocked}</p>
                <p className="text-xs text-dark-muted mt-1">Block Rate: {summary.block_rate}%</p>
              </div>
              <XCircle className="w-10 h-10 text-danger opacity-20" />
            </div>
          </div>

          <div className="bg-dark-card border border-dark-border rounded-xl p-6">
            <div className="flex items-center justify-between">
              <div>
                <p className="text-dark-muted text-sm">Signals Ignored</p>
                <p className="text-3xl font-bold text-dark-muted mt-1">{summary.signals_ignored}</p>
              </div>
              <Clock className="w-10 h-10 text-dark-muted opacity-20" />
            </div>
          </div>
        </div>
      )}

      {/* Blocking Breakdown */}
      {blockingStats && blockingStats.breakdown && Object.keys(blockingStats.breakdown).length > 0 && (
        <div className="bg-dark-card border border-dark-border rounded-xl p-6">
          <h2 className="text-lg font-semibold text-dark-text mb-4 flex items-center gap-2">
            <Filter className="w-5 h-5 text-warning" />
            Blocking Breakdown
          </h2>
          <div className="space-y-3">
            {Object.entries(blockingStats.breakdown)
              .sort((a, b) => b[1].count - a[1].count)
              .map(([filterName, data]) => (
                <div key={filterName} className="flex items-center gap-4">
                  <div className="flex-1">
                    <div className="flex items-center justify-between mb-1">
                      <span className="text-dark-text font-medium">{filterName}</span>
                      <span className="text-dark-muted text-sm">{data.count} blocks ({data.percentage}%)</span>
                    </div>
                    <div className="w-full bg-dark-bg rounded-full h-2">
                      <div
                        className="bg-warning h-2 rounded-full transition-all"
                        style={{ width: `${data.percentage}%` }}
                      />
                    </div>
                  </div>
                </div>
              ))}
          </div>
        </div>
      )}

      {/* Filter Health */}
      {filterHealth && filterHealth.filters && (
        <div className="bg-dark-card border border-dark-border rounded-xl p-6">
          <h2 className="text-lg font-semibold text-dark-text mb-4 flex items-center gap-2">
            <TrendingUp className="w-5 h-5 text-primary" />
            Filter Health Status
          </h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filterHealth.filters.map((filter, idx) => (
              <div
                key={idx}
                className="bg-dark-bg border border-dark-border rounded-lg p-4"
              >
                <div className="flex items-center justify-between mb-2">
                  <span className="font-medium text-dark-text">{filter.name}</span>
                  <span className={`text-xs px-2 py-1 rounded ${
                    filter.status === 'active' ? 'bg-profit/10 text-profit' :
                    filter.status === 'disabled' ? 'bg-loss/10 text-loss' :
                    'bg-warning/10 text-warning'
                  }`}>
                    {filter.status}
                  </span>
                </div>
                {filter.details && (
                  <div className="text-xs text-dark-muted space-y-1">
                    {Object.entries(filter.details).map(([key, value]) => (
                      <div key={key} className="flex justify-between">
                        <span>{key}:</span>
                        <span className="font-mono">{String(value)}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Signal Journey Feed */}
      <div className="bg-dark-card border border-dark-border rounded-xl p-6">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-lg font-semibold text-dark-text flex items-center gap-2">
            <Activity className="w-5 h-5 text-primary" />
            Signal Journey Feed
          </h2>
          <label className="flex items-center gap-2 text-sm text-dark-muted">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="rounded"
            />
            Auto-refresh (10s)
          </label>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-dark-border">
              <tr>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm w-8"></th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Time</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Signal</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Score</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Status</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Duration</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Filters</th>
                <th className="text-left py-3 px-4 text-dark-muted font-medium text-sm">Reason</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-dark-border">
              {journeys.length === 0 ? (
                <tr>
                  <td colSpan="8" className="py-8 text-center text-dark-muted">
                    No signal data available yet
                  </td>
                </tr>
              ) : (
                journeys.map((journey) => {
                  const isExpanded = expandedRows[journey.journey_id]
                  const dualBuyFilter = (journey.filters || []).find((f) =>
                    typeof f.filter_name === 'string' &&
                    (f.filter_name === 'Dual-BUY Arbitration' || f.filter_name.includes('Dual-BUY'))
                  )
                  const dualCtx = dualBuyFilter?.context || {}
                  return (
                  <React.Fragment key={journey.journey_id}>
                    {/* Main Row */}
                    <tr 
                      className="hover:bg-dark-hover transition-colors cursor-pointer"
                      onClick={() => toggleRowExpansion(journey.journey_id)}
                    >
                      <td className="py-3 px-4 text-dark-muted">
                        {isExpanded ? (
                          <ChevronDown className="w-4 h-4" />
                        ) : (
                          <ChevronRight className="w-4 h-4" />
                        )}
                      </td>
                      <td className="py-3 px-4 text-dark-muted text-sm font-mono">
                        {formatTime(journey.timestamp)}
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex flex-col">
                          <span className="text-dark-text font-medium">{journey.symbol}</span>
                          <span className="text-xs text-dark-muted">
                            {journey.option_type} {journey.action}
                          </span>
                          {dualBuyFilter && (
                            <span className="mt-1 inline-flex w-fit text-[10px] px-1.5 py-0.5 rounded bg-amber-400/15 text-amber-400 border border-amber-400/30 font-medium">
                              Dual-BUY
                              {dualCtx.winner != null ? ` · ${dualCtx.winner}` : ''}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-4">
                        <span className={`font-mono text-sm ${
                          journey.score > 0.6 ? 'text-profit' :
                          journey.score > 0.5 ? 'text-warning' :
                          'text-dark-muted'
                        }`}>
                          {journey.score != null ? Number(journey.score).toFixed(3) : '—'}
                        </span>
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-2">
                          {getStatusIcon(journey.status)}
                          {getStatusBadge(journey.status)}
                        </div>
                      </td>
                      <td className="py-3 px-4 text-dark-muted text-sm font-mono">
                        {formatDuration(journey.execution_time_ms)}
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex flex-wrap gap-1">
                          {journey.filters
                            .filter((f) => f.result === 'passed' || f.result === 'blocked')
                            .map((filter, idx) => (
                            <span
                              key={idx}
                              className={`text-xs px-2 py-1 rounded font-medium ${
                                filter.result === 'passed' ? 'bg-profit/20 text-profit border border-profit/30' :
                                'bg-loss/20 text-loss border border-loss/30'
                              }`}
                              title={filter.reason || filter.filter_name}
                            >
                              {filter.result === 'passed' ? '✓ ' : '✗ '}
                              {filter.filter_name}
                            </span>
                          ))}
                        </div>
                      </td>
                      <td className="py-3 px-4 text-dark-muted text-sm max-w-xs truncate">
                        {journey.final_reason || '--'}
                      </td>
                    </tr>
                    
                    {/* Expanded Filter Details Row */}
                    {isExpanded && (
                      <tr key={`${journey.journey_id}-details`} className="bg-dark-hover/50">
                        <td colSpan="8" className="py-4 px-6">
                          <div className="ml-8 space-y-2">
                            {dualBuyFilter && (
                              <div className="mb-4 p-4 rounded-xl border border-amber-400/40 bg-amber-400/10">
                                <div className="text-xs font-semibold text-amber-400 uppercase tracking-wide mb-2">
                                  Dual-BUY Arbitration
                                  {dualBuyFilter.result && (
                                    <span className={`ml-2 normal-case tracking-normal text-[10px] px-1.5 py-0.5 rounded ${
                                      dualBuyFilter.result === 'passed' ? 'bg-profit/20 text-profit' :
                                      dualBuyFilter.result === 'blocked' ? 'bg-loss/20 text-loss' :
                                      'bg-dark-muted/20 text-dark-muted'
                                    }`}>
                                      {dualBuyFilter.result}
                                    </span>
                                  )}
                                </div>
                                {(dualBuyFilter.reason || dualCtx.reason) && (
                                  <p className="text-sm text-dark-text mb-3">
                                    {dualBuyFilter.reason || dualCtx.reason}
                                  </p>
                                )}
                                <div className="flex flex-wrap gap-2">
                                  {['my_eq', 'opp_eq', 'winner', 'reason']
                                    .filter((k) => dualCtx[k] != null && k !== 'reason')
                                    .concat(
                                      Object.keys(dualCtx).filter(
                                        (k) => !['my_eq', 'opp_eq', 'winner', 'reason'].includes(k)
                                      )
                                    )
                                    .map((key) => {
                                      const value = dualCtx[key]
                                      return (
                                        <span
                                          key={key}
                                          className="text-xs px-2 py-1 bg-dark-surface rounded border border-amber-400/30"
                                        >
                                          <span className="text-dark-muted">{key}:</span>{' '}
                                          <span className="text-amber-300 font-mono">
                                            {typeof value === 'number'
                                              ? (value.toFixed?.(3) ?? value)
                                              : String(value)}
                                          </span>
                                        </span>
                                      )
                                    })}
                                </div>
                              </div>
                            )}
                            <div className="text-xs font-semibold text-dark-muted uppercase tracking-wide mb-3">
                              Filter Details
                            </div>
                            {journey.filters.map((filter, idx) => (
                              <div 
                                key={idx}
                                className={`flex items-start gap-3 p-3 rounded-lg border ${
                                  filter.result === 'passed' 
                                    ? 'bg-profit/5 border-profit/20' 
                                    : filter.result === 'blocked'
                                    ? 'bg-loss/5 border-loss/20'
                                    : 'bg-dark-surface border-dark-border'
                                }`}
                              >
                                {/* Status Icon */}
                                <div className={`mt-0.5 ${
                                  filter.result === 'passed' ? 'text-profit' :
                                  filter.result === 'blocked' ? 'text-loss' :
                                  'text-dark-muted'
                                }`}>
                                  {filter.result === 'passed' ? (
                                    <CheckCircle className="w-4 h-4" />
                                  ) : filter.result === 'blocked' ? (
                                    <XCircle className="w-4 h-4" />
                                  ) : (
                                    <Clock className="w-4 h-4" />
                                  )}
                                </div>
                                
                                {/* Filter Info */}
                                <div className="flex-1 min-w-0">
                                  <div className="flex items-center gap-2 mb-1">
                                    <span className={`font-medium text-sm ${
                                      filter.result === 'passed' ? 'text-profit' :
                                      filter.result === 'blocked' ? 'text-loss' :
                                      'text-dark-muted'
                                    }`}>
                                      {filter.filter_name}
                                    </span>
                                    <span className={`text-xs px-1.5 py-0.5 rounded ${
                                      filter.result === 'passed' ? 'bg-profit/20 text-profit' :
                                      filter.result === 'blocked' ? 'bg-loss/20 text-loss' :
                                      'bg-dark-muted/20 text-dark-muted'
                                    }`}>
                                      {filter.result?.toUpperCase()}
                                    </span>
                                  </div>
                                  
                                  {/* Reason */}
                                  {filter.reason && (
                                    <div className="text-sm text-dark-text mb-1">
                                      {filter.reason}
                                    </div>
                                  )}
                                  
                                  {/* Context Details */}
                                  {filter.context && Object.keys(filter.context).length > 0 && (
                                    <div className="flex flex-wrap gap-2 mt-2">
                                      {Object.entries(filter.context).map(([key, value]) => (
                                        <span 
                                          key={key}
                                          className="text-xs px-2 py-1 bg-dark-surface rounded border border-dark-border"
                                        >
                                          <span className="text-dark-muted">{key}:</span>{' '}
                                          <span className="text-dark-text font-mono">
                                            {typeof value === 'number' ? value.toFixed?.(3) || value : String(value)}
                                          </span>
                                        </span>
                                      ))}
                                    </div>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>
                        </td>
                      </tr>
                    )}
                  </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}

export default SignalAnalysis
