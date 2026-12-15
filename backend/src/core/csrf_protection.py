#!/usr/bin/env python3
"""
🛡️ CSRF PROTECTION v1.0
========================

Provides CSRF token validation for state-changing requests.
Uses double-submit cookie pattern compatible with SPA frontends.

Usage:
    from src.core.csrf_protection import CSRFMiddleware, get_csrf_token
    
    # Add middleware to FastAPI app
    app.add_middleware(CSRFMiddleware)
    
    # Get token for frontend
    @app.get("/api/csrf-token")
    async def csrf_token(request: Request):
        return {"csrf_token": get_csrf_token(request)}
"""

import hashlib
import hmac
import logging
import os
import secrets
import time
from typing import Callable, Optional, Set

from fastapi import HTTPException, Request, Response, status
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger(__name__)


# Configuration
CSRF_SECRET = os.getenv('CSRF_SECRET', os.getenv('JWT_SECRET', secrets.token_hex(32)))
CSRF_TOKEN_LENGTH = 32
CSRF_HEADER_NAME = "X-CSRF-Token"
CSRF_COOKIE_NAME = "csrf_token"
CSRF_TOKEN_EXPIRY = 3600 * 24  # 24 hours

# Safe HTTP methods that don't need CSRF protection
SAFE_METHODS: Set[str] = {"GET", "HEAD", "OPTIONS", "TRACE"}

# Paths that skip CSRF validation (webhooks, health checks)
EXEMPT_PATHS: Set[str] = {
    "/health",
    "/metrics",
    "/api/webhook",
    "/api/health",
    "/docs",
    "/openapi.json",
    "/redoc",
}


def generate_csrf_token() -> str:
    """Generate a new CSRF token"""
    return secrets.token_urlsafe(CSRF_TOKEN_LENGTH)


def _sign_token(token: str, timestamp: int) -> str:
    """Create signed token with timestamp"""
    message = f"{token}:{timestamp}"
    signature = hmac.new(
        CSRF_SECRET.encode(),
        message.encode(),
        hashlib.sha256
    ).hexdigest()[:16]
    return f"{token}.{timestamp}.{signature}"


def _verify_signed_token(signed_token: str) -> bool:
    """Verify a signed token"""
    try:
        parts = signed_token.split(".")
        if len(parts) != 3:
            return False
        
        token, timestamp_str, provided_sig = parts
        timestamp = int(timestamp_str)
        
        # Check expiry
        if time.time() - timestamp > CSRF_TOKEN_EXPIRY:
            return False
        
        # Verify signature
        message = f"{token}:{timestamp}"
        expected_sig = hmac.new(
            CSRF_SECRET.encode(),
            message.encode(),
            hashlib.sha256
        ).hexdigest()[:16]
        
        return hmac.compare_digest(expected_sig, provided_sig)
        
    except (ValueError, TypeError):
        return False


def get_csrf_token(request: Request) -> str:
    """
    Get or create CSRF token for request.
    
    Returns existing token from cookie if valid,
    otherwise generates a new one.
    """
    existing = request.cookies.get(CSRF_COOKIE_NAME)
    
    if existing and _verify_signed_token(existing):
        return existing
    
    # Generate new token
    token = generate_csrf_token()
    timestamp = int(time.time())
    return _sign_token(token, timestamp)


def validate_csrf_token(request: Request) -> bool:
    """
    Validate CSRF token from header matches cookie.
    
    Uses double-submit cookie pattern:
    1. Token stored in cookie (set by server)
    2. Same token sent in header (by JavaScript)
    3. Attacker can't read cookie to put in header
    """
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME)
    header_token = request.headers.get(CSRF_HEADER_NAME)
    
    if not cookie_token or not header_token:
        logger.debug("CSRF validation failed: missing token")
        return False
    
    # Both must be valid signed tokens
    if not _verify_signed_token(cookie_token):
        logger.debug("CSRF validation failed: invalid cookie token")
        return False
    
    if not _verify_signed_token(header_token):
        logger.debug("CSRF validation failed: invalid header token")
        return False
    
    # Tokens must match
    if not hmac.compare_digest(cookie_token, header_token):
        logger.debug("CSRF validation failed: token mismatch")
        return False
    
    return True


