"""
Monitoring API Routes - Prometheus Metrics & Enhanced Health Checks.

This module provides:
- Prometheus metrics endpoint (/metrics)
- Enhanced health checks with component-level detail
- Kubernetes-compatible probes (/health/live, /health/ready)
- Structured logging integration

Endpoints:
- GET /metrics              - Prometheus metrics (scrape target)
- GET /api/v2/health        - Enhanced health check with all components
- GET /api/v2/health/live   - Kubernetes liveness probe
- GET /api/v2/health/ready  - Kubernetes readiness probe
- GET /api/v2/status        - Quick status summary
"""

import logging
from datetime import datetime
from typing import Dict, Any

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse, PlainTextResponse

from src.core.metrics import (
    get_metrics, 
    generate_metrics_response, 
    PROMETHEUS_AVAILABLE,
    TradingMetrics
)
from src.core.health_check import (
    get_health_checker, 
    HealthChecker,
    HealthStatus,
    ComponentHealth
)
from src.core.structured_logging import (
    get_logger,
    get_correlation_id,
    CorrelationContext
)

logger = get_logger(__name__)
router = APIRouter(tags=["Monitoring"])


# ============ Prometheus Metrics ============

@router.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics():
    """
    Prometheus metrics endpoint.
    
    Exposes all application metrics in Prometheus text format.
    Configure your Prometheus server to scrape this endpoint.
    
    Example prometheus.yml configuration:
    ```yaml
    scrape_configs:
      - job_name: 'quantalgo'
        scrape_interval: 15s
        static_configs:
          - targets: ['your-server:8000']
        metrics_path: '/metrics'
    ```
    
    Available metric families:
    - quantalgo_trades_total: Trade execution counter
    - quantalgo_signals_total: Signal generation counter
    - quantalgo_daily_pnl_rupees: Daily P&L gauge
    - quantalgo_tick_rate_per_second: Market data tick rate
    - quantalgo_http_requests_total: API request counter
    - quantalgo_http_request_duration_seconds: Request latency histogram
    - quantalgo_component_status: Component health (1=healthy, 0=unhealthy)
    - quantalgo_memory_usage_bytes: Memory consumption
    - quantalgo_cpu_percent: CPU utilization
    """
    content, content_type = generate_metrics_response()
    return Response(content=content, media_type=content_type)


@router.get("/metrics/json")
async def metrics_json():
    """
    Get key metrics in JSON format (for non-Prometheus consumers).
    
    Returns a subset of important metrics in JSON format for
    dashboards or monitoring systems that don't support Prometheus.
    """
    metrics = get_metrics()
    
    # Collect current metric values (simplified view)
    return {
        "prometheus_available": PROMETHEUS_AVAILABLE,
        "metrics_endpoint": "/metrics",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "note": "For full metrics, scrape /metrics with Prometheus"
    }


# ============ Enhanced Health Checks (v2) ============

@router.get("/api/v2/health")
async def enhanced_health_check():
    """
    Enhanced health check with detailed component status.
    
    Returns comprehensive health information including:
    - Overall system status (healthy/degraded/unhealthy)
    - Individual component health (PostgreSQL, Redis, QuestDB, etc.)
    - System metrics (CPU, memory, uptime)
    - Latency measurements for each component
    
    Response codes:
    - 200: System is healthy or degraded but operational
    - 503: System is unhealthy (critical components down)
    """
    with CorrelationContext() as ctx:
        checker = get_health_checker()
        health = await checker.check_all(use_cache=False)
        
        # Add correlation ID to response
        response_data = health.to_dict()
        response_data["correlation_id"] = ctx.correlation_id
        
        status_code = 200 if health.status in [HealthStatus.HEALTHY, HealthStatus.DEGRADED] else 503
        
        logger.info(f"Health check completed: {health.status.value}")
        
        return JSONResponse(status_code=status_code, content=response_data)


@router.get("/api/v2/health/live")
async def liveness_probe():
    """
    Kubernetes liveness probe.
    
    Returns 200 if the process is alive and responsive.
    Used by Kubernetes to determine if the container should be restarted.
    
    This is a lightweight check - it only verifies the process is running,
    not that all dependencies are available.
    """
    return {
        "status": "alive",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "correlation_id": get_correlation_id()
    }


