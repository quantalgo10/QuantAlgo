import { useCallback, useEffect, useMemo, useState } from 'react'
import { 
  TrendingUp, 
  TrendingDown,
  BarChart3, 
  PieChart,
  Calendar,
  Clock,
  Target,
  Trophy,
  AlertTriangle,
  RefreshCw,
  ArrowUpRight,
  ArrowDownRight,
  Minus
} from 'lucide-react'
import { 
  LineChart, 
  Line, 
  XAxis, 
  YAxis, 
  CartesianGrid, 
  Tooltip, 
  ResponsiveContainer,
  BarChart,
  Bar,
  PieChart as RechartsPie,
  Pie,
  Cell,
  Legend
} from 'recharts'
import { buildApiUrl } from '../utils/env'
import { formatCurrency } from '../utils/formatters'

// Glass Card Component
const GlassCard = ({ children, className = '' }) => (
  <div className={`glass-card p-5 relative overflow-hidden backdrop-blur-xl bg-dark-card/40 border border-white/5 ${className}`}>
    <div className="absolute top-0 right-0 w-32 h-32 bg-white/5 rounded-full blur-3xl -translate-y-1/2 translate-x-1/2 pointer-events-none" />
    <div className="relative z-10 h-full">{children}</div>
  </div>
)

// Stat Card
const StatCard = ({ icon: Icon, label, value, change, colorClass = 'text-white' }) => (
  <GlassCard>
    <div className="flex items-start justify-between">
      <div>
        <p className="text-xs text-dark-muted uppercase tracking-wider mb-1">{label}</p>
        <p className={`text-2xl font-bold ${colorClass}`}>{value}</p>
        {change !== undefined && (
          <p className={`text-xs mt-1 flex items-center gap-1 ${change >= 0 ? 'text-profit' : 'text-loss'}`}>
            {change >= 0 ? <ArrowUpRight size={12} /> : <ArrowDownRight size={12} />}
            {Math.abs(change).toFixed(1)}%
          </p>
        )}
      </div>
      <div className="p-2 rounded-xl bg-primary/10">
        <Icon size={20} className="text-primary" />
      </div>
    </div>
  </GlassCard>
)

// Chart Colors
const COLORS = {
  profit: '#00E676',
  loss: '#FF1744',
  primary: '#00D4FF',
  warning: '#FFB300',
  muted: '#6B7280'
}

const PIE_COLORS = ['#00D4FF', '#FF1744', '#00E676', '#FFB300', '#8B5CF6', '#EC4899']

