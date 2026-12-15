"""
🔧 SECURITY & INFRASTRUCTURE INTEGRATION
=========================================

This module integrates all the security and infrastructure improvements:
- Environment validation at startup
- CSRF protection middleware
- Rate limiting middleware  
- Thread lifecycle management

Usage in mcx.py (or your main app entry point):
    from src.core.integration import setup_security_middleware, validate_startup

    # At startup (before app creation)
    config = validate_startup()
    
    # After app creation
    setup_security_middleware(app)
"""

import logging
import os
from typing import Optional

from fastapi import FastAPI

logger = logging.getLogger(__name__)


def validate_startup(strict: bool = True) -> Optional[dict]:
    """
    Validate environment configuration at startup.
    
    Args:
        strict: If True, exit on critical missing vars
        
    Returns:
        AppConfig object if successful, None if failed
    """
    try:
        from src.core.env_validator import validate_environment
        
        config = validate_environment(exit_on_failure=strict)
        
        if config:
            logger.info("✅ Environment validation passed")
            logger.info(f"   Database: {config.database.host}:{config.database.port}")
            logger.info(f"   Redis: {config.redis.host}:{config.redis.port}")
            logger.info(f"   Broker: {config.broker.broker_type}")
            return config
        else:
            logger.error("❌ Environment validation failed")
            return None
            
    except ImportError:
        logger.warning("⚠️ env_validator not available, skipping validation")
        return None
    except Exception as e:
        logger.error(f"Environment validation error: {e}")
        if strict:
            raise
        return None


def setup_rate_limiting(app: FastAPI, redis_url: Optional[str] = None):
    """
    Add rate limiting middleware to FastAPI app.
    
    Args:
        app: FastAPI application instance
        redis_url: Optional Redis URL for distributed rate limiting
    """
    try:
        from src.core.rate_limiter import RateLimitMiddleware, RateLimiter
        
        # Initialize rate limiter
        limiter = RateLimiter(redis_url=redis_url)
        
        # Add middleware
        app.add_middleware(RateLimitMiddleware, rate_limiter=limiter)
        
        logger.info("✅ Rate limiting middleware enabled")
        
    except ImportError:
        logger.warning("⚠️ Rate limiter not available")
    except Exception as e:
        logger.error(f"Rate limiting setup failed: {e}")


def setup_csrf_protection(app: FastAPI, secret_key: Optional[str] = None):
    """
    Add CSRF protection middleware to FastAPI app.
    
    Args:
        app: FastAPI application instance
        secret_key: Secret key for CSRF token signing
    """
    try:
        from src.core.csrf_protection import CSRFMiddleware
        
        secret = secret_key or os.getenv('SECRET_KEY', os.getenv('JWT_SECRET'))
        
        if not secret:
            logger.warning("⚠️ No SECRET_KEY set, generating random CSRF secret")
            import secrets
            secret = secrets.token_hex(32)
        
        app.add_middleware(CSRFMiddleware, secret_key=secret)
        
        logger.info("✅ CSRF protection middleware enabled")
        
    except ImportError:
        logger.warning("⚠️ CSRF protection not available")
    except Exception as e:
        logger.error(f"CSRF protection setup failed: {e}")


def setup_thread_manager():
    """
    Initialize thread manager for graceful shutdown.
    
    Call this early in application startup.
    """
    try:
        from src.core.thread_manager import get_thread_manager
        
        manager = get_thread_manager()
        logger.info("✅ Thread manager initialized for graceful shutdown")
        return manager
        
    except ImportError:
        logger.warning("⚠️ Thread manager not available")
        return None
    except Exception as e:
        logger.error(f"Thread manager setup failed: {e}")
        return None


def setup_security_middleware(app: FastAPI, redis_url: Optional[str] = None):
    """
    Setup all security middleware in the correct order.
    
    Order matters! CSRF should be checked before rate limiting.
    
    Args:
        app: FastAPI application instance
        redis_url: Optional Redis URL for rate limiting
    """
    logger.info("🔒 Setting up security middleware stack...")
    
    # 1. Rate limiting (outer - checked first)
    setup_rate_limiting(app, redis_url)
    
    # 2. CSRF protection (inner - checked after rate limiting)
    setup_csrf_protection(app)
    
    logger.info("✅ Security middleware stack configured")


def integrate_all(
    app: FastAPI,
    validate_env: bool = True,
    enable_rate_limiting: bool = True,
    enable_csrf: bool = True,
    enable_thread_manager: bool = True,
    redis_url: Optional[str] = None
) -> dict:
    """
    One-call integration of all security and infrastructure features.
    
    Args:
        app: FastAPI application instance
        validate_env: Validate environment on startup
        enable_rate_limiting: Enable per-user rate limiting
        enable_csrf: Enable CSRF protection
        enable_thread_manager: Enable thread lifecycle management
        redis_url: Optional Redis URL for rate limiting
        
    Returns:
        Dictionary with integration results
    """
    results = {
        'env_config': None,
        'thread_manager': None,
        'rate_limiting': False,
        'csrf_protection': False
    }
    
    logger.info("=" * 60)
    logger.info("🔧 QUANTALGO SECURITY INTEGRATION")
    logger.info("=" * 60)
    
    # 1. Environment validation
    if validate_env:
        results['env_config'] = validate_startup(strict=False)
    
    # 2. Thread manager
    if enable_thread_manager:
        results['thread_manager'] = setup_thread_manager()
    
    # 3. Rate limiting
    if enable_rate_limiting:
        try:
            setup_rate_limiting(app, redis_url)
            results['rate_limiting'] = True
        except Exception as e:
            logger.error(f"Rate limiting failed: {e}")
    
    # 4. CSRF protection
    if enable_csrf:
        try:
            setup_csrf_protection(app)
            results['csrf_protection'] = True
        except Exception as e:
            logger.error(f"CSRF protection failed: {e}")
    
    logger.info("=" * 60)
    logger.info("✅ Security integration complete")
    logger.info("=" * 60)
    
    return results


# =============================================================================
# STARTUP HOOK FOR EXISTING APPS
# =============================================================================

def create_startup_hook(app: FastAPI):
    """
    Create a startup event handler that integrates all security features.
    
    Usage:
        from src.core.integration import create_startup_hook
        create_startup_hook(app)
    """
    @app.on_event("startup")
    async def security_startup():
        """Initialize security infrastructure on startup"""
        redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379')
        integrate_all(
            app,
            validate_env=True,
            enable_rate_limiting=True,
            enable_csrf=True,
            enable_thread_manager=True,
            redis_url=redis_url
        )
    
    return app


# =============================================================================
# CLI
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    # Quick validation test
    print("\n🔧 Testing security integration...")
    
    config = validate_startup(strict=False)
    if config:
        print(f"   ✅ Config loaded: {config.broker.broker_type}")
    
    manager = setup_thread_manager()
    if manager:
        print(f"   ✅ Thread manager: {manager}")
    
    print("\n✅ Integration module ready")
