"""
Error Tracking Middleware - Captures HTTP requests and errors
"""

import time
import traceback
from typing import Callable
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp
import logging

from src.services.error_tracker import error_tracker, Severity

logger = logging.getLogger(__name__)


class ErrorTrackingMiddleware(BaseHTTPMiddleware):
    """
    Middleware that:
    1. Adds breadcrumbs for all HTTP requests
    2. Captures unhandled exceptions with full context
    3. Tracks request duration
    """
    
    def __init__(self, app: ASGIApp):
        super().__init__(app)
        
        # Paths to ignore (health checks, static files)
        self.ignore_paths = {
            '/health',
            '/api/health',
            '/metrics',
            '/favicon.ico',
            '/static',
        }
    
    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        # Skip ignored paths
        if any(request.url.path.startswith(p) for p in self.ignore_paths):
            return await call_next(request)
        
        start_time = time.time()
        
        # Extract request info
        request_info = {
            "method": request.method,
            "url": str(request.url),
            "path": request.url.path,
            "query": str(request.query_params),
            "client_ip": self._get_client_ip(request),
            "user_agent": request.headers.get("user-agent", ""),
        }
        
        # Try to get user from session/auth
        user_id = None
        try:
            # Check for auth header or session
            auth_header = request.headers.get("authorization", "")
            if auth_header:
                request_info["has_auth"] = True
        except:
            pass
        
        response = None
        error_occurred = False
        
        try:
            response = await call_next(request)
            return response
            
        except Exception as exc:
            error_occurred = True
            
            # Capture the exception with full context
            error_tracker.capture_exception(
                message=f"Unhandled exception in {request.method} {request.url.path}: {str(exc)}",
                level=Severity.ERROR,
                request=request_info,
                extra={
                    "traceback": traceback.format_exc()
                }
            )
            
            # Re-raise to let FastAPI handle the response
            raise
            
        finally:
            # Calculate duration
            duration_ms = (time.time() - start_time) * 1000
            
            # Determine status code
            status_code = 500 if error_occurred else (response.status_code if response else 0)
            
            # Add breadcrumb for this request
            error_tracker.add_http_breadcrumb(
                method=request.method,
                url=request.url.path,
                status_code=status_code,
                duration_ms=round(duration_ms, 2)
            )
            
            # Log slow requests
            if duration_ms > 5000:  # > 5 seconds
                error_tracker.capture_message(
                    f"Slow request: {request.method} {request.url.path} took {duration_ms:.0f}ms",
                    level=Severity.WARNING,
                    extra={"duration_ms": duration_ms, **request_info}
                )
    
    def _get_client_ip(self, request: Request) -> str:
        """Extract client IP from request"""
        # Check X-Forwarded-For header (for proxied requests)
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
        
        # Check X-Real-IP header
        real_ip = request.headers.get("x-real-ip")
        if real_ip:
            return real_ip
        
        # Fall back to direct client
        if request.client:
            return request.client.host
        
        return "unknown"


def setup_error_tracking(app):
    """Setup error tracking middleware on FastAPI app"""
    app.add_middleware(ErrorTrackingMiddleware)
    logger.info("🔍 Error tracking middleware installed")
