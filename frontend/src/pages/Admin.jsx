import { useEffect, useState, useCallback } from 'react';
import {
    Users,
    Activity,
    Clock,
    Shield,
    UserCheck,
    UserX,
    RefreshCw,
    Search,
    LogOut,
    Monitor,
    Smartphone,
    Globe,
    AlertTriangle,
    CheckCircle,
    XCircle,
    TrendingUp,
    Edit3,
    Trash2,
    Key,
    X,
    ArrowLeft,
    Home,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { buildApiUrl } from '../utils/env';
import InstrumentConfig from './InstrumentConfig';
import ErrorLogViewer from '../components/ErrorLogViewer';
import OpsDashboard from './OpsDashboard';
import ErrorDashboard from '../components/ErrorDashboard';
import { Bug } from 'lucide-react';

const Admin = () => {
    const navigate = useNavigate();
    const [stats, setStats] = useState(null);
    const [sessions, setSessions] = useState([]);
    const [users, setUsers] = useState([]);
    const [events, setEvents] = useState([]);
    const [activeTab, setActiveTab] = useState('sessions');
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState(null);
    const [searchQuery, setSearchQuery] = useState('');
    const [refreshing, setRefreshing] = useState(false);

    // Modal states
    const [editModal, setEditModal] = useState({ open: false, user: null });
    const [deleteModal, setDeleteModal] = useState({ open: false, user: null });
    const [resetPasswordModal, setResetPasswordModal] = useState({ open: false, user: null });
    const [actionLoading, setActionLoading] = useState(false);

    const fetchData = useCallback(async () => {
        try {
            setError(null);
            const [statsRes, sessionsRes, usersRes, eventsRes] = await Promise.all([
                fetch(buildApiUrl('/api/admin/stats'), { credentials: 'include' }),
                fetch(buildApiUrl('/api/admin/sessions'), { credentials: 'include' }),
                fetch(buildApiUrl('/api/admin/users'), { credentials: 'include' }),
                fetch(buildApiUrl('/api/admin/auth-events?limit=100'), { credentials: 'include' }),
            ]);

            const statsData = await statsRes.json();
            const sessionsData = await sessionsRes.json();
            const usersData = await usersRes.json();
            const eventsData = await eventsRes.json();

            if (statsData.success) setStats(statsData.stats);
            if (sessionsData.success) setSessions(sessionsData.sessions);
            if (usersData.success) setUsers(usersData.users);
            if (eventsData.success) setEvents(eventsData.events);
        } catch (err) {
            setError('Failed to fetch admin data');
            console.error('Admin fetch error:', err);
        } finally {
            setLoading(false);
            setRefreshing(false);
        }
    }, []);

    useEffect(() => {
        fetchData();
        const interval = setInterval(fetchData, 30000);
        return () => clearInterval(interval);
    }, [fetchData]);

    const handleRefresh = () => {
        setRefreshing(true);
        fetchData();
    };

    const handleForceLogout = async (sessionId) => {
        if (!confirm('Are you sure you want to force logout this session?')) return;
        try {
            const res = await fetch(buildApiUrl(`/api/admin/sessions/${sessionId}`), { method: 'DELETE', credentials: 'include' });
            const data = await res.json();
            if (data.success) fetchData();
        } catch (err) {
            console.error('Force logout error:', err);
        }
    };

    const handleLogout = async () => {
        if (!confirm('Are you sure you want to logout?')) return;
        try {
            await fetch(buildApiUrl('/api/admin/logout'), { method: 'POST', credentials: 'include' });
            window.location.href = '/admin/login';
        } catch (err) {
            console.error('Logout failed:', err);
            window.location.href = '/admin/login';
        }
    };

    // User Actions
    const handleEditUser = async (e) => {
        e.preventDefault();
        setActionLoading(true);
        const formData = new FormData(e.target);
        try {
            const res = await fetch(buildApiUrl(`/api/admin/users/${editModal.user.id}`), {
                method: 'PUT',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    full_name: formData.get('full_name'),
                    username: formData.get('username'),
                }),
            });
            const data = await res.json();
            if (data.success) {
                setEditModal({ open: false, user: null });
                fetchData();
            } else {
                alert(data.detail || 'Failed to update user');
            }
        } catch (err) {
            console.error('Edit user error:', err);
            alert('Failed to update user');
        } finally {
            setActionLoading(false);
        }
    };

    const handleDeleteUser = async () => {
        setActionLoading(true);
        try {
            const res = await fetch(buildApiUrl(`/api/admin/users/${deleteModal.user.id}`), {
                method: 'DELETE',
                credentials: 'include',
            });
            const data = await res.json();
            if (data.success) {
                setDeleteModal({ open: false, user: null });
                fetchData();
            } else {
                alert(data.detail || 'Failed to delete user');
            }
        } catch (err) {
            console.error('Delete user error:', err);
            alert('Failed to delete user');
        } finally {
            setActionLoading(false);
        }
    };

    const handleResetPassword = async (e) => {
        e.preventDefault();
        setActionLoading(true);
        const formData = new FormData(e.target);
        const newPassword = formData.get('new_password');
        const confirmPassword = formData.get('confirm_password');

        if (newPassword !== confirmPassword) {
            alert('Passwords do not match');
            setActionLoading(false);
            return;
        }

        try {
            const res = await fetch(buildApiUrl(`/api/admin/users/${resetPasswordModal.user.id}/reset-password`), {
                method: 'POST',
                credentials: 'include',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ new_password: newPassword }),
            });
            const data = await res.json();
            if (data.success) {
                setResetPasswordModal({ open: false, user: null });
                alert(data.message);
                fetchData();
            } else {
                alert(data.detail || 'Failed to reset password');
            }
        } catch (err) {
            console.error('Reset password error:', err);
            alert('Failed to reset password');
        } finally {
            setActionLoading(false);
        }
    };

    const handleForceLogoutUser = async (username) => {
        if (!confirm(`Force logout all sessions for ${username}?`)) return;
        try {
            const res = await fetch(buildApiUrl(`/api/admin/users/${username}/sessions`), {
                method: 'DELETE',
                credentials: 'include',
            });
            const data = await res.json();
            if (data.success) fetchData();
        } catch (err) {
            console.error('Force logout user error:', err);
        }
    };

    const formatDate = (dateStr) => {
        if (!dateStr) return '-';
        const date = new Date(dateStr);
        return date.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
    };

    const formatTimeAgo = (dateStr) => {
        if (!dateStr) return '-';
        const date = new Date(dateStr);
        const now = new Date();
        const diffMs = now - date;
        const diffMins = Math.floor(diffMs / 60000);
        const diffHours = Math.floor(diffMins / 60);
        const diffDays = Math.floor(diffHours / 24);
        if (diffMins < 1) return 'Just now';
        if (diffMins < 60) return `${diffMins}m ago`;
        if (diffHours < 24) return `${diffHours}h ago`;
        return `${diffDays}d ago`;
    };

    const getDeviceIcon = (deviceInfo) => {
        const type = deviceInfo?.device_type || 'desktop';
        if (type === 'mobile') return <Smartphone className="w-4 h-4" />;
        return <Monitor className="w-4 h-4" />;
    };

    const filteredSessions = sessions.filter(s =>
        s.username?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        s.full_name?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        s.ip_address?.includes(searchQuery)
    );

    const filteredUsers = users.filter(u =>
        u.username?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        u.full_name?.toLowerCase().includes(searchQuery.toLowerCase())
    );

    const filteredEvents = events.filter(e =>
        e.username?.toLowerCase().includes(searchQuery.toLowerCase()) ||
        e.event_type?.toLowerCase().includes(searchQuery.toLowerCase())
    );

    if (loading) {
        return (
            <div className="min-h-screen bg-dark-bg flex items-center justify-center">
                <div className="flex flex-col items-center gap-4">
                    <div className="w-12 h-12 rounded-full border-4 border-primary/30 border-t-primary animate-spin" />
                    <p className="text-dark-muted">Loading admin dashboard...</p>
                </div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-dark-bg">
            {/* Header */}
            <div className="bg-dark-card border-b border-dark-border sticky top-0 z-10">
                <div className="w-full px-4 sm:px-6 lg:px-8">
                    <div className="flex items-center justify-between h-16">
                        <div className="flex items-center gap-3">
                            {/* Back to Dashboard Button */}
                            <button
                                onClick={() => navigate('/dashboard')}
                                className="p-2 rounded-lg bg-dark-bg hover:bg-white/10 text-dark-muted hover:text-white transition-colors"
                                title="Back to Dashboard"
                            >
                                <ArrowLeft className="w-5 h-5" />
                            </button>
                            <div className="p-2 rounded-lg bg-primary/10">
                                <Shield className="w-6 h-6 text-primary" />
                            </div>
                            <div>
                                <h1 className="text-xl font-bold text-white">Admin Dashboard</h1>
                                <p className="text-xs text-dark-muted">User Session Management</p>
                            </div>
                        </div>
                        <div className="flex items-center gap-4">
                            <div className="relative">
                                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-dark-muted" />
                                <input
                                    type="text"
                                    placeholder="Search..."
                                    value={searchQuery}
                                    onChange={(e) => setSearchQuery(e.target.value)}
                                    className="pl-9 pr-4 py-2 bg-dark-bg border border-dark-border rounded-lg text-sm text-white placeholder-dark-muted focus:outline-none focus:border-primary/50 w-64"
                                />
                            </div>
                            <button
                                onClick={handleRefresh}
                                disabled={refreshing}
                                className="flex items-center gap-2 px-4 py-2 bg-primary/10 hover:bg-primary/20 text-primary rounded-lg transition-colors disabled:opacity-50"
                            >
                                <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin' : ''}`} />
                                Refresh
                            </button>
                            <button
                                onClick={handleLogout}
                                className="flex items-center gap-2 px-4 py-2 bg-loss/10 hover:bg-loss/20 text-loss rounded-lg transition-colors"
                            >
                                <LogOut className="w-4 h-4" />
                                Logout
                            </button>
                        </div>
                    </div>
                </div>
            </div>

            <div className="w-full px-4 sm:px-6 lg:px-8 py-8">
                {error && (
                    <div className="mb-6 p-4 rounded-xl bg-loss/10 border border-loss/20 flex items-center gap-3">
                        <AlertTriangle className="w-5 h-5 text-loss" />
                        <p className="text-sm text-loss">{error}</p>
                    </div>
                )}

                {/* Stats Cards */}
                <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-4 mb-8">
                    <StatCard icon={<Users className="w-5 h-5" />} label="Total Users" value={stats?.total_users || 0} color="primary" />
                    <StatCard icon={<Activity className="w-5 h-5" />} label="Active Sessions" value={stats?.active_sessions || 0} color="profit" />
                    <StatCard icon={<UserCheck className="w-5 h-5" />} label="Users Online" value={stats?.active_users || 0} color="secondary" />
                    <StatCard icon={<TrendingUp className="w-5 h-5" />} label="Logins Today" value={stats?.logins_today || 0} color="cyan" />
                    <StatCard icon={<Users className="w-5 h-5" />} label="Signups Today" value={stats?.signups_today || 0} color="violet" />
                    <StatCard icon={<UserX className="w-5 h-5" />} label="Failed Logins" value={stats?.failed_logins_today || 0} color="loss" />
                </div>

                {/* Tabs */}
                <div className="flex gap-2 mb-6 flex-wrap">
                    {[
                        { id: 'sessions', label: 'Active Sessions', count: sessions.length },
                        { id: 'users', label: 'Users', count: users.length },
                        { id: 'events', label: 'Auth Events', count: events.length },
                        { id: 'operations', label: 'Operations', count: null, icon: Activity },
                        { id: 'instruments', label: 'Instruments', count: null },
                        { id: 'issues', label: 'Issues', count: null, icon: Bug },
                    ].map(tab => (
                        <button
                            key={tab.id}
                            onClick={() => setActiveTab(tab.id)}
                            className={`px-4 py-2 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 ${activeTab === tab.id ? 'bg-primary text-primary-foreground' : 'bg-dark-card text-dark-muted hover:bg-dark-border hover:text-white'}`}
                        >
                            {tab.icon && <tab.icon size={16} />}
                            {tab.label}
                            {tab.count !== null && <span className="ml-2 px-1.5 py-0.5 rounded-full bg-white/10 text-xs">{tab.count}</span>}
                        </button>
                    ))}
                </div>

                {/* Active Sessions Tab */}
                {activeTab === 'sessions' && (
                    <div className="bg-dark-card rounded-xl border border-dark-border overflow-hidden">
                        <div className="overflow-x-auto">
                            <table className="w-full">
                                <thead>
                                    <tr className="bg-dark-bg/50">
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">User</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Device</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">IP Address</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Last Activity</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Session Start</th>
                                        <th className="px-4 py-3 text-right text-xs font-medium text-dark-muted uppercase">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-dark-border">
                                    {filteredSessions.length === 0 ? (
                                        <tr><td colSpan={6} className="px-4 py-8 text-center text-dark-muted">No active sessions found</td></tr>
                                    ) : (
                                        filteredSessions.map((session) => (
                                            <tr key={session.session_id} className="hover:bg-dark-bg/30 transition-colors">
                                                <td className="px-4 py-3">
                                                    <div>
                                                        <p className="font-medium text-white">{session.full_name}</p>
                                                        <p className="text-xs text-dark-muted">@{session.username}</p>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3">
                                                    <div className="flex items-center gap-2 text-dark-muted">
                                                        {getDeviceIcon(session.device_info)}
                                                        <span className="text-sm">{session.device_info?.browser || 'Unknown'} / {session.device_info?.os || 'Unknown'}</span>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3">
                                                    <div className="flex items-center gap-2 text-dark-muted">
                                                        <Globe className="w-4 h-4" />
                                                        <span className="text-sm font-mono">{session.ip_address || '-'}</span>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3">
                                                    <div className="flex items-center gap-2">
                                                        <div className="w-2 h-2 rounded-full bg-profit animate-pulse" />
                                                        <span className="text-sm text-white">{formatTimeAgo(session.last_activity)}</span>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3 text-sm text-dark-muted">{formatDate(session.created_at)}</td>
                                                <td className="px-4 py-3 text-right">
                                                    <button onClick={() => handleForceLogout(session.session_id)} className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-loss/10 text-loss hover:bg-loss/20 transition-colors text-xs font-medium">
                                                        <LogOut className="w-3 h-3" /> Force Logout
                                                    </button>
                                                </td>
                                            </tr>
                                        ))
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                )}

                {/* Users Tab */}
                {activeTab === 'users' && (
                    <div className="bg-dark-card rounded-xl border border-dark-border overflow-hidden">
                        <div className="overflow-x-auto">
                            <table className="w-full">
                                <thead>
                                    <tr className="bg-dark-bg/50">
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">User</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Registered</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Last Login</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Sessions</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Status</th>
                                        <th className="px-4 py-3 text-right text-xs font-medium text-dark-muted uppercase">Actions</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-dark-border">
                                    {filteredUsers.length === 0 ? (
                                        <tr><td colSpan={6} className="px-4 py-8 text-center text-dark-muted">No users found</td></tr>
                                    ) : (
                                        filteredUsers.map((user) => (
                                            <tr key={user.id} className="hover:bg-dark-bg/30 transition-colors">
                                                <td className="px-4 py-3">
                                                    <div>
                                                        <p className="font-medium text-white">{user.full_name}</p>
                                                        <p className="text-xs text-dark-muted">@{user.username}</p>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3 text-sm text-dark-muted">{formatDate(user.created_at)}</td>
                                                <td className="px-4 py-3 text-sm text-dark-muted">{user.last_login ? formatTimeAgo(user.last_login) : 'Never'}</td>
                                                <td className="px-4 py-3">
                                                    <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${user.active_sessions > 0 ? 'bg-profit/10 text-profit' : 'bg-dark-bg text-dark-muted'}`}>
                                                        {user.active_sessions}
                                                    </span>
                                                </td>
                                                <td className="px-4 py-3">
                                                    {user.active_sessions > 0 ? (
                                                        <span className="inline-flex items-center gap-1 text-xs text-profit">
                                                            <div className="w-2 h-2 rounded-full bg-profit animate-pulse" /> Online
                                                        </span>
                                                    ) : (
                                                        <span className="text-xs text-dark-muted">Offline</span>
                                                    )}
                                                </td>
                                                <td className="px-4 py-3">
                                                    <div className="flex items-center justify-end gap-1">
                                                        <button onClick={() => setEditModal({ open: true, user })} className="p-1.5 rounded-lg hover:bg-primary/10 text-dark-muted hover:text-primary transition-colors" title="Edit user">
                                                            <Edit3 className="w-4 h-4" />
                                                        </button>
                                                        <button onClick={() => setResetPasswordModal({ open: true, user })} className="p-1.5 rounded-lg hover:bg-yellow-500/10 text-dark-muted hover:text-yellow-500 transition-colors" title="Reset password">
                                                            <Key className="w-4 h-4" />
                                                        </button>
                                                        {user.active_sessions > 0 && (
                                                            <button onClick={() => handleForceLogoutUser(user.username)} className="p-1.5 rounded-lg hover:bg-orange-500/10 text-dark-muted hover:text-orange-500 transition-colors" title="Force logout all">
                                                                <LogOut className="w-4 h-4" />
                                                            </button>
                                                        )}
                                                        <button onClick={() => setDeleteModal({ open: true, user })} className="p-1.5 rounded-lg hover:bg-loss/10 text-dark-muted hover:text-loss transition-colors" title="Delete user">
                                                            <Trash2 className="w-4 h-4" />
                                                        </button>
                                                    </div>
                                                </td>
                                            </tr>
                                        ))
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                )}

                {/* Auth Events Tab */}
                {activeTab === 'events' && (
                    <div className="bg-dark-card rounded-xl border border-dark-border overflow-hidden">
                        <div className="overflow-x-auto">
                            <table className="w-full">
                                <thead>
                                    <tr className="bg-dark-bg/50">
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Time</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">User</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Event</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Status</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">IP</th>
                                        <th className="px-4 py-3 text-left text-xs font-medium text-dark-muted uppercase">Note</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-dark-border">
                                    {filteredEvents.length === 0 ? (
                                        <tr><td colSpan={6} className="px-4 py-8 text-center text-dark-muted">No auth events found</td></tr>
                                    ) : (
                                        filteredEvents.map((event) => (
                                            <tr key={event.id} className="hover:bg-dark-bg/30 transition-colors">
                                                <td className="px-4 py-3">
                                                    <div className="flex items-center gap-2 text-dark-muted">
                                                        <Clock className="w-4 h-4" />
                                                        <span className="text-sm">{formatTimeAgo(event.created_at)}</span>
                                                    </div>
                                                </td>
                                                <td className="px-4 py-3 text-sm font-medium text-white">@{event.username}</td>
                                                <td className="px-4 py-3">
                                                    <span className={`inline-flex items-center px-2 py-1 rounded-full text-xs font-medium ${event.event_type === 'login' ? 'bg-primary/10 text-primary' :
                                                        event.event_type === 'signup' ? 'bg-profit/10 text-profit' :
                                                            event.event_type === 'logout' ? 'bg-yellow-500/10 text-yellow-500' :
                                                                'bg-dark-bg text-dark-muted'
                                                        }`}>
                                                        {event.event_type}
                                                    </span>
                                                </td>
                                                <td className="px-4 py-3">
                                                    {event.success ? (
                                                        <span className="inline-flex items-center gap-1 text-xs text-profit"><CheckCircle className="w-3 h-3" /> Success</span>
                                                    ) : (
                                                        <span className="inline-flex items-center gap-1 text-xs text-loss"><XCircle className="w-3 h-3" /> Failed</span>
                                                    )}
                                                </td>
                                                <td className="px-4 py-3 text-sm font-mono text-dark-muted">{event.ip_address || '-'}</td>
                                                <td className="px-4 py-3 text-sm text-dark-muted truncate max-w-[200px]">{event.note || '-'}</td>
                                            </tr>
                                        ))
                                    )}
                                </tbody>
                            </table>
                        </div>
                    </div>
                )}

                {/* Operations Dashboard Tab */}
                {activeTab === 'operations' && (
                    <OpsDashboard />
                )}

                {/* Instruments Tab */}
                {activeTab === 'instruments' && (
                    <InstrumentConfig />
                )}

                {/* Issues = Sentry-lite: tracker + raw logs in one place */}
                {activeTab === 'issues' && (
                    <div className="space-y-6">
                        <div>
                            <h2 className="text-lg font-semibold text-white mb-1">Issues</h2>
                            <p className="text-sm text-dark-muted mb-4">
                                Grouped app problems and recent error log detail (one place).
                            </p>
                            <ErrorDashboard />
                        </div>
                        <div className="border-t border-dark-border pt-6">
                            <h3 className="text-sm font-medium text-dark-muted mb-3 uppercase tracking-wide">
                                Recent error log
                            </h3>
                            <ErrorLogViewer />
                        </div>
                    </div>
                )}
            </div>

            {/* Edit User Modal */}
            {editModal.open && (
                <Modal title="Edit User" onClose={() => setEditModal({ open: false, user: null })}>
                    <form onSubmit={handleEditUser} className="space-y-4">
                        <div>
                            <label className="block text-sm font-medium text-dark-muted mb-1">Full Name</label>
                            <input name="full_name" defaultValue={editModal.user?.full_name} className="w-full px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary" required />
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-dark-muted mb-1">Username</label>
                            <input name="username" defaultValue={editModal.user?.username} className="w-full px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary" required />
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <button type="button" onClick={() => setEditModal({ open: false, user: null })} className="px-4 py-2 text-dark-muted hover:text-white transition-colors">Cancel</button>
                            <button type="submit" disabled={actionLoading} className="px-4 py-2 bg-primary text-primary-foreground rounded-lg hover:bg-primary/90 disabled:opacity-50">{actionLoading ? 'Saving...' : 'Save Changes'}</button>
                        </div>
                    </form>
                </Modal>
            )}

            {/* Delete User Modal */}
            {deleteModal.open && (
                <Modal title="Delete User" onClose={() => setDeleteModal({ open: false, user: null })}>
                    <div className="space-y-4">
                        <div className="p-4 rounded-lg bg-loss/10 border border-loss/20">
                            <p className="text-sm text-loss">This action cannot be undone. This will permanently delete the user <strong>@{deleteModal.user?.username}</strong> and all their sessions.</p>
                        </div>
                        <div className="flex justify-end gap-2 pt-2">
                            <button onClick={() => setDeleteModal({ open: false, user: null })} className="px-4 py-2 text-dark-muted hover:text-white transition-colors">Cancel</button>
                            <button onClick={handleDeleteUser} disabled={actionLoading} className="px-4 py-2 bg-loss text-white rounded-lg hover:bg-loss/90 disabled:opacity-50">{actionLoading ? 'Deleting...' : 'Delete User'}</button>
                        </div>
                    </div>
                </Modal>
            )}

            {/* Reset Password Modal */}
            {resetPasswordModal.open && (
                <Modal title="Reset Password" onClose={() => setResetPasswordModal({ open: false, user: null })}>
                    <form onSubmit={handleResetPassword} className="space-y-4">
                        <p className="text-sm text-dark-muted">Reset password for <strong className="text-white">@{resetPasswordModal.user?.username}</strong></p>
                        <div>
                            <label className="block text-sm font-medium text-dark-muted mb-1">New Password</label>
                            <input name="new_password" type="password" minLength={6} className="w-full px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary" required />
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-dark-muted mb-1">Confirm Password</label>
                            <input name="confirm_password" type="password" minLength={6} className="w-full px-3 py-2 bg-dark-bg border border-dark-border rounded-lg text-white focus:outline-none focus:border-primary" required />
                        </div>
                        <p className="text-xs text-yellow-500">⚠️ All active sessions will be terminated after password reset.</p>
                        <div className="flex justify-end gap-2 pt-2">
                            <button type="button" onClick={() => setResetPasswordModal({ open: false, user: null })} className="px-4 py-2 text-dark-muted hover:text-white transition-colors">Cancel</button>
                            <button type="submit" disabled={actionLoading} className="px-4 py-2 bg-yellow-500 text-black font-medium rounded-lg hover:bg-yellow-400 disabled:opacity-50">{actionLoading ? 'Resetting...' : 'Reset Password'}</button>
                        </div>
                    </form>
                </Modal>
            )}
        </div>
    );
};

// Stat Card Component
const StatCard = ({ icon, label, value, color }) => {
    const colorClasses = {
        primary: 'bg-primary/10 text-primary',
        profit: 'bg-profit/10 text-profit',
        loss: 'bg-loss/10 text-loss',
        secondary: 'bg-secondary/10 text-secondary',
        cyan: 'bg-cyan-500/10 text-cyan-400',
        violet: 'bg-violet-500/10 text-violet-400',
    };

    return (
        <div className="bg-dark-card rounded-xl border border-dark-border p-4">
            <div className={`inline-flex p-2 rounded-lg ${colorClasses[color]} mb-3`}>{icon}</div>
            <p className="text-2xl font-bold text-white">{value}</p>
            <p className="text-xs text-dark-muted">{label}</p>
        </div>
    );
};

// Modal Component
const Modal = ({ title, children, onClose }) => (
    <div className="fixed inset-0 z-50 flex items-center justify-center">
        <div className="absolute inset-0 bg-black/60 backdrop-blur-sm" onClick={onClose} />
        <div className="relative bg-dark-card border border-dark-border rounded-xl p-6 w-full max-w-md mx-4 shadow-2xl">
            <div className="flex items-center justify-between mb-4">
                <h3 className="text-lg font-semibold text-white">{title}</h3>
                <button onClick={onClose} className="p-1 rounded-lg hover:bg-dark-border text-dark-muted hover:text-white transition-colors">
                    <X className="w-5 h-5" />
                </button>
            </div>
            {children}
        </div>
    </div>
);

export default Admin;