class CSRFMiddleware(BaseHTTPMiddleware):
    """
    🛡️ CSRF PROTECTION MIDDLEWARE
    
    Implements double-submit cookie pattern for CSRF protection.
    
    Safe methods (GET, HEAD, etc.) are allowed without CSRF token.
    State-changing methods (POST, PUT, DELETE, PATCH) require valid token.
    """
    
    def __init__(
        self,
        app,
        exempt_paths: Set[str] = None,
        enabled: bool = None
    ):
        super().__init__(app)
        self.exempt_paths = exempt_paths or EXEMPT_PATHS
        
        # Allow disabling via env for development
        if enabled is None:
            enabled = os.getenv('CSRF_ENABLED', 'true').lower() == 'true'
        self.enabled = enabled
        
        if not enabled:
            logger.warning("⚠️ CSRF protection is DISABLED")
    
    async def dispatch(
        self,
        request: Request,
        call_next: Callable
    ) -> Response:
        """Process request with CSRF validation"""
        
        # Skip if disabled
        if not self.enabled:
            return await call_next(request)
        
        # Skip safe methods
        if request.method in SAFE_METHODS:
            response = await call_next(request)
            # Ensure CSRF cookie is set on safe requests
            self._set_csrf_cookie(request, response)
            return response
        
        # Skip exempt paths
        path = request.url.path
        if any(path.startswith(p) for p in self.exempt_paths):
            return await call_next(request)
        
        # Validate CSRF token for state-changing requests
        if not validate_csrf_token(request):
            logger.warning(f"🛡️ CSRF validation failed: {request.method} {path}")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF token validation failed"
            )
        
        response = await call_next(request)
        return response
    
    def _set_csrf_cookie(self, request: Request, response: Response):
        """Set CSRF token cookie if not present or expired"""
        existing = request.cookies.get(CSRF_COOKIE_NAME)
        
        if existing and _verify_signed_token(existing):
            return
        
        # Generate new token
        token = get_csrf_token(request)
        
        is_production = os.getenv('APP_ENV', 'production') == 'production'
        response.set_cookie(
            key=CSRF_COOKIE_NAME,
            value=token,
            max_age=CSRF_TOKEN_EXPIRY,
            httponly=False,  # JavaScript needs to read this
            samesite="lax",
            secure=is_production,
            path="/"
        )


# =============================================================================
# FASTAPI ROUTE FOR CSRF TOKEN
# =============================================================================

from fastapi import APIRouter

csrf_router = APIRouter(prefix="/api", tags=["Security"])


@csrf_router.get("/csrf-token")
async def get_csrf_token_endpoint(request: Request, response: Response):
    """
    Get CSRF token for use in subsequent requests.
    
    Include this token in the X-CSRF-Token header for POST/PUT/DELETE requests.
    """
    token = get_csrf_token(request)
    
    # Set cookie
    is_production = os.getenv('APP_ENV', 'production') == 'production'
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=token,
        max_age=CSRF_TOKEN_EXPIRY,
        httponly=False,
        samesite="lax",
        secure=is_production,
        path="/"
    )
    
    return {"csrf_token": token}


# =============================================================================
# CLI TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    
    print("\n" + "="*60)
    print("CSRF PROTECTION TEST")
    print("="*60)
    
    # Generate token
    token = generate_csrf_token()
    timestamp = int(time.time())
    signed = _sign_token(token, timestamp)
    
    print(f"\nGenerated token: {token[:16]}...")
    print(f"Signed token: {signed[:32]}...")
    print(f"Token valid: {_verify_signed_token(signed)}")
    
    # Test expired token
    old_timestamp = int(time.time()) - CSRF_TOKEN_EXPIRY - 100
    expired = _sign_token(token, old_timestamp)
    print(f"Expired token valid: {_verify_signed_token(expired)}")
    
    # Test tampered token
    tampered = signed[:-1] + ("a" if signed[-1] != "a" else "b")
    print(f"Tampered token valid: {_verify_signed_token(tampered)}")
    
    print("\n" + "="*60)
