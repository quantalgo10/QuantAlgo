import { useState, useEffect, useCallback } from 'react';
import { 
    Activity, 
    TrendingUp, 
    AlertTriangle, 
    CheckCircle,
    XCircle,
    Clock,
    Zap,
    Server,
    Cpu,
    HardDrive,
    Database,
    Wifi,
    RefreshCw,
    TrendingDown,
    Hash,
    AlertOctagon,
    Lightbulb,
    ExternalLink
} from 'lucide-react';
import { 
    LineChart, 
    Line, 
    BarChart,
    Bar,
    XAxis, 
    YAxis, 
    CartesianGrid, 
    Tooltip, 
    Legend,
    ResponsiveContainer 
} from 'recharts';
import { buildApiUrl } from '../utils/env';
import AnalyticsDetails from './AnalyticsDetails';

const OpsDashboard = () => {
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [systemHealth, setSystemHealth] = useState(null);
    const [tradingMetrics, setTradingMetrics] = useState(null);
    const [performanceMetrics, setPerformanceMetrics] = useState(null);
    const [errorTrends, setErrorTrends] = useState([]);
    const [topErrors, setTopErrors] = useState([]);
    const [analytics, setAnalytics] = useState(null);
    const [selectedPattern, setSelectedPattern] = useState(null);
    const [latencyTrends, setLatencyTrends] = useState([]);
    const [successTrends, setSuccessTrends] = useState([]);
    const [pnlTrends, setPnlTrends] = useState([]);
    const [showAnalyticsDetails, setShowAnalyticsDetails] = useState(false);

    const fetchAllData = useCallback(async () => {
        try {
            setRefreshing(true);
            
            const response = await fetch(buildApiUrl('/api/ops/dashboard'));
            const result = await response.json();

            if (result.success) {
                const data = result.data;
                setSystemHealth(data.system_health);
                setTradingMetrics(data.trading_metrics);
                setPerformanceMetrics(data.performance_metrics);
                setErrorTrends(data.error_trends);
                setTopErrors(data.top_error_sources);
                setAnalytics(data.analytics);
                
                // Snapshot-only series (no synthetic Math.random trends)
                buildSnapshotTrendSeries(data);
            }
        } catch (err) {
            console.error('Failed to fetch dashboard data:', err);
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, []);
    
    const buildSnapshotTrendSeries = (data) => {
        const hours = (data.error_trends || []).map((item) => item.hour);
        if (!hours.length) {
            setLatencyTrends([]);
            setSuccessTrends([]);
            setPnlTrends([]);
            return;
        }
        const redis = Number(data.system_health?.redis_latency_ms ?? 0);
        const db = Number(data.system_health?.db_query_time_ms ?? 0);
        const successRate = Number(data.system_health?.order_success_rate ?? 0);
        const todayPnl = Number(data.trading_metrics?.today_pnl ?? 0);
        const mtmPnl = Number(data.trading_metrics?.mtm_pnl ?? 0);
        // Flat measured snapshot repeated across known hours — not fabricated history
        setLatencyTrends(hours.map((hour) => ({
            hour,
            redis_latency: redis,
            db_latency: db,
        })));
        setSuccessTrends(hours.map((hour) => ({
            hour,
            success_rate: successRate,
        })));
        setPnlTrends(hours.map((hour) => ({
            hour,
            pnl: todayPnl,
            mtm: mtmPnl,
        })));
    };

    useEffect(() => {
        fetchAllData();
        const interval = setInterval(fetchAllData, 30000); // Refresh every 30s
        return () => clearInterval(interval);
    }, [fetchAllData]);

    const getStatusColor = (status) => {
        switch (status) {
            case 'operational':
            case 'good':
                return 'text-green-400';
            case 'degraded':
            case 'warning':
                return 'text-yellow-400';
            case 'critical':
                return 'text-red-400';
            default:
                return 'text-gray-400';
        }
    };

    const getStatusIcon = (status) => {
        switch (status) {
            case 'operational':
            case 'good':
                return <CheckCircle className="text-green-400" size={20} />;
            case 'degraded':
            case 'warning':
                return <AlertTriangle className="text-yellow-400" size={20} />;
            case 'critical':
                return <XCircle className="text-red-400" size={20} />;
            default:
                return <Activity className="text-gray-400" size={20} />;
        }
    };

    const formatCurrency = (value) => {
        return new Intl.NumberFormat('en-IN', {
            style: 'currency',
            currency: 'INR',
            maximumFractionDigits: 0
        }).format(value);
    };

    const formatPercent = (value) => {
        return `${(value * 100).toFixed(2)}%`;
    };

    if (loading) {
        return (
            <div className="flex items-center justify-center h-screen bg-gray-900">
                <div className="text-center">
                    <RefreshCw className="animate-spin mx-auto mb-4 text-blue-400" size={48} />
                    <p className="text-gray-400">Loading Operations Dashboard...</p>
                </div>
            </div>
        );
    }

    // Show Analytics Details View
    if (showAnalyticsDetails) {
        return <AnalyticsDetails onBack={() => setShowAnalyticsDetails(false)} />;
    }

    return (
        <div className="min-h-screen bg-gray-900 text-white p-6">
            {/* Header */}
            <div className="mb-6">
                <div className="flex items-center justify-between">
                    <div>
                        <h1 className="text-3xl font-bold flex items-center gap-3">
                            <Activity className="text-blue-400" size={32} />
                            Trading Operations Command Center
                        </h1>
                        <p className="text-gray-400 mt-1">
                            Status: <span className={getStatusColor(systemHealth?.status)}>{systemHealth?.status?.toUpperCase()}</span>
                            {systemHealth?.last_error_time && (
                                <span className="ml-4">
                                    Last Error: <Clock className="inline" size={14} /> {new Date(systemHealth.last_error_time).toLocaleTimeString()}
                                </span>
                            )}
                        </p>
                    </div>
                    <div className="flex items-center gap-3">
                        <button
                            onClick={fetchAllData}
                            disabled={refreshing}
                            className="flex items-center gap-2 px-4 py-2 bg-blue-600 hover:bg-blue-700 rounded-lg transition-colors disabled:opacity-50"
                        >
                            <RefreshCw className={refreshing ? 'animate-spin' : ''} size={18} />
                            Refresh
                        </button>
                    </div>
                </div>
            </div>

            {/* Top Row - Key Metrics */}
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4 mb-6">
                {/* System Health */}
                <MetricCard
                    title="Order Success Rate"
                    value={systemHealth?.order_success_rate == null ? '—' : formatPercent(systemHealth.order_success_rate)}
                    icon={<CheckCircle />}
                    status={systemHealth?.order_success_rate >= 0.95 ? 'good' : 'warning'}
                    subtitle={`${systemHealth?.orders_today || 0} orders today`}
                />
                
                <MetricCard
                    title="WebSocket Uptime"
                    value={systemHealth?.websocket_uptime == null ? '—' : formatPercent(systemHealth.websocket_uptime)}
                    icon={<Wifi />}
                    status={systemHealth?.websocket_uptime >= 0.999 ? 'good' : 'warning'}
                    subtitle={`${systemHealth?.broker_disconnections_today || 0} disconnections`}
                />
                
                <MetricCard
                    title="Active Positions"
                    value={tradingMetrics?.active_positions || 0}
                    icon={<TrendingUp />}
                    status="good"
                    subtitle={`${tradingMetrics?.active_strategies || 0} strategies`}
                />
                
                <MetricCard
                    title="Today's P&L"
                    value={formatCurrency(tradingMetrics?.today_pnl || 0)}
                    icon={tradingMetrics?.today_pnl >= 0 ? <TrendingUp /> : <TrendingDown />}
                    status={tradingMetrics?.today_pnl >= 0 ? 'good' : 'warning'}
                    subtitle={formatCurrency(tradingMetrics?.mtm_pnl || 0) + ' MTM'}
                />
            </div>

            {/* Trend Charts Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
                {/* Error Trend Chart */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <div className="flex items-center justify-between mb-4">
                        <h2 className="text-lg font-bold flex items-center gap-2">
                            <AlertTriangle className="text-yellow-400" size={20} />
                            Error Rate (live series)
                        </h2>
                        <span className="text-[10px] text-gray-500">History when API provides it</span>
                    </div>
                    <ResponsiveContainer width="100%" height={250}>
                        <LineChart data={errorTrends}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                            <XAxis 
                                dataKey="hour" 
                                stroke="#9CA3AF"
                                tick={{ fontSize: 12 }}
                                tickFormatter={(value) => new Date(value).toLocaleTimeString('en-US', { hour: '2-digit' })}
                            />
                            <YAxis stroke="#9CA3AF" tick={{ fontSize: 12 }} />
                            <Tooltip 
                                contentStyle={{ backgroundColor: '#1F2937', border: '1px solid #374151', fontSize: 12 }}
                                labelFormatter={(value) => new Date(value).toLocaleTimeString()}
                            />
                            <Legend wrapperStyle={{ fontSize: 12 }} />
                            <Line type="monotone" dataKey="error_count" stroke="#F59E0B" strokeWidth={2} name="Errors" dot={{ fill: '#F59E0B', r: 3 }} />
                            <Line type="monotone" dataKey="critical_count" stroke="#EF4444" strokeWidth={2} name="Critical" dot={{ fill: '#EF4444', r: 3 }} />
                        </LineChart>
                    </ResponsiveContainer>
                </div>

                {/* Success Rate — snapshot only (no historical series yet) */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h2 className="text-lg font-bold mb-1 flex items-center gap-2">
                        <CheckCircle className="text-green-400" size={20} />
                        Order Success Rate
                    </h2>
                    <p className="text-[10px] text-gray-500 mb-4">Current snapshot only — not a time series</p>
                    {systemHealth?.order_success_rate == null ? (
                        <div className="h-[250px] flex items-center justify-center text-gray-500 text-sm">No success-rate sample yet</div>
                    ) : (
                        <div className="h-[250px] flex flex-col items-center justify-center gap-2">
                            <div className="text-4xl font-bold text-green-400">
                                {(Number(systemHealth.order_success_rate) * 100).toFixed(1)}%
                            </div>
                            <div className="text-xs text-gray-500">orders today: {systemHealth.orders_today ?? '—'}</div>
                        </div>
                    )}
                </div>

                {/* Latency Trend */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h2 className="text-lg font-bold mb-4 flex items-center gap-2">
                        <Zap className="text-yellow-400" size={20} />
                            System Latency (snapshot)
                        </h2>
                        <span className="text-[10px] text-gray-500">Flat = current reading only</span>
                    <ResponsiveContainer width="100%" height={250}>
                        <LineChart data={latencyTrends}>
                            <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                            <XAxis 
                                dataKey="hour" 
                                stroke="#9CA3AF"
                                tick={{ fontSize: 12 }}
                                tickFormatter={(value) => new Date(value).toLocaleTimeString('en-US', { hour: '2-digit' })}
                            />
                            <YAxis stroke="#9CA3AF" tick={{ fontSize: 12 }} label={{ value: 'ms', angle: -90, position: 'insideLeft', style: { fontSize: 12 } }} />
                            <Tooltip 
                                contentStyle={{ backgroundColor: '#1F2937', border: '1px solid #374151', fontSize: 12 }}
                                labelFormatter={(value) => new Date(value).toLocaleTimeString()}
                                formatter={(value) => `${value.toFixed(1)}ms`}
                            />
                            <Legend wrapperStyle={{ fontSize: 12 }} />
                            <Line type="monotone" dataKey="redis_latency" stroke="#3B82F6" strokeWidth={2} name="Redis" dot={{ fill: '#3B82F6', r: 2 }} />
                            <Line type="monotone" dataKey="db_latency" stroke="#8B5CF6" strokeWidth={2} name="Database" dot={{ fill: '#8B5CF6', r: 2 }} />
                        </LineChart>
                    </ResponsiveContainer>
                </div>

                {/* P&L — snapshot only */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h2 className="text-lg font-bold mb-1 flex items-center gap-2">
                        <TrendingUp className="text-green-400" size={20} />
                        Session P&L
                    </h2>
                    <p className="text-[10px] text-gray-500 mb-4">Current snapshot — not historical progression</p>
                    <div className="h-[250px] flex flex-col items-center justify-center gap-3">
                        <div className="text-center">
                            <div className="text-xs text-gray-500 mb-1">Realized</div>
                            <div className={`text-3xl font-bold ${(tradingMetrics?.today_pnl ?? 0) >= 0 ? 'text-green-400' : 'text-red-400'}`}>
                                {formatCurrency(tradingMetrics?.today_pnl ?? 0)}
                            </div>
                        </div>
                        <div className="text-center">
                            <div className="text-xs text-gray-500 mb-1">MTM</div>
                            <div className={`text-2xl font-semibold ${(tradingMetrics?.mtm_pnl ?? 0) >= 0 ? 'text-blue-400' : 'text-red-400'}`}>
                                {formatCurrency(tradingMetrics?.mtm_pnl ?? 0)}
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            {/* Middle Row - Detailed Panels */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mb-6">
                {/* System Health Details */}
                <SystemHealthPanel health={systemHealth} />
                
                {/* Performance Metrics */}
                <PerformancePanel performance={performanceMetrics} />
                
                {/* Trading Metrics */}
                <TradingPanel metrics={tradingMetrics} />
            </div>

            {/* Bottom Row - Issues and Insights */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Top Error Sources */}
                <TopErrorsPanel errors={topErrors} />
                
                {/* Analytics Insights */}
                <AnalyticsPanel analytics={analytics} onViewDetails={() => setShowAnalyticsDetails(true)} />
            </div>
        </div>
    );
};

// Reusable Metric Card Component
const MetricCard = ({ title, value, icon, status, subtitle }) => {
    const statusColors = {
        good: 'border-green-500/30 bg-green-900/10',
        warning: 'border-yellow-500/30 bg-yellow-900/10',
        critical: 'border-red-500/30 bg-red-900/10'
    };

    return (
        <div className={`bg-gray-800 rounded-lg p-4 border ${statusColors[status] || 'border-gray-700'}`}>
            <div className="flex items-center justify-between mb-2">
                <span className="text-gray-400 text-sm">{title}</span>
                <div className={status === 'good' ? 'text-green-400' : status === 'warning' ? 'text-yellow-400' : 'text-red-400'}>
                    {icon}
                </div>
            </div>
            <div className="text-2xl font-bold mb-1">{value}</div>
            {subtitle && <div className="text-gray-500 text-xs">{subtitle}</div>}
        </div>
    );
};

// System Health Panel
const SystemHealthPanel = ({ health }) => {
    if (!health) return null;

    return (
        <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
            <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                <Server className="text-blue-400" />
                System Health
            </h3>
            
            <div className="space-y-3">
                <HealthItem
                    label="Order Placement"
                    value={`${(health.order_success_rate * 100).toFixed(1)}%`}
                    status={health.order_success_rate >= 0.95 ? 'good' : 'warning'}
                />
                <HealthItem
                    label="WebSocket"
                    value={`${(health.websocket_uptime * 100).toFixed(2)}%`}
                    status={health.websocket_uptime >= 0.999 ? 'good' : 'warning'}
                />
                <HealthItem
                    label="Redis Latency"
                    value={`${health.redis_latency_ms}ms`}
                    status={health.redis_latency_ms < 10 ? 'good' : 'warning'}
                />
                <HealthItem
                    label="DB Query Time"
                    value={`${health.db_query_time_ms}ms`}
                    status={health.db_query_time_ms < 100 ? 'good' : 'warning'}
                />
                <HealthItem
                    label="Broker Status"
                    value={health.broker_status}
                    status={health.broker_status === 'connected' ? 'good' : 'critical'}
                />
            </div>

            <div className="mt-4 pt-4 border-t border-gray-700">
                <div className="flex justify-between text-sm">
                    <span className="text-gray-400">Errors (Last Hour)</span>
                    <span className="text-yellow-400">{health.errors_last_hour}</span>
                </div>
                <div className="flex justify-between text-sm mt-2">
                    <span className="text-gray-400">Critical (Today)</span>
                    <span className="text-red-400">{health.critical_errors_today}</span>
                </div>
            </div>
        </div>
    );
};

// Performance Panel
const PerformancePanel = ({ performance }) => {
    if (!performance) return null;

    return (
        <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
            <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                <Zap className="text-yellow-400" />
                Performance
            </h3>
            
            <div className="space-y-4">
                <PerformanceBar
                    icon={<Cpu size={16} />}
                    label="CPU"
                    value={performance.cpu?.percent || 0}
                    status={performance.cpu?.status || 'good'}
                />
                <PerformanceBar
                    icon={<Server size={16} />}
                    label="Memory"
                    value={performance.memory?.percent || 0}
                    status={performance.memory?.status || 'good'}
                    subtitle={`${performance.memory?.used_gb || 0} / ${performance.memory?.total_gb || 0} GB`}
                />
                <PerformanceBar
                    icon={<HardDrive size={16} />}
                    label="Disk"
                    value={performance.disk?.percent || 0}
                    status={performance.disk?.status || 'good'}
                    subtitle={`${performance.disk?.used_gb || 0} / ${performance.disk?.total_gb || 0} GB`}
                />
            </div>
        </div>
    );
};

// Trading Panel
const TradingPanel = ({ metrics }) => {
    if (!metrics) return null;

    return (
        <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
            <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                <TrendingUp className="text-green-400" />
                Trading Operations
            </h3>
            
            <div className="space-y-3">
                <TradingItem
                    label="Active Positions"
                    value={metrics.active_positions}
                />
                <TradingItem
                    label="Active Strategies"
                    value={metrics.active_strategies}
                />
                <TradingItem
                    label="Open Orders"
                    value={metrics.open_orders}
                />
                <TradingItem
                    label="Total Capital"
                    value={new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(metrics.total_capital || 0)}
                />
                <TradingItem
                    label="Available Margin"
                    value={new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(metrics.available_margin || 0)}
                />
                <TradingItem
                    label="Avg Execution Time"
                    value={`${metrics.avg_execution_time_ms}ms`}
                />
            </div>
        </div>
    );
};

// Top Errors Panel
const TopErrorsPanel = ({ errors }) => {
    if (!errors || errors.length === 0) {
        return (
            <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                    <AlertTriangle className="text-yellow-400" />
                    Top Error Sources
                </h3>
                <div className="text-center py-8 text-gray-500">
                    <CheckCircle className="mx-auto mb-2" size={48} />
                    <p>No errors detected! 🎉</p>
                </div>
            </div>
        );
    }

    return (
        <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
            <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                <AlertTriangle className="text-yellow-400" />
                Top Error Sources
            </h3>
            
            <div className="space-y-2">
                {errors.slice(0, 5).map((error, idx) => (
                    <div key={idx} className="bg-gray-900 rounded p-3 border border-gray-700">
                        <div className="flex items-center justify-between mb-1">
                            <span className="font-mono text-sm text-blue-400">{error.module}.{error.function}</span>
                            <span className="flex items-center gap-1 text-yellow-400">
                                <Hash size={12} />
                                {error.error_count}
                            </span>
                        </div>
                        <p className="text-xs text-gray-400 truncate">{error.sample_message}</p>
                        {error.critical_count > 0 && (
                            <span className="text-xs text-red-400">{error.critical_count} critical</span>
                        )}
                    </div>
                ))}
            </div>
        </div>
    );
};

// Analytics Panel
const AnalyticsPanel = ({ analytics, onViewDetails }) => {
    if (!analytics) return null;

    const { patterns, anomalies, correlations } = analytics;

    return (
        <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
            <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-bold flex items-center gap-2">
                    <Lightbulb className="text-blue-400" />
                    Ops Insights
                </h3>
                <button
                    onClick={onViewDetails}
                    className="flex items-center gap-1 text-xs text-blue-400 hover:text-blue-300 transition-colors"
                >
                    View Details
                    <ExternalLink size={12} />
                </button>
            </div>
            
            <div className="space-y-4">
                {/* Patterns */}
                {patterns && patterns.length > 0 && (
                    <div>
                        <h4 className="text-sm font-semibold text-gray-400 mb-2">Recurring Patterns ({patterns.length})</h4>
                        {patterns.slice(0, 2).map((pattern, idx) => (
                            <div 
                                key={idx} 
                                onClick={onViewDetails}
                                className="bg-blue-900/20 border border-blue-500/30 rounded p-2 mb-2 cursor-pointer hover:border-blue-400 transition-colors"
                            >
                                <div className="flex items-center justify-between">
                                    <p className="text-sm font-medium">{pattern.pattern_name}</p>
                                    <ExternalLink size={12} className="text-blue-400" />
                                </div>
                                <p className="text-xs text-gray-400">{pattern.frequency} • {pattern.occurrence_count}× occurrences</p>
                            </div>
                        ))}
                    </div>
                )}

                {/* Anomalies */}
                {anomalies && anomalies.length > 0 && (
                    <div>
                        <h4 className="text-sm font-semibold text-gray-400 mb-2">Anomalies Detected ({anomalies.length})</h4>
                        {anomalies.slice(0, 2).map((anomaly, idx) => (
                            <div key={idx} className="bg-red-900/20 border border-red-500/30 rounded p-2 mb-2">
                                <p className="text-sm font-medium text-red-400">{anomaly.description}</p>
                                <p className="text-xs text-gray-400">{anomaly.started_at}</p>
                            </div>
                        ))}
                    </div>
                )}

                {/* Correlations */}
                {correlations && correlations.length > 0 && (
                    <div>
                        <h4 className="text-sm font-semibold text-gray-400 mb-2">Correlations Found</h4>
                        {correlations.slice(0, 2).map((corr, idx) => (
                            <div key={idx} className="bg-purple-900/20 border border-purple-500/30 rounded p-2 mb-2">
                                <p className="text-sm">{corr.error_type}</p>
                                <p className="text-xs text-purple-400">↔ {corr.correlated_with} ({Math.round(corr.correlation_strength * 100)}%)</p>
                            </div>
                        ))}
                    </div>
                )}

                {(!patterns || patterns.length === 0) && (!anomalies || anomalies.length === 0) && (
                    <div className="text-center py-4 text-gray-500">
                        <Lightbulb className="mx-auto mb-2" size={32} />
                        <p className="text-sm">No insights yet</p>
                        <p className="text-xs">No recurring patterns or anomalies</p>
                    </div>
                )}
            </div>
        </div>
    );
};

// Helper Components
const HealthItem = ({ label, value, status }) => {
    return (
        <div className="flex items-center justify-between">
            <span className="text-gray-400 text-sm">{label}</span>
            <div className="flex items-center gap-2">
                <span className="font-mono text-sm">{value}</span>
                {status === 'good' ? (
                    <CheckCircle className="text-green-400" size={16} />
                ) : status === 'warning' ? (
                    <AlertTriangle className="text-yellow-400" size={16} />
                ) : (
                    <XCircle className="text-red-400" size={16} />
                )}
            </div>
        </div>
    );
};

const PerformanceBar = ({ icon, label, value, status, subtitle }) => {
    const colorMap = {
        good: 'bg-green-500',
        warning: 'bg-yellow-500',
        critical: 'bg-red-500'
    };

    return (
        <div>
            <div className="flex items-center justify-between mb-1">
                <span className="flex items-center gap-2 text-sm text-gray-400">
                    {icon}
                    {label}
                </span>
                <span className="text-sm font-mono">{value.toFixed(1)}%</span>
            </div>
            <div className="w-full bg-gray-700 rounded-full h-2">
                <div 
                    className={`h-2 rounded-full ${colorMap[status] || 'bg-blue-500'}`}
                    style={{ width: `${value}%` }}
                ></div>
            </div>
            {subtitle && <p className="text-xs text-gray-500 mt-1">{subtitle}</p>}
        </div>
    );
};

const TradingItem = ({ label, value }) => {
    return (
        <div className="flex items-center justify-between">
            <span className="text-gray-400 text-sm">{label}</span>
            <span className="font-mono text-sm">{value}</span>
        </div>
    );
};

export default OpsDashboard;
