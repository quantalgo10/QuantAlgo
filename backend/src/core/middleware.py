"""
FastAPI Middleware for QuantAlgo Trading System.

Provides:
- Request/response logging with correlation IDs
- Automatic metrics collection
- Request timing
- Error tracking
"""

import time
import logging
from typing import Callable
from uuid import uuid4

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from src.core.structured_logging import (
    correlation_id_var,
    get_logger,
    CorrelationContext
)
from src.core.metrics import get_metrics, PROMETHEUS_AVAILABLE

logger = get_logger(__name__)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """
    Middleware for request logging with correlation IDs.
    
    Features:
    - Generates correlation ID for each request
    - Logs request start and completion
    - Tracks request duration
    - Records metrics for Prometheus
    """
    
    # Paths to skip logging (health checks, metrics)
    SKIP_PATHS = {"/health", "/metrics", "/api/health/live", "/api/v2/health/live"}
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Skip logging for health checks and metrics
        if request.url.path in self.SKIP_PATHS:
            return await call_next(request)
        
        # Generate or extract correlation ID
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid4())[:8]
        
        # Set correlation ID in context
        token = correlation_id_var.set(correlation_id)
        
        try:
            # Log request start
            start_time = time.perf_counter()
            
            logger.info(
                f"→ {request.method} {request.url.path}",
                extra={"extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "query": str(request.query_params) if request.query_params else None,
                    "client_ip": self._get_client_ip(request),
                    "user_agent": request.headers.get("user-agent", "")[:100]
                }}
            )
            
            # Process request
            response = await call_next(request)
            
            # Calculate duration
            duration_ms = (time.perf_counter() - start_time) * 1000
            
            # Log response
            log_level = logging.INFO if response.status_code < 400 else logging.WARNING
            logger.log(
                log_level,
                f"← {request.method} {request.url.path} {response.status_code} ({duration_ms:.1f}ms)",
                extra={"extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "duration_ms": round(duration_ms, 2)
                }}
            )
            
            # Record metrics
            if PROMETHEUS_AVAILABLE:
                metrics = get_metrics()
                endpoint = self._normalize_endpoint(request.url.path)
                metrics.record_http_request(
                    method=request.method,
                    endpoint=endpoint,
                    status=response.status_code,
                    duration=duration_ms / 1000  # Convert to seconds for histogram
                )
            
            # Add correlation ID to response headers
            response.headers["X-Correlation-ID"] = correlation_id
            
            return response
            
        except Exception as e:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                f"✗ {request.method} {request.url.path} ERROR ({duration_ms:.1f}ms): {str(e)}",
                exc_info=True
            )
            
            # Record error metric
            if PROMETHEUS_AVAILABLE:
                metrics = get_metrics()
                endpoint = self._normalize_endpoint(request.url.path)
                metrics.record_http_request(
                    method=request.method,
                    endpoint=endpoint,
                    status=500,
                    duration=duration_ms / 1000
                )
            
            raise
            
        finally:
            # Reset correlation ID
            correlation_id_var.reset(token)
    
    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP, handling proxies."""
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"
    
    def _normalize_endpoint(self, path: str) -> str:
        """
        Normalize endpoint path to reduce cardinality.
        
        Replaces dynamic segments with placeholders:
        /api/orders/12345 -> /api/orders/{id}
        """
        parts = path.split("/")
        normalized = []
        
        for part in parts:
            # Replace numeric IDs
            if part.isdigit():
                normalized.append("{id}")
            # Replace UUIDs
            elif len(part) == 36 and part.count("-") == 4:
                normalized.append("{uuid}")
            # Replace common dynamic segments
            elif part in ["CE", "PE"]:
                normalized.append("{option_type}")
            else:
                normalized.append(part)
        
        return "/".join(normalized)


class MetricsMiddleware(BaseHTTPMiddleware):
    """
    Lightweight middleware for metrics only (no logging).
    
    Use this if you want metrics without the logging overhead.
    """
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        if not PROMETHEUS_AVAILABLE:
            return await call_next(request)
        
        start_time = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start_time
        
        metrics = get_metrics()
        
        # Normalize path to reduce cardinality
        path = request.url.path
        if path.startswith("/api/"):
            parts = path.split("/")
            if len(parts) > 4:
                path = "/".join(parts[:4]) + "/..."
        
        metrics.record_http_request(
            method=request.method,
            endpoint=path,
            status=response.status_code,
            duration=duration
        )
        
        return response


def setup_middleware(app):
    """
    Configure all middleware for the FastAPI application.
    
    Usage:
        from fastapi import FastAPI
        from src.core.middleware import setup_middleware
        
        app = FastAPI()
        setup_middleware(app)
    """
    # Add request logging middleware
    app.add_middleware(RequestLoggingMiddleware)
    
    logger.info("✅ Middleware configured: RequestLogging, Metrics")
