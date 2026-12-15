"""
Error Log Handler - Store recent errors in Redis for UI viewing
Provides fast, in-memory error log storage without impacting performance
Features: Error grouping, spike detection, trading context
"""
import logging
import json
import traceback
import hashlib
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional

try:
    import redis
    REDIS_AVAILABLE = True
except ImportError:
    REDIS_AVAILABLE = False

logger = logging.getLogger(__name__)


class RedisErrorHandler(logging.Handler):
    """
    Custom logging handler that stores ERROR and CRITICAL logs in Redis
    Features:
    - Error grouping by fingerprint
    - Spike detection (>5 errors in 5 mins)
    - Trading context capture
    """
    
    def __init__(self, redis_client=None, max_errors=500):
        super().__init__()
        self.redis_client = redis_client
        self.max_errors = max_errors
        self.key = "app_errors"
        self.spike_key = "error_spike_timestamps"
        self.last_spike_alert_key = "last_spike_alert"
        self.setLevel(logging.ERROR)  # Only capture ERROR and CRITICAL
        
    def _generate_fingerprint(self, message: str, module: str) -> str:
        """Generate hash for grouping similar errors"""
        # Normalize message (remove timestamps, numbers, IDs)
        normalized = message.split('(')[0].strip()  # Remove function params
        normalized = ''.join(c for c in normalized if not c.isdigit())  # Remove numbers
        fingerprint_str = f"{module}:{normalized}"
        return hashlib.md5(fingerprint_str.encode()).hexdigest()[:8]
    
    def _check_spike(self):
        """Check if error spike is occurring (>5 errors in 5 mins)"""
        try:
            now = datetime.now()
            five_mins_ago = now - timedelta(minutes=5)
            
            # Add current timestamp
            self.redis_client.zadd(self.spike_key, {now.timestamp(): now.timestamp()})
            
            # Remove old timestamps (>5 mins)
            self.redis_client.zremrangebyscore(self.spike_key, 0, five_mins_ago.timestamp())
            
            # Count errors in last 5 minutes
            error_count = self.redis_client.zcard(self.spike_key)
            
            if error_count >= 5:
                # Check if we already alerted recently (avoid spam)
                last_alert = self.redis_client.get(self.last_spike_alert_key)
                if last_alert:
                    last_alert_time = datetime.fromisoformat(last_alert.decode())
                    if now - last_alert_time < timedelta(minutes=15):
                        return False  # Already alerted recently
                
                # Mark alert sent
                self.redis_client.setex(self.last_spike_alert_key, 900, now.isoformat())  # 15 min TTL
                
                # Trigger spike alert
                try:
                    from src.core.alert_system import alert_system
                    alert_system.alert_critical_error(
                        error_message=f"⚠️ ERROR SPIKE DETECTED: {error_count} errors in last 5 minutes",
                        module="error_spike_detector",
                        traceback="Check Error Log Viewer for details"
                    )
                except Exception as e:
                    logger.warning(f"Failed to send spike alert: {e}")
                
                return True
        except Exception as e:
            logger.warning(f"Spike check failed: {e}")
        return False
    
    def emit(self, record):
        """Store error log in Redis with grouping and spike detection"""
        if not self.redis_client:
            return
            
        try:
            message = record.getMessage()

            # Drop Windows/asyncio client-disconnect noise (WinError 10054, etc.)
            try:
                from src.core.asyncio_noise import is_benign_disconnect
                exc = record.exc_info[1] if record.exc_info else None
                combined = f"{record.name} {record.module} {record.funcName} {message}"
                if is_benign_disconnect(exc, combined):
                    return
            except Exception:
                pass

            # Drop Angel order/market WS WAF HTML handshake rejects (not Socket.IO)
            try:
                from src.core.angel_ws_noise import is_angel_waf_handshake_reject
                if is_angel_waf_handshake_reject(message):
                    return
            except Exception:
                pass
            
            # Generate fingerprint for grouping
            fingerprint = self._generate_fingerprint(message, record.module)
            
            # Build error entry
            error_entry = {
                'timestamp': datetime.now().isoformat(),
                'level': record.levelname,
                'logger': record.name,
                'message': message,
                'module': record.module,
                'function': record.funcName,
                'line': record.lineno,
                'pathname': record.pathname,
                'fingerprint': fingerprint,
            }
            
            # Add trading context if available
            if hasattr(record, 'trading_context'):
                error_entry['trading_context'] = record.trading_context
            
            # Add exception info if available
            if record.exc_info:
                error_entry['exception'] = {
                    'type': record.exc_info[0].__name__ if record.exc_info[0] else None,
                    'value': str(record.exc_info[1]) if record.exc_info[1] else None,
                    'traceback': ''.join(traceback.format_exception(*record.exc_info))
                }
            
            # Store in Redis list (LPUSH = newest first)
            self.redis_client.lpush(self.key, json.dumps(error_entry))
            
            # Trim to max_errors
            self.redis_client.ltrim(self.key, 0, self.max_errors - 1)
            
            # Check for error spike
            if record.levelname in ('ERROR', 'CRITICAL'):
                self._check_spike()
            
        except Exception as e:
            # Don't let logging failure crash the app
            print(f"Failed to store error in Redis: {e}")


