"""
Observability Setup for QuantAlgo Trading System.

One-stop initialization for:
- Structured logging
- Prometheus metrics
- Health checks
- Request middleware

Usage:
    from src.core.observability import setup_observability
    
    app = FastAPI()
    setup_observability(app)
"""

import os
import logging
from typing import Optional

from fastapi import FastAPI

from src.core.structured_logging import setup_structured_logging, get_logger
from src.core.metrics import TradingMetrics, MetricsConfig, get_metrics
from src.core.health_check import HealthChecker, get_health_checker
from src.core.middleware import setup_middleware


logger = get_logger(__name__)


def setup_observability(
    app: FastAPI,
    service_name: str = "quantalgo",
    version: str = None,
    enable_metrics: bool = True,
    enable_logging: bool = True,
    enable_health_checks: bool = True,
    enable_middleware: bool = True,
    log_level: str = None,
    json_logs: bool = None
) -> dict:
    """
    Initialize all observability components for the application.
    
    Args:
        app: FastAPI application instance
        service_name: Service name for logs and metrics
        version: Application version
        enable_metrics: Enable Prometheus metrics
        enable_logging: Enable structured logging
        enable_health_checks: Enable health check endpoints
        enable_middleware: Enable request logging middleware
        log_level: Override log level (default: from LOG_LEVEL env var)
        json_logs: Force JSON logging (default: auto based on ENVIRONMENT)
    
    Returns:
        Dict with initialized components
    """
    components = {}
    
    # 1. Setup structured logging
    if enable_logging:
        setup_structured_logging(
            service_name=service_name,
            log_level=log_level,
            json_format=json_logs
        )
        components["logging"] = True
        logger.info(f"📝 Structured logging initialized for {service_name}")
    
    # 2. Setup Prometheus metrics
    if enable_metrics:
        config = MetricsConfig(
            enabled=True,
            prefix=service_name.replace("-", "_")
        )
        metrics = TradingMetrics.get_instance(config)
        
        # Set application info
        app_version = version or os.getenv("APP_VERSION", "9.0.0")
        environment = os.getenv("ENVIRONMENT", "development")
        metrics.set_app_info(
            version=app_version,
            environment=environment,
            service=service_name
        )
        
        components["metrics"] = metrics
        logger.info(f"📊 Prometheus metrics initialized (prefix: {config.prefix})")
    
    # 3. Setup health checks
    if enable_health_checks:
        checker = HealthChecker.get_instance()
        components["health_checker"] = checker
        logger.info("🏥 Health checks initialized")
    
    # 4. Setup middleware
    if enable_middleware:
        setup_middleware(app)
        components["middleware"] = True
        logger.info("🔗 Request middleware initialized")
    
    # 5. Register monitoring routes
    try:
        from src.api.routes.monitoring import router as monitoring_router
        app.include_router(monitoring_router, tags=["Monitoring"])
        components["routes"] = True
        logger.info("🛣️ Monitoring routes registered (/metrics, /api/v2/health)")
    except ImportError as e:
        logger.warning(f"Could not import monitoring routes: {e}")
    
    # Log summary
    logger.info(
        f"✅ Observability setup complete: "
        f"logging={enable_logging}, metrics={enable_metrics}, "
        f"health={enable_health_checks}, middleware={enable_middleware}"
    )
    
    return components


def record_trade_metrics(
    side: str,
    symbol: str,
    pnl: float,
    mode: str = "paper",
    status: str = "executed"
):
    """
    Convenience function to record trade metrics.
    
    Args:
        side: BUY or SELL
        symbol: Trading symbol
        pnl: Profit/loss amount
        mode: paper or live
        status: executed, rejected, etc.
    """
    try:
        metrics = get_metrics()
        metrics.record_trade(side, symbol, pnl, mode, status)
        
        # Also log the trade
        logger.info(
            f"TRADE: {side} {symbol} | P&L: ₹{pnl:.2f} | Mode: {mode} | Status: {status}",
            extra={"extra_fields": {
                "event_type": "trade",
                "side": side,
                "symbol": symbol,
                "pnl": pnl,
                "mode": mode,
                "status": status
            }}
        )
    except Exception as e:
        logger.error(f"Failed to record trade metrics: {e}")


def record_signal_metrics(
    option_type: str,
    score: float,
    status: str = "generated",
    **details
):
    """
    Convenience function to record signal metrics.
    
    Args:
        option_type: CE or PE
        score: Signal score (0-1)
        status: generated, rejected, executed
        **details: Additional signal details
    """
    try:
        metrics = get_metrics()
        metrics.record_signal(option_type, score, status)
        
        # Also log the signal
        logger.info(
            f"SIGNAL: {option_type} | Score: {score:.2f} | Status: {status}",
            extra={"extra_fields": {
                "event_type": "signal",
                "option_type": option_type,
                "score": score,
                "status": status,
                **details
            }}
        )
    except Exception as e:
        logger.error(f"Failed to record signal metrics: {e}")


def update_component_health(component: str, healthy: bool, message: str = ""):
    """
    Update health status for a component.
    
    Args:
        component: Component name
        healthy: True if healthy
        message: Optional status message
    """
    try:
        metrics = get_metrics()
        metrics.set_component_health(component, healthy)
        
        if not healthy:
            logger.warning(f"Component unhealthy: {component} - {message}")
    except Exception as e:
        logger.error(f"Failed to update component health: {e}")


# ============ Decorators for Easy Integration ============

def track_operation(operation_name: str = None):
    """
    Decorator to track operation timing and success/failure.
    
    Usage:
        @track_operation("fetch_option_chain")
        def fetch_option_chain():
            ...
    """
    def decorator(func):
        import functools
        import time
        
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            op_name = operation_name or func.__name__
            start = time.perf_counter()
            
            try:
                result = func(*args, **kwargs)
                duration_ms = (time.perf_counter() - start) * 1000
                
                logger.debug(
                    f"Operation {op_name} completed in {duration_ms:.2f}ms",
                    extra={"extra_fields": {
                        "operation": op_name,
                        "duration_ms": duration_ms,
                        "status": "success"
                    }}
                )
                
                return result
                
            except Exception as e:
                duration_ms = (time.perf_counter() - start) * 1000
                
                logger.error(
                    f"Operation {op_name} failed after {duration_ms:.2f}ms: {e}",
                    extra={"extra_fields": {
                        "operation": op_name,
                        "duration_ms": duration_ms,
                        "status": "error",
                        "error": str(e)
                    }}
                )
                raise
        
        return wrapper
    return decorator


def track_async_operation(operation_name: str = None):
    """
    Async decorator to track operation timing and success/failure.
    
    Usage:
        @track_async_operation("fetch_market_data")
        async def fetch_market_data():
            ...
    """
    def decorator(func):
        import functools
        import time
        
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            op_name = operation_name or func.__name__
            start = time.perf_counter()
            
            try:
                result = await func(*args, **kwargs)
                duration_ms = (time.perf_counter() - start) * 1000
                
                logger.debug(
                    f"Async operation {op_name} completed in {duration_ms:.2f}ms",
                    extra={"extra_fields": {
                        "operation": op_name,
                        "duration_ms": duration_ms,
                        "status": "success"
                    }}
                )
                
                return result
                
            except Exception as e:
                duration_ms = (time.perf_counter() - start) * 1000
                
                logger.error(
                    f"Async operation {op_name} failed after {duration_ms:.2f}ms: {e}",
                    extra={"extra_fields": {
                        "operation": op_name,
                        "duration_ms": duration_ms,
                        "status": "error",
                        "error": str(e)
                    }}
                )
                raise
        
        return wrapper
    return decorator
