"""
Redis Caching Decorator
=======================
Provides caching for expensive API calls like Greeks, option chain data.

Features:
- TTL-based expiration
- Automatic serialization (JSON, pickle)
- Cache invalidation helpers
- Metrics for cache hits/misses

Usage:
    from src.core.cache import cached, cache_manager
    
    @cached(ttl=60, prefix="greeks")
    async def get_greeks(symbol: str) -> dict:
        # Expensive API call
        return await broker.get_greeks(symbol)
    
    # Invalidate cache
    cache_manager.invalidate("greeks:CRUDEOIL")
"""

import os
import json
import pickle
import hashlib
import logging
import functools
from typing import Any, Callable, Optional, Union
from datetime import datetime
import asyncio

logger = logging.getLogger(__name__)

# Try to import redis
try:
    import redis.asyncio as aioredis
    REDIS_AVAILABLE = True
except ImportError:
    try:
        import aioredis
        REDIS_AVAILABLE = True
    except ImportError:
        REDIS_AVAILABLE = False
        logger.warning("Redis not available, using in-memory cache fallback")


class InMemoryCache:
    """Fallback in-memory cache when Redis is unavailable"""
    
    def __init__(self):
        self._cache: dict = {}
        self._expiry: dict = {}
    
    async def get(self, key: str) -> Optional[bytes]:
        if key in self._cache:
            if key in self._expiry:
                if datetime.now().timestamp() > self._expiry[key]:
                    del self._cache[key]
                    del self._expiry[key]
                    return None
            return self._cache[key]
        return None
    
    async def set(self, key: str, value: bytes, ex: int = None):
        self._cache[key] = value
        if ex:
            self._expiry[key] = datetime.now().timestamp() + ex
    
    async def delete(self, key: str):
        self._cache.pop(key, None)
        self._expiry.pop(key, None)
    
    async def keys(self, pattern: str) -> list:
        import fnmatch
        return [k for k in self._cache.keys() if fnmatch.fnmatch(k, pattern)]


class CacheManager:
    """
    Redis cache manager with fallback to in-memory cache.
    Singleton pattern for shared connection.
    """
    
    _instance: Optional['CacheManager'] = None
    _redis: Optional[Any] = None
    _fallback: Optional[InMemoryCache] = None
    
    # Metrics
    _hits: int = 0
    _misses: int = 0
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._fallback = InMemoryCache()
        return cls._instance
    
    async def get_client(self):
        """Get Redis client or fallback"""
        if self._redis is not None:
            try:
                await self._redis.ping()
                return self._redis
            except Exception:
                self._redis = None
        
        if REDIS_AVAILABLE:
            try:
                redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
                self._redis = await aioredis.from_url(
                    redis_url,
                    encoding="utf-8",
                    decode_responses=False
                )
                await self._redis.ping()
                logger.info("✅ Redis cache connected")
                return self._redis
            except Exception as e:
                logger.warning(f"Redis unavailable, using in-memory cache: {e}")
                self._redis = None
        
        return self._fallback
    
    async def get(self, key: str) -> Optional[Any]:
        """Get value from cache"""
        client = await self.get_client()
        try:
            data = await client.get(key)
            if data:
                self._hits += 1
                return pickle.loads(data) if isinstance(data, bytes) else data
            self._misses += 1
            return None
        except Exception as e:
            logger.error(f"Cache get error: {e}")
            self._misses += 1
            return None
    
    async def set(self, key: str, value: Any, ttl: int = 300):
        """Set value in cache with TTL"""
        client = await self.get_client()
        try:
            data = pickle.dumps(value)
            await client.set(key, data, ex=ttl)
        except Exception as e:
            logger.error(f"Cache set error: {e}")
    
    async def delete(self, key: str):
        """Delete a key from cache"""
        client = await self.get_client()
        try:
            await client.delete(key)
        except Exception as e:
            logger.error(f"Cache delete error: {e}")
    
    async def invalidate(self, pattern: str):
        """Invalidate all keys matching pattern"""
        client = await self.get_client()
        try:
            keys = await client.keys(pattern)
            if keys:
                for key in keys:
                    await client.delete(key)
                logger.info(f"Invalidated {len(keys)} cache keys matching '{pattern}'")
        except Exception as e:
            logger.error(f"Cache invalidate error: {e}")
    
    def get_stats(self) -> dict:
        """Get cache statistics"""
        total = self._hits + self._misses
        hit_rate = (self._hits / total * 100) if total > 0 else 0
        return {
            "hits": self._hits,
            "misses": self._misses,
            "total": total,
            "hit_rate_percent": round(hit_rate, 2),
            "backend": "redis" if self._redis else "memory"
        }


