"""
Request Tracing Middleware
==========================
Adds correlation IDs to all requests for distributed tracing.

Features:
- Unique request ID for each request
- Correlation ID propagation across services
- Automatic logging context injection
- Response header with trace ID

Usage:
    from src.core.tracing import TracingMiddleware, get_correlation_id
    
    app = FastAPI()
    app.add_middleware(TracingMiddleware)
    
    # In any handler:
    correlation_id = get_correlation_id()
"""

import uuid
import time
import logging
from typing import Optional, Callable
from contextvars import ContextVar
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

logger = logging.getLogger(__name__)

# Context variable to store correlation ID for current request
_correlation_id: ContextVar[Optional[str]] = ContextVar("correlation_id", default=None)
_request_start_time: ContextVar[Optional[float]] = ContextVar("request_start_time", default=None)


# Header names (following OpenTelemetry conventions)
CORRELATION_ID_HEADER = "X-Correlation-ID"
REQUEST_ID_HEADER = "X-Request-ID"
TRACE_PARENT_HEADER = "traceparent"  # W3C Trace Context


def get_correlation_id() -> Optional[str]:
    """
    Get the correlation ID for the current request.
    Can be called from anywhere in the request lifecycle.
    """
    return _correlation_id.get()


def get_request_duration() -> Optional[float]:
    """Get the duration of the current request in seconds"""
    start = _request_start_time.get()
    if start:
        return time.time() - start
    return None


def generate_correlation_id() -> str:
    """Generate a new unique correlation ID"""
    return str(uuid.uuid4())


class TracingMiddleware(BaseHTTPMiddleware):
    """
    Middleware that adds request tracing to all HTTP requests.
    
    - Extracts or generates correlation ID
    - Logs request/response with timing
    - Adds trace headers to response
    """
    
    def __init__(
        self,
        app,
        log_requests: bool = True,
        log_responses: bool = True,
        exclude_paths: Optional[list] = None
    ):
        super().__init__(app)
        self.log_requests = log_requests
        self.log_responses = log_responses
        self.exclude_paths = exclude_paths or ["/health", "/metrics", "/favicon.ico"]
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Check if path should be excluded from logging
        should_log = request.url.path not in self.exclude_paths
        
        # Extract or generate correlation ID
        correlation_id = (
            request.headers.get(CORRELATION_ID_HEADER) or
            request.headers.get(REQUEST_ID_HEADER) or
            self._extract_from_traceparent(request.headers.get(TRACE_PARENT_HEADER)) or
            generate_correlation_id()
        )
        
        # Set context variables
        _correlation_id.set(correlation_id)
        _request_start_time.set(time.time())
        
        # Add correlation ID to logging context
        extra = {
            "correlation_id": correlation_id,
            "method": request.method,
            "path": request.url.path,
            "client_ip": self._get_client_ip(request),
        }
        
        # Log request
        if should_log and self.log_requests:
            logger.info(
                f"→ {request.method} {request.url.path}",
                extra=extra
            )
        
        # Process request
        try:
            response = await call_next(request)
            
            # Calculate duration
            duration_ms = (time.time() - _request_start_time.get()) * 1000
            
            # Add tracing headers to response
            response.headers[CORRELATION_ID_HEADER] = correlation_id
            response.headers[REQUEST_ID_HEADER] = correlation_id
            response.headers["X-Response-Time"] = f"{duration_ms:.2f}ms"
            
            # Log response
            if should_log and self.log_responses:
                extra["status_code"] = response.status_code
                extra["duration_ms"] = round(duration_ms, 2)
                
                log_level = logging.INFO if response.status_code < 400 else logging.WARNING
                logger.log(
                    log_level,
                    f"← {response.status_code} {request.url.path} ({duration_ms:.0f}ms)",
                    extra=extra
                )
            
            return response
            
        except Exception as e:
            # Log error with correlation ID
            duration_ms = (time.time() - _request_start_time.get()) * 1000
            extra["duration_ms"] = round(duration_ms, 2)
            extra["error"] = str(e)
            
            logger.error(
                f"✗ Error {request.url.path}: {e}",
                extra=extra,
                exc_info=True
            )
            raise
        
        finally:
            # Clear context variables
            _correlation_id.set(None)
            _request_start_time.set(None)
    
    def _extract_from_traceparent(self, traceparent: Optional[str]) -> Optional[str]:
        """Extract trace ID from W3C traceparent header"""
        if not traceparent:
            return None
        
        # traceparent format: version-trace_id-parent_id-flags
        # Example: 00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01
        parts = traceparent.split("-")
        if len(parts) >= 2:
            return parts[1]
        return None
    
    def _get_client_ip(self, request: Request) -> str:
        """Get client IP, handling proxies"""
        # Check X-Forwarded-For first (for reverse proxies)
        forwarded = request.headers.get("X-Forwarded-For")
        if forwarded:
            return forwarded.split(",")[0].strip()
        
        # Check X-Real-IP
        real_ip = request.headers.get("X-Real-IP")
        if real_ip:
            return real_ip
        
        # Fall back to direct client
        if request.client:
            return request.client.host
        
        return "unknown"


class CorrelationIdFilter(logging.Filter):
    """
    Logging filter that adds correlation ID to all log records.
    
    Usage:
        handler = logging.StreamHandler()
        handler.addFilter(CorrelationIdFilter())
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(correlation_id)s] %(levelname)s: %(message)s"
        ))
    """
    
    def filter(self, record: logging.LogRecord) -> bool:
        record.correlation_id = get_correlation_id() or "-"
        return True


def setup_logging_with_tracing(
    log_level: str = "INFO",
    log_format: Optional[str] = None
):
    """
    Configure logging with correlation ID support.
    
    Args:
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        log_format: Custom log format string
    """
    if log_format is None:
        log_format = (
            "%(asctime)s [%(correlation_id)s] %(levelname)s "
            "%(name)s:%(lineno)d - %(message)s"
        )
    
    # Create handler with correlation ID filter
    handler = logging.StreamHandler()
    handler.addFilter(CorrelationIdFilter())
    handler.setFormatter(logging.Formatter(log_format))
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level.upper()))
    root_logger.handlers = [handler]
    
    logger.info("Logging configured with tracing support")


def propagate_correlation_id(headers: dict) -> dict:
    """
    Add correlation ID to outgoing request headers.
    Use when making HTTP calls to other services.
    
    Usage:
        headers = propagate_correlation_id({"Content-Type": "application/json"})
        response = await httpx.get(url, headers=headers)
    """
    correlation_id = get_correlation_id()
    if correlation_id:
        headers[CORRELATION_ID_HEADER] = correlation_id
        headers[REQUEST_ID_HEADER] = correlation_id
    return headers
