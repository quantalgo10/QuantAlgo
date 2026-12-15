import { useState, useEffect, useCallback } from 'react';
import {
    AlertTriangle,
    XCircle,
    AlertCircle,
    CheckCircle,
    RefreshCw,
    Search,
    Filter,
    ChevronDown,
    ChevronUp,
    ChevronRight,
    Clock,
    Code,
    Globe,
    User,
    TrendingUp,
    Activity,
    Eye,
    EyeOff,
    Check,
    X,
    Layers,
    Terminal,
    Smartphone,
    Server,
    Bell,
    Send,
} from 'lucide-react';
import { buildApiUrl } from '../utils/env';

// Module-scoped so IssueDetail (and the list view) can both use it
const formatTime = (timestamp) => {
    if (!timestamp) return '-';
    const date = new Date(timestamp);
    if (Number.isNaN(date.getTime())) return '-';
    // Always show absolute IST so admin logs match market hours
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
};

const ErrorDashboard = () => {
    const [stats, setStats] = useState(null);
    const [issues, setIssues] = useState([]);
    const [events, setEvents] = useState([]);
    const [selectedIssue, setSelectedIssue] = useState(null);
    const [selectedEvent, setSelectedEvent] = useState(null);
    const [loading, setLoading] = useState(true);
    const [view, setView] = useState('issues'); // 'issues' or 'events'
    const [alertConfig, setAlertConfig] = useState(null);
    
    // Filters
    const [levelFilter, setLevelFilter] = useState('');
    const [sourceFilter, setSourceFilter] = useState('');
    const [statusFilter, setStatusFilter] = useState('unresolved');
    const [searchQuery, setSearchQuery] = useState('');

    const fetchData = useCallback(async () => {
        try {
            // 🛡️ Safe parallel fetch with individual error handling (v9.4)
            const results = await Promise.allSettled([
                fetch(buildApiUrl('/api/errors/stats')),
                fetch(buildApiUrl(`/api/errors/issues?limit=50&status=${statusFilter || ''}&level=${levelFilter}&source=${sourceFilter}`)),
                fetch(buildApiUrl(`/api/errors/events?limit=100&level=${levelFilter}&source=${sourceFilter}`)),
                fetch(buildApiUrl('/api/errors/alerts/config'))
            ]);

            // Process each result safely
            if (results[0].status === 'fulfilled' && results[0].value.ok) {
                const statsData = await results[0].value.json();
                if (statsData.success) setStats(statsData.stats);
            }
            if (results[1].status === 'fulfilled' && results[1].value.ok) {
                const issuesData = await results[1].value.json();
                if (issuesData.success) setIssues(issuesData.issues || []);
            }
            if (results[2].status === 'fulfilled' && results[2].value.ok) {
                const eventsData = await results[2].value.json();
                if (eventsData.success) setEvents(eventsData.events || []);
            }
            if (results[3].status === 'fulfilled' && results[3].value.ok) {
                const alertData = await results[3].value.json();
                if (alertData.success) setAlertConfig(alertData.config);
            }
        } catch (err) {
            console.error('Failed to fetch error data:', err);
        } finally {
            setLoading(false);
        }
    }, [statusFilter, levelFilter, sourceFilter]);

    const sendTestAlert = async () => {
        try {
            const res = await fetch(buildApiUrl('/api/errors/alerts/test'), { method: 'POST' });
            const data = await res.json();
            alert(data.message || (data.success ? 'Test alert sent!' : 'Failed to send'));
        } catch (err) {
            alert('Failed to send test alert: ' + err.message);
        }
    };

    const sendSummary = async () => {
        try {
            const res = await fetch(buildApiUrl('/api/errors/alerts/summary'), { method: 'POST' });
            const data = await res.json();
            alert(data.message || (data.success ? 'Summary sent!' : 'Failed to send'));
        } catch (err) {
            alert('Failed to send summary: ' + err.message);
        }
    };

    useEffect(() => {
        fetchData();
        const interval = setInterval(fetchData, 15000);
        return () => clearInterval(interval);
    }, [fetchData]);

    const fetchIssueDetails = async (issueId) => {
        try {
            const res = await fetch(buildApiUrl(`/api/errors/issues/${issueId}`));
            const data = await res.json();
            if (data.success) {
                setSelectedIssue(data.issue);
            }
        } catch (err) {
            console.error('Failed to fetch issue:', err);
        }
    };

    const fetchEventDetails = async (eventId) => {
        try {
            const res = await fetch(buildApiUrl(`/api/errors/events/${eventId}`));
            const data = await res.json();
            if (data.success) {
                setSelectedEvent(data.event);
            }
        } catch (err) {
            console.error('Failed to fetch event:', err);
        }
    };

    const updateIssueStatus = async (issueId, status) => {
        try {
            await fetch(buildApiUrl(`/api/errors/issues/${issueId}/status?status=${status}`), {
                method: 'PUT'
            });
            fetchData();
            if (selectedIssue?.id === issueId) {
                setSelectedIssue({ ...selectedIssue, status });
            }
        } catch (err) {
            console.error('Failed to update status:', err);
        }
    };

    const getLevelIcon = (level) => {
        switch (level) {
            case 'critical': return <XCircle className="w-4 h-4 text-red-500" />;
            case 'error': return <AlertTriangle className="w-4 h-4 text-orange-500" />;
            case 'warning': return <AlertCircle className="w-4 h-4 text-yellow-500" />;
            default: return <AlertCircle className="w-4 h-4 text-blue-500" />;
        }
    };

    const getLevelColor = (level) => {
        switch (level) {
            case 'critical': return 'bg-red-500/10 text-red-500 border-red-500/30';
            case 'error': return 'bg-orange-500/10 text-orange-500 border-orange-500/30';
            case 'warning': return 'bg-yellow-500/10 text-yellow-500 border-yellow-500/30';
            default: return 'bg-blue-500/10 text-blue-500 border-blue-500/30';
        }
    };

    const getSourceIcon = (source) => {
        switch (source) {
            case 'frontend': return <Smartphone className="w-4 h-4" />;
            case 'backend': return <Server className="w-4 h-4" />;
            default: return <Terminal className="w-4 h-4" />;
        }
    };

    const filteredIssues = issues.filter(issue => {
        if (searchQuery) {
            const query = searchQuery.toLowerCase();
            return issue.title?.toLowerCase().includes(query) ||
                   issue.exception_type?.toLowerCase().includes(query) ||
                   issue.module?.toLowerCase().includes(query);
        }
        return true;
    });

    if (loading) {
        return (
            <div className="flex items-center justify-center h-96">
                <RefreshCw className="w-8 h-8 animate-spin text-primary" />
            </div>
        );
    }

    // 🛡️ Safe stats with defaults to prevent null crashes (v9.4)
    const safeStats = stats || {};
    const safeSources = safeStats.by_source || {};

    return (
        <div className="space-y-6">
            {/* Stats Cards */}
            <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-6 gap-4">
                <StatCard
                    icon={<Layers className="w-5 h-5" />}
                    label="Total Issues"
                    value={safeStats.total_issues ?? 0}
                    color="primary"
                />
                <StatCard
                    icon={<AlertTriangle className="w-5 h-5" />}
                    label="Unresolved"
                    value={safeStats.unresolved_issues ?? 0}
                    color="loss"
                />
                <StatCard
                    icon={<Activity className="w-5 h-5" />}
                    label="Last Hour"
                    value={safeStats.events_last_hour ?? 0}
                    color="warning"
                />
                <StatCard
                    icon={<Clock className="w-5 h-5" />}
                    label="Last 24h"
                    value={safeStats.events_last_24h ?? 0}
                    color="secondary"
                />
                <StatCard
                    icon={<Server className="w-5 h-5" />}
                    label="Backend"
                    value={safeSources.backend ?? 0}
                    color="cyan"
                />
                <StatCard
                    icon={<Smartphone className="w-5 h-5" />}
                    label="Frontend"
                    value={safeSources.frontend ?? 0}
                    color="violet"
                />
            </div>

            {/* Filters & Alert Controls */}
            <div className="flex flex-wrap items-center gap-3 p-4 bg-dark-card rounded-xl border border-dark-border">
                <div className="relative flex-1 min-w-[200px]">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-dark-muted" />
                    <input
                        type="text"
                        placeholder="Search errors..."
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                        className="w-full pl-10 pr-4 py-2 bg-dark-bg border border-dark-border rounded-lg text-white placeholder-dark-muted focus:outline-none focus:border-primary/50"
                    />
                </div>
                
                <select
                    value={statusFilter}
                    onChange={(e) => setStatusFilter(e.target.value)}
                    className="px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary/50"
                >
                    <option value="">All Status</option>
                    <option value="unresolved">Unresolved</option>
                    <option value="resolved">Resolved</option>
                    <option value="ignored">Ignored</option>
                </select>
                
                <select
                    value={levelFilter}
                    onChange={(e) => setLevelFilter(e.target.value)}
                    className="px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary/50"
                >
                    <option value="">All Levels</option>
                    <option value="critical">Critical</option>
                    <option value="error">Error</option>
                    <option value="warning">Warning</option>
                </select>
                
                <select
                    value={sourceFilter}
                    onChange={(e) => setSourceFilter(e.target.value)}
                    className="px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary/50"
                >
                    <option value="">All Sources</option>
                    <option value="backend">Backend</option>
                    <option value="frontend">Frontend</option>
                </select>

                <button
                    onClick={fetchData}
                    className="flex items-center gap-2 px-4 py-2 bg-primary/10 hover:bg-primary/20 text-primary rounded-lg transition-colors"
                >
                    <RefreshCw className="w-4 h-4" />
                    Refresh
                </button>

                {/* Alert Controls */}
                <div className="flex items-center gap-2 ml-auto border-l border-dark-border pl-3">
                    {alertConfig && (
                        <span className={`flex items-center gap-1 text-xs ${alertConfig.telegram_enabled ? 'text-profit' : 'text-dark-muted'}`}>
                            <Bell className="w-3 h-3" />
                            {alertConfig.telegram_enabled ? 'Alerts ON' : 'Alerts OFF'}
                        </span>
                    )}
                    <button
                        onClick={sendTestAlert}
                        className="flex items-center gap-1 px-3 py-1.5 bg-yellow-500/10 hover:bg-yellow-500/20 text-yellow-500 rounded text-xs"
                        title="Send test alert to Telegram"
                    >
                        <Bell className="w-3 h-3" />
                        Test
                    </button>
                    <button
                        onClick={sendSummary}
                        className="flex items-center gap-1 px-3 py-1.5 bg-cyan-500/10 hover:bg-cyan-500/20 text-cyan-400 rounded text-xs"
                        title="Send daily summary to Telegram"
                    >
                        <Send className="w-3 h-3" />
                        Summary
                    </button>
                    <button
                        onClick={async () => {
                            if (confirm('Clear all error data? This cannot be undone.')) {
                                await fetch(buildApiUrl('/api/errors/clear'), { method: 'DELETE' });
                                fetchData();
                            }
                        }}
                        className="flex items-center gap-1 px-3 py-1.5 bg-red-500/10 hover:bg-red-500/20 text-red-400 rounded text-xs"
                        title="Clear all errors"
                    >
                        <X className="w-3 h-3" />
                        Clear
                    </button>
                </div>
            </div>

            {/* Main Content */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                {/* Issues List */}
                <div className="lg:col-span-2 bg-dark-card rounded-xl border border-dark-border overflow-hidden">
                    <div className="p-4 border-b border-dark-border flex items-center justify-between">
                        <h3 className="font-semibold text-white flex items-center gap-2">
                            <Layers className="w-5 h-5 text-primary" />
                            Issues ({filteredIssues.length})
                        </h3>
                        <div className="flex gap-2">
                            <button
                                onClick={() => setView('issues')}
                                className={`px-3 py-1 rounded text-sm ${view === 'issues' ? 'bg-primary text-white' : 'text-dark-muted hover:text-white'}`}
                            >
                                Issues
                            </button>
                            <button
                                onClick={() => setView('events')}
                                className={`px-3 py-1 rounded text-sm ${view === 'events' ? 'bg-primary text-white' : 'text-dark-muted hover:text-white'}`}
                            >
                                Events
                            </button>
                        </div>
                    </div>
                    
                    <div className="divide-y divide-dark-border max-h-[600px] overflow-y-auto">
                        {view === 'issues' ? (
                            filteredIssues.length === 0 ? (
                                <div className="p-8 text-center text-dark-muted">
                                    <CheckCircle className="w-12 h-12 mx-auto mb-3 text-profit" />
                                    <p>No issues found</p>
                                </div>
                            ) : (
                                filteredIssues.map((issue) => (
                                    <div
                                        key={issue.id}
                                        onClick={() => fetchIssueDetails(issue.id)}
                                        className={`p-4 hover:bg-dark-bg/50 cursor-pointer transition-colors ${
                                            selectedIssue?.id === issue.id ? 'bg-dark-bg/50 border-l-2 border-primary' : ''
                                        }`}
                                    >
                                        <div className="flex items-start gap-3">
                                            {getLevelIcon(issue.level)}
                                            <div className="flex-1 min-w-0">
                                                <div className="flex items-center gap-2 mb-1">
                                                    <span className={`px-2 py-0.5 rounded text-xs font-medium ${getLevelColor(issue.level)}`}>
                                                        {issue.level}
                                                    </span>
                                                    <span className="text-xs text-dark-muted flex items-center gap-1">
                                                        {getSourceIcon(issue.source)}
                                                        {issue.source}
                                                    </span>
                                                    {issue.status === 'resolved' && (
                                                        <span className="px-2 py-0.5 rounded text-xs bg-profit/10 text-profit">
                                                            Resolved
                                                        </span>
                                                    )}
                                                </div>
                                                <p className="text-sm text-white font-medium truncate">
                                                    {issue.title || issue.exception_value || issue.culprit || `Issue #${issue.id}`}
                                                </p>
                                                <p className="text-xs text-dark-muted mt-1">
                                                    {issue.exception_type || 'Error'} • {issue.culprit || issue.module || 'Unknown'}
                                                </p>
                                                <div className="flex items-center gap-4 mt-2 text-xs text-dark-muted">
                                                    <span className="flex items-center gap-1">
                                                        <Activity className="w-3 h-3" />
                                                        {issue.event_count} events
                                                    </span>
                                                    <span className="flex items-center gap-1">
                                                        <Clock className="w-3 h-3" />
                                                        {formatTime(issue.last_seen)}
                                                    </span>
                                                </div>
                                            </div>
                                            <ChevronRight className="w-4 h-4 text-dark-muted" />
                                        </div>
                                    </div>
                                ))
                            )
                        ) : (
                            events.length === 0 ? (
                                <div className="p-8 text-center text-dark-muted">
                                    <CheckCircle className="w-12 h-12 mx-auto mb-3 text-profit" />
                                    <p>No events found</p>
                                </div>
                            ) : (
                                events.map((event) => (
                                    <div
                                        key={event.event_id}
                                        onClick={() => fetchEventDetails(event.event_id)}
                                        className={`p-4 hover:bg-dark-bg/50 cursor-pointer transition-colors ${
                                            selectedEvent?.event_id === event.event_id ? 'bg-dark-bg/50 border-l-2 border-primary' : ''
                                        }`}
                                    >
                                        <div className="flex items-start gap-3">
                                            {getLevelIcon(event.level)}
                                            <div className="flex-1 min-w-0">
                                                <p className="text-sm text-white truncate">{event.message}</p>
                                                <div className="flex items-center gap-3 mt-1 text-xs text-dark-muted">
                                                    <span>{event.module || event.source}</span>
                                                    <span>{formatTime(event.timestamp)}</span>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                ))
                            )
                        )}
                    </div>
                </div>

                {/* Detail Panel */}
                <div className="bg-dark-card rounded-xl border border-dark-border overflow-hidden">
                    <div className="p-4 border-b border-dark-border">
                        <h3 className="font-semibold text-white">Details</h3>
                    </div>
                    
                    {selectedIssue ? (
                        <IssueDetail 
                            issue={selectedIssue} 
                            onStatusChange={(status) => updateIssueStatus(selectedIssue.id, status)}
                            onClose={() => setSelectedIssue(null)}
                        />
                    ) : selectedEvent ? (
                        <EventDetail 
                            event={selectedEvent}
                            onClose={() => setSelectedEvent(null)}
                        />
                    ) : (
                        <div className="p-8 text-center text-dark-muted">
                            <Eye className="w-12 h-12 mx-auto mb-3 opacity-50" />
                            <p>Select an issue or event to view details</p>
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};

// Stat Card Component
const StatCard = ({ icon, label, value, color }) => {
    const colorClasses = {
        primary: 'bg-primary/10 text-primary',
        profit: 'bg-profit/10 text-profit',
        loss: 'bg-loss/10 text-loss',
        warning: 'bg-yellow-500/10 text-yellow-500',
        secondary: 'bg-secondary/10 text-secondary',
        cyan: 'bg-cyan-500/10 text-cyan-400',
        violet: 'bg-violet-500/10 text-violet-400',
    };

    return (
        <div className="bg-dark-card rounded-xl border border-dark-border p-4">
            <div className={`inline-flex p-2 rounded-lg ${colorClasses[color]} mb-2`}>{icon}</div>
            <p className="text-2xl font-bold text-white">{value}</p>
            <p className="text-xs text-dark-muted">{label}</p>
        </div>
    );
};

// Issue Detail Component
const IssueDetail = ({ issue, onStatusChange, onClose }) => {
    return (
        <div className="p-4 space-y-4 max-h-[600px] overflow-y-auto">
            <div className="flex items-center justify-between">
                <span className={`px-2 py-1 rounded text-xs font-medium ${
                    issue.level === 'critical' ? 'bg-red-500/10 text-red-500' :
                    issue.level === 'error' ? 'bg-orange-500/10 text-orange-500' :
                    'bg-yellow-500/10 text-yellow-500'
                }`}>
                    {issue.level?.toUpperCase()}
                </span>
                <button onClick={onClose} className="p-1 hover:bg-dark-border rounded">
                    <X className="w-4 h-4 text-dark-muted" />
                </button>
            </div>
            
            <div>
                <p className="text-xs text-dark-muted mb-1">Exception</p>
                <p className="text-sm text-white font-mono">{issue.exception_type}</p>
            </div>
            
            <div>
                <p className="text-xs text-dark-muted mb-1">Message</p>
                <p className="text-sm text-white">{issue.title}</p>
            </div>
            
            <div>
                <p className="text-xs text-dark-muted mb-1">Location</p>
                <p className="text-sm text-white font-mono">{issue.culprit || `${issue.module}.${issue.function}`}</p>
            </div>
            
            <div className="grid grid-cols-2 gap-4">
                <div>
                    <p className="text-xs text-dark-muted mb-1">Events</p>
                    <p className="text-lg font-bold text-white">{issue.event_count}</p>
                </div>
                <div>
                    <p className="text-xs text-dark-muted mb-1">First Seen</p>
                    <p className="text-sm text-white">{formatTime(issue.first_seen)}</p>
                </div>
            </div>

            <div className="pt-4 border-t border-dark-border">
                <p className="text-xs text-dark-muted mb-2">Actions</p>
                <div className="flex flex-wrap gap-2">
                    {issue.status !== 'resolved' && (
                        <button
                            onClick={() => onStatusChange('resolved')}
                            className="flex items-center gap-1 px-3 py-1.5 bg-profit/10 text-profit rounded text-sm hover:bg-profit/20"
                        >
                            <Check className="w-4 h-4" />
                            Resolve
                        </button>
                    )}
                    {issue.status !== 'ignored' && (
                        <button
                            onClick={() => onStatusChange('ignored')}
                            className="flex items-center gap-1 px-3 py-1.5 bg-dark-border text-dark-muted rounded text-sm hover:text-white"
                        >
                            <EyeOff className="w-4 h-4" />
                            Ignore
                        </button>
                    )}
                    {issue.status !== 'unresolved' && (
                        <button
                            onClick={() => onStatusChange('unresolved')}
                            className="flex items-center gap-1 px-3 py-1.5 bg-dark-border text-dark-muted rounded text-sm hover:text-white"
                        >
                            Reopen
                        </button>
                    )}
                </div>
            </div>
        </div>
    );
};

// Event Detail Component
const EventDetail = ({ event, onClose }) => {
    const [showBreadcrumbs, setShowBreadcrumbs] = useState(false);
    const [showStacktrace, setShowStacktrace] = useState(true);
    
    return (
        <div className="p-4 space-y-4 max-h-[500px] overflow-y-auto">
            <div className="flex items-center justify-between">
                <span className="text-xs text-dark-muted font-mono">{event.event_id?.slice(0, 8)}</span>
                <button onClick={onClose} className="p-1 hover:bg-dark-border rounded">
                    <X className="w-4 h-4 text-dark-muted" />
                </button>
            </div>
            
            <div>
                <p className="text-xs text-dark-muted mb-1">Message</p>
                <p className="text-sm text-white">{event.message}</p>
            </div>
            
            {event.exception_type && (
                <div>
                    <p className="text-xs text-dark-muted mb-1">Exception</p>
                    <p className="text-sm text-red-400 font-mono">{event.exception_type}: {event.exception_value}</p>
                </div>
            )}
            
            {/* Stacktrace */}
            {event.stacktrace && event.stacktrace.length > 0 && (
                <div>
                    <button
                        onClick={() => setShowStacktrace(!showStacktrace)}
                        className="flex items-center gap-2 text-xs text-dark-muted hover:text-white mb-2"
                    >
                        {showStacktrace ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                        Stacktrace ({event.stacktrace.length} frames)
                    </button>
                    {showStacktrace && (
                        <div className="bg-dark-bg rounded p-3 space-y-2 max-h-48 overflow-y-auto">
                            {event.stacktrace.map((frame, i) => (
                                <div key={i} className="text-xs font-mono">
                                    <p className="text-cyan-400">{frame.function || '<anonymous>'}</p>
                                    <p className="text-dark-muted">{frame.filename}:{frame.lineno}</p>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            )}
            
            {/* Breadcrumbs */}
            {event.breadcrumbs && event.breadcrumbs.length > 0 && (
                <div>
                    <button
                        onClick={() => setShowBreadcrumbs(!showBreadcrumbs)}
                        className="flex items-center gap-2 text-xs text-dark-muted hover:text-white mb-2"
                    >
                        {showBreadcrumbs ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                        Breadcrumbs ({event.breadcrumbs.length})
                    </button>
                    {showBreadcrumbs && (
                        <div className="bg-dark-bg rounded p-3 space-y-2 max-h-48 overflow-y-auto">
                            {event.breadcrumbs.map((bc, i) => (
                                <div key={i} className="text-xs border-l-2 border-dark-border pl-2">
                                    <p className="text-white">{bc.message}</p>
                                    <p className="text-dark-muted">{bc.category} • {bc.type}</p>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            )}
            
            {/* Trading Context */}
            {event.trading_context && (
                <div>
                    <p className="text-xs text-dark-muted mb-1">Trading Context</p>
                    <div className="bg-dark-bg rounded p-3 text-xs font-mono">
                        <pre className="text-cyan-400">{JSON.stringify(event.trading_context, null, 2)}</pre>
                    </div>
                </div>
            )}
            
            {/* Request */}
            {event.request && event.request.method && (
                <div>
                    <p className="text-xs text-dark-muted mb-1">Request</p>
                    <p className="text-sm text-white font-mono">
                        {event.request.method} {event.request.url}
                    </p>
                </div>
            )}
        </div>
    );
};

export default ErrorDashboard;
