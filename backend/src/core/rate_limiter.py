#!/usr/bin/env python3
"""
🚦 API RATE LIMITER v1.0 - Per-User Rate Limiting
==================================================

Implements rate limiting for user-facing API endpoints.
Uses sliding window algorithm with Redis for distributed support.

Features:
- Per-user rate limiting (by IP or session)
- Configurable limits per endpoint
- Redis-backed for distributed deployments
- Fallback to in-memory for single instance

Usage:
    from src.core.rate_limiter import RateLimiter, rate_limit
    
    # As decorator
    @rate_limit(requests=100, window=60)  # 100 req/min
    async def my_endpoint():
        ...
    
    # As dependency
    limiter = RateLimiter()
    
    @app.get("/api/data")
    async def get_data(request: Request):
        await limiter.check(request, limit=100, window=60)
        ...
"""

import asyncio
import hashlib
import logging
import os
import time
from collections import defaultdict
from dataclasses import dataclass
from functools import wraps
from typing import Callable, Dict, Optional, Tuple

from fastapi import HTTPException, Request, status

logger = logging.getLogger(__name__)


@dataclass
class RateLimitConfig:
    """Rate limit configuration"""
    requests: int = 100      # Number of requests
    window: int = 60         # Time window in seconds
    key_prefix: str = "rl:"  # Redis key prefix
    by_ip: bool = True       # Limit by IP (vs session)
    burst_multiplier: float = 1.5  # Allow burst up to 1.5x


# Default limits by endpoint type
DEFAULT_LIMITS = {
    'default': RateLimitConfig(requests=100, window=60),
    'auth': RateLimitConfig(requests=10, window=60),      # Strict for auth
    'admin': RateLimitConfig(requests=30, window=60),
    'webhook': RateLimitConfig(requests=50, window=60),
    'data': RateLimitConfig(requests=200, window=60),     # More lenient for data
    'ws': RateLimitConfig(requests=1000, window=60),      # WebSocket connections
}


class InMemoryStore:
    """In-memory rate limit store for single-instance deployments"""
    
    def __init__(self):
        self._requests: Dict[str, list] = defaultdict(list)
        self._lock = asyncio.Lock()
        self._cleanup_task: Optional[asyncio.Task] = None
    
    async def _cleanup(self):
        """Periodic cleanup of expired entries"""
        while True:
            try:
                await asyncio.sleep(60)
                now = time.time()
                async with self._lock:
                    expired_keys = [
                        k for k, v in self._requests.items()
                        if not v or all(t < now - 300 for t in v)
                    ]
                    for k in expired_keys:
                        del self._requests[k]
                    if expired_keys:
                        logger.debug(f"🧹 Cleaned up {len(expired_keys)} expired rate limit entries")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Rate limiter cleanup error: {e}")
    
    def start_cleanup(self):
        """Start background cleanup task"""
        if self._cleanup_task is None:
            self._cleanup_task = asyncio.create_task(self._cleanup())
    
    async def add_request(self, key: str, window: int) -> Tuple[int, int]:
        """
        Add a request and return (current_count, window_remaining).
        
        Args:
            key: Rate limit key
            window: Time window in seconds
        
        Returns:
            Tuple of (request_count_in_window, seconds_until_reset)
        """
        now = time.time()
        cutoff = now - window
        
        async with self._lock:
            # Remove expired requests
            self._requests[key] = [t for t in self._requests[key] if t > cutoff]
            
            # Add new request
            self._requests[key].append(now)
            count = len(self._requests[key])
            
            # Calculate reset time
            if self._requests[key]:
                reset_at = self._requests[key][0] + window
                remaining = max(0, int(reset_at - now))
            else:
                remaining = window
        
        return count, remaining


