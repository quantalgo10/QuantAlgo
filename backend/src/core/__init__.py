"""
Core application modules for QuantAlgo Trading System.

Exports:
- Observability: Logging, metrics, health checks
- Signal execution
- Database pooling
- Kill switch
"""

# Observability exports
from src.core.structured_logging import (
    setup_structured_logging,
    get_logger,
    CorrelationContext,
    get_correlation_id,
    timed
)

from src.core.metrics import (
    TradingMetrics,
    get_metrics,
    PROMETHEUS_AVAILABLE
)

from src.core.health_check import (
    HealthChecker,
    get_health_checker,
    HealthStatus,
    ComponentHealth
)

from src.core.observability import (
    setup_observability,
    record_trade_metrics,
    record_signal_metrics,
    update_component_health,
    track_operation,
    track_async_operation
)

__all__ = [
    # Logging
    "setup_structured_logging",
    "get_logger",
    "CorrelationContext",
    "get_correlation_id",
    "timed",
    
    # Metrics
    "TradingMetrics",
    "get_metrics",
    "PROMETHEUS_AVAILABLE",
    
    # Health
    "HealthChecker",
    "get_health_checker",
    "HealthStatus",
    "ComponentHealth",
    
    # Observability
    "setup_observability",
    "record_trade_metrics",
    "record_signal_metrics",
    "update_component_health",
    "track_operation",
    "track_async_operation",
]
