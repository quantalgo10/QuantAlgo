"""
Sentry Integration for Error Tracking
=====================================
Integrates Sentry for automatic error capturing in FastAPI.

Features:
- Automatic exception capture
- Performance tracing
- User context injection
- Custom tags and breadcrumbs

Setup:
    1. Set SENTRY_DSN in .env
    2. Call init_sentry() in app startup
"""

import os
import logging
from typing import Optional, Dict, Any
from functools import wraps

logger = logging.getLogger(__name__)

# Try to import sentry_sdk
try:
    import sentry_sdk
    from sentry_sdk.integrations.fastapi import FastApiIntegration
    from sentry_sdk.integrations.sqlalchemy import SqlalchemyIntegration
    from sentry_sdk.integrations.redis import RedisIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration
    SENTRY_AVAILABLE = True
except ImportError:
    SENTRY_AVAILABLE = False
    logger.info("Sentry SDK not installed, error tracking disabled")

_sentry_initialized = False


def is_sentry_enabled() -> bool:
    """Honor app_settings.SENTRY_ENABLED (DB) with env fallback."""
    env_default = os.getenv('SENTRY_ENABLED', 'true').lower() in ('1', 'true', 'yes')
    try:
        from src.core.app_settings import settings_manager
        return bool(settings_manager.get_bool('SENTRY_ENABLED', env_default))
    except Exception:
        return env_default


def init_sentry(
    dsn: Optional[str] = None,
    environment: Optional[str] = None,
    release: Optional[str] = None,
    sample_rate: float = 1.0,
    traces_sample_rate: float = 0.1
) -> bool:
    """
    Initialize Sentry error tracking.
    
    Args:
        dsn: Sentry DSN (defaults to SENTRY_DSN env var)
        environment: Environment name (defaults to ENVIRONMENT env var)
        release: Release version (defaults to APP_VERSION env var)
        sample_rate: Error sample rate (0.0 to 1.0)
        traces_sample_rate: Performance trace sample rate
    
    Returns:
        True if Sentry was initialized, False otherwise
    """
    global _sentry_initialized
    if not SENTRY_AVAILABLE:
        logger.warning("Sentry SDK not installed. Run: pip install sentry-sdk[fastapi]")
        return False

    if not is_sentry_enabled():
        logger.info("SENTRY_ENABLED=false — error tracking disabled")
        return False
    
    dsn = dsn or os.getenv("SENTRY_DSN", "")
    if not dsn:
        logger.info("SENTRY_DSN not set, error tracking disabled")
        return False
    
    environment = environment or os.getenv("ENVIRONMENT", "development")
    release = release or os.getenv("APP_VERSION", "1.0.0")
    
    try:
        sentry_sdk.init(
            dsn=dsn,
            environment=environment,
            release=f"quantalgo@{release}",
            
            # Sample rates
            sample_rate=sample_rate,
            traces_sample_rate=traces_sample_rate,
            
            # Integrations
            integrations=[
                FastApiIntegration(
                    transaction_style="endpoint"
                ),
                SqlalchemyIntegration(),
                RedisIntegration(),
                LoggingIntegration(
                    level=logging.INFO,
                    event_level=logging.ERROR
                ),
            ],
            
            # Data scrubbing (remove sensitive data)
            before_send=_scrub_sensitive_data,
            
            # Don't send PII by default
            send_default_pii=False,
            
            # Attach stack traces to messages
            attach_stacktrace=True,
            
            # Include local variables in stack traces (dev only)
            include_local_variables=(environment == "development"),
        )
        
        _sentry_initialized = True
        logger.info(f"✅ Sentry initialized: environment={environment}, release={release}")
        return True
        
    except Exception as e:
        logger.error(f"Failed to initialize Sentry: {e}")
        return False


def disable_sentry() -> None:
    """Flush and close Sentry client (runtime toggle off)."""
    global _sentry_initialized
    if not SENTRY_AVAILABLE:
        return
    try:
        sentry_sdk.flush(timeout=2)
        client = None
        if hasattr(sentry_sdk, 'get_client'):
            client = sentry_sdk.get_client()
        elif hasattr(sentry_sdk, 'Hub'):
            client = getattr(getattr(sentry_sdk.Hub, 'current', None), 'client', None)
        if client is not None and hasattr(client, 'close'):
            client.close(timeout=2)
        elif hasattr(sentry_sdk, 'close'):
            sentry_sdk.close(timeout=2)
        _sentry_initialized = False
        logger.info("Sentry disabled at runtime")
    except Exception as e:
        logger.warning(f"Failed to disable Sentry: {e}")