class RedisStore:
    """Redis-backed rate limit store for distributed deployments"""
    
    def __init__(self, redis_url: str = None):
        self._redis = None
        self._redis_url = redis_url or os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    
    async def _get_redis(self):
        """Lazy Redis connection"""
        if self._redis is None:
            try:
                import redis.asyncio as aioredis
                self._redis = aioredis.from_url(self._redis_url)
            except ImportError:
                logger.warning("redis.asyncio not available, falling back to in-memory")
                return None
        return self._redis
    
    async def add_request(self, key: str, window: int) -> Tuple[int, int]:
        """Add request using Redis sliding window"""
        redis = await self._get_redis()
        if redis is None:
            return 0, window
        
        now = time.time()
        pipe = redis.pipeline()
        
        try:
            # Remove old entries
            pipe.zremrangebyscore(key, 0, now - window)
            # Add new request
            pipe.zadd(key, {str(now): now})
            # Count requests in window
            pipe.zcard(key)
            # Set expiry on key
            pipe.expire(key, window + 10)
            
            results = await pipe.execute()
            count = results[2]
            
            # Get oldest request for reset time
            oldest = await redis.zrange(key, 0, 0, withscores=True)
            if oldest:
                reset_at = oldest[0][1] + window
                remaining = max(0, int(reset_at - now))
            else:
                remaining = window
            
            return count, remaining
            
        except Exception as e:
            logger.error(f"Redis rate limit error: {e}")
            return 0, window


class RateLimiter:
    """
    🚦 API RATE LIMITER
    
    Provides per-user rate limiting with configurable limits.
    """
    
    def __init__(self, use_redis: bool = None):
        """
        Initialize rate limiter.
        
        Args:
            use_redis: Force Redis (True) or in-memory (False).
                      None = auto-detect based on REDIS_URL
        """
        self._use_redis = use_redis
        self._memory_store = InMemoryStore()
        self._redis_store: Optional[RedisStore] = None
        
        if use_redis is None:
            use_redis = bool(os.getenv('REDIS_URL'))
        
        if use_redis:
            self._redis_store = RedisStore()
            logger.info("🚦 RateLimiter initialized with Redis backend")
        else:
            logger.info("🚦 RateLimiter initialized with in-memory backend")
    
    def _get_client_key(self, request: Request, by_ip: bool = True) -> str:
        """
        Extract rate limit key from request.
        
        Priority:
        1. X-Forwarded-For (if behind proxy)
        2. X-Real-IP
        3. Client IP
        4. Session ID (if not by_ip)
        """
        if not by_ip:
            # Try session-based limiting
            session_id = request.cookies.get('session_id')
            if session_id:
                return f"session:{session_id[:32]}"
        
        # IP-based limiting
        forwarded = request.headers.get('X-Forwarded-For')
        if forwarded:
            ip = forwarded.split(',')[0].strip()
        else:
            ip = request.headers.get('X-Real-IP') or \
                 (request.client.host if request.client else 'unknown')
        
        return f"ip:{ip}"
    
    async def check(
        self,
        request: Request,
        limit: int = None,
        window: int = None,
        endpoint_type: str = 'default',
        raise_on_limit: bool = True
    ) -> Tuple[bool, Dict]:
        """
        Check if request is within rate limits.
        
        Args:
            request: FastAPI request
            limit: Max requests (overrides endpoint_type default)
            window: Time window in seconds
            endpoint_type: Type for default limits
            raise_on_limit: Raise HTTPException if limited
        
        Returns:
            Tuple of (allowed: bool, headers: dict)
        
        Raises:
            HTTPException 429 if rate limited and raise_on_limit=True
        """
        config = DEFAULT_LIMITS.get(endpoint_type, DEFAULT_LIMITS['default'])
        limit = limit or config.requests
        window = window or config.window
        
        client_key = self._get_client_key(request, by_ip=config.by_ip)
        endpoint = request.url.path
        key = f"rl:{endpoint}:{client_key}"
        
        # Use Redis if available, else memory
        if self._redis_store:
            count, remaining = await self._redis_store.add_request(key, window)
        else:
            count, remaining = await self._memory_store.add_request(key, window)
        
        # Build rate limit headers
        headers = {
            'X-RateLimit-Limit': str(limit),
            'X-RateLimit-Remaining': str(max(0, limit - count)),
            'X-RateLimit-Reset': str(remaining),
        }
        
        allowed = count <= limit
        
        if not allowed:
            logger.warning(f"🚫 Rate limit exceeded: {client_key} on {endpoint} ({count}/{limit})")
            headers['Retry-After'] = str(remaining)
            
            if raise_on_limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Rate limit exceeded. Try again in {remaining} seconds.",
                    headers=headers
                )
        
        return allowed, headers
    
    def start_cleanup(self):
        """Start background cleanup for in-memory store"""
        self._memory_store.start_cleanup()


