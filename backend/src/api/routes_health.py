"""
Health Check Endpoints for QuantAlgo Trading System
Provides comprehensive health monitoring for all system components
"""
import logging
import os
import time
from datetime import datetime
from typing import Dict, Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse


logger = logging.getLogger(__name__)
router = APIRouter(tags=["Health"])


def _get_mcx_context():
    """Lazy import of app and REDIS_LIB_AVAILABLE from mcx to avoid circular imports."""
    from mcx import app, REDIS_LIB_AVAILABLE  # type: ignore
    return app, REDIS_LIB_AVAILABLE


# /api/system_health SSOT lives in mcx.py (_build_system_health_snapshot + cache).
# Do not re-register that path here — avoids an ambiguous duplicate handler.


@router.get('/health')
@router.get('/api/health')
def simple_health_check():
    """
    Simple health check for load balancers and monitoring.
    Returns 200 OK if the service is running.
    """
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@router.get('/api/health/ready')
def readiness_check():
    """
    Readiness check - verifies all critical dependencies are available.
    Returns 503 if any critical service is down.
    """
    try:
        import psycopg2
        import redis as redis_lib
        
        checks: Dict[str, bool] = {}
        all_ready = True
        
        # PostgreSQL check (critical)
        try:
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                port=int(os.getenv('DB_PORT', '5432')),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'postgres'),
                database=os.getenv('DB_NAME', 'quantalgo_db'),
                connect_timeout=2
            )
            conn.close()
            checks['postgresql'] = True
        except Exception:
            checks['postgresql'] = False
            all_ready = False
        
        # Redis check (critical for tick data)
        try:
            redis_url = os.getenv('REDIS_URL')
            if redis_url:
                r = redis_lib.Redis.from_url(redis_url, socket_connect_timeout=1)
            else:
                r = redis_lib.Redis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', '6379')),
                    password=os.getenv('REDIS_PASSWORD') or None,
                    socket_connect_timeout=1,
                )
            r.ping()
            checks['redis'] = True
        except Exception:
            checks['redis'] = False
            all_ready = False
        
        # Trading engine check
        try:
            app, _ = _get_mcx_context()
            checks['trading_engine'] = hasattr(app, 'ws') and app.ws is not None
            if not checks['trading_engine']:
                all_ready = False
        except Exception:
            checks['trading_engine'] = False
            all_ready = False
        
        status_code = 200 if all_ready else 503
        return JSONResponse(
            content={
                "ready": all_ready,
                "checks": checks,
                "timestamp": datetime.now().isoformat()
            },
            status_code=status_code
        )
    except Exception as e:
        return JSONResponse(
            content={"ready": False, "error": str(e)},
            status_code=503
        )


@router.get('/api/health/live')
def liveness_check():
    """
    Liveness check - verifies the application is running and responsive.
    Used by Kubernetes/Docker for restart decisions.
    """
    return {"alive": True, "timestamp": datetime.now().isoformat()}


@router.get('/api/health/broker')
def broker_health_check():
    """
    Check broker (Angel One) connectivity status.
    """
    try:
        app, _ = _get_mcx_context()
        
        broker_status = {
            "connected": False,
            "authenticated": False,
            "can_trade": False,
            "last_heartbeat": None,
            "error": None
        }
        
        if hasattr(app, 'ws') and app.ws:
            ws = app.ws
            
            # Check broker instance
            if hasattr(ws, 'broker') and ws.broker:
                broker_status["connected"] = True
                
                # Check if SmartAPI is authenticated
                if hasattr(ws.broker, 'smart_api') and ws.broker.smart_api:
                    broker_status["authenticated"] = True
                    
                    # Try to get profile to verify connection
                    try:
                        profile = ws.broker.smart_api.getProfile(ws.broker.smart_api.refresh_token)
                        if profile and profile.get('status'):
                            broker_status["can_trade"] = True
                    except Exception as e:
                        broker_status["error"] = f"Profile check failed: {str(e)}"
            
            # Check live trading engine status
            if hasattr(ws, 'live_engine') and ws.live_engine:
                broker_status["live_trading_enabled"] = ws.live_engine.is_live_trading
                broker_status["trades_today"] = ws.live_engine.trades_today
                broker_status["daily_pnl"] = ws.live_engine.daily_pnl
        
        return JSONResponse(content={
            "broker": broker_status,
            "timestamp": datetime.now().isoformat()
        })
    except Exception as e:
        logger.error(f"Broker health check error: {e}")
        return JSONResponse(
            content={"broker": {"connected": False, "error": str(e)}},
            status_code=500
        )


