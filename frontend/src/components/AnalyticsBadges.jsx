import { useAnalytics } from '../contexts/AnalyticsContext';
import { Zap, AlertTriangle } from 'lucide-react';
import { safeFixed } from '../utils/formatters';

/**
 * Error Rate Indicator - Shows recent error rate
 */
export const ErrorRateIndicator = ({ threshold = 5, compact = false }) => {
  const { systemHealth, loading } = useAnalytics();

  if (loading || !systemHealth) return null;

  const errorCount = Number(systemHealth.errors_last_hour) || 0;
  const isHigh = errorCount >= threshold;

  if (errorCount === 0) return null;

  if (compact) {
    return (
      <div className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-xs ${
        isHigh ? 'text-red-400 bg-red-900/30 border-red-500/30' : 'text-yellow-400 bg-yellow-900/30 border-yellow-500/30'
      }`}>
        <AlertTriangle size={12} />
        <span className="font-semibold">{errorCount}</span>
      </div>
    );
  }

  return (
    <div className={`flex items-center gap-2 px-3 py-2 rounded-lg border ${
      isHigh ? 'text-red-400 bg-red-900/30 border-red-500/30' : 'text-yellow-400 bg-yellow-900/30 border-yellow-500/30'
    }`}>
      <AlertTriangle size={16} />
      <div className="flex flex-col">
        <span className="text-xs font-semibold">Errors (1h)</span>
        <span className="text-sm font-bold">{errorCount}</span>
      </div>
    </div>
  );
};

/**
 * Order Success Badge - Shows order execution success rate
 */
export const OrderSuccessBadge = ({ compact = false }) => {
  const { systemHealth, loading } = useAnalytics();

  if (loading || !systemHealth) return null;

  if (systemHealth.order_success_rate == null) return null;
  const successRate = Number(systemHealth.order_success_rate) * 100;
  if (!Number.isFinite(successRate)) return null;
  const rateLabel = safeFixed(successRate, 1, null);
  if (rateLabel == null) return null;

  const getColor = () => {
    if (successRate >= 95) return 'text-green-400 bg-green-900/30 border-green-500/30';
    if (successRate >= 85) return 'text-yellow-400 bg-yellow-900/30 border-yellow-500/30';
    return 'text-red-400 bg-red-900/30 border-red-500/30';
  };

  if (compact) {
    return (
      <div className={`inline-flex items-center gap-1 px-2 py-1 rounded border text-xs ${getColor()}`}>
        <Zap size={12} />
        <span className="font-semibold">{rateLabel}%</span>
      </div>
    );
  }

  return (
    <div className={`flex items-center gap-2 px-3 py-2 rounded-lg border ${getColor()}`}>
      <Zap size={16} />
      <div className="flex flex-col">
        <span className="text-xs font-semibold">Order Success</span>
        <span className="text-sm font-bold">{rateLabel}%</span>
      </div>
    </div>
  );
};

/**
 * Pattern Warning - Shows if patterns detected
 */
export const PatternWarning = ({ compact = false }) => {
  const { hasPatterns, analytics, loading } = useAnalytics();

  if (loading || !hasPatterns) return null;

  const patternCount = analytics?.patterns?.length || 0;

  if (compact) {
    return (
      <div className="inline-flex items-center gap-1 px-2 py-1 rounded border text-xs bg-blue-900/30 border-blue-500/30 text-blue-400">
        <AlertTriangle size={12} />
        <span className="font-semibold">{patternCount}</span>
      </div>
    );
  }

  return (
    <div className="flex items-center gap-2 px-3 py-2 rounded-lg border bg-blue-900/30 border-blue-500/30 text-blue-400">
      <AlertTriangle size={16} />
      <div className="flex flex-col">
        <span className="text-xs font-semibold">Patterns Detected</span>
        <span className="text-sm font-bold">{patternCount}</span>
      </div>
    </div>
  );
};

/**
 * System Status Pill - Compact status indicator
 */
export const SystemStatusPill = () => {
  const { status, healthScore, loading } = useAnalytics();

  if (loading) return null;

  const statusConfig = {
    operational: { color: 'bg-green-500', text: 'Operational', textColor: 'text-green-400' },
    degraded: { color: 'bg-yellow-500', text: 'Degraded', textColor: 'text-yellow-400' },
    critical: { color: 'bg-red-500', text: 'Critical', textColor: 'text-red-400' },
    unknown: { color: 'bg-gray-500', text: 'Unknown', textColor: 'text-gray-400' },
  };

  const config = statusConfig[status] || statusConfig.unknown;

  return (
    <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-gray-900/50 border border-gray-700">
      <div className={`w-2 h-2 rounded-full ${config.color}`}></div>
      <span className={`text-xs font-semibold ${config.textColor}`}>{config.text}</span>
      {healthScore != null && (
        <span className="text-xs text-gray-500">{healthScore}%</span>
      )}
    </div>
  );
};
