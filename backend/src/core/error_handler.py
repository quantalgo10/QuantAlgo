"""
Centralized Error Handling
==========================
Provides consistent error responses across all API endpoints.

Features:
- Standardized error response format
- Custom exception classes for different error types
- Automatic error logging with context
- Sentry integration for error tracking

Usage:
    from src.core.error_handler import (
        setup_exception_handlers,
        APIError, NotFoundError, ValidationError
    )
    
    # In app setup
    setup_exception_handlers(app)
    
    # In route handlers
    raise NotFoundError("User not found", details={"user_id": user_id})
"""

import logging
import traceback
from typing import Optional, Dict, Any, Union
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError as PydanticValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from src.core.tracing import get_correlation_id

logger = logging.getLogger(__name__)


# ============================================
# Standard Error Response Schema
# ============================================

class ErrorResponse:
    """
    Standard error response format.
    All API errors should follow this structure.
    """
    
    @staticmethod
    def create(
        status_code: int,
        error_type: str,
        message: str,
        details: Optional[Dict] = None,
        path: Optional[str] = None
    ) -> Dict:
        return {
            "success": False,
            "error": {
                "type": error_type,
                "message": message,
                "code": status_code,
                "details": details or {},
                "timestamp": datetime.utcnow().isoformat(),
                "correlation_id": get_correlation_id(),
                "path": path,
            }
        }


# ============================================
# Custom Exception Classes
# ============================================

class APIError(Exception):
    """Base class for API errors"""
    
    status_code: int = 500
    error_type: str = "internal_error"
    
    def __init__(
        self,
        message: str,
        details: Optional[Dict] = None,
        status_code: Optional[int] = None,
        error_type: Optional[str] = None
    ):
        self.message = message
        self.details = details or {}
        if status_code:
            self.status_code = status_code
        if error_type:
            self.error_type = error_type
        super().__init__(message)


class NotFoundError(APIError):
    """Resource not found (404)"""
    status_code = 404
    error_type = "not_found"


class ValidationError(APIError):
    """Validation error (400)"""
    status_code = 400
    error_type = "validation_error"


class AuthenticationError(APIError):
    """Authentication failed (401)"""
    status_code = 401
    error_type = "authentication_error"


class AuthorizationError(APIError):
    """Not authorized (403)"""
    status_code = 403
    error_type = "authorization_error"


class RateLimitError(APIError):
    """Rate limit exceeded (429)"""
    status_code = 429
    error_type = "rate_limit_exceeded"


class ConflictError(APIError):
    """Resource conflict (409)"""
    status_code = 409
    error_type = "conflict"


class ServiceUnavailableError(APIError):
    """External service unavailable (503)"""
    status_code = 503
    error_type = "service_unavailable"


# Trading-specific errors
class TradingError(APIError):
    """Base class for trading-related errors"""
    error_type = "trading_error"


class BrokerConnectionError(TradingError):
    """Broker connection failed"""
    status_code = 503
    error_type = "broker_connection_error"


class OrderExecutionError(TradingError):
    """Order execution failed"""
    status_code = 400
    error_type = "order_execution_error"


class RiskLimitError(TradingError):
    """Risk limit exceeded"""
    status_code = 400
    error_type = "risk_limit_error"


class InsufficientFundsError(TradingError):
    """Insufficient funds for trade"""
    status_code = 400
    error_type = "insufficient_funds"


# ============================================
# Exception Handlers
# ============================================

async def api_error_handler(request: Request, exc: APIError) -> JSONResponse:
    """Handle custom API errors"""
    
    # Log the error
    logger.warning(
        f"API Error: {exc.error_type} - {exc.message}",
        extra={
            "error_type": exc.error_type,
            "status_code": exc.status_code,
            "path": request.url.path,
            "details": exc.details,
            "correlation_id": get_correlation_id(),
        }
    )
    
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse.create(
            status_code=exc.status_code,
            error_type=exc.error_type,
            message=exc.message,
            details=exc.details,
            path=request.url.path
        )
    )


async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    """Handle FastAPI/Starlette HTTP exceptions"""
    
    # Map common status codes to error types
    error_type_map = {
        400: "bad_request",
        401: "unauthorized",
        403: "forbidden",
        404: "not_found",
        405: "method_not_allowed",
        422: "unprocessable_entity",
        429: "rate_limit_exceeded",
        500: "internal_error",
        502: "bad_gateway",
        503: "service_unavailable",
    }
    
    error_type = error_type_map.get(exc.status_code, "http_error")
    
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse.create(
            status_code=exc.status_code,
            error_type=error_type,
            message=str(exc.detail),
            path=request.url.path
        )
    )