# =============================================================================
# DECORATOR
# =============================================================================

def rate_limit(
    requests: int = 100,
    window: int = 60,
    endpoint_type: str = 'default'
) -> Callable:
    """
    Rate limit decorator for FastAPI endpoints.
    
    Usage:
        @app.get("/api/data")
        @rate_limit(requests=100, window=60)
        async def get_data(request: Request):
            ...
    """
    _limiter = RateLimiter()
    
    def decorator(func: Callable) -> Callable:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            # Find Request in args/kwargs
            request = None
            for arg in args:
                if isinstance(arg, Request):
                    request = arg
                    break
            if not request:
                request = kwargs.get('request')
            
            if request:
                allowed, headers = await _limiter.check(
                    request,
                    limit=requests,
                    window=window,
                    endpoint_type=endpoint_type
                )
            
            return await func(*args, **kwargs)
        
        return wrapper
    return decorator


# =============================================================================
# FASTAPI MIDDLEWARE
# =============================================================================

class RateLimitMiddleware:
    """
    FastAPI middleware for global rate limiting.
    
    Usage:
        app.add_middleware(RateLimitMiddleware, requests_per_minute=100)
    """
    
    def __init__(self, app, requests_per_minute: int = 100):
        self.app = app
        self.limiter = RateLimiter()
        self.limit = requests_per_minute
        self.window = 60
    
    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        
        from starlette.requests import Request
        request = Request(scope, receive)
        
        # Skip rate limiting for certain paths
        skip_paths = ['/health', '/metrics', '/docs', '/openapi.json']
        if any(request.url.path.startswith(p) for p in skip_paths):
            await self.app(scope, receive, send)
            return
        
        try:
            allowed, headers = await self.limiter.check(
                request,
                limit=self.limit,
                window=self.window,
                raise_on_limit=True
            )
        except HTTPException as e:
            # Return 429 response
            response_body = f'{{"detail": "{e.detail}"}}'.encode()
            await send({
                'type': 'http.response.start',
                'status': e.status_code,
                'headers': [
                    (k.lower().encode(), v.encode())
                    for k, v in e.headers.items()
                ] + [(b'content-type', b'application/json')]
            })
            await send({
                'type': 'http.response.body',
                'body': response_body
            })
            return
        
        await self.app(scope, receive, send)


# =============================================================================
# SINGLETON
# =============================================================================

_rate_limiter: Optional[RateLimiter] = None


def get_rate_limiter() -> RateLimiter:
    """Get or create the global rate limiter"""
    global _rate_limiter
    if _rate_limiter is None:
        _rate_limiter = RateLimiter()
    return _rate_limiter


# =============================================================================
# CLI TEST
# =============================================================================

if __name__ == "__main__":
    import asyncio
    logging.basicConfig(level=logging.DEBUG)
    
    async def test():
        limiter = RateLimiter(use_redis=False)
        
        # Mock request
        class MockClient:
            host = "127.0.0.1"
        
        class MockRequest:
            url = type('obj', (object,), {'path': '/api/test'})()
            headers = {}
            cookies = {}
            client = MockClient()
        
        print("\n" + "="*60)
        print("RATE LIMITER TEST")
        print("="*60)
        
        # Test 5 requests
        for i in range(7):
            try:
                allowed, headers = await limiter.check(
                    MockRequest(),
                    limit=5,
                    window=10,
                    raise_on_limit=False
                )
                print(f"Request {i+1}: {'✅ Allowed' if allowed else '❌ Limited'} - Remaining: {headers['X-RateLimit-Remaining']}")
            except Exception as e:
                print(f"Request {i+1}: ❌ {e}")
        
        print("\n" + "="*60)
    
    asyncio.run(test())