# Global cache manager instance
cache_manager = CacheManager()


def _make_cache_key(prefix: str, func_name: str, args: tuple, kwargs: dict) -> str:
    """Generate a unique cache key from function call"""
    # Create a hash of the arguments
    key_data = json.dumps({
        "args": [str(a) for a in args],
        "kwargs": {k: str(v) for k, v in sorted(kwargs.items())}
    }, sort_keys=True)
    
    args_hash = hashlib.md5(key_data.encode()).hexdigest()[:12]
    
    return f"cache:{prefix}:{func_name}:{args_hash}"


def cached(
    ttl: int = 300,
    prefix: str = "api",
    key_func: Optional[Callable] = None,
    condition: Optional[Callable] = None
):
    """
    Caching decorator for async functions.
    
    Args:
        ttl: Time to live in seconds (default 5 minutes)
        prefix: Cache key prefix for grouping
        key_func: Custom function to generate cache key
        condition: Function that returns True if result should be cached
    
    Example:
        @cached(ttl=60, prefix="greeks")
        async def get_greeks(symbol: str) -> dict:
            return await expensive_api_call(symbol)
    """
    def decorator(func: Callable):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            # Generate cache key
            if key_func:
                cache_key = key_func(*args, **kwargs)
            else:
                cache_key = _make_cache_key(prefix, func.__name__, args, kwargs)
            
            # Try to get from cache
            cached_value = await cache_manager.get(cache_key)
            if cached_value is not None:
                logger.debug(f"Cache HIT: {cache_key}")
                return cached_value
            
            # Call the actual function
            result = await func(*args, **kwargs)
            
            # Check if we should cache the result
            should_cache = True
            if condition:
                should_cache = condition(result)
            
            if should_cache and result is not None:
                await cache_manager.set(cache_key, result, ttl=ttl)
                logger.debug(f"Cache SET: {cache_key} (TTL: {ttl}s)")
            
            return result
        
        # Add cache control methods to the wrapper
        wrapper.invalidate = lambda: cache_manager.invalidate(f"cache:{prefix}:{func.__name__}:*")
        wrapper.cache_key_prefix = f"cache:{prefix}:{func.__name__}"
        
        return wrapper
    return decorator


def cached_sync(
    ttl: int = 300,
    prefix: str = "api"
):
    """
    Caching decorator for synchronous functions.
    Uses asyncio.run() internally.
    """
    def decorator(func: Callable):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            cache_key = _make_cache_key(prefix, func.__name__, args, kwargs)
            
            # Run async cache operations
            loop = asyncio.new_event_loop()
            try:
                cached_value = loop.run_until_complete(cache_manager.get(cache_key))
                if cached_value is not None:
                    return cached_value
                
                result = func(*args, **kwargs)
                
                if result is not None:
                    loop.run_until_complete(cache_manager.set(cache_key, result, ttl=ttl))
                
                return result
            finally:
                loop.close()
        
        return wrapper
    return decorator


# Convenience decorators for common use cases
def cache_greeks(ttl: int = 30):
    """Cache Greeks data (short TTL due to volatility)"""
    return cached(ttl=ttl, prefix="greeks")


def cache_option_chain(ttl: int = 5):
    """Cache option chain data (very short TTL)"""
    return cached(ttl=ttl, prefix="option_chain")


def cache_instrument_data(ttl: int = 3600):
    """Cache instrument data (long TTL, rarely changes)"""
    return cached(ttl=ttl, prefix="instruments")


def cache_user_session(ttl: int = 1800):
    """Cache user session data (30 min TTL)"""
    return cached(ttl=ttl, prefix="session")
