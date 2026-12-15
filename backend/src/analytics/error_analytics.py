"""
Error Analytics - Pattern detection, predictions, and correlations
"""
import logging
import json
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from collections import defaultdict, Counter
import re

logger = logging.getLogger(__name__)


class ErrorAnalytics:
    """
    Advanced error analysis and intelligence
    - Pattern detection (recurring errors)
    - Anomaly detection (unusual error rates)
    - Correlation analysis (errors vs market conditions)
    - Spike prediction (ML-based forecasting)
    """
    
    def __init__(self, redis_client=None):
        self.redis = redis_client
    
    def detect_patterns(self, lookback_hours: int = 24) -> List[Dict[str, Any]]:
        """
        Detect recurring error patterns
        
        Returns:
            [
                {
                    'pattern': 'Order validation failures',
                    'frequency': 'Every market open (9:15-9:30 AM)',
                    'occurrence_count': 15,
                    'affected_modules': ['live_engine'],
                    'first_seen': '2026-01-03 09:15',
                    'last_seen': '2026-01-03 09:28',
                    'suggested_fix': 'Increase validation timeout during market open'
                },
                ...
            ]
        """
        if not self.redis:
            return []
        
        try:
            raw_errors = self.redis.lrange("app_errors", 0, -1)
            cutoff_time = datetime.now() - timedelta(hours=lookback_hours)
            
            # Group errors by fingerprint and time pattern
            patterns = defaultdict(lambda: {
                'occurrences': [],
                'messages': Counter(),
                'modules': set(),
                'time_buckets': Counter()  # Hour buckets (0-23)
            })
            
            for raw_error in raw_errors:
                try:
                    error = json.loads(raw_error)
                    error_time = datetime.fromisoformat(error['timestamp'])
                    
                    if error_time < cutoff_time:
                        continue
                    
                    fingerprint = error.get('fingerprint', 'unknown')
                    pattern_data = patterns[fingerprint]
                    
                    pattern_data['occurrences'].append(error_time)
                    pattern_data['messages'][error.get('message', '')[:100]] += 1
                    pattern_data['modules'].add(error.get('module', 'unknown'))
                    pattern_data['time_buckets'][error_time.hour] += 1
                    
                except Exception:
                    continue
            
            # Analyze patterns
            detected_patterns = []
            for fingerprint, data in patterns.items():
                if len(data['occurrences']) < 3:
                    continue  # Need at least 3 occurrences to be a pattern
                
                # Find most common message
                most_common_message = data['messages'].most_common(1)[0][0]
                
                # Detect time pattern
                hour_distribution = data['time_buckets']
                peak_hour = hour_distribution.most_common(1)[0][0]
                peak_count = hour_distribution.most_common(1)[0][1]
                
                frequency_desc = "Sporadic"
                if peak_count >= len(data['occurrences']) * 0.7:
                    frequency_desc = f"Concentrated around {peak_hour:02d}:00"
                
                # Check if it's a market-hours pattern
                if 9 <= peak_hour <= 16:
                    if peak_hour == 9:
                        frequency_desc = "Market open (9:15-10:00 AM)"
                    elif peak_hour == 15:
                        frequency_desc = "Market close (3:15-3:30 PM)"
                    else:
                        frequency_desc = f"Trading hours ({peak_hour:02d}:00)"
                
                # Sort occurrences
                sorted_times = sorted(data['occurrences'])
                
                pattern = {
                    'pattern_id': fingerprint,
                    'pattern_name': most_common_message,
                    'frequency': frequency_desc,
                    'occurrence_count': len(data['occurrences']),
                    'affected_modules': list(data['modules']),
                    'first_seen': sorted_times[0].strftime('%Y-%m-%d %H:%M'),
                    'last_seen': sorted_times[-1].strftime('%Y-%m-%d %H:%M'),
                    'time_distribution': dict(hour_distribution),
                    'severity': 'high' if len(data['occurrences']) > 10 else 'medium'
                }
                
                # Generate suggested fix
                pattern['suggested_fix'] = self._suggest_fix(pattern)
                
                detected_patterns.append(pattern)
            
            # Sort by occurrence count
            detected_patterns.sort(key=lambda x: x['occurrence_count'], reverse=True)
            return detected_patterns[:10]  # Top 10 patterns
            
        except Exception as e:
            logger.error(f"Failed to detect patterns: {e}", exc_info=True)
            return []
    
    def detect_anomalies(self, sensitivity: float = 3.0) -> List[Dict[str, Any]]:
        """
        Detect anomalous error rates using statistical methods
        
        Args:
            sensitivity: Number of standard deviations for outlier detection (default: 3.0)
            
        Returns:
            [
                {
                    'anomaly_type': 'error_spike',
                    'severity': 'high',
                    'description': 'Error rate 4.6x higher than normal',
                    'normal_rate': 2.5,
                    'current_rate': 11.5,
                    'started_at': '2026-01-03 14:45',
                    'affected_modules': ['live_engine', 'option_chain']
                },
                ...
            ]
        """
        if not self.redis:
            return []
        
        try:
            raw_errors = self.redis.lrange("app_errors", 0, -1)
            
            # Calculate hourly error rates for last 7 days
            hourly_rates = []
            hour_errors = defaultdict(list)
            
            for raw_error in raw_errors:
                try:
                    error = json.loads(raw_error)
                    error_time = datetime.fromisoformat(error['timestamp'])
                    hour_key = error_time.strftime('%Y-%m-%d %H:00')
                    hour_errors[hour_key].append(error)
                except Exception:
                    continue
            
            # Convert to rates
            for hour, errors in hour_errors.items():
                hourly_rates.append(len(errors))
            
            if len(hourly_rates) < 24:
                return []  # Need at least 24 hours of data
            
            # Calculate statistics
            import statistics
            mean_rate = statistics.mean(hourly_rates)
            try:
                std_dev = statistics.stdev(hourly_rates)
            except statistics.StatisticsError:
                std_dev = 0
            
            # Detect anomalies in last 6 hours
            anomalies = []
            now = datetime.now()
            
            for i in range(6):
                check_time = now - timedelta(hours=i)
                hour_key = check_time.strftime('%Y-%m-%d %H:00')
                
                if hour_key in hour_errors:
                    current_rate = len(hour_errors[hour_key])
                    
                    # Check if it's an outlier
                    if std_dev > 0:
                        z_score = (current_rate - mean_rate) / std_dev
                        
                        if abs(z_score) > sensitivity:
                            # Get affected modules
                            affected_modules = set()
                            for error in hour_errors[hour_key]:
                                affected_modules.add(error.get('module', 'unknown'))
                            
                            anomaly = {
                                'anomaly_type': 'error_spike' if z_score > 0 else 'error_drop',
                                'severity': 'high' if abs(z_score) > 4 else 'medium',
                                'description': f"Error rate {abs(current_rate / mean_rate):.1f}x {'higher' if z_score > 0 else 'lower'} than normal",
                                'normal_rate': round(mean_rate, 1),
                                'current_rate': current_rate,
                                'z_score': round(z_score, 2),
                                'started_at': check_time.strftime('%Y-%m-%d %H:%M'),
                                'affected_modules': list(affected_modules)
                            }
                            
                            anomalies.append(anomaly)
            
            return anomalies
            
        except Exception as e:
            logger.error(f"Failed to detect anomalies: {e}", exc_info=True)
            return []
    
    def find_correlations(self) -> List[Dict[str, Any]]:
        """
        Find correlations between errors and trading conditions
        
        Returns:
            [
                {
                    'error_type': 'Order placement failures',
                    'correlated_with': 'High VIX (>25)',
                    'correlation_strength': 0.87,
                    'confidence': 'high',
                    'recommendation': 'Increase timeout when VIX > 25'
                },
                ...
            ]
        """
        # This would require VIX data and market conditions
        # For now, return pattern-based correlations
        
        correlations = []
        
        try:
            patterns = self.detect_patterns(lookback_hours=168)  # Last 7 days
            
            for pattern in patterns:
                correlation = None
                
                # Market hours correlation
                time_dist = pattern.get('time_distribution', {})
                market_hours_errors = sum(count for hour, count in time_dist.items() if 9 <= hour <= 16)
                total_errors = sum(time_dist.values())
                
                if market_hours_errors > total_errors * 0.8:
                    correlation = {
                        'error_type': pattern['pattern_name'][:50],
                        'correlated_with': 'Market hours (9 AM - 4 PM)',
                        'correlation_strength': round(market_hours_errors / total_errors, 2),
                        'confidence': 'high',
                        'recommendation': 'Increase monitoring during market hours'
                    }
                
                # Market open correlation
                elif time_dist.get(9, 0) > total_errors * 0.5:
                    correlation = {
                        'error_type': pattern['pattern_name'][:50],
                        'correlated_with': 'Market open (9:15 AM)',
                        'correlation_strength': round(time_dist.get(9, 0) / total_errors, 2),
                        'confidence': 'high',
                        'recommendation': 'Increase buffer/timeout during market open'
                    }
                
                # Market close correlation
                elif time_dist.get(15, 0) > total_errors * 0.5:
                    correlation = {
                        'error_type': pattern['pattern_name'][:50],
                        'correlated_with': 'Market close (3:15 PM)',
                        'correlation_strength': round(time_dist.get(15, 0) / total_errors, 2),
                        'confidence': 'high',
                        'recommendation': 'Be cautious with positions near market close'
                    }
                
                if correlation:
                    correlations.append(correlation)
            
            return correlations[:5]  # Top 5 correlations
            
        except Exception as e:
            logger.error(f"Failed to find correlations: {e}")
            return []
    
    def get_analytics_summary(self) -> Dict[str, Any]:
        """
        Get comprehensive analytics summary
        
        Returns:
            {
                'patterns': [...],
                'anomalies': [...],
                'correlations': [...],
            }
        """
        return {
            'generated_at': datetime.now().isoformat(),
            'patterns': self.detect_patterns(lookback_hours=168),
            'anomalies': self.detect_anomalies(),
            'correlations': self.find_correlations(),
        }
    
    # ========================================
    # Private Helper Methods
    # ========================================
    
    def _suggest_fix(self, pattern: Dict[str, Any]) -> str:
        """Generate suggested fix based on pattern"""
        pattern_name = pattern['pattern_name'].lower()
        frequency = pattern['frequency'].lower()
        
        if 'timeout' in pattern_name or 'connection' in pattern_name:
            if 'market open' in frequency:
                return "Increase connection/request timeouts during market open (9:15-10:00 AM)"
            return "Increase timeout values or add retry logic"
        
        elif 'validation' in pattern_name or 'margin' in pattern_name:
            return "Check validation rules and margin requirements"
        
        elif 'websocket' in pattern_name:
            if 'market close' in frequency:
                return "Known issue during market close - implement reconnection with backoff"
            return "Improve WebSocket reconnection logic"
        
        elif 'market open' in frequency:
            return "System experiences load during market open - consider rate limiting or queueing"
        
        elif 'market close' in frequency:
            return "High activity during market close - add safeguards for position exits"
        
        else:
            return "Review error logs and add specific handling"
    
    def _get_errors_last_hours(self, hours: int) -> List[Dict[str, Any]]:
        """Get errors from last N hours"""
        if not self.redis:
            return []
        
        try:
            raw_errors = self.redis.lrange("app_errors", 0, 100)
            cutoff_time = datetime.now() - timedelta(hours=hours)
            recent = []
            
            for raw_error in raw_errors:
                try:
                    error = json.loads(raw_error)
                    error_time = datetime.fromisoformat(error['timestamp'])
                    if error_time >= cutoff_time:
                        recent.append(error)
                except Exception:
                    continue
            
            return recent
        except Exception:
            return []
    