@router.get('/api/health/summary')
def health_summary():
    """
    Quick summary of all health checks in one call.
    Useful for dashboards and monitoring.
    """
    try:
        import psycopg2
        import redis as redis_lib
        import requests
        
        app, _ = _get_mcx_context()
        
        summary = {
            "status": "healthy",
            "services": {},
            "timestamp": datetime.now().isoformat()
        }
        
        # Quick checks with timeouts
        checks = {
            "api": True,  # If we're here, API is up
            "postgresql": False,
            "redis": False,
            "questdb": False,
            "websocket": False,
            "broker": False
        }
        
        # PostgreSQL
        try:
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                port=int(os.getenv('DB_PORT', '5432')),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'postgres'),
                database=os.getenv('DB_NAME', 'quantalgo_db'),
                connect_timeout=1
            )
            conn.close()
            checks["postgresql"] = True
        except Exception:
            pass
        
        # Redis
        try:
            redis_url = os.getenv('REDIS_URL')
            if redis_url:
                r = redis_lib.Redis.from_url(redis_url, socket_connect_timeout=1)
            else:
                r = redis_lib.Redis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', '6379')),
                    password=os.getenv('REDIS_PASSWORD') or None,
                    socket_connect_timeout=1,
                )
            r.ping()
            checks["redis"] = True
        except Exception:
            pass
        
        # QuestDB
        try:
            resp = requests.get('http://localhost:9000/exec?query=SELECT%201', timeout=1)
            checks["questdb"] = resp.ok
        except Exception:
            pass
        
        # WebSocket/Trading Engine
        if hasattr(app, 'ws') and app.ws:
            checks["websocket"] = True
            if hasattr(app.ws, 'broker') and app.ws.broker:
                checks["broker"] = True
        
        summary["services"] = checks
        
        # Determine overall status
        critical_services = ["postgresql", "redis", "websocket"]
        if not all(checks.get(svc, False) for svc in critical_services):
            summary["status"] = "degraded"
        
        if not checks["api"]:
            summary["status"] = "down"
        
        return JSONResponse(content=summary)
    except Exception as e:
        return JSONResponse(
            content={"status": "error", "error": str(e)},
            status_code=500
        )


@router.get('/api/health/detailed')
async def get_detailed_health():
    """
    Comprehensive health check endpoint for monitoring.
    Returns detailed status of all system components with latency metrics.
    
    **Use Cases:**
    - SystemHealth.jsx frontend dashboard
    - Grafana monitoring panels
    - External health check services
    - DevOps alerting systems
    """
    try:
        app, REDIS_LIB_AVAILABLE = _get_mcx_context()
        
        health = {
            'timestamp': datetime.now().isoformat(),
            'overall_status': 'healthy',
            'components': {}
        }
        
        # Redis Check
        try:
            if REDIS_LIB_AVAILABLE:
                import redis as redis_lib
                r = redis_lib.Redis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', 6379)),
                    socket_timeout=2,
                    socket_connect_timeout=2
                )
                start = time.time()
                r.ping()
                latency_ms = (time.time() - start) * 1000
                health['components']['redis'] = {
                    'status': 'up',
                    'latency_ms': round(latency_ms, 2)
                }
            else:
                health['components']['redis'] = {'status': 'unavailable', 'reason': 'redis-py not installed'}
        except Exception as e:
            health['components']['redis'] = {'status': 'down', 'error': str(e)}
            health['overall_status'] = 'degraded'
        
        # PostgreSQL Check
        try:
            import psycopg2
            start = time.time()
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                port=int(os.getenv('DB_PORT', 5432)),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'postgres'),
                database=os.getenv('DB_NAME', 'quantalgo_db'),
                connect_timeout=2
            )
            conn.close()
            latency_ms = (time.time() - start) * 1000
            health['components']['postgresql'] = {
                'status': 'up',
                'latency_ms': round(latency_ms, 2)
            }
        except Exception as e:
            health['components']['postgresql'] = {'status': 'down', 'error': str(e)}
            health['overall_status'] = 'degraded'
        
        # WebSocket Handler Check
        ws_status = 'down'
        if hasattr(app, 'ws') and app.ws:
            ws_status = 'up'
        health['components']['websocket'] = {'status': ws_status}
        
        # Broker API Check
        try:
            if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'broker') and app.ws.broker:
                broker_api = app.ws.broker.smart_api
                if broker_api:
                    # Get broker balance as health indicator
                    funds = broker_api.rmsLimit()
                    if funds and funds.get('status'):
                        available_cash = float(funds.get('data', {}).get('availablecash', 0))
                        health['components']['broker'] = {
                            'status': 'up',
                            'balance': round(available_cash, 2)
                        }
                    else:
                        health['components']['broker'] = {'status': 'error', 'reason': 'API call failed'}
                else:
                    health['components']['broker'] = {'status': 'down', 'reason': 'No smart_api instance'}
            else:
                health['components']['broker'] = {'status': 'down', 'reason': 'Not connected'}
        except Exception as e:
            health['components']['broker'] = {'status': 'error', 'error': str(e)}
            health['overall_status'] = 'degraded'
        
        # Trading Engine Check
        try:
            if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
                engine = app.ws.live_engine
                health['components']['trading_engine'] = {
                    'status': 'up',
                    'live_trading': getattr(engine, 'is_live_trading', False),
                    'active_positions': len(getattr(engine, 'active_positions', {})),
                    'trades_today': getattr(engine, 'trades_today', 0)
                }
            else:
                health['components']['trading_engine'] = {'status': 'down', 'reason': 'Engine not initialized'}
                health['overall_status'] = 'degraded'
        except Exception as e:
            health['components']['trading_engine'] = {'status': 'error', 'error': str(e)}
            health['overall_status'] = 'degraded'
        
        return JSONResponse(content=health)
        
    except Exception as e:
        logger.error(f"❌ Health check failed: {e}", exc_info=True)
        return JSONResponse(
            content={'overall_status': 'error', 'error': str(e)},
            status_code=500
        )