const TradeAnalytics = () => {
  const [analytics, setAnalytics] = useState(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [days, setDays] = useState(30)

  const fetchAnalytics = useCallback(async () => {
    setLoading(true)
    try {
      const res = await fetch(buildApiUrl(`/api/analytics/trades?days=${days}`))
      if (!res.ok) throw new Error('Failed to fetch analytics')
      const data = await res.json()
      setAnalytics(data)
      setError(null)
    } catch (err) {
      console.error('Analytics fetch error:', err)
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [days])

  useEffect(() => {
    fetchAnalytics()
  }, [fetchAnalytics])

  // Prepare chart data
  const pnlCurveData = useMemo(() => {
    if (!analytics?.pnl_curve) return []
    return analytics.pnl_curve.map(p => ({
      time: p.time ? new Date(p.time).toLocaleDateString() : '',
      pnl: p.pnl
    }))
  }, [analytics])

  const hourlyData = useMemo(() => {
    if (!analytics?.pnl_by_hour) return []
    return Object.entries(analytics.pnl_by_hour)
      .sort((a, b) => a[0].localeCompare(b[0]))
      .map(([hour, pnl]) => ({
        hour,
        pnl,
        trades: analytics.trades_by_hour?.[hour] || 0
      }))
  }, [analytics])

  const instrumentData = useMemo(() => {
    if (!analytics?.pnl_by_instrument) return []
    return Object.entries(analytics.pnl_by_instrument)
      .map(([name, value]) => ({ name, value: Math.abs(value), pnl: value }))
      .sort((a, b) => b.value - a.value)
      .slice(0, 6)
  }, [analytics])

  const dailyData = useMemo(() => {
    if (!analytics?.pnl_by_day) return []
    return Object.entries(analytics.pnl_by_day)
      .sort((a, b) => a[0].localeCompare(b[0]))
      .slice(-14) // Last 14 days
      .map(([date, pnl]) => ({
        date: new Date(date).toLocaleDateString('en-US', { month: 'short', day: 'numeric' }),
        pnl
      }))
  }, [analytics])

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <RefreshCw className="w-8 h-8 animate-spin text-primary" />
      </div>
    )
  }

  return (
    <div className="p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between flex-wrap gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-xl bg-primary/10 border border-primary/20">
            <BarChart3 className="w-6 h-6 text-primary" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-white">Trade Analytics</h1>
            <p className="text-sm text-dark-muted">Comprehensive trading performance analysis</p>
          </div>
        </div>
        
        <div className="flex items-center gap-3">
          <select 
            value={days} 
            onChange={(e) => setDays(Number(e.target.value))}
            className="px-4 py-2 rounded-xl bg-dark-card border border-dark-border text-white focus:border-primary outline-none"
          >
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
            <option value={365}>Last year</option>
          </select>
          
          <button 
            onClick={fetchAnalytics}
            className="flex items-center gap-2 px-4 py-2 rounded-xl bg-white/5 hover:bg-white/10 text-dark-muted hover:text-white transition-all"
          >
            <RefreshCw size={16} />
            Refresh
          </button>
        </div>
      </div>

      {/* Key Stats */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4">
        <StatCard 
          icon={BarChart3}
          label="Total Trades"
          value={analytics?.total_trades || 0}
        />
        <StatCard 
          icon={Target}
          label="Win Rate"
          value={`${analytics?.win_rate || 0}%`}
          colorClass={analytics?.win_rate >= 50 ? 'text-profit' : 'text-loss'}
        />
        <StatCard 
          icon={analytics?.total_pnl >= 0 ? TrendingUp : TrendingDown}
          label="Total P&L"
          value={formatCurrency(analytics?.total_pnl || 0)}
          colorClass={analytics?.total_pnl >= 0 ? 'text-profit' : 'text-loss'}
        />
        <StatCard 
          icon={Trophy}
          label="Best Trade"
          value={formatCurrency(analytics?.best_trade || 0)}
          colorClass="text-profit"
        />
        <StatCard 
          icon={AlertTriangle}
          label="Worst Trade"
          value={formatCurrency(analytics?.worst_trade || 0)}
          colorClass="text-loss"
        />
        <StatCard 
          icon={Clock}
          label="Avg Hold Time"
          value={analytics?.avg_hold_time_minutes != null
            ? `${Math.round(analytics.avg_hold_time_minutes)}m`
            : '—'}
        />
      </div>

      {/* P&L Curve */}
      <GlassCard>
        <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
          <TrendingUp className="text-primary" size={20} />
          Cumulative P&L Curve
        </h3>
        
        {pnlCurveData.length > 0 ? (
          <ResponsiveContainer width="100%" height={300}>
            <LineChart data={pnlCurveData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#333" />
              <XAxis 
                dataKey="time" 
                stroke="#666"
                tick={{ fontSize: 11 }}
                interval="preserveStartEnd"
              />
              <YAxis 
                stroke="#666"
                tick={{ fontSize: 11 }}
                tickFormatter={(v) => `₹${(v/1000).toFixed(0)}k`}
              />
              <Tooltip 
                contentStyle={{ 
                  background: 'rgba(20,20,30,0.95)', 
                  border: '1px solid #333',
                  borderRadius: '8px'
                }}
                formatter={(value) => [formatCurrency(value), 'P&L']}
              />
              <Line 
                type="monotone" 
                dataKey="pnl" 
                stroke={COLORS.primary}
                strokeWidth={2}
                dot={false}
              />
            </LineChart>
          </ResponsiveContainer>
        ) : (
          <div className="text-center py-16 text-dark-muted">
            <BarChart3 className="w-12 h-12 mx-auto mb-2 opacity-30" />
            <p>No trade data available</p>
          </div>
        )}
      </GlassCard>

      {/* Charts Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Daily P&L */}
        <GlassCard>
          <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <Calendar className="text-primary" size={20} />
            Daily P&L (Last 14 Days)
          </h3>
          
          {dailyData.length > 0 ? (
            <ResponsiveContainer width="100%" height={250}>
              <BarChart data={dailyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#333" />
                <XAxis dataKey="date" stroke="#666" tick={{ fontSize: 10 }} />
                <YAxis stroke="#666" tick={{ fontSize: 10 }} />
                <Tooltip 
                  contentStyle={{ 
                    background: 'rgba(20,20,30,0.95)', 
                    border: '1px solid #333',
                    borderRadius: '8px'
                  }}
                  formatter={(value) => [formatCurrency(value), 'P&L']}
                />
                <Bar 
                  dataKey="pnl" 
                  fill={COLORS.primary}
                  radius={[4, 4, 0, 0]}
                >
                  {dailyData.map((entry, index) => (
                    <Cell key={index} fill={entry.pnl >= 0 ? COLORS.profit : COLORS.loss} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="text-center py-12 text-dark-muted">No data</div>
          )}
        </GlassCard>

        {/* Hourly Heatmap */}
        <GlassCard>
          <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <Clock className="text-primary" size={20} />
            P&L by Hour
          </h3>
          
          {hourlyData.length > 0 ? (
            <ResponsiveContainer width="100%" height={250}>
              <BarChart data={hourlyData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#333" />
                <XAxis dataKey="hour" stroke="#666" tick={{ fontSize: 10 }} />
                <YAxis stroke="#666" tick={{ fontSize: 10 }} />
                <Tooltip 
                  contentStyle={{ 
                    background: 'rgba(20,20,30,0.95)', 
                    border: '1px solid #333',
                    borderRadius: '8px'
                  }}
                  formatter={(value, name) => [
                    name === 'pnl' ? formatCurrency(value) : value,
                    name === 'pnl' ? 'P&L' : 'Trades'
                  ]}
                />
                <Bar 
                  dataKey="pnl" 
                  fill={COLORS.primary}
                  radius={[4, 4, 0, 0]}
                >
                  {hourlyData.map((entry, index) => (
                    <Cell key={index} fill={entry.pnl >= 0 ? COLORS.profit : COLORS.loss} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="text-center py-12 text-dark-muted">No data</div>
          )}
        </GlassCard>
      </div>

      {/* Instrument Breakdown & Stats */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Instrument Pie Chart */}
        <GlassCard>
          <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <PieChart className="text-primary" size={20} />
            P&L by Instrument
          </h3>
          
          {instrumentData.length > 0 ? (
            <ResponsiveContainer width="100%" height={250}>
              <RechartsPie>
                <Pie
                  data={instrumentData}
                  cx="50%"
                  cy="50%"
                  innerRadius={50}
                  outerRadius={80}
                  paddingAngle={2}
                  dataKey="value"
                  label={({ name, pnl }) => `${name}: ${pnl >= 0 ? '+' : ''}${Math.round(pnl)}`}
                  labelLine={false}
                >
                  {instrumentData.map((entry, index) => (
                    <Cell 
                      key={index} 
                      fill={entry.pnl >= 0 ? COLORS.profit : COLORS.loss}
                      opacity={0.8 - index * 0.1}
                    />
                  ))}
                </Pie>
                <Tooltip 
                  contentStyle={{ 
                    background: 'rgba(20,20,30,0.95)', 
                    border: '1px solid #333',
                    borderRadius: '8px'
                  }}
                  formatter={(value, name, props) => [formatCurrency(props.payload.pnl), 'P&L']}
                />
              </RechartsPie>
            </ResponsiveContainer>
          ) : (
            <div className="text-center py-12 text-dark-muted">No data</div>
          )}
        </GlassCard>

        {/* Performance Metrics */}
        <GlassCard className="lg:col-span-2">
          <h3 className="text-lg font-semibold text-white mb-4 flex items-center gap-2">
            <Target className="text-primary" size={20} />
            Performance Metrics
          </h3>
          
          <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Winning Trades</p>
              <p className="text-xl font-bold text-profit">{analytics?.winning_trades || 0}</p>
            </div>
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Losing Trades</p>
              <p className="text-xl font-bold text-loss">{analytics?.losing_trades || 0}</p>
            </div>
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Profit Factor</p>
              <p className={`text-xl font-bold ${analytics?.profit_factor >= 1 ? 'text-profit' : 'text-loss'}`}>
                {analytics?.profit_factor?.toFixed(2) || 'N/A'}
              </p>
            </div>
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Avg Win</p>
              <p className="text-xl font-bold text-profit">{formatCurrency(analytics?.avg_win || 0)}</p>
            </div>
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Avg Loss</p>
              <p className="text-xl font-bold text-loss">{formatCurrency(analytics?.avg_loss || 0)}</p>
            </div>
            <div className="p-4 rounded-xl bg-white/5">
              <p className="text-xs text-dark-muted mb-1">Max Drawdown</p>
              <p className="text-xl font-bold text-warning">{formatCurrency(analytics?.max_drawdown || 0)}</p>
            </div>
          </div>
        </GlassCard>
      </div>

      {/* Recent Trades */}
      <GlassCard>
        <h3 className="text-lg font-semibold text-white mb-4">Recent Trades</h3>
        
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-dark-muted border-b border-dark-border">
                <th className="text-left py-3 px-2">Symbol</th>
                <th className="text-left py-3 px-2">Side</th>
                <th className="text-right py-3 px-2">P&L</th>
                <th className="text-left py-3 px-2">Entry Time</th>
                <th className="text-left py-3 px-2">Exit Time</th>
                <th className="text-left py-3 px-2">Exit Reason</th>
              </tr>
            </thead>
            <tbody>
              {analytics?.recent_trades?.map((trade, idx) => (
                <tr key={idx} className="border-b border-dark-border/50 hover:bg-white/5">
                  <td className="py-3 px-2 font-medium text-white">{trade.symbol?.slice(0, 20)}</td>
                  <td className="py-3 px-2">
                    <span className={`px-2 py-1 rounded text-xs font-bold ${trade.side === 'BUY' ? 'bg-profit/20 text-profit' : 'bg-loss/20 text-loss'}`}>
                      {trade.side}
                    </span>
                  </td>
                  <td className={`py-3 px-2 text-right font-bold ${trade.pnl >= 0 ? 'text-profit' : 'text-loss'}`}>
                    {trade.pnl >= 0 ? '+' : ''}{formatCurrency(trade.pnl)}
                  </td>
                  <td className="py-3 px-2 text-dark-muted">
                    {trade.entry_time ? new Date(trade.entry_time).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) : '-'}
                  </td>
                  <td className="py-3 px-2 text-dark-muted">
                    {trade.exit_time ? new Date(trade.exit_time).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) : '-'}
                  </td>
                  <td className="py-3 px-2 text-dark-muted text-xs">
                    {trade.exit_reason || '-'}
                  </td>
                </tr>
              ))}
              {(!analytics?.recent_trades || analytics.recent_trades.length === 0) && (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-dark-muted">
                    No recent trades
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </GlassCard>
    </div>
  )
}

export default TradeAnalytics
