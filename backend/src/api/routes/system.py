"""
System Health & Diagnostics API Routes
Handles system monitoring, health checks, and debugging endpoints
"""
from fastapi import APIRouter, Request, Depends
from fastapi.responses import JSONResponse
from datetime import datetime
import logging
import os
import pytz
import time

try:
    import requests
except ImportError:  # pragma: no cover - requests is part of runtime deps
    requests = None

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["System"])


def _require_admin_session(request: Request):
    """Reuse admin cookie auth without circular import at module load."""
    from src.api.routes.admin import verify_admin_session
    return verify_admin_session(request)


# ═══════════════════════════════════════════════════════════════════════════════
# 📊 FULL HEALTH DASHBOARD (v9.3) - Aggregated monitoring endpoint
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/health/full")
def get_full_health(request: Request):
    """
    📊 FULL HEALTH DASHBOARD (v9.3)
    
    Aggregates ALL health checks into one comprehensive view for ops monitoring:
    - System resources (CPU, memory, disk)
    - Database connections (PostgreSQL, Redis, QuestDB)
    - Trading engine status
    - WebSocket connection health
    - Thread health (reconciliation, order threads)
    - Strategy health (CE/PE evaluation status)
    - Circuit breaker status
    - Risk limits status
    
    Returns:
        Comprehensive health object with overall status and component details
    """
    ist = pytz.timezone('Asia/Kolkata')
    now = datetime.now(ist)
    
    health = {
        'timestamp': now.isoformat(),
        'overall_status': 'healthy',  # Will be downgraded if issues found
        'overall_score': 100,  # 0-100 health score
        'components': {},
        'alerts': [],  # Critical issues requiring attention
        'warnings': [],  # Non-critical issues
    }
    
    issues_found = 0
    warnings_found = 0
    
    # ─────────────────────────────────────────────────────────────────────────
    # 1. SYSTEM RESOURCES
    # ─────────────────────────────────────────────────────────────────────────
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=0.1)
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage('/')
        
        health['components']['system'] = {
            'status': 'operational',
            'cpu_percent': cpu,
            'memory_percent': mem.percent,
            'memory_available_gb': round(mem.available / (1024**3), 2),
            'disk_percent': disk.percent,
            'disk_free_gb': round(disk.free / (1024**3), 2),
        }
        
        if cpu > 90:
            health['warnings'].append('CPU usage above 90%')
            warnings_found += 1
        if mem.percent > 90:
            health['alerts'].append('Memory usage critical (>90%)')
            issues_found += 1
        if disk.percent > 95:
            health['alerts'].append('Disk space critical (>95%)')
            issues_found += 1
    except Exception as e:
        health['components']['system'] = {'status': 'error', 'error': str(e)}
        issues_found += 1
    
    # ─────────────────────────────────────────────────────────────────────────
    # 2. DATABASE CONNECTIONS
    # ─────────────────────────────────────────────────────────────────────────
    health['components']['databases'] = {}
    
    # PostgreSQL
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=os.getenv('DB_HOST', 'localhost'),
            port=int(os.getenv('DB_PORT', '5432')),
            user=os.getenv('DB_USER', 'postgres'),
            password=os.getenv('DB_PASSWORD', ''),
            database=os.getenv('DB_NAME', 'quantalgo_db'),
            connect_timeout=2
        )
        conn.close()
        health['components']['databases']['postgresql'] = {'status': 'operational'}
    except Exception as e:
        health['components']['databases']['postgresql'] = {'status': 'down', 'error': str(e)[:100]}
        health['alerts'].append('PostgreSQL connection failed')
        issues_found += 1
    
    # Redis
    try:
        import redis as redis_lib
        redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        r = redis_lib.from_url(redis_url, socket_connect_timeout=2)
        r.ping()
        health['components']['databases']['redis'] = {'status': 'operational'}
    except Exception as e:
        health['components']['databases']['redis'] = {'status': 'down', 'error': str(e)[:100]}
        health['alerts'].append('Redis connection failed')
        issues_found += 1
    
    # QuestDB
    try:
        if requests:
            resp = requests.get('http://localhost:9000/exec?query=SELECT%201', timeout=2)
            health['components']['databases']['questdb'] = {
                'status': 'operational' if resp.ok else 'degraded'
            }
        else:
            health['components']['databases']['questdb'] = {'status': 'unknown'}
    except Exception as e:
        health['components']['databases']['questdb'] = {'status': 'down', 'error': str(e)[:100]}
        health['warnings'].append('QuestDB connection failed')
        warnings_found += 1
    
    # ─────────────────────────────────────────────────────────────────────────
    # 3. TRADING ENGINE
    # ─────────────────────────────────────────────────────────────────────────
    try:
        ws = getattr(request.app, 'ws', None)
        if ws:
            live_engine = getattr(ws, 'live_engine', None)
            
            health['components']['trading_engine'] = {
                'status': 'operational' if live_engine else 'not_initialized',
                'live_trading_enabled': getattr(live_engine, 'is_live_trading', False) if live_engine else False,
                'trades_today': getattr(live_engine, 'trades_today', 0) if live_engine else 0,
                'daily_pnl': getattr(live_engine, 'daily_pnl', 0) if live_engine else 0,
                'active_positions': len(getattr(live_engine, 'active_positions', {})) if live_engine else 0,
                'broker_connected': hasattr(ws, 'broker') and ws.broker is not None,
            }
            
            if not live_engine:
                health['warnings'].append('Live trading engine not initialized')
                warnings_found += 1
        else:
            health['components']['trading_engine'] = {'status': 'not_initialized'}
            health['warnings'].append('WebSocket handler not initialized')
            warnings_found += 1
    except Exception as e:
        health['components']['trading_engine'] = {'status': 'error', 'error': str(e)[:100]}
        issues_found += 1
    
    # ─────────────────────────────────────────────────────────────────────────
    # 4. WEBSOCKET CONNECTION
    # ─────────────────────────────────────────────────────────────────────────
    try:
        ws = getattr(request.app, 'ws', None)
        if ws and hasattr(ws, 'get_websocket_metrics'):
            ws_metrics = ws.get_websocket_metrics()
            health['components']['websocket'] = {
                'status': 'operational' if ws_metrics.get('connected') else 'disconnected',
                'connected': ws_metrics.get('connected', False),
                'reconnect_count': ws_metrics.get('reconnect_count', 0),
                'total_disconnects': ws_metrics.get('total_disconnects', 0),
                'uptime_seconds': ws_metrics.get('current_session_uptime_seconds', 0),
                'last_tick_time': ws_metrics.get('last_tick_time'),
            }
            
            if not ws_metrics.get('connected'):
                health['alerts'].append('WebSocket disconnected')
                issues_found += 1
            elif ws_metrics.get('reconnect_count', 0) > 5:
                health['warnings'].append(f"WebSocket unstable ({ws_metrics['reconnect_count']} reconnects)")
                warnings_found += 1
        else:
            health['components']['websocket'] = {'status': 'not_initialized'}
    except Exception as e:
        health['components']['websocket'] = {'status': 'error', 'error': str(e)[:100]}
        issues_found += 1
    
    # ─────────────────────────────────────────────────────────────────────────
    # 5. THREAD HEALTH
    # ─────────────────────────────────────────────────────────────────────────
    try:
        ws = getattr(request.app, 'ws', None)
        live_engine = getattr(ws, 'live_engine', None) if ws else None
        
        if live_engine and hasattr(live_engine, 'get_thread_health'):
            thread_health = live_engine.get_thread_health()
            recon_alive = thread_health.get('reconciliation_thread', {}).get('alive', False)
            
            health['components']['threads'] = {
                'status': 'operational' if recon_alive else 'degraded',
                'reconciliation_alive': recon_alive,
                'active_order_threads': thread_health.get('active_order_threads', 0),
                'shutdown_requested': thread_health.get('shutdown_requested', False),
            }
            
            if not recon_alive:
                health['warnings'].append('Reconciliation thread not running')
                warnings_found += 1
            if thread_health.get('shutdown_requested'):
                health['alerts'].append('System shutdown in progress')
                issues_found += 1
        else:
            health['components']['threads'] = {'status': 'not_available'}
    except Exception as e:
        health['components']['threads'] = {'status': 'error', 'error': str(e)[:100]}
    
    # ─────────────────────────────────────────────────────────────────────────
    # 6. STRATEGY HEALTH
    # ─────────────────────────────────────────────────────────────────────────
    try:
        ws = getattr(request.app, 'ws', None)
        
        health['components']['strategy'] = {'status': 'not_available', 'ce': None, 'pe': None}
        
        if ws:
            ce_healthy = False
            pe_healthy = False
            
            if hasattr(ws, 'strategy_ce') and ws.strategy_ce:
                if hasattr(ws.strategy_ce, 'get_health_metrics'):
                    ce_metrics = ws.strategy_ce.get_health_metrics()
                    health['components']['strategy']['ce'] = {
                        'eval_count': ce_metrics.get('eval_count', 0),
                        'data_points': ce_metrics.get('data_points', 0),
                        'staleness_seconds': ce_metrics.get('data_staleness_seconds'),
                        'healthy': ce_metrics.get('healthy', False),
                    }
                    ce_healthy = ce_metrics.get('healthy', False)
            
            if hasattr(ws, 'strategy_pe') and ws.strategy_pe:
                if hasattr(ws.strategy_pe, 'get_health_metrics'):
                    pe_metrics = ws.strategy_pe.get_health_metrics()
                    health['components']['strategy']['pe'] = {
                        'eval_count': pe_metrics.get('eval_count', 0),
                        'data_points': pe_metrics.get('data_points', 0),
                        'staleness_seconds': pe_metrics.get('data_staleness_seconds'),
                        'healthy': pe_metrics.get('healthy', False),
                    }
                    pe_healthy = pe_metrics.get('healthy', False)
            
            if ce_healthy or pe_healthy:
                health['components']['strategy']['status'] = 'operational'
            elif health['components']['strategy']['ce'] or health['components']['strategy']['pe']:
                health['components']['strategy']['status'] = 'degraded'
                health['warnings'].append('Strategy data may be stale')
                warnings_found += 1
    except Exception as e:
        health['components']['strategy'] = {'status': 'error', 'error': str(e)[:100]}
    
    # ─────────────────────────────────────────────────────────────────────────
    # 7. CIRCUIT BREAKER & RISK LIMITS
    # ─────────────────────────────────────────────────────────────────────────
    try:
        ws = getattr(request.app, 'ws', None)
        live_engine = getattr(ws, 'live_engine', None) if ws else None
        
        if live_engine:
            gt = getattr(live_engine, 'global_trader', None)
            
            cb_status = gt.get_circuit_breaker_status() if gt else {}
            daily_loss_exceeded = getattr(live_engine, '_daily_loss_exceeded', False)
            
            health['components']['risk_controls'] = {
                'status': 'triggered' if (cb_status.get('active') or daily_loss_exceeded) else 'normal',
                'circuit_breaker_active': cb_status.get('active', False),
                'circuit_breaker_remaining_seconds': cb_status.get('remaining_seconds', 0),
                'daily_loss_exceeded': daily_loss_exceeded,
                'daily_loss_limit': getattr(live_engine, 'daily_loss_limit', 0),
                'current_daily_pnl': gt.daily_pnl if gt else 0,
                'trades_today': getattr(live_engine, 'trades_today', 0),
                'max_trades_per_day': getattr(live_engine, 'max_trades_per_day', 0),
            }
            
            if cb_status.get('active'):
                health['alerts'].append(f"Circuit breaker active ({cb_status.get('remaining_seconds', 0)}s remaining)")
                issues_found += 1
            if daily_loss_exceeded:
                health['alerts'].append('Daily loss limit exceeded - trading blocked')
                issues_found += 1
        else:
            health['components']['risk_controls'] = {'status': 'not_available'}
    except Exception as e:
        health['components']['risk_controls'] = {'status': 'error', 'error': str(e)[:100]}
    
    # ─────────────────────────────────────────────────────────────────────────
    # CALCULATE OVERALL STATUS
    # ─────────────────────────────────────────────────────────────────────────
    # Deduct points for issues
    health['overall_score'] = max(0, 100 - (issues_found * 20) - (warnings_found * 5))
    
    if issues_found > 0:
        health['overall_status'] = 'critical' if issues_found >= 3 else 'degraded'
    elif warnings_found > 2:
        health['overall_status'] = 'degraded'
    else:
        health['overall_status'] = 'healthy'
    
    health['summary'] = {
        'critical_issues': issues_found,
        'warnings': warnings_found,
        'components_checked': len(health['components']),
    }
    
    return health


