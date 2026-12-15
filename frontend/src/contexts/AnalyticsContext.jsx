import { createContext, useContext, useState, useEffect, useCallback, useMemo } from 'react';
import { buildApiUrl } from '../utils/env';

/** Safe defaults — never crash the app if a consumer mounts outside the provider (HMR / partial trees). */
const defaultAnalytics = {
  systemHealth: null,
  tradingMetrics: null,
  performanceMetrics: null,
  analytics: null,
  recentErrors: [],
  status: 'unknown',
  healthScore: null,
  hasActiveErrors: false,
  hasAnomalies: false,
  hasPatterns: false,
  loading: true,
  lastUpdate: null,
  refresh: async () => {},
};

const AnalyticsContext = createContext(defaultAnalytics);

export const useAnalytics = () => {
  try {
    return useContext(AnalyticsContext) || defaultAnalytics;
  } catch {
    return defaultAnalytics;
  }
};

const deriveStatus = (systemHealth) => {
  try {
    if (!systemHealth || typeof systemHealth !== 'object') return 'unknown';
    if (systemHealth.status) return String(systemHealth.status);

    const orderRate = systemHealth.order_success_rate;
    const wsUptime = systemHealth.websocket_uptime;
    if (orderRate == null && wsUptime == null) return 'unknown';

    const order = orderRate == null ? null : Number(orderRate);
    const ws = wsUptime == null ? null : Number(wsUptime);

    if (
      order != null &&
      Number.isFinite(order) &&
      order >= 0.95 &&
      (ws == null || !Number.isFinite(ws) || ws >= 0.999)
    ) {
      return 'operational';
    }
    if (order != null && Number.isFinite(order) && order >= 0.85) return 'degraded';
    if (order == null || !Number.isFinite(order)) return 'unknown';
    return 'critical';
  } catch {
    return 'unknown';
  }
};

const deriveHealthScore = (systemHealth) => {
  try {
    if (!systemHealth || typeof systemHealth !== 'object') return null;
    const order = Number(systemHealth.order_success_rate);
    const ws = Number(systemHealth.websocket_uptime);
    if (!Number.isFinite(order) || !Number.isFinite(ws)) return null;

    const redisMs = systemHealth.redis_latency_ms;
    const dbMs = systemHealth.db_query_time_ms;
    const redisScore =
      redisMs == null || !Number.isFinite(Number(redisMs))
        ? 0
        : Number(redisMs) < 10
          ? 15
          : Number(redisMs) < 20
            ? 10
            : 5;
    const dbScore =
      dbMs == null || !Number.isFinite(Number(dbMs))
        ? 0
        : Number(dbMs) < 100
          ? 15
          : Number(dbMs) < 200
            ? 10
            : 5;

    return Math.round(order * 40 + ws * 30 + redisScore + dbScore);
  } catch {
    return null;
  }
};

export const AnalyticsProvider = ({ children }) => {
  const [systemHealth, setSystemHealth] = useState(null);
  const [tradingMetrics, setTradingMetrics] = useState(null);
  const [performanceMetrics, setPerformanceMetrics] = useState(null);
  const [analytics, setAnalytics] = useState(null);
  const [recentErrors, setRecentErrors] = useState([]);
  const [loading, setLoading] = useState(true);
  const [lastUpdate, setLastUpdate] = useState(null);

  const fetchAnalytics = useCallback(async () => {
    try {
      const response = await fetch(buildApiUrl('/api/ops/dashboard'));
      if (!response.ok) return;
      const result = await response.json().catch(() => null);
      if (!result?.success || !result.data) return;

      const data = result.data;
      setSystemHealth(data.system_health && typeof data.system_health === 'object' ? data.system_health : null);
      setTradingMetrics(data.trading_metrics ?? null);
      setPerformanceMetrics(data.performance_metrics ?? null);
      setAnalytics(data.analytics && typeof data.analytics === 'object' ? data.analytics : null);
      const topErrors = data.top_error_sources;
      setRecentErrors(Array.isArray(topErrors) ? topErrors.slice(0, 5) : []);
      setLastUpdate(new Date());
    } catch (err) {
      console.error('Failed to fetch analytics:', err);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchAnalytics();
  }, [fetchAnalytics]);

  useEffect(() => {
    const interval = setInterval(fetchAnalytics, 30000);
    return () => clearInterval(interval);
  }, [fetchAnalytics]);

  const status = deriveStatus(systemHealth);
  const healthScore = deriveHealthScore(systemHealth);
  const hasActiveErrors = Number(systemHealth?.errors_last_hour) > 0;
  const hasAnomalies = Array.isArray(analytics?.anomalies) && analytics.anomalies.length > 0;
  const hasPatterns = Array.isArray(analytics?.patterns) && analytics.patterns.length > 0;

  const value = useMemo(
    () => ({
      systemHealth,
      tradingMetrics,
      performanceMetrics,
      analytics,
      recentErrors,
      status,
      healthScore,
      hasActiveErrors,
      hasAnomalies,
      hasPatterns,
      loading,
      lastUpdate,
      refresh: fetchAnalytics,
    }),
    [
      systemHealth,
      tradingMetrics,
      performanceMetrics,
      analytics,
      recentErrors,
      status,
      healthScore,
      hasActiveErrors,
      hasAnomalies,
      hasPatterns,
      loading,
      lastUpdate,
      fetchAnalytics,
    ]
  );

  return (
    <AnalyticsContext.Provider value={value}>
      {children}
    </AnalyticsContext.Provider>
  );
};