@router.get("/api/v2/health/ready")
async def readiness_probe():
    """
    Kubernetes readiness probe.
    
    Returns 200 if the service is ready to accept traffic.
    Returns 503 if critical dependencies are unavailable.
    
    Critical components checked:
    - PostgreSQL (instrument data)
    - Redis (tick buffer, caching)
    
    Non-critical components (won't fail readiness):
    - QuestDB (historical data)
    - Broker API (can operate in paper mode)
    """
    checker = get_health_checker()
    health = await checker.check_all(use_cache=True)
    
    # Define critical components
    critical_components = ["postgresql", "redis"]
    
    # Check if all critical components are healthy
    critical_status = {}
    all_critical_healthy = True
    
    for comp_name in critical_components:
        comp = health.components.get(comp_name)
        if comp:
            critical_status[comp_name] = comp.status.value
            if comp.status != HealthStatus.HEALTHY:
                all_critical_healthy = False
        else:
            critical_status[comp_name] = "unknown"
            all_critical_healthy = False
    
    if all_critical_healthy:
        return {
            "status": "ready",
            "critical_components": critical_status,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }
    else:
        return JSONResponse(
            status_code=503,
            content={
                "status": "not_ready",
                "critical_components": critical_status,
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }
        )


@router.get("/api/v2/health/{component}")
async def component_health(component: str):
    """
    Get health status for a specific component.
    
    Available components:
    - postgresql: Database connectivity
    - redis: Cache/tick buffer
    - questdb: Time-series database
    - broker_api: Angel One API
    - websocket: Market data WebSocket
    - system_resources: CPU/memory/disk
    - trading_engine: Trading system status
    """
    checker = get_health_checker()
    health = await checker.check_all(use_cache=True)
    
    if component in health.components:
        comp = health.components[component]
        status_code = 200 if comp.status in [HealthStatus.HEALTHY, HealthStatus.DEGRADED] else 503
        return JSONResponse(status_code=status_code, content=comp.to_dict())
    else:
        available = list(health.components.keys())
        return JSONResponse(
            status_code=404,
            content={
                "error": f"Component '{component}' not found",
                "available_components": available
            }
        )


@router.get("/api/v2/status")
async def quick_status():
    """
    Quick system status summary.
    
    Lighter than /api/v2/health - returns basic status without
    running all health checks. Uses cached results when available.
    
    Useful for frequent polling from dashboards.
    """
    checker = get_health_checker()
    health = await checker.check_all(use_cache=True)
    
    # Count component statuses
    status_counts = {"healthy": 0, "degraded": 0, "unhealthy": 0, "unknown": 0}
    for comp in health.components.values():
        status_counts[comp.status.value] = status_counts.get(comp.status.value, 0) + 1
    
    return {
        "status": health.status.value,
        "version": health.version,
        "uptime_seconds": health.uptime_seconds,
        "components": status_counts,
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }


# ============ Debug Endpoints ============

@router.get("/api/v2/debug/metrics")
async def debug_metrics():
    """
    Debug endpoint showing metrics configuration.
    
    Returns information about the metrics system setup,
    useful for troubleshooting Prometheus integration.
    """
    metrics = get_metrics()
    
    return {
        "prometheus_available": PROMETHEUS_AVAILABLE,
        "metrics_prefix": metrics.prefix,
        "scrape_endpoint": "/metrics",
        "content_type": "text/plain; version=0.0.4; charset=utf-8",
        "example_metrics": [
            f"{metrics.prefix}_trades_total",
            f"{metrics.prefix}_signals_total",
            f"{metrics.prefix}_daily_pnl_rupees",
            f"{metrics.prefix}_http_requests_total",
            f"{metrics.prefix}_component_status"
        ]
    }


@router.get("/api/v2/debug/logging")
async def debug_logging():
    """
    Debug endpoint showing logging configuration.
    
    Returns information about structured logging setup.
    """
    import os
    
    return {
        "log_level": os.getenv('LOG_LEVEL', 'INFO'),
        "environment": os.getenv('ENVIRONMENT', 'development'),
        "json_format": os.getenv('ENVIRONMENT', 'development').lower() == 'production',
        "correlation_id": get_correlation_id(),
        "features": [
            "Correlation IDs for request tracing",
            "JSON format in production",
            "Human-readable format in development",
            "Trade and signal event logging",
            "Performance timing decorators"
        ]
    }