@router.get("/system_health")
def get_system_health(request: Request):
    """Get system health status for monitoring dashboard"""
    try:
        import psutil
        import redis as redis_lib
        
        health = {
            'timestamp': datetime.now().isoformat(),
            'components': {},
            'metrics': {}
        }
        
        # Trading Engine Status
        health['components']['trading_engine'] = {
            'status': 'operational' if hasattr(request.app, 'ws') and request.app.ws else 'down',
            'live_trading': getattr(getattr(request.app, 'ws', None), 'live_engine', None) and 
                          getattr(request.app.ws.live_engine, 'is_live_trading', False) if hasattr(request.app, 'ws') else False
        }
        
        # WebSocket Status — object existence alone is not operational
        ws_obj = getattr(request.app, 'ws', None)
        ws_active = bool(getattr(ws_obj, 'ws_connected', False)) if ws_obj is not None else False
                
        health['components']['websocket'] = {
            'status': 'operational' if ws_active else 'down'
        }
        
        # Market Data Status
        health['components']['market_data'] = {
            'status': 'operational' if ws_active else 'down'
        }
        
        # PostgreSQL Status
        try:
            import psycopg2
            conn = psycopg2.connect(
                host=os.getenv('DB_HOST', 'localhost'),
                port=int(os.getenv('DB_PORT', '5432')),
                user=os.getenv('DB_USER', 'postgres'),
                password=os.getenv('DB_PASSWORD', 'postgres'),
                database=os.getenv('DB_NAME', 'quantalgo_db'),
                connect_timeout=2
            )
            conn.autocommit = True
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT 1")
                cursor.fetchone()
                cursor.close()
            finally:
                conn.close()
            health['components']['postgresql'] = {'status': 'operational'}
        except Exception as e:
            logger.warning(f"PostgreSQL health check failed: {e}")
            health['components']['postgresql'] = {'status': 'down', 'error': str(e)}
        
        # Redis Status + tick metrics
        ticks_processed = 0
        ticks_per_sec = 0.0
        redis_client = None
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            redis_client = redis_lib.from_url(redis_url, socket_connect_timeout=2, decode_responses=True)
            redis_client.ping()
            health['components']['redis'] = {'status': 'operational'}

            # Tick stream diagnostics
            tick_stream = os.getenv('REDIS_TICK_STREAM', 'tick_stream')
            if redis_client.exists(tick_stream):
                current_ticks = int(redis_client.xlen(tick_stream))
                ticks_processed = current_ticks

                now_ts = time.time()
                last_len = getattr(request.app, '_health_last_stream_len', None)
                last_time = getattr(request.app, '_health_last_time_stream', None)
                if last_len is not None and last_time is not None:
                    dt = now_ts - float(last_time)
                    if dt > 0:
                        dlen = current_ticks - int(last_len)
                        ticks_per_sec = round(max(0.0, dlen / dt), 2)
                request.app._health_last_stream_len = current_ticks
                request.app._health_last_time_stream = now_ts
            else:
                logger.warning("system_health: redis tick_stream missing")
        except Exception as e:
            logger.warning(f"Redis health check failed: {e}")
            health['components']['redis'] = {'status': 'down', 'error': str(e)}

        # QuestDB Status (native HTTP API)
        try:
            if requests is None:
                raise RuntimeError("requests not available")
            questdb_host = os.getenv('QUESTDB_HTTP_HOST', 'localhost')
            questdb_port = os.getenv('QUESTDB_HTTP_PORT', '9000')
            if str(questdb_host).startswith('http://') or str(questdb_host).startswith('https://'):
                questdb_base = str(questdb_host).rstrip('/')
            else:
                questdb_base = f"http://{questdb_host}:{questdb_port}"
            resp = requests.get(f"{questdb_base}/exec?query=SELECT%201", timeout=2)
            health['components']['questdb'] = {'status': 'operational' if resp.ok else 'down'}
        except Exception as e:
            logger.warning(f"QuestDB health check failed: {e}")
            health['components']['questdb'] = {'status': 'down', 'error': str(e)}
        
        # System Metrics
        try:
            health['metrics']['cpu_percent'] = psutil.cpu_percent(interval=0.1)
            health['metrics']['memory_percent'] = psutil.virtual_memory().percent
            health['metrics']['disk_percent'] = psutil.disk_usage('/').percent
        except Exception as e:
            logger.warning(f"System metrics collection failed: {e}")

        # Tick metrics (populated only if Redis succeeded)
        health['metrics']['ticks_processed'] = ticks_processed
        health['metrics']['ticks_per_second'] = ticks_per_sec

        # Latency placeholder from websocket handler if available
        if hasattr(request.app, 'ws') and hasattr(request.app.ws, 'avg_latency_ms'):
            health['metrics']['latency_ms'] = round(getattr(request.app.ws, 'avg_latency_ms', 0), 2)
        else:
            health['metrics']['latency_ms'] = 0
        
        # Overall health
        component_statuses = [comp['status'] for comp in health['components'].values()]
        if all(status == 'operational' for status in component_statuses):
            health['overall_status'] = 'healthy'
        elif any(status == 'operational' for status in component_statuses):
            health['overall_status'] = 'degraded'
        else:
            health['overall_status'] = 'critical'
        
        return health
        
    except Exception as e:
        logger.error(f"Error in system health check: {e}", exc_info=True)
        return JSONResponse(
            content={
                'timestamp': datetime.now().isoformat(),
                'overall_status': 'error',
                'error': str(e)
            },
            status_code=500
        )


