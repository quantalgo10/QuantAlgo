import { useState, useEffect, useCallback } from 'react';
import { 
    AlertTriangle, 
    XCircle, 
    RefreshCw, 
    Trash2, 
    Filter, 
    Search,
    ChevronDown,
    ChevronUp,
    Code,
    Clock,
    FileText,
    TrendingUp,
    ShoppingCart,
    Hash
} from 'lucide-react';
import { buildApiUrl } from '../utils/env';

const ErrorLogViewer = () => {
    const [errors, setErrors] = useState([]);
    const [stats, setStats] = useState(null);
    const [loading, setLoading] = useState(true);
    const [refreshing, setRefreshing] = useState(false);
    const [levelFilter, setLevelFilter] = useState('');
    const [moduleFilter, setModuleFilter] = useState('');
    const [searchQuery, setSearchQuery] = useState('');
    const [expandedErrors, setExpandedErrors] = useState(new Set());
    const [limit, setLimit] = useState(100);

    const fetchErrors = useCallback(async () => {
        try {
            setRefreshing(true);
            const params = new URLSearchParams();
            params.append('limit', limit);
            if (levelFilter) params.append('level', levelFilter);
            if (moduleFilter) params.append('module', moduleFilter);

            const [errorsRes, statsRes] = await Promise.all([
                fetch(buildApiUrl(`/api/admin/error-logs?${params}`)),
                fetch(buildApiUrl('/api/admin/error-logs/stats'))
            ]);

            const errorsData = await errorsRes.json();
            const statsData = await statsRes.json();

            if (errorsData.success) setErrors(errorsData.errors);
            if (statsData.success) setStats(statsData.stats);
        } catch (err) {
            console.error('Failed to fetch error logs:', err);
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, [limit, levelFilter, moduleFilter]);

    useEffect(() => {
        fetchErrors();
        const interval = setInterval(fetchErrors, 10000); // Refresh every 10s
        return () => clearInterval(interval);
    }, [fetchErrors]);

    const handleClearLogs = async () => {
        if (!confirm('Are you sure you want to clear all error logs? This cannot be undone.')) return;
        
        try {
            const res = await fetch(buildApiUrl('/api/admin/error-logs'), { method: 'DELETE' });
            const data = await res.json();
            if (data.success) {
                setErrors([]);
                setStats(null);
                alert('Error logs cleared successfully');
            }
        } catch (err) {
            alert('Failed to clear logs: ' + err.message);
        }
    };

    const toggleExpand = (index) => {
        const newExpanded = new Set(expandedErrors);
        if (newExpanded.has(index)) {
            newExpanded.delete(index);
        } else {
            newExpanded.add(index);
        }
        setExpandedErrors(newExpanded);
    };

    const filteredErrors = errors.filter(error => {
        if (searchQuery) {
            const query = searchQuery.toLowerCase();
            return (
                error.message.toLowerCase().includes(query) ||
                error.module.toLowerCase().includes(query) ||
                error.function.toLowerCase().includes(query)
            );
        }
        return true;
    });

    const getLevelColor = (level) => {
        switch (level) {
            case 'CRITICAL':
                return 'bg-red-900/20 text-red-400 border-red-500';
            case 'ERROR':
                return 'bg-orange-900/20 text-orange-400 border-orange-500';
            default:
                return 'bg-gray-800 text-gray-400 border-gray-600';
        }
    };

    const getLevelIcon = (level) => {
        return level === 'CRITICAL' ? <XCircle size={16} /> : <AlertTriangle size={16} />;
    };

    const formatTimestamp = (timestamp) => {
        try {
            const date = new Date(timestamp);
            if (Number.isNaN(date.getTime())) return timestamp;
            return date.toLocaleString('en-IN', {
                timeZone: 'Asia/Kolkata',
                day: '2-digit',
                month: 'short',
                year: 'numeric',
                hour: '2-digit',
                minute: '2-digit',
                second: '2-digit',
                hour12: false,
            }) + ' IST';
        } catch {
            return timestamp;
        }
    };

    if (loading) {
        return (
            <div className="p-6 text-center">
                <RefreshCw className="animate-spin mx-auto mb-2" size={32} />
                <p className="text-gray-400">Loading error logs...</p>
            </div>
        );
    }

    return (
        <div className="p-6 space-y-6">
            {/* Header */}
            <div className="flex items-center justify-between">
                <div>
                    <h2 className="text-2xl font-bold text-white flex items-center gap-2">
                        <AlertTriangle size={28} className="text-orange-400" />
                        Error Log Viewer
                    </h2>
                    <p className="text-gray-400 mt-1">
                        View and debug application errors in real-time
                    </p>
                </div>
                <div className="flex gap-2">
                    <button
                        onClick={fetchErrors}
                        disabled={refreshing}
                        className="px-4 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg flex items-center gap-2 disabled:opacity-50"
                    >
                        <RefreshCw size={16} className={refreshing ? 'animate-spin' : ''} />
                        Refresh
                    </button>
                    <button
                        onClick={handleClearLogs}
                        className="px-4 py-2 bg-red-600 hover:bg-red-700 text-white rounded-lg flex items-center gap-2"
                    >
                        <Trash2 size={16} />
                        Clear Logs
                    </button>
                </div>
            </div>

            {/* Stats */}
            {stats && (
                <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                    <div className="bg-gray-800 rounded-lg p-4 border border-gray-700">
                        <div className="text-gray-400 text-sm mb-1">Total Errors</div>
                        <div className="text-2xl font-bold text-white">{stats.total}</div>
                    </div>
                    <div className="bg-red-900/20 rounded-lg p-4 border border-red-500/30">
                        <div className="text-red-400 text-sm mb-1">Critical</div>
                        <div className="text-2xl font-bold text-red-400">
                            {stats.by_level?.CRITICAL || 0}
                        </div>
                    </div>
                    <div className="bg-orange-900/20 rounded-lg p-4 border border-orange-500/30">
                        <div className="text-orange-400 text-sm mb-1">Last Hour</div>
                        <div className="text-2xl font-bold text-orange-400">{stats.recent_1h}</div>
                    </div>
                    <div className="bg-yellow-900/20 rounded-lg p-4 border border-yellow-500/30">
                        <div className="text-yellow-400 text-sm mb-1">Last 24 Hours</div>
                        <div className="text-2xl font-bold text-yellow-400">{stats.recent_24h}</div>
                    </div>
                </div>
            )}

            {/* Filters */}
            <div className="bg-gray-800 rounded-lg p-4 border border-gray-700 space-y-3">
                <div className="flex items-center gap-2 text-gray-400 font-medium">
                    <Filter size={18} />
                    Filters
                </div>
                <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
                    <div className="relative">
                        <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-500" size={16} />
                        <input
                            type="text"
                            placeholder="Search errors..."
                            value={searchQuery}
                            onChange={(e) => setSearchQuery(e.target.value)}
                            className="w-full pl-10 pr-3 py-2 bg-gray-900 border border-gray-700 rounded text-white placeholder-gray-500 focus:border-blue-500 focus:outline-none"
                        />
                    </div>
                    <select
                        value={levelFilter}
                        onChange={(e) => setLevelFilter(e.target.value)}
                        className="px-3 py-2 bg-gray-900 border border-gray-700 rounded text-white focus:border-blue-500 focus:outline-none"
                    >
                        <option value="">All Levels</option>
                        <option value="ERROR">ERROR</option>
                        <option value="CRITICAL">CRITICAL</option>
                    </select>
                    <input
                        type="text"
                        placeholder="Module filter..."
                        value={moduleFilter}
                        onChange={(e) => setModuleFilter(e.target.value)}
                        className="px-3 py-2 bg-gray-900 border border-gray-700 rounded text-white placeholder-gray-500 focus:border-blue-500 focus:outline-none"
                    />
                    <select
                        value={limit}
                        onChange={(e) => setLimit(Number(e.target.value))}
                        className="px-3 py-2 bg-gray-900 border border-gray-700 rounded text-white focus:border-blue-500 focus:outline-none"
                    >
                        <option value="50">Last 50</option>
                        <option value="100">Last 100</option>
                        <option value="200">Last 200</option>
                        <option value="500">Last 500</option>
                    </select>
                </div>
            </div>

            {/* Error List */}
            <div className="space-y-2">
                {filteredErrors.length === 0 ? (
                    <div className="bg-gray-800 rounded-lg p-8 text-center border border-gray-700">
                        <AlertTriangle size={48} className="mx-auto mb-3 text-gray-600" />
                        <p className="text-gray-400">No errors found</p>
                        <p className="text-gray-500 text-sm mt-1">
                            {errors.length > 0 ? 'Try adjusting your filters' : 'System is running smoothly! 🎉'}
                        </p>
                    </div>
                ) : (
                    filteredErrors.map((error, index) => {
                        const isExpanded = expandedErrors.has(index);
                        return (
                            <div
                                key={index}
                                className={`border rounded-lg overflow-hidden transition-all ${getLevelColor(error.level)}`}
                            >
                                {/* Error Header */}
                                <div
                                    className="p-4 cursor-pointer hover:bg-black/20"
                                    onClick={() => toggleExpand(index)}
                                >
                                    <div className="flex items-start justify-between gap-4">
                                        <div className="flex items-start gap-3 flex-1 min-w-0">
                                            <div className="flex-shrink-0 mt-1">
                                                {getLevelIcon(error.level)}
                                            </div>
                                            <div className="flex-1 min-w-0">
                                                <div className="flex items-center gap-2 mb-1 flex-wrap">
                                                    <span className="font-semibold">{error.level}</span>
                                                    {error.occurrence_count && error.occurrence_count > 1 && (
                                                        <span className="px-2 py-0.5 bg-yellow-500/20 text-yellow-400 rounded-full text-xs font-bold border border-yellow-500/30 flex items-center gap-1">
                                                            <Hash size={10} />
                                                            {error.occurrence_count}× occurrences
                                                        </span>
                                                    )}
                                                    <span className="text-xs opacity-75">•</span>
                                                    <span className="text-sm opacity-90">{error.module}</span>
                                                    <span className="text-xs opacity-75">→</span>
                                                    <span className="text-xs opacity-75">{error.function}</span>
                                                </div>
                                                <p className="text-sm font-mono break-words">
                                                    {error.message}
                                                </p>
                                                <div className="flex items-center gap-4 mt-2 text-xs opacity-75 flex-wrap">
                                                    <div className="flex items-center gap-1">
                                                        <Clock size={12} />
                                                        {formatTimestamp(error.last_occurrence || error.timestamp)}
                                                    </div>
                                                    {error.occurrence_count > 1 && (
                                                        <span className="text-xs opacity-60">
                                                            First: {formatTimestamp(error.first_occurrence)}
                                                        </span>
                                                    )}
                                                </div>
                                            </div>
                                        </div>
                                        <button className="flex-shrink-0 p-1 hover:bg-black/30 rounded">
                                            {isExpanded ? <ChevronUp size={20} /> : <ChevronDown size={20} />}
                                        </button>
                                    </div>
                                </div>

                                {/* Expanded Details */}
                                {isExpanded && (
                                    <div className="border-t border-current/20 bg-black/30 p-4 space-y-3">
                                        {/* Trading Context */}
                                        {error.trading_context && (
                                            <div className="bg-blue-900/20 border border-blue-500/30 rounded-lg p-3">
                                                <div className="opacity-75 mb-2 flex items-center gap-2 text-sm font-semibold text-blue-400">
                                                    <TrendingUp size={16} />
                                                    Trading Context
                                                </div>
                                                <div className="grid grid-cols-2 md:grid-cols-3 gap-3 text-sm">
                                                    {error.trading_context.order_id && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Order ID</div>
                                                            <div className="font-mono text-blue-300">{error.trading_context.order_id}</div>
                                                        </div>
                                                    )}
                                                    {error.trading_context.symbol && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Symbol</div>
                                                            <div className="font-mono text-blue-300">{error.trading_context.symbol}</div>
                                                        </div>
                                                    )}
                                                    {error.trading_context.strategy && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Strategy</div>
                                                            <div className="font-mono text-blue-300">{error.trading_context.strategy}</div>
                                                        </div>
                                                    )}
                                                    {error.trading_context.broker && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Broker</div>
                                                            <div className="font-mono text-blue-300">{error.trading_context.broker}</div>
                                                        </div>
                                                    )}
                                                    {error.trading_context.market_price !== undefined && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Market Price</div>
                                                            <div className="font-mono text-blue-300">₹{error.trading_context.market_price}</div>
                                                        </div>
                                                    )}
                                                    {error.trading_context.account_balance !== undefined && (
                                                        <div>
                                                            <div className="text-xs opacity-70 mb-0.5">Account Balance</div>
                                                            <div className="font-mono text-blue-300">₹{error.trading_context.account_balance}</div>
                                                        </div>
                                                    )}
                                                </div>
                                            </div>
                                        )}

                                        <div className="grid grid-cols-2 gap-4 text-sm">
                                            <div>
                                                <div className="opacity-75 mb-1 flex items-center gap-1">
                                                    <FileText size={14} />
                                                    Logger
                                                </div>
                                                <div className="font-mono">{error.logger}</div>
                                            </div>
                                            <div>
                                                <div className="opacity-75 mb-1 flex items-center gap-1">
                                                    <Code size={14} />
                                                    Line
                                                </div>
                                                <div className="font-mono">
                                                    {error.pathname.split('/').pop()}:{error.line}
                                                </div>
                                            </div>
                                        </div>

                                        {error.exception && (
                                            <div>
                                                <div className="opacity-75 mb-2 flex items-center gap-1 text-sm">
                                                    <AlertTriangle size={14} />
                                                    Exception Details
                                                </div>
                                                <div className="bg-black/40 rounded p-3 font-mono text-xs">
                                                    <div className="text-red-400 mb-1">
                                                        {error.exception.type}: {error.exception.value}
                                                    </div>
                                                    <pre className="whitespace-pre-wrap text-gray-400 max-h-64 overflow-y-auto">
                                                        {error.exception.traceback}
                                                    </pre>
                                                </div>
                                            </div>
                                        )}
                                    </div>
                                )}
                            </div>
                        );
                    })
                )}
            </div>
        </div>
    );
};

export default ErrorLogViewer;
