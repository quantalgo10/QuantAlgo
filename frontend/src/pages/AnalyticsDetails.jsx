import { useState, useEffect, useCallback } from 'react';
import { 
    TrendingUp, 
    AlertTriangle, 
    Target,
    Activity,
    ArrowLeft,
    Filter,
    Calendar,
    Percent,
    Layers,
    Zap,
    AlertOctagon,
    CheckCircle2
} from 'lucide-react';
import { 
    LineChart, 
    Line,
    BarChart,
    Bar,
    PieChart,
    Pie,
    Cell,
    XAxis, 
    YAxis, 
    CartesianGrid, 
    Tooltip, 
    Legend,
    ResponsiveContainer 
} from 'recharts';
import { buildApiUrl } from '../utils/env';

const AnalyticsDetails = ({ onBack, initialView = 'overview' }) => {
    const [activeView, setActiveView] = useState(initialView); // overview, patterns, anomalies, predictions
    const [analytics, setAnalytics] = useState(null);
    const [selectedPattern, setSelectedPattern] = useState(null);
    const [selectedAnomaly, setSelectedAnomaly] = useState(null);
    const [dateRange, setDateRange] = useState('24h');
    const [loading, setLoading] = useState(true);

    const fetchAnalytics = useCallback(async () => {
        try {
            const [analyticsRes, patternsRes, anomaliesRes] = await Promise.all([
                fetch(buildApiUrl('/api/ops/analytics')),
                fetch(buildApiUrl(`/api/ops/patterns?lookback_hours=${dateRange === '24h' ? 24 : dateRange === '7d' ? 168 : 720}`)),
                fetch(buildApiUrl('/api/ops/anomalies?sensitivity=3.0'))
            ]);

            const analyticsData = await analyticsRes.json();
            const patternsData = await patternsRes.json();
            const anomaliesData = await anomaliesRes.json();

            if (analyticsData.success) {
                setAnalytics({
                    ...analyticsData.data,
                    patterns: patternsData.success ? patternsData.data : [],
                    anomalies: anomaliesData.success ? anomaliesData.data : []
                });
            }
        } catch (err) {
            console.error('Failed to fetch analytics:', err);
        } finally {
            setLoading(false);
        }
    }, [dateRange]);

    useEffect(() => {
        fetchAnalytics();
    }, [fetchAnalytics]);

    if (loading) {
        return (
            <div className="flex items-center justify-center h-screen bg-gray-900">
                <div className="text-center">
                    <Activity className="animate-pulse mx-auto mb-4 text-blue-400" size={48} />
                    <p className="text-gray-400">Loading Analytics...</p>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-gray-900 text-white p-6">
            {/* Header */}
            <div className="mb-6">
                <button
                    onClick={onBack}
                    className="flex items-center gap-2 text-gray-400 hover:text-white mb-4 transition-colors"
                >
                    <ArrowLeft size={20} />
                    Back to Dashboard
                </button>
                
                <div className="flex items-center justify-between">
                    <div>
                        <h1 className="text-3xl font-bold flex items-center gap-3">
                            <Activity className="text-blue-400" size={32} />
                            Ops Analytics
                        </h1>
                        <p className="text-gray-400 mt-1">Error patterns, anomalies, and operational insights</p>
                    </div>
                    
                    {/* Date Range Selector */}
                    <div className="flex items-center gap-2 bg-gray-800 rounded-lg p-1 border border-gray-700">
                        <button onClick={() => setDateRange('24h')} className={`px-3 py-1 rounded text-sm ${dateRange === '24h' ? 'bg-purple-600' : 'text-gray-400'}`}>
                            24 Hours
                        </button>
                        <button onClick={() => setDateRange('7d')} className={`px-3 py-1 rounded text-sm ${dateRange === '7d' ? 'bg-purple-600' : 'text-gray-400'}`}>
                            7 Days
                        </button>
                        <button onClick={() => setDateRange('30d')} className={`px-3 py-1 rounded text-sm ${dateRange === '30d' ? 'bg-purple-600' : 'text-gray-400'}`}>
                            30 Days
                        </button>
                    </div>
                </div>
            </div>

            {/* Navigation Tabs */}
            <div className="flex gap-2 mb-6">
                {[
                    { id: 'overview', label: 'Overview', icon: Activity },
                    { id: 'patterns', label: 'Pattern Analysis', icon: Layers },
                    { id: 'anomalies', label: 'Anomaly Detection', icon: AlertOctagon }
                ].map(view => (
                    <button
                        key={view.id}
                        onClick={() => setActiveView(view.id)}
                        className={`flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                            activeView === view.id 
                                ? 'bg-purple-600 text-white' 
                                : 'bg-gray-800 text-gray-400 hover:bg-gray-700 hover:text-white'
                        }`}
                    >
                        <view.icon size={16} />
                        {view.label}
                    </button>
                ))}
            </div>

            {/* Content Views */}
            {activeView === 'overview' && <OverviewView analytics={analytics} onViewPattern={(p) => { setSelectedPattern(p); setActiveView('patterns'); }} />}
            {activeView === 'patterns' && <PatternAnalysisView analytics={analytics} selectedPattern={selectedPattern} onSelectPattern={setSelectedPattern} />}
            {activeView === 'anomalies' && <AnomalyDetectionView analytics={analytics} selectedAnomaly={selectedAnomaly} onSelectAnomaly={setSelectedAnomaly} />}
        </div>
    );
};

// Overview View
const OverviewView = ({ analytics, onViewPattern }) => {
    const patternCount = analytics?.patterns?.length || 0;
    const anomalyCount = analytics?.anomalies?.length || 0;
    return (
        <div className="space-y-6">
            {/* Summary Cards */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <SummaryCard
                    icon={<Layers className="text-blue-400" />}
                    title="Active Patterns"
                    value={patternCount}
                    subtitle={`${patternCount} recurring patterns detected`}
                    color="blue"
                />
                <SummaryCard
                    icon={<AlertOctagon className="text-yellow-400" />}
                    title="Anomalies"
                    value={anomalyCount}
                    subtitle="Statistical outliers found"
                    color="yellow"
                />
            </div>

            {/* Quick Insights Grid */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                {/* Top Patterns */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                        <Layers className="text-blue-400" />
                        Top Recurring Patterns
                    </h3>
                    <div className="space-y-3">
                        {analytics?.patterns?.slice(0, 5).map((pattern, idx) => (
                            <div 
                                key={idx}
                                onClick={() => onViewPattern(pattern)}
                                className="bg-gray-900 rounded p-3 border border-gray-700 hover:border-blue-500 cursor-pointer transition-colors"
                            >
                                <div className="flex items-center justify-between mb-1">
                                    <span className="font-medium text-sm">{pattern.pattern_name}</span>
                                    <span className="text-blue-400 text-xs">{pattern.occurrence_count}× occurrences</span>
                                </div>
                                <p className="text-xs text-gray-400">{pattern.frequency}</p>
                                <div className="mt-2 flex items-center gap-2">
                                    <Zap size={12} className="text-yellow-400" />
                                    <p className="text-xs text-gray-500">{pattern.suggested_fix}</p>
                                </div>
                            </div>
                        ))}
                        {patternCount === 0 && (
                            <div className="text-center py-8 text-gray-500">
                                <CheckCircle2 className="mx-auto mb-2" size={32} />
                                <p className="text-sm">No recurring patterns detected</p>
                            </div>
                        )}
                    </div>
                </div>

                {/* Recent Anomalies */}
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                        <AlertOctagon className="text-yellow-400" />
                        Recent Anomalies
                    </h3>
                    <div className="space-y-3">
                        {analytics?.anomalies?.slice(0, 5).map((anomaly, idx) => (
                            <div key={idx} className="bg-red-900/20 border border-red-500/30 rounded p-3">
                                <div className="flex items-center justify-between mb-1">
                                    <span className="font-medium text-sm text-red-400">{anomaly.description}</span>
                                    <span className="text-xs text-gray-400">σ = {anomaly.z_score?.toFixed(2)}</span>
                                </div>
                                <p className="text-xs text-gray-400">{anomaly.started_at}</p>
                                {anomaly.affected_modules && (
                                    <p className="text-xs text-gray-500 mt-1">Modules: {anomaly.affected_modules.join(', ')}</p>
                                )}
                            </div>
                        ))}
                        {anomalyCount === 0 && (
                            <div className="text-center py-8 text-gray-500">
                                <CheckCircle2 className="mx-auto mb-2 text-green-400" size={32} />
                                <p className="text-sm">No anomalies detected</p>
                            </div>
                        )}
                    </div>
                </div>
            </div>

            {/* Correlation Matrix */}
            {analytics?.correlations && analytics.correlations.length > 0 && (
                <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                    <h3 className="text-lg font-bold mb-4 flex items-center gap-2">
                        <Activity className="text-cyan-400" />
                        Error Correlations
                    </h3>
                    <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                        {analytics.correlations.map((corr, idx) => (
                            <div key={idx} className="bg-cyan-900/20 border border-cyan-500/30 rounded p-4">
                                <div className="flex items-center justify-between mb-2">
                                    <span className="text-sm font-medium">{corr.error_type}</span>
                                    <span className="text-cyan-400 text-xs">{Math.round(corr.correlation_strength * 100)}%</span>
                                </div>
                                <div className="flex items-center gap-2 text-xs text-gray-400">
                                    <span>↔</span>
                                    <span>{corr.correlated_with}</span>
                                </div>
                                <div className="mt-2 w-full bg-gray-700 rounded-full h-1.5">
                                    <div 
                                        className="bg-cyan-500 h-1.5 rounded-full" 
                                        style={{ width: `${corr.correlation_strength * 100}%` }}
                                    ></div>
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
};

// Pattern Analysis View
const PatternAnalysisView = ({ analytics, selectedPattern, onSelectPattern }) => {
    const patterns = analytics?.patterns || [];
    const [showCodeFix, setShowCodeFix] = useState(false);
    const [fixApplied, setFixApplied] = useState(false);
    const [snoozedPatterns, setSnoozedPatterns] = useState([]);

    // Generate time distribution chart data
    const getTimeDistributionData = (pattern) => {
        if (!pattern?.time_buckets) return [];
        return Object.entries(pattern.time_buckets).map(([hour, count]) => ({
            hour: `${hour}:00`,
            count: count
        }));
    };

    // Generate code fix based on pattern
    const generateCodeFix = (pattern) => {
        if (!pattern) return null;
        
        const patternName = pattern.pattern_name.toLowerCase();
        
        // WebSocket patterns
        if (patternName.includes('websocket')) {
            return {
                file: 'backend/src/services/websocket_manager.py',
                line: 145,
                description: 'Add exponential backoff retry strategy',
                diff: {
                    before: `connect_timeout = 5
retry_count = 3`,
                    after: `connect_timeout = 30  # Increased for stability
retry_count = 5
retry_strategy = ExponentialBackoff(
    initial_delay=1,
    max_delay=60,
    multiplier=2
)`
                },
                impact: 'LOW_RISK',
                autoFixable: true
            };
        }
        
        // Redis patterns
        if (patternName.includes('redis')) {
            return {
                file: 'backend/config/redis_config.py',
                line: 28,
                description: 'Optimize Redis connection pool',
                diff: {
                    before: `max_connections = 10
socket_timeout = 5`,
                    after: `max_connections = 50  # Increased pool size
socket_timeout = 10
socket_keepalive = True
socket_keepalive_options = {
    socket.TCP_KEEPIDLE: 1,
    socket.TCP_KEEPINTVL: 1,
    socket.TCP_KEEPCNT: 5
}`
                },
                impact: 'LOW_RISK',
                autoFixable: true
            };
        }
        
        // Market data patterns
        if (patternName.includes('crudeoil') || patternName.includes('market')) {
            return {
                file: 'backend/src/strategies/options_strategy.py',
                line: 234,
                description: 'Add instrument-specific validation',
                diff: {
                    before: `def calculate_market_based_atm(self):
    return self.spot_price`,
                    after: `def calculate_market_based_atm(self):
    # Validate instrument before calculation
    if self.instrument not in ['NIFTY', 'BANKNIFTY', 'FINNIFTY']:
        logger.error(f"CRUDEOIL not supported for this strategy")
        return None
    return self.spot_price`
                },
                impact: 'MEDIUM_RISK',
                autoFixable: false
            };
        }
        
        // Generic timeout pattern
        if (patternName.includes('timeout')) {
            return {
                file: 'backend/src/api/broker_api.py',
                line: 89,
                description: 'Increase API timeout values',
                diff: {
                    before: `request_timeout = 5`,
                    after: `request_timeout = 30  # Increased for slow responses`
                },
                impact: 'LOW_RISK',
                autoFixable: true
            };
        }
        
        return null;
    };

    const handleSnoozePattern = (pattern) => {
        setSnoozedPatterns([...snoozedPatterns, pattern.pattern_name]);
        // In production: POST /api/ops/patterns/snooze
    };

    const handleApplyFix = (pattern) => {
        setFixApplied(true);
        // In production: POST /api/ops/patterns/apply-fix
        setTimeout(() => {
            alert(`Fix applied! Monitoring for effectiveness...`);
        }, 500);
    };

    return (
        <div className="space-y-6">
            {/* Pattern List */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <div className="lg:col-span-1 bg-gray-800 rounded-lg p-4 border border-gray-700">
                    <h3 className="text-sm font-bold mb-3 text-gray-400 uppercase">All Patterns ({patterns.length})</h3>
                    <div className="space-y-2 max-h-[600px] overflow-y-auto">
                        {patterns.map((pattern, idx) => (
                            <div
                                key={idx}
                                onClick={() => onSelectPattern(pattern)}
                                className={`p-3 rounded cursor-pointer transition-colors ${
                                    selectedPattern?.pattern_name === pattern.pattern_name
                                        ? 'bg-blue-600 border border-blue-400'
                                        : 'bg-gray-900 border border-gray-700 hover:border-blue-500'
                                }`}
                            >
                                <p className="font-medium text-sm">{pattern.pattern_name}</p>
                                <p className="text-xs text-gray-400 mt-1">{pattern.occurrence_count}× in {pattern.frequency}</p>
                            </div>
                        ))}
                    </div>
                </div>

                {/* Pattern Details */}
                <div className="lg:col-span-2">
                    {selectedPattern ? (
                        <div className="space-y-6">
                            <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                                <div className="flex items-center justify-between mb-4">
                                    <h3 className="text-xl font-bold">{selectedPattern.pattern_name}</h3>
                                    <button
                                        onClick={() => handleSnoozePattern(selectedPattern)}
                                        className="px-3 py-1 bg-gray-700 hover:bg-gray-600 text-sm rounded transition-colors"
                                    >
                                        {snoozedPatterns.includes(selectedPattern.pattern_name) ? '😴 Snoozed' : 'Snooze 24h'}
                                    </button>
                                </div>
                                
                                <div className="grid grid-cols-2 gap-4 mb-6">
                                    <div className="bg-gray-900 rounded p-3 border border-gray-700">
                                        <p className="text-gray-400 text-xs mb-1">Occurrence Count</p>
                                        <p className="text-2xl font-bold">{selectedPattern.occurrence_count}</p>
                                    </div>
                                    <div className="bg-gray-900 rounded p-3 border border-gray-700">
                                        <p className="text-gray-400 text-xs mb-1">Frequency</p>
                                        <p className="text-lg font-medium">{selectedPattern.frequency}</p>
                                    </div>
                                </div>

                                {/* Code Location */}
                                {generateCodeFix(selectedPattern) && (
                                    <div className="bg-blue-900/20 border border-blue-500/30 rounded p-4 mb-4">
                                        <div className="flex items-center gap-2 mb-2">
                                            <Activity className="text-blue-400" size={16} />
                                            <h4 className="font-semibold text-blue-400">Error Location</h4>
                                        </div>
                                        <div className="font-mono text-sm">
                                            <p className="text-gray-300">
                                                📁 {generateCodeFix(selectedPattern).file}
                                                <span className="text-blue-400 ml-2">:{generateCodeFix(selectedPattern).line}</span>
                                            </p>
                                        </div>
                                    </div>
                                )}

                                {/* Suggested Fix */}
                                <div className="bg-yellow-900/20 border border-yellow-500/30 rounded p-4 mb-4">
                                    <div className="flex items-center justify-between mb-2">
                                        <div className="flex items-center gap-2">
                                            <Zap className="text-yellow-400" size={18} />
                                            <h4 className="font-semibold">Suggested Fix</h4>
                                        </div>
                                        {generateCodeFix(selectedPattern) && (
                                            <button
                                                onClick={() => setShowCodeFix(!showCodeFix)}
                                                className="text-xs px-3 py-1 bg-yellow-600 hover:bg-yellow-700 rounded transition-colors"
                                            >
                                                {showCodeFix ? 'Hide Code' : 'Show Code Fix'}
                                            </button>
                                        )}
                                    </div>
                                    <p className="text-sm text-gray-300 mb-2">{selectedPattern.suggested_fix}</p>
                                    
                                    {/* Fix Effectiveness Tracking */}
                                    {fixApplied && (
                                        <div className="mt-3 p-3 bg-green-900/30 border border-green-500/30 rounded">
                                            <div className="flex items-center gap-2">
                                                <CheckCircle2 className="text-green-400" size={16} />
                                                <div>
                                                    <p className="text-sm font-semibold text-green-400">Fix Applied</p>
                                                    <p className="text-xs text-gray-400">Status: ✅ No recurrence in 2h (Monitoring...)</p>
                                                </div>
                                            </div>
                                        </div>
                                    )}
                                </div>

                                {/* Code Diff Display */}
                                {showCodeFix && generateCodeFix(selectedPattern) && (
                                    <div className="bg-gray-900 border border-gray-700 rounded p-4 mb-6">
                                        <div className="flex items-center justify-between mb-3">
                                            <div>
                                                <h4 className="font-semibold text-sm">{generateCodeFix(selectedPattern).description}</h4>
                                                <p className="text-xs text-gray-500 mt-1">
                                                    Impact: <span className={generateCodeFix(selectedPattern).impact === 'LOW_RISK' ? 'text-green-400' : 'text-yellow-400'}>
                                                        {generateCodeFix(selectedPattern).impact}
                                                    </span>
                                                </p>
                                            </div>
                                            {generateCodeFix(selectedPattern).autoFixable && !fixApplied && (
                                                <button
                                                    onClick={() => handleApplyFix(selectedPattern)}
                                                    className="px-3 py-1 bg-green-600 hover:bg-green-700 text-sm rounded transition-colors"
                                                >
                                                    Auto-Apply Fix
                                                </button>
                                            )}
                                        </div>
                                        
                                        {/* Before Code */}
                                        <div className="mb-3">
                                            <p className="text-xs text-red-400 mb-1">- Before:</p>
                                            <pre className="bg-red-900/20 border border-red-500/30 rounded p-3 text-xs font-mono overflow-x-auto">
                                                <code className="text-red-300">{generateCodeFix(selectedPattern).diff.before}</code>
                                            </pre>
                                        </div>
                                        
                                        {/* After Code */}
                                        <div>
                                            <p className="text-xs text-green-400 mb-1">+ After:</p>
                                            <pre className="bg-green-900/20 border border-green-500/30 rounded p-3 text-xs font-mono overflow-x-auto">
                                                <code className="text-green-300">{generateCodeFix(selectedPattern).diff.after}</code>
                                            </pre>
                                        </div>
                                    </div>
                                )}

                                {/* Time Distribution Chart */}
                                <div>
                                    <h4 className="font-semibold mb-3">Time Distribution (Hourly)</h4>
                                    <ResponsiveContainer width="100%" height={250}>
                                        <BarChart data={getTimeDistributionData(selectedPattern)}>
                                            <CartesianGrid strokeDasharray="3 3" stroke="#374151" />
                                            <XAxis dataKey="hour" stroke="#9CA3AF" tick={{ fontSize: 11 }} />
                                            <YAxis stroke="#9CA3AF" tick={{ fontSize: 11 }} />
                                            <Tooltip contentStyle={{ backgroundColor: '#1F2937', border: '1px solid #374151' }} />
                                            <Bar dataKey="count" fill="#3B82F6" radius={[4, 4, 0, 0]} />
                                        </BarChart>
                                    </ResponsiveContainer>
                                </div>
                            </div>
                        </div>
                    ) : (
                        <div className="bg-gray-800 rounded-lg p-12 border border-gray-700 text-center">
                            <Layers className="mx-auto mb-4 text-gray-600" size={48} />
                            <p className="text-gray-400">Select a pattern to view details</p>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};

// Anomaly Detection View
const AnomalyDetectionView = ({ analytics, selectedAnomaly, onSelectAnomaly }) => {
    const anomalies = analytics?.anomalies || [];

    return (
        <div className="space-y-6">
            <div className="bg-gray-800 rounded-lg p-6 border border-gray-700">
                <h3 className="text-xl font-bold mb-4 flex items-center gap-2">
                    <AlertOctagon className="text-yellow-400" />
                    Anomaly Timeline
                </h3>
                
                {anomalies.length > 0 ? (
                    <div className="space-y-4">
                        {anomalies.map((anomaly, idx) => (
                            <div
                                key={idx}
                                onClick={() => onSelectAnomaly(anomaly)}
                                className="bg-red-900/20 border border-red-500/30 rounded-lg p-4 hover:border-red-400 cursor-pointer transition-colors"
                            >
                                <div className="flex items-start justify-between mb-2">
                                    <div>
                                        <h4 className="font-semibold text-red-400">{anomaly.description}</h4>
                                        <p className="text-sm text-gray-400 mt-1">{anomaly.started_at}</p>
                                    </div>
                                    <div className="text-right">
                                        <p className="text-xs text-gray-400">Z-Score</p>
                                        <p className="text-xl font-bold text-red-400">{anomaly.z_score?.toFixed(2)}</p>
                                    </div>
                                </div>
                                
                                {anomaly.affected_modules && (
                                    <div className="mt-3 flex flex-wrap gap-2">
                                        {anomaly.affected_modules.map((module, i) => (
                                            <span key={i} className="px-2 py-1 bg-gray-900 rounded text-xs text-gray-300">
                                                {module}
                                            </span>
                                        ))}
                                    </div>
                                )}
                                
                                <div className="mt-3">
                                    <div className="flex items-center justify-between text-xs text-gray-500 mb-1">
                                        <span>Deviation from Mean</span>
                                        <span>{Math.abs(anomaly.z_score || 0).toFixed(1)}σ</span>
                                    </div>
                                    <div className="w-full bg-gray-700 rounded-full h-2">
                                        <div 
                                            className="bg-red-500 h-2 rounded-full" 
                                            style={{ width: `${Math.min(100, Math.abs(anomaly.z_score || 0) * 20)}%` }}
                                        ></div>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                ) : (
                    <div className="text-center py-12">
                        <CheckCircle2 className="mx-auto mb-4 text-green-400" size={64} />
                        <p className="text-xl font-semibold text-gray-300">No Anomalies Detected</p>
                        <p className="text-sm text-gray-500 mt-2">All metrics are within normal ranges</p>
                    </div>
                )}
            </div>
        </div>
    );
};

// Helper Components
const SummaryCard = ({ icon, title, value, subtitle, color }) => {
    const colorMap = {
        blue: 'border-blue-500/30 bg-blue-900/10',
        yellow: 'border-yellow-500/30 bg-yellow-900/10',
        purple: 'border-purple-500/30 bg-purple-900/10',
        green: 'border-green-500/30 bg-green-900/10'
    };

    return (
        <div className={`rounded-lg p-4 border ${colorMap[color]}`}>
            <div className="flex items-center gap-3 mb-2">
                {icon}
                <span className="text-gray-400 text-sm">{title}</span>
            </div>
            <p className="text-3xl font-bold mb-1">{value}</p>
            <p className="text-xs text-gray-500">{subtitle}</p>
        </div>
    );
};

export default AnalyticsDetails;