def get_error_logs(redis_client, limit=100, level_filter=None, module_filter=None, group_similar=True) -> List[Dict[str, Any]]:
    """
    Retrieve error logs from Redis with optional filtering and grouping
    
    Args:
        redis_client: Redis connection
        limit: Maximum number of errors to return
        level_filter: Filter by log level (ERROR, CRITICAL)
        module_filter: Filter by module name
        group_similar: Group errors by fingerprint (default: True)
        
    Returns:
        List of error log entries (grouped if enabled)
    """
    if not redis_client:
        return []
    
    try:
        # Get errors from Redis
        raw_errors = redis_client.lrange("app_errors", 0, limit * 2 - 1)  # Get more for grouping
        errors = []
        grouped = {}
        
        for raw_error in raw_errors:
            try:
                error = json.loads(raw_error)
                
                # Apply filters
                if level_filter and error.get('level') != level_filter:
                    continue
                if module_filter and module_filter.lower() not in error.get('module', '').lower():
                    continue
                
                if group_similar and 'fingerprint' in error:
                    fingerprint = error['fingerprint']
                    if fingerprint in grouped:
                        # Update group with latest occurrence
                        grouped[fingerprint]['occurrence_count'] += 1
                        grouped[fingerprint]['last_occurrence'] = error['timestamp']
                        # Keep first occurrence timestamp
                        if error['timestamp'] < grouped[fingerprint]['first_occurrence']:
                            grouped[fingerprint]['first_occurrence'] = error['timestamp']
                    else:
                        # New group
                        error['occurrence_count'] = 1
                        error['first_occurrence'] = error['timestamp']
                        error['last_occurrence'] = error['timestamp']
                        grouped[fingerprint] = error
                else:
                    errors.append(error)
            except json.JSONDecodeError:
                continue
        
        # Return grouped or raw errors
        if group_similar and grouped:
            # Sort by last occurrence (newest first)
            result = sorted(grouped.values(), key=lambda x: x['last_occurrence'], reverse=True)
            return result[:limit]
        
        return errors[:limit]
    except Exception as e:
        logger.error(f"Failed to retrieve error logs: {e}")
        return []


def clear_error_logs(redis_client):
    """Clear all stored error logs"""
    if redis_client:
        try:
            redis_client.delete("app_errors")
            redis_client.delete("error_spike_timestamps")
            redis_client.delete("last_spike_alert")
            return True
        except Exception as e:
            logger.error(f"Failed to clear error logs: {e}")
            return False
    return False


def log_with_context(logger_instance, level: str, message: str, trading_context: Optional[Dict[str, Any]] = None, exc_info=None):
    """
    Log error with trading context for better debugging
    
    Args:
        logger_instance: Logger to use
        level: Log level (ERROR, CRITICAL, WARNING, INFO)
        message: Error message
        trading_context: Trading-specific data (order_id, symbol, strategy, etc.)
        exc_info: Exception info tuple
    
    Example:
        log_with_context(
            logger, 
            'ERROR',
            'Order placement failed',
            trading_context={
                'order_id': 'ORD123',
                'symbol': 'CRUDEOIL26FEB32500CE',
                'strategy': 'Iron Condor',
                'broker': 'AngelOne',
                'account_balance': 50000
            }
        )
    """
    log_func = getattr(logger_instance, level.lower(), logger_instance.error)
    
    # Create log record with extra data
    extra = {}
    if trading_context:
        extra['trading_context'] = trading_context
    
    log_func(message, extra=extra, exc_info=exc_info)


def setup_error_logging(redis_client=None, max_errors=500):
    """
    Setup error log handler for the application
    Call this during app initialization
    
    Args:
        redis_client: Redis connection (optional)
        max_errors: Maximum number of errors to store
        
    Returns:
        RedisErrorHandler instance
    """
    if not REDIS_AVAILABLE or not redis_client:
        logger.warning("⚠️ Redis not available - error log viewer will not work")
        return None

    try:
        from src.core.angel_ws_noise import install_angel_waf_websocket_filter
        install_angel_waf_websocket_filter()
    except Exception as e:
        logger.debug("Angel WAF websocket filter skipped: %s", e)
    
    # Create handler
    handler = RedisErrorHandler(redis_client, max_errors)
    
    # Add formatter
    formatter = logging.Formatter(
        '%(asctime)s | %(levelname)s | %(name)s | %(message)s'
    )
    handler.setFormatter(formatter)
    
    # Add to root logger
    logging.getLogger().addHandler(handler)
    
    logger.info("✅ Error log handler initialized - errors will be stored in Redis")
    return handler