async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError
) -> JSONResponse:
    """Handle Pydantic validation errors"""
    
    # Format validation errors
    errors = []
    for error in exc.errors():
        field = " -> ".join(str(loc) for loc in error["loc"])
        errors.append({
            "field": field,
            "message": error["msg"],
            "type": error["type"]
        })
    
    logger.warning(
        f"Validation Error: {len(errors)} errors",
        extra={
            "path": request.url.path,
            "errors": errors,
            "correlation_id": get_correlation_id(),
        }
    )
    
    return JSONResponse(
        status_code=422,
        content=ErrorResponse.create(
            status_code=422,
            error_type="validation_error",
            message="Request validation failed",
            details={"errors": errors},
            path=request.url.path
        )
    )


async def unhandled_exception_handler(
    request: Request,
    exc: Exception
) -> JSONResponse:
    """Handle unexpected exceptions"""
    
    # Log full traceback for debugging
    logger.error(
        f"Unhandled Exception: {type(exc).__name__}: {exc}",
        extra={
            "path": request.url.path,
            "method": request.method,
            "correlation_id": get_correlation_id(),
            "traceback": traceback.format_exc(),
        },
        exc_info=True
    )
    
    # Capture into QuantAlgo Error Tracker → Telegram/Email alerter
    try:
        from src.services.error_tracker import error_tracker, Severity
        error_tracker.capture_exception(
            message=f"Unhandled {type(exc).__name__} on {request.method} {request.url.path}: {exc}",
            level=Severity.CRITICAL,
            request={"method": request.method, "path": request.url.path},
            extra={"traceback": traceback.format_exc(), "correlation_id": get_correlation_id()},
        )
    except Exception:
        pass

    # Try to capture in Sentry
    try:
        from src.core.sentry_integration import capture_exception
        capture_exception(exc, extra={"path": request.url.path})
    except ImportError:
        pass
    
    # Don't expose internal details in production
    import os
    is_debug = os.getenv("DEBUG", "false").lower() == "true"
    
    if is_debug:
        message = f"{type(exc).__name__}: {exc}"
        details = {"traceback": traceback.format_exc().split("\n")}
    else:
        message = "An unexpected error occurred"
        details = {}
    
    return JSONResponse(
        status_code=500,
        content=ErrorResponse.create(
            status_code=500,
            error_type="internal_error",
            message=message,
            details=details,
            path=request.url.path
        )
    )


# ============================================
# Setup Function
# ============================================

def setup_exception_handlers(app: FastAPI):
    """
    Register all exception handlers with the FastAPI app.
    
    Usage:
        app = FastAPI()
        setup_exception_handlers(app)
    """
    # Custom API errors
    app.add_exception_handler(APIError, api_error_handler)
    
    # HTTP exceptions
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    
    # Validation errors
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    
    # Catch-all for unhandled exceptions
    app.add_exception_handler(Exception, unhandled_exception_handler)
    
    logger.info("✅ Exception handlers configured")


# ============================================
# Helper Functions
# ============================================

def success_response(
    data: Any,
    message: Optional[str] = None,
    status_code: int = 200
) -> Dict:
    """
    Create a standardized success response.
    
    Usage:
        return success_response({"user": user_data}, "User created successfully")
    """
    response = {
        "success": True,
        "data": data,
    }
    
    if message:
        response["message"] = message
    
    response["timestamp"] = datetime.utcnow().isoformat()
    response["correlation_id"] = get_correlation_id()
    
    return response


def paginated_response(
    items: list,
    total: int,
    page: int,
    page_size: int,
    message: Optional[str] = None
) -> Dict:
    """
    Create a standardized paginated response.
    
    Usage:
        return paginated_response(
            items=users,
            total=100,
            page=1,
            page_size=20
        )
    """
    total_pages = (total + page_size - 1) // page_size
    
    return {
        "success": True,
        "data": items,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_items": total,
            "total_pages": total_pages,
            "has_next": page < total_pages,
            "has_prev": page > 1,
        },
        "message": message,
        "timestamp": datetime.utcnow().isoformat(),
        "correlation_id": get_correlation_id(),
    }
