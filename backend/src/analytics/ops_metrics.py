"""
Operations Metrics - Collect system health and trading metrics
"""
import logging
import psutil
import time
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from collections import defaultdict

logger = logging.getLogger(__name__)


class OpsMetrics:
    """
    Collect and aggregate trading operations metrics
    Provides real-time insights into system health and trading performance
    """
    
    def __init__(self, db_session=None, redis_client=None):
        self.db = db_session
        self.redis = redis_client
        self._cache = {}
        self._cache_ttl = 10  # Cache for 10 seconds
    
    def get_system_health(self) -> Dict[str, Any]:
        """
        Get overall system health metrics
        
        Returns:
            {
                'order_success_rate': float,
                'websocket_uptime': float,
                'redis_latency_ms': float,
                'db_query_time_ms': float,
                'api_response_times': dict,
                'broker_status': str,
                'last_error_time': str
            }
        """
        cache_key = 'system_health'
        if self._is_cached(cache_key):
            return self._cache[cache_key]['data']
        
        try:
            health = {
                'timestamp': datetime.now().isoformat(),
                'status': 'operational',  # operational, degraded, critical
                
                # Order metrics
                'order_success_rate': self._get_order_success_rate(),
                'orders_today': self._get_orders_today(),
                'failed_orders_today': self._get_failed_orders_today(),
                
                # System metrics
                'websocket_uptime': self._get_websocket_uptime(),
                'redis_latency_ms': self._measure_redis_latency(),
                'db_query_time_ms': self._measure_db_latency(),
                
                # API performance — null when unmeasured (do not invent ms)
                'api_response_times': {
                    'order_placement_ms': self._get_avg_metric('order_placement_time', None),
                    'option_chain_ms': self._get_avg_metric('option_chain_time', None),
                    'greeks_calc_ms': self._get_avg_metric('greeks_calc_time', None),
                    'position_update_ms': self._get_avg_metric('position_update_time', None)
                },
                
                # Broker status
                'broker_status': self._get_broker_status(),
                'broker_disconnections_today': self._get_broker_disconnections_today(),
                
                # Recent errors
                'errors_last_hour': self._get_errors_count(hours=1),
                'critical_errors_today': self._get_critical_errors_today(),
                'last_error_time': self._get_last_error_time()
            }
            
            # Determine overall status (skip rate checks when no order sample yet)
            osr = health['order_success_rate']
            broker = str(health.get('broker_status') or '').lower()
            if (osr is not None and osr < 0.90) or health['critical_errors_today'] > 10:
                health['status'] = 'critical'
            elif (osr is not None and osr < 0.95) or health['errors_last_hour'] > 20:
                health['status'] = 'degraded'
            elif broker in ('connected', 'fully_operational', 'ok'):
                health['status'] = 'operational'
            elif broker in ('disconnected', 'error', 'down'):
                health['status'] = 'degraded'
            elif osr is None and health.get('websocket_uptime') is None and broker in ('', 'unknown'):
                # Still usable if Redis/DB respond — don't force UNKNOWN forever in paper mode
                if (health.get('redis_latency_ms') or 0) > 0 or health.get('db_query_time_ms') is not None:
                    health['status'] = 'operational'
                else:
                    health['status'] = 'unknown'
            
            self._set_cache(cache_key, health)
            return health
            
        except Exception as e:
            logger.error(f"Failed to get system health: {e}", exc_info=True)
            return {'status': 'error', 'message': str(e)}
    
    def get_trading_metrics(self) -> Dict[str, Any]:
        """
        Get current trading operations metrics
        
        Returns:
            {
                'active_positions': int,
                'active_strategies': int,
                'total_capital': float,
                'today_pnl': float,
                'orders_today': int,
                'avg_execution_time_ms': float
            }
        """
        cache_key = 'trading_metrics'
        if self._is_cached(cache_key):
            return self._cache[cache_key]['data']
        
        try:
            metrics = {
                'timestamp': datetime.now().isoformat(),
                
                # Position metrics
                'active_positions': self._get_active_positions_count(),
                'active_strategies': self._get_active_strategies_count(),
                'open_orders': self._get_open_orders_count(),
                
                # Financial metrics
                'total_capital': self._get_total_capital(),
                'available_margin': self._get_available_margin(),
                'used_margin': self._get_used_margin(),
                'today_pnl': self._get_today_pnl(),
                'mtm_pnl': self._get_mtm_pnl(),
                
                # Order metrics
                'orders_today': self._get_orders_today(),
                'orders_success': self._get_orders_today() - self._get_failed_orders_today(),
                'orders_failed': self._get_failed_orders_today(),
                'success_rate': self._get_order_success_rate(),
                'avg_execution_time_ms': self._get_avg_metric('order_execution_time', 150),
                
                # Strategy metrics
                'strategies': self._get_strategy_summary()
            }
            
            self._set_cache(cache_key, metrics)
            return metrics
            
        except Exception as e:
            logger.error(f"Failed to get trading metrics: {e}", exc_info=True)
            return {'error': str(e)}
    
    def get_performance_metrics(self) -> Dict[str, Any]:
        """
        Get system performance metrics (CPU, Memory, Network)
        """
        try:
            cpu_percent = psutil.cpu_percent(interval=1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage('/')
            
            # Network I/O
            net_io = psutil.net_io_counters()
            
            return {
                'timestamp': datetime.now().isoformat(),
                'cpu': {
                    'percent': cpu_percent,
                    'count': psutil.cpu_count(),
                    'status': 'good' if cpu_percent < 70 else 'warning' if cpu_percent < 90 else 'critical'
                },
                'memory': {
                    'percent': memory.percent,
                    'used_gb': round(memory.used / (1024**3), 2),
                    'total_gb': round(memory.total / (1024**3), 2),
                    'available_gb': round(memory.available / (1024**3), 2),
                    'status': 'good' if memory.percent < 70 else 'warning' if memory.percent < 90 else 'critical'
                },
                'disk': {
                    'percent': disk.percent,
                    'used_gb': round(disk.used / (1024**3), 2),
                    'total_gb': round(disk.total / (1024**3), 2),
                    'free_gb': round(disk.free / (1024**3), 2),
                    'status': 'good' if disk.percent < 70 else 'warning' if disk.percent < 90 else 'critical'
                },
                'network': {
                    'bytes_sent_mb': round(net_io.bytes_sent / (1024**2), 2),
                    'bytes_recv_mb': round(net_io.bytes_recv / (1024**2), 2),
                    'packets_sent': net_io.packets_sent,
                    'packets_recv': net_io.packets_recv
                }
            }
        except Exception as e:
            logger.error(f"Failed to get performance metrics: {e}")
            return {'error': str(e)}
    
    def get_error_trends(self, hours: int = 24) -> List[Dict[str, Any]]:
        """
        Get hourly error counts for specified time range
        
        Args:
            hours: Number of hours to look back
            
        Returns:
            [{'hour': '2026-01-03 14:00', 'error_count': 5, 'critical_count': 2}, ...]
        """
        if not self.redis:
            return []
        
        try:
            # Get all errors from Redis
            raw_errors = self.redis.lrange("app_errors", 0, -1)
            
            # Parse and group by hour
            hourly_counts = defaultdict(lambda: {'ERROR': 0, 'CRITICAL': 0, 'total': 0})
            cutoff_time = datetime.now() - timedelta(hours=hours)
            
            for raw_error in raw_errors:
                try:
                    import json
                    error = json.loads(raw_error)
                    error_time = datetime.fromisoformat(error['timestamp'])
                    
                    if error_time < cutoff_time:
                        continue
                    
                    # Round to hour
                    hour_key = error_time.strftime('%Y-%m-%d %H:00')
                    level = error.get('level', 'ERROR')
                    
                    hourly_counts[hour_key][level] += 1
                    hourly_counts[hour_key]['total'] += 1
                    
                except Exception:
                    continue
            
            # Convert to list and sort
            result = []
            for hour in sorted(hourly_counts.keys()):
                result.append({
                    'hour': hour,
                    'timestamp': datetime.strptime(hour, '%Y-%m-%d %H:00').isoformat(),
                    'error_count': hourly_counts[hour]['ERROR'],
                    'critical_count': hourly_counts[hour]['CRITICAL'],
                    'total_count': hourly_counts[hour]['total']
                })
            
            # Fill gaps with zeros
            if result:
                start_time = datetime.fromisoformat(result[0]['timestamp'])
                end_time = datetime.now()
                current_time = start_time
                filled_result = []
                
                while current_time <= end_time:
                    hour_key = current_time.strftime('%Y-%m-%d %H:00')
                    existing = next((r for r in result if r['hour'] == hour_key), None)
                    
                    if existing:
                        filled_result.append(existing)
                    else:
                        filled_result.append({
                            'hour': hour_key,
                            'timestamp': current_time.isoformat(),
                            'error_count': 0,
                            'critical_count': 0,
                            'total_count': 0
                        })
                    
                    current_time += timedelta(hours=1)
                
                return filled_result
            
            return result
            
        except Exception as e:
            logger.error(f"Failed to get error trends: {e}", exc_info=True)
            return []
    
    def get_top_error_sources(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get modules/functions with most errors
        
        Returns:
            [{'module': 'live_engine', 'function': 'place_order', 'count': 23, 'last_occurrence': '...'}, ...]
        """
        if not self.redis:
            return []
        
        try:
            import json
            raw_errors = self.redis.lrange("app_errors", 0, 500)
            
            # Count by module and function
            source_counts = defaultdict(lambda: {
                'count': 0, 
                'critical_count': 0,
                'last_occurrence': None,
                'sample_message': None
            })
            
            for raw_error in raw_errors:
                try:
                    error = json.loads(raw_error)
                    key = f"{error.get('module', 'unknown')}.{error.get('function', 'unknown')}"
                    
                    source_counts[key]['count'] += 1
                    if error.get('level') == 'CRITICAL':
                        source_counts[key]['critical_count'] += 1
                    
                    if not source_counts[key]['last_occurrence']:
                        source_counts[key]['last_occurrence'] = error.get('timestamp')
                        source_counts[key]['sample_message'] = error.get('message', '')[:100]
                    
                except Exception:
                    continue
            
            # Convert to list and sort by count
            result = []
            for source, data in source_counts.items():
                module, function = source.rsplit('.', 1)
                result.append({
                    'module': module,
                    'function': function,
                    'error_count': data['count'],
                    'critical_count': data['critical_count'],
                    'last_occurrence': data['last_occurrence'],
                    'sample_message': data['sample_message']
                })
            
            result.sort(key=lambda x: x['error_count'], reverse=True)
            return result[:limit]
            
        except Exception as e:
            logger.error(f"Failed to get top error sources: {e}")
            return []
    
    # ========================================
    # Private Helper Methods
    # ========================================
    
    def _is_cached(self, key: str) -> bool:
        """Check if data is in cache and not expired"""
        if key not in self._cache:
            return False
        cache_age = time.time() - self._cache[key]['timestamp']
        return cache_age < self._cache_ttl
    
    def _set_cache(self, key: str, data: Any):
        """Store data in cache with timestamp"""
        self._cache[key] = {
            'data': data,
            'timestamp': time.time()
        }
    
    def _get_order_success_rate(self):
        """Calculate order success rate for today (None = no data yet)"""
        try:
            if self.redis:
                success = int(self.redis.get('orders_success_today') or 0)
                failed = int(self.redis.get('orders_failed_today') or 0)
                total = success + failed
                return round(success / total, 3) if total > 0 else None
        except Exception:
            pass
        return None
    
    def _get_orders_today(self) -> int:
        """Get total orders placed today (Redis live counters, else paper stats)"""
        try:
            if self.redis:
                v = self.redis.get('orders_total_today')
                if v is not None:
                    return int(v)
        except Exception:
            pass
        try:
            _ws, _broker, paper = self._get_app_ws()
            if paper is not None:
                stats = getattr(paper, 'stats', None) or {}
                return int(stats.get('trades_today') or stats.get('entries_today') or 0)
        except Exception:
            pass
        return 0
    
    def _get_failed_orders_today(self) -> int:
        """Get failed orders today"""
        try:
            if self.redis:
                return int(self.redis.get('orders_failed_today') or 0)
        except Exception:
            pass
        return 0
    
    def _get_websocket_uptime(self):
        """Get WebSocket uptime percentage (None = not tracked yet)"""
        try:
            if self.redis:
                raw = self.redis.get('websocket_uptime')
                if raw is None:
                    return None
                return round(float(raw), 4)
        except Exception:
            pass
        return None
    
    def _measure_redis_latency(self) -> float:
        """Measure Redis response time"""
        if not self.redis:
            return 0
        try:
            start = time.time()
            self.redis.ping()
            return round((time.time() - start) * 1000, 2)  # ms
        except Exception:
            return 0
    
    def _measure_db_latency(self) -> float:
        """Measure database query time"""
        if not self.db:
            return 0
        try:
            start = time.time()
            # Simple query to test latency
            self.db.execute("SELECT 1")
            return round((time.time() - start) * 1000, 2)  # ms
        except Exception:
            return 0
    
    def _get_avg_metric(self, metric_name: str, default=None):
        """Get average metric from Redis; return default (often None) when unmeasured."""
        try:
            if self.redis:
                value = self.redis.get(f'metric_avg_{metric_name}')
                return float(value) if value else default
        except Exception:
            pass
        return default
    
    def _get_app_ws(self):
        """Best-effort live WebSocket / trading objects from the running app."""
        try:
            import mcx
            app = getattr(mcx, 'app', None)
            if app is None:
                return None, None, None
            ws = getattr(app, 'ws', None)
            broker = getattr(app, 'broker', None)
            paper = getattr(app, 'paper_trader', None)
            if paper is None and ws is not None:
                paper = getattr(ws, 'paper_trader', None)
            return ws, broker, paper
        except Exception:
            return None, None, None

    def _get_broker_status(self) -> str:
        """Get broker connection status — never invent 'connected'."""
        try:
            if self.redis:
                status = self.redis.get('broker_status')
                if status:
                    return status.decode() if isinstance(status, (bytes, bytearray)) else str(status)
        except Exception:
            pass
        # Fallback: live app objects (Redis key is often never written)
        ws, broker, _paper = self._get_app_ws()
        try:
            if ws is not None:
                if getattr(ws, 'connected', None) is True or getattr(ws, 'is_connected', None) is True:
                    return 'connected'
                sws = getattr(ws, 'sws', None) or getattr(ws, 'smart_websocket', None)
                if sws is not None and getattr(sws, 'wsapp', None) is not None:
                    return 'connected'
            if broker is not None and getattr(broker, 'smart_api', None) is not None:
                return 'connected'
        except Exception:
            pass
        return 'unknown'
    
    def _get_broker_disconnections_today(self) -> int:
        """Get broker disconnection count today"""
        try:
            if self.redis:
                return int(self.redis.get('broker_disconnections_today') or 0)
        except Exception:
            pass
        return 0
    
    def _get_errors_count(self, hours: int = 1) -> int:
        """Get error count for last N hours"""
        try:
            if self.redis:
                import json
                raw_errors = self.redis.lrange("app_errors", 0, 500)
                cutoff = datetime.now() - timedelta(hours=hours)
                count = 0
                
                for raw_error in raw_errors:
                    try:
                        error = json.loads(raw_error)
                        error_time = datetime.fromisoformat(error['timestamp'])
                        if error_time >= cutoff:
                            count += 1
                    except Exception:
                        continue
                
                return count
        except Exception:
            pass
        return 0
    
    def _get_critical_errors_today(self) -> int:
        """Get critical error count today"""
        try:
            if self.redis:
                import json
                raw_errors = self.redis.lrange("app_errors", 0, 500)
                today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                count = 0
                
                for raw_error in raw_errors:
                    try:
                        error = json.loads(raw_error)
                        if error.get('level') == 'CRITICAL':
                            error_time = datetime.fromisoformat(error['timestamp'])
                            if error_time >= today_start:
                                count += 1
                    except Exception:
                        continue
                
                return count
        except Exception:
            pass
        return 0
    
    def _get_last_error_time(self) -> Optional[str]:
        """Get timestamp of last error"""
        try:
            if self.redis:
                import json
                raw_error = self.redis.lindex("app_errors", 0)
                if raw_error:
                    error = json.loads(raw_error)
                    return error.get('timestamp')
        except Exception:
            pass
        return None
    
    def _get_active_positions_count(self) -> int:
        """Get count of active positions"""
        try:
            if self.redis:
                v = self.redis.get('active_positions_count')
                if v is not None:
                    return int(v)
        except Exception:
            pass
        try:
            _ws, _broker, paper = self._get_app_ws()
            if paper is not None:
                stats = getattr(paper, 'stats', None) or {}
                if 'open_positions' in stats:
                    return int(stats.get('open_positions') or 0)
                positions = getattr(paper, 'positions', None) or getattr(paper, 'open_positions', None)
                if positions is not None:
                    return len(positions)
        except Exception:
            pass
        return 0
    
    def _get_active_strategies_count(self) -> int:
        """Get count of active strategies"""
        try:
            if self.redis:
                return int(self.redis.get('active_strategies_count') or 0)
        except Exception:
            pass
        return 0
    
    def _get_open_orders_count(self) -> int:
        """Get count of open orders"""
        try:
            if self.redis:
                return int(self.redis.get('open_orders_count') or 0)
        except Exception:
            pass
        return 0
    
    def _get_total_capital(self) -> float:
        """Get total capital"""
        try:
            if self.redis:
                return float(self.redis.get('total_capital') or 0)
        except Exception:
            pass
        return 0.0
    
    def _get_available_margin(self) -> float:
        """Get available margin"""
        try:
            if self.redis:
                return float(self.redis.get('available_margin') or 0)
        except Exception:
            pass
        return 0.0
    
    def _get_used_margin(self) -> float:
        """Get used margin"""
        try:
            if self.redis:
                return float(self.redis.get('used_margin') or 0)
        except Exception:
            pass
        return 0.0
    
    def _get_today_pnl(self) -> float:
        """Get today's P&L (Redis first, then paper trader SSOT)"""
        try:
            if self.redis:
                v = self.redis.get('today_pnl')
                if v is not None:
                    return float(v)
        except Exception:
            pass
        try:
            _ws, _broker, paper = self._get_app_ws()
            if paper is not None:
                stats = getattr(paper, 'stats', None) or {}
                if 'total_pnl' in stats:
                    return float(stats.get('total_pnl') or 0)
                if 'net_pnl' in stats:
                    return float(stats.get('net_pnl') or 0)
        except Exception:
            pass
        return 0.0
    
    def _get_mtm_pnl(self) -> float:
        """Get mark-to-market P&L"""
        try:
            if self.redis:
                v = self.redis.get('mtm_pnl')
                if v is not None:
                    return float(v)
        except Exception:
            pass
        try:
            _ws, _broker, paper = self._get_app_ws()
            if paper is not None:
                stats = getattr(paper, 'stats', None) or {}
                if 'unrealized_pnl' in stats:
                    return float(stats.get('unrealized_pnl') or 0)
        except Exception:
            pass
        return 0.0
    
    def _get_strategy_summary(self) -> List[Dict[str, Any]]:
        """Get summary of active strategies"""
        try:
            if self.redis:
                import json
                data = self.redis.get('strategy_summary')
                if data:
                    return json.loads(data)
        except Exception:
            pass
        return []


# Singleton instance
ops_metrics = OpsMetrics()