@router.get("/debug/trading_state")
def debug_trading_state(request: Request):
    """Get detailed debug info for trading state"""
    try:
        debug_info = {
            'live_engine_exists': hasattr(request.app.ws, 'live_engine') if hasattr(request.app, 'ws') else False,
            'broker_exists': hasattr(request.app.ws, 'broker') and request.app.ws.broker is not None if hasattr(request.app, 'ws') else False,
            'global_trader_state': None,
            'active_positions': {},
            'can_trade_flags': {}
        }
        
        if hasattr(request.app, 'ws') and hasattr(request.app.ws, 'live_engine') and request.app.ws.live_engine:
            debug_info['global_trader_state'] = {
                'current_trade': request.app.ws.live_engine.global_trader.current_trade,
                'can_start_new_trade': request.app.ws.live_engine.global_trader.can_start_new_trade(),
                'trades_today': request.app.ws.live_engine.trades_today,
                'max_trades_per_day': request.app.ws.live_engine.max_trades_per_day,
                'daily_pnl': request.app.ws.live_engine.daily_pnl,
                'is_live_trading': request.app.ws.live_engine.is_live_trading
            }
            debug_info['active_positions'] = dict(request.app.ws.live_engine.active_positions)
            debug_info['can_trade_flags'] = {
                'is_live_trading': request.app.ws.live_engine.is_live_trading,
                'trades_today': f"{request.app.ws.live_engine.trades_today}/{request.app.ws.live_engine.max_trades_per_day}",
                'daily_pnl': request.app.ws.live_engine.daily_pnl,
                'can_trade': request.app.ws.live_engine.can_trade()
            }
        
        return debug_info
    except Exception as e:
        logger.error(f"Error in debug trading state: {e}", exc_info=True)
        return JSONResponse(content={'error': str(e)}, status_code=500)