def _scrub_sensitive_data(event: Dict, hint: Dict) -> Optional[Dict]:
    """
    Scrub sensitive data before sending to Sentry.
    This prevents API keys, passwords, etc. from being logged.
    """
    # Fields to scrub
    sensitive_fields = {
        "password", "api_key", "secret", "token", "authorization",
        "totp", "otp", "credit_card", "ssn", "session_id"
    }
    
    def scrub_dict(d: Dict) -> Dict:
        """Recursively scrub sensitive fields from a dict"""
        if not isinstance(d, dict):
            return d
        
        result = {}
        for key, value in d.items():
            key_lower = key.lower()
            
            # Check if this key should be scrubbed
            if any(s in key_lower for s in sensitive_fields):
                result[key] = "[REDACTED]"
            elif isinstance(value, dict):
                result[key] = scrub_dict(value)
            elif isinstance(value, list):
                result[key] = [scrub_dict(v) if isinstance(v, dict) else v for v in value]
            else:
                result[key] = value
        
        return result
    
    # Scrub request data
    if "request" in event:
        event["request"] = scrub_dict(event["request"])
    
    # Scrub extra data
    if "extra" in event:
        event["extra"] = scrub_dict(event["extra"])
    
    return event


def set_user_context(
    user_id: str,
    email: Optional[str] = None,
    username: Optional[str] = None,
    role: Optional[str] = None
):
    """
    Set user context for Sentry error reports.
    Call this after user authentication.
    """
    if not SENTRY_AVAILABLE:
        return
    
    sentry_sdk.set_user({
        "id": user_id,
        "email": email,
        "username": username,
        "role": role,
    })


def add_breadcrumb(
    message: str,
    category: str = "action",
    level: str = "info",
    data: Optional[Dict] = None
):
    """
    Add a breadcrumb to the current Sentry scope.
    Breadcrumbs are events leading up to an error.
    """
    if not SENTRY_AVAILABLE:
        return
    
    sentry_sdk.add_breadcrumb(
        message=message,
        category=category,
        level=level,
        data=data or {}
    )


def capture_exception(
    error: Exception,
    extra: Optional[Dict] = None,
    tags: Optional[Dict] = None
):
    """
    Manually capture an exception to Sentry.
    """
    if not SENTRY_AVAILABLE or not is_sentry_enabled():
        logger.exception(f"Error (Sentry disabled): {error}")
        return
    
    with sentry_sdk.push_scope() as scope:
        if extra:
            for key, value in extra.items():
                scope.set_extra(key, value)
        
        if tags:
            for key, value in tags.items():
                scope.set_tag(key, value)
        
        sentry_sdk.capture_exception(error)


def capture_message(
    message: str,
    level: str = "info",
    extra: Optional[Dict] = None,
    tags: Optional[Dict] = None
):
    """
    Capture a message to Sentry (for non-exception events).
    """
    if not SENTRY_AVAILABLE or not is_sentry_enabled():
        logger.log(getattr(logging, level.upper(), logging.INFO), message)
        return
    
    with sentry_sdk.push_scope() as scope:
        if extra:
            for key, value in extra.items():
                scope.set_extra(key, value)
        
        if tags:
            for key, value in tags.items():
                scope.set_tag(key, value)
        
        sentry_sdk.capture_message(message, level=level)


def sentry_trace(operation_name: str):
    """
    Decorator to add Sentry performance tracing to a function.
    
    Usage:
        @sentry_trace("calculate_greeks")
        async def calculate_greeks(symbol: str):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            if not SENTRY_AVAILABLE:
                return await func(*args, **kwargs)
            
            with sentry_sdk.start_transaction(name=operation_name, op="function"):
                return await func(*args, **kwargs)
        
        @wraps(func)
        def sync_wrapper(*args, **kwargs):
            if not SENTRY_AVAILABLE:
                return func(*args, **kwargs)
            
            with sentry_sdk.start_transaction(name=operation_name, op="function"):
                return func(*args, **kwargs)
        
        # Return appropriate wrapper based on function type
        import asyncio
        if asyncio.iscoroutinefunction(func):
            return async_wrapper
        return sync_wrapper
    
    return decorator


# Trading-specific error categories
class TradingErrorCategory:
    BROKER_CONNECTION = "broker.connection"
    ORDER_EXECUTION = "order.execution"
    SIGNAL_PROCESSING = "signal.processing"
    MARKET_DATA = "market.data"
    RISK_VIOLATION = "risk.violation"


def capture_trading_error(
    error: Exception,
    category: str,
    symbol: Optional[str] = None,
    order_id: Optional[str] = None,
    extra: Optional[Dict] = None
):
    """
    Capture a trading-specific error with relevant context.
    """
    tags = {"category": category}
    if symbol:
        tags["symbol"] = symbol
    if order_id:
        tags["order_id"] = order_id
    
    capture_exception(error, extra=extra, tags=tags)