@router.post("/reset_global_trader")
async def reset_global_trader(request: Request):
    """🚨 EMERGENCY: Reset global trader state to clear any stuck positions"""
    try:
        if not hasattr(request.app, 'ws') or not hasattr(request.app.ws, 'live_engine') or not request.app.ws.live_engine:
            return JSONResponse(content={'error': 'Live engine not available'}, status_code=400)
        
        # Store old state for logging
        old_trade = request.app.ws.live_engine.global_trader.current_trade
        old_positions = len(request.app.ws.live_engine.active_positions)
        
        # Force reset global trader state
        request.app.ws.live_engine.global_trader.current_trade = None
        request.app.ws.live_engine.global_trader.trade_entry_price = None
        request.app.ws.live_engine.global_trader.trade_entry_time = None
        request.app.ws.live_engine.global_trader.trade_type = None
        
        # Clear active positions if needed
        request.app.ws.live_engine.active_positions.clear()
        request.app.ws.live_engine.entry_prices.clear()
        
        logger.warning(f"🚨 EMERGENCY RESET: Global trader state cleared! Old trade: {old_trade}, Old positions: {old_positions}")
        
        return {
            'success': True,
            'message': 'Global trader state reset successfully',
            'old_state': {
                'trade': old_trade,
                'positions': old_positions
            },
            'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        }
            
    except Exception as e:
        logger.error(f"Error resetting global trader: {e}", exc_info=True)
        return JSONResponse(content={'error': str(e)}, status_code=500)


@router.get("/signals_monitor")
def get_signals_monitor(request: Request, limit: int = 60):
    """Get signal monitoring data"""
    try:
        if not hasattr(request.app, 'signal_monitor') or not request.app.signal_monitor:
            return JSONResponse(
                content={'error': 'Signal monitor not available'},
                status_code=503
            )
        
        payload = request.app.signal_monitor.to_payload(limit=limit)
        return JSONResponse(content=payload)
    except Exception as e:
        logger.error(f"Error getting signal monitor data: {e}", exc_info=True)
        return JSONResponse(
            content={
                'error': str(e),
                'status': 'error',
                'message': 'Failed to retrieve signal monitor data'
            },
            status_code=500
        )


@router.get("/tick_processor_metrics")
def get_tick_processor_metrics(request: Request):
    """
    🚀 Get FastTickProcessor performance metrics.
    
    Returns latency stats, throughput, and processing mode.
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(
                content={
                    'enabled': False,
                    'error': 'WebSocket not initialized',
                    'processor_type': 'None'
                },
                status_code=200
            )
        
        metrics = request.app.ws.get_tick_processor_metrics()
        metrics['timestamp'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        
        # Add interpretation
        if metrics.get('enabled') and metrics.get('hot_path_avg_us'):
            avg_us = metrics['hot_path_avg_us']
            if avg_us < 100:
                metrics['performance_rating'] = 'excellent'
                metrics['performance_note'] = f'Hot path avg {avg_us:.1f}μs - Ultra-low latency'
            elif avg_us < 500:
                metrics['performance_rating'] = 'good'
                metrics['performance_note'] = f'Hot path avg {avg_us:.1f}μs - Low latency'
            elif avg_us < 2000:
                metrics['performance_rating'] = 'acceptable'
                metrics['performance_note'] = f'Hot path avg {avg_us:.1f}μs - Normal latency'
            else:
                metrics['performance_rating'] = 'degraded'
                metrics['performance_note'] = f'Hot path avg {avg_us:.1f}μs - High latency, check system load'
        
        return metrics
        
    except Exception as e:
        logger.error(f"Error getting tick processor metrics: {e}", exc_info=True)
        return JSONResponse(
            content={
                'error': str(e),
                'enabled': False,
                'processor_type': 'Error'
            },
            status_code=500
        )


@router.get("/websocket_metrics")
def get_websocket_metrics(request: Request):
    """
    📊 Get WebSocket connection metrics (v9.2)
    
    Returns reconnection count, uptime, and connection health.
    Useful for monitoring connection stability.
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(
                content={
                    'connected': False,
                    'error': 'WebSocket not initialized',
                    'reconnect_count': 0
                },
                status_code=200
            )
        
        # Get metrics from WebSocket handler
        if hasattr(request.app.ws, 'get_websocket_metrics'):
            metrics = request.app.ws.get_websocket_metrics()
        else:
            # Fallback for older versions
            metrics = {
                'connected': getattr(request.app.ws, 'ws_connected', False),
                'reconnect_count': 0,
                'total_disconnects': 0,
            }
        
        metrics['timestamp'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        
        # Add health assessment
        if metrics.get('connected'):
            if metrics.get('reconnect_count', 0) == 0:
                metrics['health'] = 'excellent'
                metrics['health_note'] = 'No reconnections - Stable connection'
            elif metrics.get('reconnect_count', 0) < 3:
                metrics['health'] = 'good'
                metrics['health_note'] = f"{metrics['reconnect_count']} reconnection(s) - Minor instability"
            else:
                metrics['health'] = 'degraded'
                metrics['health_note'] = f"{metrics['reconnect_count']} reconnections - Check network stability"
        else:
            metrics['health'] = 'disconnected'
            metrics['health_note'] = 'WebSocket not connected'
        
        return metrics
        
    except Exception as e:
        logger.error(f"Error getting WebSocket metrics: {e}", exc_info=True)
        return JSONResponse(
            content={'error': str(e), 'connected': False},
            status_code=500
        )


@router.get("/circuit_breaker_status")
def get_circuit_breaker_status(request: Request):
    """
    🛡️ Get circuit breaker status (v9.2)
    
    Returns whether trading is paused due to rapid losses.
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(
                content={'active': False, 'error': 'WebSocket not initialized'},
                status_code=200
            )
        
        if not hasattr(request.app.ws, 'live_engine') or not request.app.ws.live_engine:
            return JSONResponse(
                content={'active': False, 'error': 'Live engine not initialized'},
                status_code=200
            )
        
        live_engine = request.app.ws.live_engine
        gt = getattr(live_engine, 'global_trader', None)
        if not gt:
            return JSONResponse(
                content={'active': False, 'error': 'Global trader not initialized'},
                status_code=200
            )
        
        # Get circuit breaker status from GlobalTrader
        cb_status = gt.get_circuit_breaker_status()
        
        # Add daily loss limit status
        cb_status['daily_loss_exceeded'] = live_engine._daily_loss_exceeded
        cb_status['daily_loss_limit'] = live_engine.daily_loss_limit
        cb_status['current_daily_pnl'] = getattr(gt, 'daily_pnl', 0)
        cb_status['timestamp'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        
        # Overall trading blocked status
        cb_status['trading_blocked'] = cb_status['active'] or cb_status['daily_loss_exceeded']
        
        if cb_status['trading_blocked']:
            if cb_status['active']:
                cb_status['block_reason'] = f"Circuit breaker: {cb_status['threshold']} losses in {cb_status['window_seconds']}s"
            else:
                cb_status['block_reason'] = f"Daily loss limit exceeded: ₹{cb_status['current_daily_pnl']:,.0f}"
        else:
            cb_status['block_reason'] = None
        
        return cb_status
        
    except Exception as e:
        logger.error(f"Error getting circuit breaker status: {e}", exc_info=True)
        return JSONResponse(
            content={'error': str(e), 'active': False},
            status_code=500
        )


@router.post("/reset_circuit_breaker")
async def reset_circuit_breaker(
    request: Request,
    auth: bool = Depends(_require_admin_session),
):
    """
    🛡️ Manually reset circuit breaker (v9.2). Requires admin session.
    
    Prefer /api/admin/settings/circuit_breaker/reset from Settings/LiveTrade.
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(content={'error': 'WebSocket not initialized'}, status_code=400)
        
        if not hasattr(request.app.ws, 'live_engine') or not request.app.ws.live_engine:
            return JSONResponse(content={'error': 'Live engine not initialized'}, status_code=400)
        
        live_engine = request.app.ws.live_engine
        gt = getattr(live_engine, 'global_trader', None)
        if not gt:
            return JSONResponse(content={'error': 'Global trader not initialized'}, status_code=400)
        
        # Store old state
        was_active = gt._circuit_breaker_active
        was_daily_exceeded = live_engine._daily_loss_exceeded
        
        # Reset circuit breaker
        gt._circuit_breaker_active = False
        gt._circuit_breaker_until = None
        gt._recent_losses.clear()
        
        # Reset daily loss flag (but NOT the actual P&L)
        live_engine._daily_loss_exceeded = False
        
        logger.warning(f"🛡️ MANUAL RESET: Circuit breaker reset. Was active: {was_active}, Daily exceeded: {was_daily_exceeded}")
        
        return {
            'success': True,
            'message': 'Circuit breaker and daily loss flag reset',
            'previous_state': {
                'circuit_breaker_active': was_active,
                'daily_loss_exceeded': was_daily_exceeded
            },
            'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error resetting circuit breaker: {e}", exc_info=True)
        return JSONResponse(content={'error': str(e)}, status_code=500)


@router.get("/thread_health")
def get_thread_health(request: Request):
    """
    📊 Get background thread health status (v9.2)
    
    Returns status of reconciliation and order threads for monitoring.
    Useful for detecting stuck or dead threads.
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(
                content={'error': 'WebSocket not initialized', 'healthy': False},
                status_code=200
            )
        
        if not hasattr(request.app.ws, 'live_engine') or not request.app.ws.live_engine:
            return JSONResponse(
                content={'error': 'Live engine not initialized', 'healthy': False},
                status_code=200
            )
        
        live_engine = request.app.ws.live_engine
        
        # Get thread health from live engine
        if hasattr(live_engine, 'get_thread_health'):
            health = live_engine.get_thread_health()
        else:
            # Fallback for older versions
            health = {
                'reconciliation_thread': {'alive': False, 'name': None},
                'active_order_threads': 0,
                'order_thread_names': [],
                'shutdown_requested': False,
            }
        
        health['timestamp'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        
        # Overall health assessment
        recon_alive = health.get('reconciliation_thread', {}).get('alive', False)
        shutdown = health.get('shutdown_requested', False)
        
        if shutdown:
            health['healthy'] = False
            health['status'] = 'shutting_down'
            health['status_note'] = 'System is shutting down'
        elif recon_alive:
            health['healthy'] = True
            health['status'] = 'operational'
            health['status_note'] = 'All background threads running normally'
        else:
            health['healthy'] = False
            health['status'] = 'degraded'
            health['status_note'] = 'Reconciliation thread not running'
        
        return health
        
    except Exception as e:
        logger.error(f"Error getting thread health: {e}", exc_info=True)
        return JSONResponse(
            content={'error': str(e), 'healthy': False},
            status_code=500
        )


@router.get("/strategy_health")
def get_strategy_health(request: Request):
    """
    📊 Get strategy evaluation health status (v9.3)
    
    Returns metrics about strategy health:
    - Data staleness
    - Evaluation count
    - Signal generation status
    """
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(
                content={'error': 'WebSocket not initialized', 'healthy': False},
                status_code=200
            )
        
        ws = request.app.ws
        health = {
            'ce_strategy': None,
            'pe_strategy': None,
            'overall_healthy': False,
            'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        }
        
        # Get CE strategy health
        if hasattr(ws, 'strategy_ce') and ws.strategy_ce:
            if hasattr(ws.strategy_ce, 'get_health_metrics'):
                health['ce_strategy'] = ws.strategy_ce.get_health_metrics()
            else:
                health['ce_strategy'] = {
                    'eval_count': getattr(ws.strategy_ce, '_eval_count', 0),
                    'data_points': len(ws.strategy_ce.data) if hasattr(ws.strategy_ce, 'data') else 0,
                    'trade_state': getattr(ws.strategy_ce, 'trade_state', 'UNKNOWN'),
                }
        
        # Get PE strategy health
        if hasattr(ws, 'strategy_pe') and ws.strategy_pe:
            if hasattr(ws.strategy_pe, 'get_health_metrics'):
                health['pe_strategy'] = ws.strategy_pe.get_health_metrics()
            else:
                health['pe_strategy'] = {
                    'eval_count': getattr(ws.strategy_pe, '_eval_count', 0),
                    'data_points': len(ws.strategy_pe.data) if hasattr(ws.strategy_pe, 'data') else 0,
                    'trade_state': getattr(ws.strategy_pe, 'trade_state', 'UNKNOWN'),
                }
        
        # Overall health assessment
        ce_healthy = health['ce_strategy'].get('healthy', False) if health['ce_strategy'] else False
        pe_healthy = health['pe_strategy'].get('healthy', False) if health['pe_strategy'] else False
        health['overall_healthy'] = ce_healthy or pe_healthy
        
        if not health['overall_healthy']:
            health['status'] = 'degraded'
            health['status_note'] = 'Strategy data may be stale'
        else:
            health['status'] = 'operational'
            health['status_note'] = 'Strategies receiving fresh data'
        
        return health
        
    except Exception as e:
        logger.error(f"Error getting strategy health: {e}", exc_info=True)
        return JSONResponse(
            content={'error': str(e), 'healthy': False},
            status_code=500
        )

@router.post("/test_live_trade")
async def test_live_trade(request: Request, option_type: str = "CE", action: str = "BUY"):
    """
    🧪 TEST: Place a manual live trade to verify broker connection
    
    Args:
        option_type: CE or PE
        action: BUY or EXIT
    """
    logger.info(f"📥 /api/test_live_trade called: option_type={option_type}, action={action}")  # 🔧 v10.1 entry logging
    try:
        if not hasattr(request.app, 'ws') or not request.app.ws:
            return JSONResponse(content={'error': 'WebSocket handler not available'}, status_code=400)
        
        ws = request.app.ws
        
        if not hasattr(ws, 'live_engine') or not ws.live_engine:
            return JSONResponse(content={'error': 'Live engine not available'}, status_code=400)
        
        live_engine = ws.live_engine
        
        # Check if broker is connected
        if not live_engine.ws.broker:
            return JSONResponse(content={'error': 'Broker not connected'}, status_code=400)
            
        # 🛡️ CRITICAL: Enforce Live Trading Mode for Manual Trades
        if not live_engine.is_live_trading:
            logger.warning("🚫 MANUAL TRADE BLOCKED: System is in Paper Trading Mode")
            return JSONResponse(
                content={
                    'error': 'System is in PAPER TRADING mode. Enable Live Trading in Settings to place real orders.',
                    'is_live_trading': False
                }, 
                status_code=400
            )
        
        # Get current price from strategy
        if option_type.upper() == "CE":
            info = ws.ce_info
            strategy = ws.strategy_ce
        else:
            info = ws.pe_info
            strategy = ws.strategy_pe
        
        if not info:
            return JSONResponse(content={'error': f'{option_type} option info not available'}, status_code=400)
        
        # Get current price
        current_price = None
        if strategy and hasattr(strategy, 'data') and not strategy.data.empty:
            current_price = float(strategy.data['ltp'].iloc[-1])
        
        if not current_price:
            current_price = 100.0  # Fallback
        
        symbol = info.get('symbol', f'CRUDE_{option_type}')
        
        logger.info(f"🧪 MANUAL LIVE TRADE: {action} {option_type} at ₹{current_price} ({symbol})")
        
        # For BUY orders, reset global trader to allow new trade
        # Note: DON'T call start_trade() here - execute_live_trade handles that
        if action.upper() == "BUY":
            if not live_engine.global_trader.can_start_new_trade():
                logger.warning(f"🧪 Resetting global trader for manual BUY trade")
                live_engine.global_trader.current_trade = None
        
        # 🔧 FIX: Capture symbol_key BEFORE execute_live_trade to ensure consistency
        # This prevents race condition where ws.atm_strike/expiry could be None
        atm_strike = ws.atm_strike
        expiry = ws.expiry
        
        if not atm_strike or not expiry:
            logger.error(f"❌ MANUAL TRADE BLOCKED: ATM strike ({atm_strike}) or expiry ({expiry}) not set")
            return JSONResponse(
                content={'error': f'Option chain not ready - ATM strike: {atm_strike}, Expiry: {expiry}'},
                status_code=400
            )
        
        symbol_key = f"{option_type}_{atm_strike}_{expiry}"
        logger.info(f"🔑 Manual trade symbol_key: {symbol_key}")
        
        success = live_engine.execute_live_trade(
            option_type.upper(), 
            action.upper(), 
            current_price,
            reason="⚡ Manual User Trade",
            symbol_key=symbol_key
        )
        
        if not success:
            return JSONResponse(content={'error': 'Trade request was blocked by internal logic (e.g. Risk Limits, Funds, or Duplicate Position)'}, status_code=400)
            
        # ⏳ WAIT FOR ASYNC CONFIRMATION (Max 5 seconds)
        # This prevents "Ghost Trades" where UI shows success but Broker API fails in background
        import time
        # symbol_key already captured above - use consistent key
        
        # Determine expected state for verification
        is_buy = action.upper() == "BUY"
        
        if is_buy:
            # 🔧 v10.3: For BUY orders, just return success immediately after execute_live_trade
            # The async thread will handle broker communication and update positions
            # Don't wait for confirmation - it causes false "rollback" errors
            logger.info(f"✅ Manual BUY order dispatched for {symbol_key}")
            
            # Get order_id if already available (might be DISPATCHING)
            position = live_engine.active_positions.get(symbol_key)
            order_id = position.get('order_id', 'DISPATCHING') if position else 'DISPATCHING'
            
            return {
                'success': True,
                'option_type': option_type.upper(),
                'action': action.upper(),
                'price': current_price,
                'symbol': symbol,
                'order_id': order_id,
                'message': 'Order dispatched to broker - check Live Trade page for confirmation',
                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
            }
        else:
            # For EXIT orders, wait briefly for confirmation
            confirmed = False
            for i in range(6):  # Wait up to 3 seconds
                time.sleep(0.5)
                position = live_engine.active_positions.get(symbol_key)
                if not position:
                    confirmed = True
                    break
            
            return {
                'success': True,
                'option_type': option_type.upper(),
                'action': action.upper(),
                'price': current_price,
                'symbol': symbol,
                'order_id': 'EXIT_DISPATCHED',
                'message': 'Exit order dispatched' if confirmed else 'Exit order sent - check Live Trade page',
                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
            }
        
    except Exception as e:
        logger.error(f"Error in test trade: {e}", exc_info=True)
        return JSONResponse(content={'error': str(e)}, status_code=500)


# ═══════════════════════════════════════════════════════════════════════════════
# 🔔 ALERT SYSTEM SETTINGS (v10.3) - Manage Sentry toggle and internal alerts
# ═══════════════════════════════════════════════════════════════════════════════

@router.get("/admin/settings/alerts")
def get_alert_settings(auth: bool = Depends(_require_admin_session)):
    """
    Get current alert system settings
    
    Returns:
        - sentry_enabled: Whether Sentry error tracking is active
        - telegram_enabled: Whether Telegram alerts are enabled
        - email_enabled: Whether email alerts are enabled
        - telegram_configured: Whether Telegram credentials are set
        - email_configured: Whether email credentials are set
    """
    try:
        from src.core.alert_system import alert_system
        from src.core.app_settings import settings_manager
        
        # Check settings from database first, fallback to environment
        sentry_enabled = settings_manager.get_bool('SENTRY_ENABLED', 
            os.getenv('SENTRY_ENABLED', 'true').lower() == 'true')
        sentry_dsn_configured = bool(os.getenv('SENTRY_DSN', ''))
        
        # Get runtime values from alert_system (synced with database)
        telegram_enabled = settings_manager.get_bool('TELEGRAM_ALERTS_ENABLED', alert_system.telegram_enabled)
        email_enabled = settings_manager.get_bool('EMAIL_ALERTS_ENABLED', alert_system.email_enabled)
        
        settings = {
            'success': True,
            'settings': {
                'sentry_enabled': sentry_enabled,
                'sentry_dsn_configured': sentry_dsn_configured,
                'telegram_enabled': telegram_enabled,
                'telegram_configured': bool(alert_system.telegram_bot_token and alert_system.telegram_chat_id),
                'email_enabled': email_enabled,
                'email_configured': bool(os.getenv('GMAIL_USER') and os.getenv('GMAIL_PASS')),
            }
        }
        
        return JSONResponse(content=settings)
        
    except Exception as e:
        logger.error(f"Failed to get alert settings: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.post("/admin/settings/alerts")
async def update_alert_settings(
    request: Request,
    auth: bool = Depends(_require_admin_session),
):
    """
    Update alert system settings (stored in PostgreSQL)
    
    Body:
        {
            "sentry_enabled": bool,
            "telegram_enabled": bool,
            "email_enabled": bool
        }
    
    Note: Settings are saved to database and applied at runtime
    """
    try:
        from src.core.alert_system import alert_system
        from src.core.app_settings import settings_manager
        
        body = await request.json()
        
        # Update Sentry setting — apply immediately (init or close)
        if 'sentry_enabled' in body:
            sentry_enabled = body['sentry_enabled']
            settings_manager.set('SENTRY_ENABLED', sentry_enabled)
            try:
                from src.core.sentry_integration import init_sentry, disable_sentry
                if sentry_enabled:
                    init_sentry()
                else:
                    disable_sentry()
            except Exception as sentry_err:
                logger.warning(f"Sentry runtime toggle failed: {sentry_err}")
        
        # Update Telegram setting
        if 'telegram_enabled' in body:
            telegram_enabled = body['telegram_enabled']
            settings_manager.set('TELEGRAM_ALERTS_ENABLED', telegram_enabled)
            # Update runtime
            alert_system.telegram_enabled = telegram_enabled
        
        # Update Email setting
        if 'email_enabled' in body:
            email_enabled = body['email_enabled']
            settings_manager.set('EMAIL_ALERTS_ENABLED', email_enabled)
            # Update runtime
            alert_system.email_enabled = email_enabled
        
        return JSONResponse(content={
            'success': True,
            'message': 'Alert settings saved to database',
            'settings': {
                'sentry_enabled': settings_manager.get_bool('SENTRY_ENABLED', True),
                'telegram_enabled': alert_system.telegram_enabled,
                'email_enabled': alert_system.email_enabled
            }
        })
        
    except Exception as e:
        logger.error(f"Failed to update alert settings: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.post("/admin/test-alert")
def test_alert(auth: bool = Depends(_require_admin_session)):
    """
    Send a test alert via Telegram and/or Email
    Used to verify alert system configuration
    """
    try:
        from src.core.alert_system import send_critical_alert
        
        send_critical_alert(
            error_message="This is a test alert from QuantAlgo Trading System",
            module="admin_test",
            traceback="No actual error - this is a configuration test"
        )
        
        return JSONResponse(content={
            'success': True,
            'message': 'Test alert sent. Check your Telegram and/or Email.'
        })
        
    except Exception as e:
        logger.error(f"Failed to send test alert: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )