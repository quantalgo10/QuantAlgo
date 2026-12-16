# === Standard Library Imports ===
import atexit
import asyncio
import json
import logging
import math
import os
import random
import sys
import time
import traceback
import threading
import warnings
from collections import deque
from datetime import datetime, timedelta
from functools import wraps

from pathlib import Path
from threading import Event

# === Sentry Error Tracking ===
# Initialize Sentry BEFORE any other imports to catch all errors
import sentry_sdk
from dotenv import load_dotenv
load_dotenv()  # Load early for SENTRY_DSN

if os.getenv('SENTRY_DSN'):
    sentry_sdk.init(
        dsn=os.getenv('SENTRY_DSN'),
        traces_sample_rate=0.1,  # 10% of transactions for performance monitoring
        environment=os.getenv('SENTRY_ENVIRONMENT', 'development'),
        # Enable performance monitoring
        enable_tracing=True,
    )
    logging.info("✓ Sentry error tracking initialized")
else:
    logging.warning("⚠ Sentry DSN not found - error tracking disabled")

# Add src directory to Python path for imports
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

# 🚀 ROCKET FUEL: Import Numba JIT-compiled indicators for 10-100x speedup
from src.core.numba_indicators import calculate_all_indicators

# Suppress RuntimeWarning from SmartAPI WebSocket in threads (doesn't affect functionality)
warnings.filterwarnings('ignore', category=RuntimeWarning, message='coroutine.*was never awaited')

# SmartApi may attempt network calls during import. Wrap to avoid fatal crash if DNS is down.
try:
    from SmartApi import SmartConnect
    from SmartApi.smartWebSocketV2 import SmartWebSocketV2
except Exception as e:  # broad except intentional here
    logging.error(f"[!] SmartApi import failed during startup: {e}. Continuing without broker connectivity.")
    SmartConnect = None  # type: ignore
    SmartWebSocketV2 = None  # type: ignore
from mcxlib.market_data import get_market_watch, get_option_chain

# === Third-Party Imports ===
import numpy as np
import pandas as pd
import pyotp
import pytz
from pytz import timezone
import requests
import socketio
from fastapi import FastAPI, Request, HTTPException, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

# === Local Imports ===
from src.strategies.strategy import HighWinRateStrategy
from src.engines.global_trader import GlobalTradingManager
from src.engines.live_engine import LiveTradingEngine
from src.utils.notifier import NotificationManager
# Pydantic models for API validation
from src.api.schemas import (
    TradeRequest, TradeResponse, PaperTradeRequest, PaperTradeToggle,
    StrategyParamsUpdate, StreamIntervalRequest, LiveTradingStartRequest,
    LiveTradingStopRequest, ErrorResponse, validate_request_body
)
# Optional file watcher: allow running without this module
try:
    from file_watcher import start_watcher  # type: ignore
except Exception:
    start_watcher = None  # type: ignore
from src.strategies.signals_service import SignalMonitor
from src.utils.option_chain_analyzer import ProfitMaximizerAnalyzer
from src.utils.config import Config
from src.brokers.angel_greeks import get_angel_greeks_api

# 🚀 NEW: Import modular trading components
from src.trading.paper_trader import PaperTrader
from src.core.signal_executor import SignalExecutor

# 🚀 NEW: Import API routers for organized endpoints
from src.api.routes import auth, brokers, paper_trading, system, session, admin, error_logs, ops_dashboard, lifecycle_audit

# 🚀 NEW: Import utilities
from src.utils.json_encoder import socketio_json
from src.utils.websocket_helpers import safe_emit_from_thread

# 🚀 CORE: Centralized Session & Socket
from src.core.socket_server import sio
from src.core.session_manager import session_manager

# � SECURITY: Secrets validation (validates on import in production)
from src.core.secrets_validator import validate_all_secrets, get_safe_env_summary

# 🐛 ERROR TRACKING: Sentry integration
from src.core.sentry_integration import init_sentry, set_user_context

# 🔍 TRACING: Request correlation IDs
from src.core.tracing import TracingMiddleware, setup_logging_with_tracing

# 🚨 ERRORS: Centralized error handling
from src.core.error_handler import setup_exception_handlers

# �🚀 PHASE 2: Import extracted modules
from src.utils.timezone_helpers import (
    _to_ist_iso, _to_ist_epoch_ms, _now_ist, _now_ist_str, 
    _now_ist_str_ms, _today_ist_yyyymmdd, _normalize_strike_to_rupees,
    _serialize_ohlc_df
)
from src.core.indicators import add_indicators_to_ohlc, _ema, _atr_from_candles, _vwap_from_candles
from src.services.instrument_service import (
    get_crude_atm_strike, resolve_token, ensure_instruments_updated
)

# Load environment variables FIRST before any other code
load_dotenv()

# 🔒 SECURITY: Setup log sanitization to mask sensitive data
try:
    from src.core.log_sanitizer import setup_log_sanitization
    setup_log_sanitization()  # Mask API keys, tokens, passwords in all logs
except ImportError:
    pass  # Log sanitizer not available, continue without it

# Ensure stdout/stderr use UTF-8 encoding on Windows consoles to avoid emoji encode errors
# Use reconfigure() when available (Python 3.7+). Fall back to setting PYTHONIOENCODING.
try:
    # Prefer using TextIOBase.reconfigure which is safe
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        # Older or wrapped streams may not support reconfigure; set env var instead
        os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
except Exception:
    # Last resort: ensure PYTHONIOENCODING is set for subprocesses
    os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

# 🏗️ CONCRETE FOUNDATION - NO FALLBACKS!
# SolidSymbolManager: Multi-exchange symbol manager (MCX, NFO, BFO)
from src.data.solid_symbol_manager import SolidSymbolManager

# Initialize configuration
config = Config()

# --- Simple API key auth for sensitive endpoints ---
def _get_request_ip(request: Request) -> str:
    """Resolve caller IP, honoring X-Forwarded-For when the app sits behind a proxy."""
    forwarded_for = request.headers.get('X-Forwarded-For')
    if forwarded_for:
        # Standard header may contain a comma-separated list; first hop is the client
        return forwarded_for.split(',')[0].strip()
    return request.client.host if request.client else '127.0.0.1'


async def verify_api_key(request: Request, api_key: str = None):
    """FastAPI dependency for API key authentication."""
    provided = request.headers.get('X-API-Key') or api_key
    expected = (getattr(config, 'API_KEY', '') or '').strip()
    placeholder_values = {'', 'change_me_before_production'}
    remote_ip = _get_request_ip(request)
    
    # 🔒 v9.0: ALLOW_INSECURE_LOCAL only works in development mode
    is_production = os.getenv('ENVIRONMENT', 'development').lower() == 'production'
    allow_insecure_local = (
        not is_production and  # BLOCKED in production
        os.getenv('ALLOW_INSECURE_LOCAL', '0').lower() in {'1', 'true', 'yes'}
    )

    # Enforce a real key match when configured
    if expected not in placeholder_values and provided == expected:
        return True

    # Optional localhost bypass - ONLY in development, strictly controlled via env flag
    if allow_insecure_local and remote_ip in {'127.0.0.1', '::1'}:
        logging.getLogger(__name__).warning(
            "[AUTH] ⚠️ ALLOW_INSECURE_LOCAL enabled — bypassing API key for localhost (DEV ONLY)"
        )
        return True
    
    # 🔒 v9.0: Log failed auth attempts for security monitoring
    logging.getLogger(__name__).warning(
        f"[AUTH] ❌ Unauthorized access attempt from {remote_ip} "
        f"(key_provided={'yes' if provided else 'no'}, production={is_production})"
    )

    raise HTTPException(status_code=401, detail="Unauthorized")

def require_api_key(func):
    """Decorator for backward compatibility supporting both sync and async FastAPI handlers."""
    import inspect
    if inspect.iscoroutinefunction(func):
        @wraps(func)
        async def async_wrapper(*args, **kwargs):
            request = kwargs.get('request') or next((a for a in args if isinstance(a, Request)), None)
            if request:
                await verify_api_key(request)
            return await func(*args, **kwargs)
        return async_wrapper
    else:
        @wraps(func)
        async def sync_wrapper(*args, **kwargs):
            request = kwargs.get('request') or next((a for a in args if isinstance(a, Request)), None)
            if request:
                await verify_api_key(request)
            return func(*args, **kwargs)
        return sync_wrapper

# Setup logging early to use in imports
def setup_logging():
    """Setup logging configuration"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    return logging.getLogger()

logger = setup_logging()

# 🚀 NOTE: safe_emit_from_thread moved to utils.websocket_helpers
# Import above handles the function - keeping backward compatibility

# Optional import for performance monitoring
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

# NEW: Redis tick buffer for high-performance data streaming
try:
    from src.data.redis_tick_buffer import HybridTickManager
    REDIS_TICK_BUFFER_AVAILABLE = True
    logger.info("✅ Redis tick buffer imported successfully")
except ImportError as e:
    REDIS_TICK_BUFFER_AVAILABLE = False
    logger.warning(f"⚠️ Redis tick buffer not available: {e}")
    HybridTickManager = None

# Optional imports for DB health checks
try:
    import psycopg2
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False

try:
    import redis as redis_lib
    REDIS_LIB_AVAILABLE = True
except ImportError:
    REDIS_LIB_AVAILABLE = False

# ---- System monitoring support ----
try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

# Performance functions removed for lightweight dashboard optimization
SPEEDTEST_AVAILABLE = False  # Disabled for performance

# Import optimized components
from src.utils.optimized_websocket import OptimizedWebSocketHandler
# Broker wrapper for order execution
from src.brokers.broker import Broker
# Import optimized components with error handling
try:
    from src.data.database_manager import OptimizedDataManager
    DATABASE_MANAGER_AVAILABLE = True
except ImportError:
    DATABASE_MANAGER_AVAILABLE = False
    # Create a dummy class for fallback
    class OptimizedDataManager:
        def __init__(self, questdb_host='localhost'):
            self.questdb_host = questdb_host
            self.running = False
            self.questdb = None
        
        def start(self):
            pass
        
        def process_tick(self, tick_data):
            pass
        
        def stop(self):
            pass

# NEW: Ultra-fast QuestDB for extreme performance
try:
    from src.data.questdb_ultra_fast import UltraFastQuestDBManager
    ULTRA_QUESTDB_AVAILABLE = True
except ImportError:
    ULTRA_QUESTDB_AVAILABLE = False

# ----- Strategy parameter management -----
# Note: Strategy parameters are now managed independently without backtest dependency

# ------------------------------
# Profit Analytics Monitor (non-blocking)
# ------------------------------
_profit_monitor_started = False
_profit_monitor_stop = Event()
_profit_report_thread = None
_profit_report_stop = Event()

def _get_current_instrument_from_session() -> tuple:
    """Get current instrument and exchange from active session or WebSocket."""
    instrument = 'CRUDEOIL'
    exchange = 'MCX'
    
    try:
        # Using centralized session manager with sync restore
        session = session_manager.get_session_sync()
        if session.get('active'):
            instrument = session.get('instrument', 'CRUDEOIL')
            exchange = session.get('exchange', 'MCX')
            return instrument, exchange
    except Exception as e:
        logger.debug(f"Session state lookup failed: {e}")
    
    try:
        # Fallback to app.ws (active WebSocket)
        if hasattr(app, 'ws') and app.ws:
            instrument = getattr(app.ws, 'instrument_name', 'CRUDEOIL') or 'CRUDEOIL'
            exchange = getattr(app.ws, 'exchange', 'MCX') or 'MCX'
        else:
            # Last resort: Try Redis session (primary key is 'session:current')
            if REDIS_LIB_AVAILABLE:
                url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
                r = redis_lib.Redis.from_url(url, decode_responses=True, socket_timeout=1)
                session_data = r.get('session:current') or r.get('current_session')
                if session_data:
                    session = json.loads(session_data)
                    instrument = session.get('instrument', 'CRUDEOIL')
                    exchange = session.get('exchange', 'MCX')
    except Exception as e:
        logger.debug(f"WebSocket/Redis session lookup failed: {e}")
    
    return instrument, exchange

def _read_option_chain_snapshot_from_redis() -> dict | None:
    """Fetch the latest option-chain snapshot for CURRENT session instrument.

    Dynamically selects Redis key based on active session:
    - CRUDEOIL → 'crudeoil:option_chain'
    - NIFTY → 'nifty:option_chain'
    - etc.
    
    NOTE: No fallback to other instruments - returns None if data not available
    for the current session's instrument.
    """
    try:
        if not REDIS_LIB_AVAILABLE:
            return None
        
        # Get current instrument dynamically
        instrument, _ = _get_current_instrument_from_session()
        redis_key = f'{instrument.lower()}:option_chain'
        
        url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        r = redis_lib.Redis.from_url(url, decode_responses=True, socket_timeout=2)
        raw = r.get(redis_key)
        
        # No fallback - only return data for the active session's instrument
        if not raw:
            logger.debug(f"No option chain data in Redis for key: {redis_key}")
            return None
        
        snapshot = json.loads(raw)
        # Verify the snapshot is for the correct instrument
        snap_instrument = snapshot.get('instrument', '').upper()
        if snap_instrument and snap_instrument != instrument.upper():
            logger.warning(f"Snapshot instrument mismatch: expected {instrument}, got {snap_instrument}")
            return None
            
        return snapshot
    except Exception as e:
        logger.debug(f"Redis option chain read error: {e}")
        return None

def _rows_to_dataframe(snapshot: dict) -> pd.DataFrame:
    """Transform worker snapshot rows into per-option rows suitable for ProfitMaximizerAnalyzer.
    
    Now includes pre-calculated Greeks from the option chain worker (IV, Delta, Gamma, Vega, Theta).
    """
    rows = snapshot.get('rows') or []
    expiry = snapshot.get('expiry') or ''
    try:
        # Handle uppercase months (e.g. 09DEC2025) by converting to title case (09Dec2025)
        exp_date = datetime.strptime(str(expiry).title(), '%d%b%Y').date()
    except Exception:
        # If not parsable, use today's date to avoid crashes (very short T)
        exp_date = datetime.now().date()

    def safe_float(val, default=0.0):
        """Safely convert value to float, handling 'N/A' and None."""
        if val is None or val == 'N/A' or val == '':
            return default
        try:
            return float(val)
        except (ValueError, TypeError):
            return default

    recs: list[dict] = []
    for r in rows:
        try:
            strike = float(r.get('Strike') or r.get('strike') or 0)
        except Exception:
            continue
        
        # CE leg - include Greeks from snapshot
        ce_ltp = safe_float(r.get('CE LTP') or r.get('CE_LTP'))
        ce_oi = safe_float(r.get('CE OI') or r.get('CE_OI'))
        if ce_ltp > 0:
            recs.append({
                'strike': strike,
                'ltp': ce_ltp,
                'type': 'CE',
                'expiry': exp_date,
                'oi': ce_oi,
                # Pre-calculated Greeks from option chain worker
                'iv': safe_float(r.get('CE IV%')) / 100 if safe_float(r.get('CE IV%')) > 0 else None,  # Convert % to decimal
                'delta': safe_float(r.get('CE Δ') or r.get('CE_Delta')),
                'gamma': safe_float(r.get('CE Γ') or r.get('CE_Gamma')),
                'vega': safe_float(r.get('CE Vega')),
                'theta': safe_float(r.get('CE Θ') or r.get('CE_Theta')),
            })
        
        # PE leg - include Greeks from snapshot
        pe_ltp = safe_float(r.get('PE LTP') or r.get('PE_LTP'))
        pe_oi = safe_float(r.get('PE OI') or r.get('PE_OI'))
        if pe_ltp > 0:
            recs.append({
                'strike': strike,
                'ltp': pe_ltp,
                'type': 'PE',
                'expiry': exp_date,
                'oi': pe_oi,
                # Pre-calculated Greeks from option chain worker
                'iv': safe_float(r.get('PE IV%')) / 100 if safe_float(r.get('PE IV%')) > 0 else None,  # Convert % to decimal
                'delta': safe_float(r.get('PE Δ') or r.get('PE_Delta')),
                'gamma': safe_float(r.get('PE Γ') or r.get('PE_Gamma')),
                'vega': safe_float(r.get('PE Vega')),
                'theta': safe_float(r.get('PE Θ') or r.get('PE_Theta')),
            })

    df = pd.DataFrame(recs)
    return df

_OC_REFRESH_MIN_INTERVAL = 5.0
_last_oc_refresh_attempt = 0.0

def _snapshot_needs_refresh(snap, stale_sec: int) -> bool:
    """True when the option-chain snapshot is missing or getting old."""
    if not snap:
        return True
    try:
        return (time.time() - float(snap.get('ts') or 0)) > (stale_sec / 3)
    except (TypeError, ValueError):
        return True

def _refresh_option_chain_snapshot(app_ref, instrument: str, exchange: str) -> bool:
    """Rebuild and store the option-chain snapshot from live ticks.

    Nothing else writes '<instrument>:option_chain' unless a browser polls
    /api/option_chain or a Docker worker runs, so the profit report went stale
    as soon as the 30s TTL lapsed. Rate-limited to one rebuild per 5s.
    """
    global _last_oc_refresh_attempt
    now = time.time()
    if now - _last_oc_refresh_attempt < _OC_REFRESH_MIN_INTERVAL:
        return False
    _last_oc_refresh_attempt = now

    ws = getattr(app_ref, 'ws', None)
    underlying = None
    if ws is not None:
        underlying = getattr(ws, '_current_underlying_price', None) or getattr(ws, '_live_spot_price', None)
    try:
        underlying = float(underlying or 0)
    except (TypeError, ValueError):
        underlying = 0.0
    if underlying <= 0:
        return False

    try:
        from src.data.live_option_chain import update_option_chain_in_redis
        return bool(update_option_chain_in_redis(instrument, exchange, underlying, num_strikes=12))
    except Exception as exc:
        logger.debug(f"Option-chain snapshot refresh failed for {instrument}: {exc}")
        return False

def _atm_priced_df_from_ws(app_ref, instrument_cfg: str, snap: dict | None = None):
    """Build a minimal priced CE/PE DataFrame from the live WS ATM when OC Redis ticks are empty."""
    ws = getattr(app_ref, 'ws', None)
    if ws is None or not getattr(ws, '_session_alive', False):
        return None
    try:
        ftp = getattr(ws, 'fast_tick_processor', None)
        ce_ltp = float(ftp.get_ce_price() or 0) if ftp and hasattr(ftp, 'get_ce_price') else 0.0
        pe_ltp = float(ftp.get_pe_price() or 0) if ftp and hasattr(ftp, 'get_pe_price') else 0.0
    except Exception:
        ce_ltp = pe_ltp = 0.0
    if ce_ltp <= 0 and pe_ltp <= 0:
        # Fall back to last strategy candle close
        try:
            for strat, attr in ((getattr(ws, 'strategy_ce', None), 'ce'), (getattr(ws, 'strategy_pe', None), 'pe')):
                if strat is None:
                    continue
                candles = getattr(strat, 'candles', None) or getattr(strat, 'df', None)
                if candles is None or getattr(candles, 'empty', True):
                    continue
                close = float(candles.iloc[-1].get('close', 0) or 0)
                if attr == 'ce':
                    ce_ltp = close
                else:
                    pe_ltp = close
        except Exception:
            pass
    if ce_ltp <= 0 and pe_ltp <= 0:
        return None

    strike = getattr(ws, 'atm_strike', None)
    try:
        strike = float(strike or (snap or {}).get('stats', {}).get('atm') or 0)
    except Exception:
        strike = 0.0
    if strike <= 0:
        return None

    expiry = (snap or {}).get('expiry') or ''
    try:
        exp_date = datetime.strptime(str(expiry).title(), '%d%b%Y').date()
    except Exception:
        exp_date = datetime.now().date()

    recs = []
    if ce_ltp > 0:
        recs.append({'strike': strike, 'ltp': ce_ltp, 'type': 'CE', 'expiry': exp_date, 'oi': 0})
    if pe_ltp > 0:
        recs.append({'strike': strike, 'ltp': pe_ltp, 'type': 'PE', 'expiry': exp_date, 'oi': 0})
    if not recs:
        return None
    logger.info(
        f"🌱 Seeded ATM profit rows from WS for {instrument_cfg}: "
        f"strike={strike} CE={ce_ltp} PE={pe_ltp}"
    )
    return pd.DataFrame(recs)


def _profit_analytics_loop(app_ref):
    """Unified background loop: compute profit report, update SignalMonitor + app cache, and broadcast via Socket.IO."""
    refresh = max(1, int(os.getenv('PROFIT_REFRESH_SEC', '1')))
    stale_sec = int(os.getenv('PROFIT_STALE_SEC', '30'))
    try:
        analyzer = ProfitMaximizerAnalyzer()
    except Exception as exc:
        logger.warning(f"⚠️ Profit analyzer unavailable: {exc}")
        return

    logger.info(f"💰 Unified Profit monitor active (refresh {refresh}s, dynamic Redis key)")

    while not _profit_monitor_stop.is_set():
        try:
            # Skip analysis noise when user has not started a session
            try:
                sess = session_manager.get_session_sync()
                session_on = bool(sess.get('active'))
            except Exception:
                session_on = False
            ws_alive = bool(
                getattr(app_ref, 'ws', None)
                and getattr(app_ref.ws, '_session_alive', False)
            )
            if not session_on and not ws_alive:
                app_ref.latest_profit_report = None
                _profit_monitor_stop.wait(timeout=refresh)
                continue

            instrument_cfg, exchange_cfg = _get_current_instrument_from_session()
            redis_key = f'{instrument_cfg.lower()}:option_chain'
            raw = analyzer.redis_client.get(redis_key) if getattr(analyzer, 'redis_client', None) else None
            snap = json.loads(raw) if raw else None
            # Self-refresh the snapshot instead of depending on a browser poll or Docker worker
            if _snapshot_needs_refresh(snap, stale_sec):
                if _refresh_option_chain_snapshot(app_ref, instrument_cfg, exchange_cfg):
                    raw = analyzer.redis_client.get(redis_key) if getattr(analyzer, 'redis_client', None) else None
                    snap = json.loads(raw) if raw else None
            if snap:
                snap_inst = (snap.get('instrument') or '').upper()
                if snap_inst and snap_inst != instrument_cfg.upper():
                    snap = None

            now_iso = _now_ist().isoformat()
            if not snap:
                # Keep a real placeholder so API is not stuck on warming_up with report=None
                app_ref.latest_profit_report = {
                    'status': 'warming_up',
                    'stale': True,
                    'note': f'No {instrument_cfg} option-chain snapshot yet',
                    'checked_at': now_iso,
                    'trades': [],
                    'top_profit_trades': [],
                    'total_opportunities': 0,
                    'summary': f'Waiting for {instrument_cfg} option chain...',
                    'instrument': instrument_cfg,
                }
                continue

            # Staleness check
            ts = snap.get('ts') or 0
            age = max(0, int(time.time()) - int(ts)) if isinstance(ts, (int, float)) else 9999
            stale = age > stale_sec

            # Transform rows to DataFrame for analyzer (includes worker pre-calculated Greeks)
            df = _rows_to_dataframe(snap)
            if df.empty:
                # Soft seed ATM CE/PE from live WS so Performance is not stuck forever
                # when OC Redis ticks are empty (e.g. REDIS_HOST mismatch) but trading is live.
                seeded = _atm_priced_df_from_ws(app_ref, instrument_cfg, snap)
                if seeded is not None and not seeded.empty:
                    df = seeded
                else:
                    signal_monitor.update_profit_report(None)
                    app_ref.latest_profit_report = {
                        'status': 'warming_up',
                        'stale': True,
                        'note': 'Option chain snapshot has no priced rows (0 live ticks)',
                        'checked_at': now_iso,
                        'trades': [],
                        'top_profit_trades': [],
                        'total_opportunities': 0,
                        'summary': 'Option chain present but no live LTPs yet — wait for OC subscribe.',
                        'instrument': instrument_cfg,
                    }
                    continue

            fut_ltp = None
            try:
                fut_ltp = float(snap.get('fut_ltp') or 0) or None
            except Exception:
                fut_ltp = None
            # Live WS underlying — Performance scout used to ERROR-spam when Redis
            # snapshot had CE/PE rows but no fut_ltp yet (restart / OC lag).
            if not fut_ltp:
                try:
                    ws = getattr(app_ref, 'ws', None)
                    for attr in ('_current_underlying_price', 'last_fut_ltp', 'current_fut_ltp'):
                        v = getattr(ws, attr, None) if ws else None
                        if v is not None and float(v) > 0:
                            fut_ltp = float(v)
                            break
                    if not fut_ltp and ws is not None:
                        md = getattr(ws, 'market_data', None) or {}
                        for key in ('FUT', 'SPOT', 'fut', 'spot'):
                            tick = md.get(key) if isinstance(md, dict) else None
                            if isinstance(tick, dict):
                                px = tick.get('ltp') or tick.get('price')
                                if px is not None and float(px) > 0:
                                    fut_ltp = float(px)
                                    break
                except Exception:
                    pass

            instrument = snap.get('instrument', instrument_cfg or 'UNKNOWN')
            report = analyzer.run_profit_analysis(
                df,
                fallback_futures_price=fut_ltp,
                instrument=instrument,
                persist_to_db=False,
            )
            if report:
                report['generated_at'] = now_iso
                report['snapshot_ts'] = snap.get('ts')
                report['stale'] = stale

                # 🎯 Transform to frontend-expected format (never clobbered by a competing loop)
                if 'top_profit_trades' in report:
                    report['trades'] = report['top_profit_trades']

                if 'market_sentiment' in report:
                    sentiment = report['market_sentiment']
                    total_opps = report.get('total_opportunities', 0)
                    summary_parts = []
                    if sentiment.get('pcr') is not None:
                        pcr = sentiment['pcr']
                        bias = 'Bullish' if pcr < 0.8 else ('Bearish' if pcr > 1.2 else 'Neutral')
                        summary_parts.append(f"PCR: {pcr:.2f} ({bias})")
                    if total_opps > 0:
                        summary_parts.append(f"{total_opps} high-conviction opportunities")
                    report['summary'] = " | ".join(summary_parts) if summary_parts else "Analyzing..."

                report['generatedLabel'] = _now_ist().strftime('%H:%M:%S')

                signal_monitor.update_profit_report(report)
                app_ref.latest_profit_report = report

                try:
                    safe_emit_from_thread(sio, 'profit_report_update', report)
                except Exception as emit_err:
                    logger.debug(f"Failed to emit profit_report_update: {emit_err}")
            else:
                signal_monitor.update_profit_report(None)
        except Exception as exc:
            logger.debug(f"Profit monitor loop error: {exc}")
        finally:
            _profit_monitor_stop.wait(timeout=refresh)

def _ensure_profit_monitor_running(app_ref):
    global _profit_monitor_started, _profit_report_thread
    enable_flag = os.getenv('ENABLE_PROFIT_MONITOR', '1').lower() in {'1', 'true', 'yes', 'on'}
    if not enable_flag:
        logger.info("💤 Profit monitor disabled via ENABLE_PROFIT_MONITOR")
        return
    if _profit_monitor_started and _profit_report_thread and _profit_report_thread.is_alive():
        return
    try:
        if _profit_monitor_stop.is_set():
            _profit_monitor_stop.clear()
        t = threading.Thread(target=_profit_analytics_loop, args=(app_ref,), daemon=True, name='ProfitMonitor')
        t.start()
        _profit_report_thread = t
        _profit_monitor_started = True
        if not hasattr(app_ref, 'latest_profit_report'):
            app_ref.latest_profit_report = None
    except Exception:
        # If starting fails, leave it off; API will still behave gracefully
        pass


def _stop_profit_analytics_monitor():
    """Signal the unified analytics monitor thread to exit."""
    global _profit_monitor_started, _profit_report_thread
    if not _profit_monitor_started and not _profit_report_thread:
        return
    _profit_monitor_stop.set()
    if _profit_report_thread and _profit_report_thread.is_alive():
        _profit_report_thread.join(timeout=5)
    _profit_report_thread = None
    _profit_monitor_started = False

# NOTE: ensure_instruments_updated moved to src/services/instrument_service.py
# Current strategy params - Default values for live trading
# Strategy parameters are now loaded from strategy.py config system
# No hardcoded parameters - all values come from config/strategy_params.json

# Config file path is now managed by strategy.py - no duplicate path definition needed

def reload_strategy_params():
    """Reload strategy parameters into live CE/PE strategies (not a throwaway instance)."""
    try:
        from src.api.routes.strategy_config import _apply_config_to_live_strategies
        result = _apply_config_to_live_strategies()
        reloaded = result.get('reloaded') or []
        if reloaded:
            logger.info(f"✅ Strategy parameters reloaded into: {reloaded}")
            return True
        # Fallback when WS not up yet — still invalidate config cache
        from src.core.strategy_config_manager import config_manager
        config_manager._invalidate_cache()
        logger.warning("⚠️ No live CE/PE strategies to reload (cache invalidated only)")
        return False
    except Exception as e:
        logger.error(f"❌ Failed to reload params: {e}")
        return False

# Config loading is now handled by strategy.py - no duplicate loading needed

# === CONFIG FROM ENVIRONMENT ===
API_KEY = os.getenv('ANGEL_ONE_API_KEY')
CLIENT_CODE = os.getenv('ANGEL_ONE_CLIENT_CODE')
PASSWORD = os.getenv('ANGEL_ONE_PASSWORD')
TOTP_SECRET = os.getenv('ANGEL_ONE_TOTP_SECRET')

# 🛡️ SAFETY FIRST: Start in PAPER mode by default for user safety
ENV_PATH = Path('.env')

# 🛡️ CRITICAL SAFETY: System starts in PAPER mode - LIVE trading must be manually activated
LIVE_TRADING = False  # 🛡️ SAFE DEFAULT: Paper trading mode

# Validate required environment variables
# Validate required environment variables with detailed feedback
missing_vars = [
    var_name for var_name, val in [
        ("ANGEL_ONE_API_KEY", API_KEY),
        ("ANGEL_ONE_CLIENT_CODE", CLIENT_CODE),
        ("ANGEL_ONE_PASSWORD", PASSWORD),
        ("ANGEL_ONE_TOTP_SECRET", TOTP_SECRET),
    ] if not val
]
if missing_vars:
    msg = (
        "\n🚫 Required credentials not found: " + ", ".join(missing_vars) +
        "\nCreate a .env file (see .env.example) in the project root with the correct values and restart the app."
    )
    logger.error(msg)
    # Exit immediately but keep the message visible
    raise SystemExit(msg)



# FINAL PostgreSQL instrument helper (PRODUCTION READY)
from src.data.instrument_db_helper_final import (
    get_mcx_instruments_from_db, 
    get_instruments_by_exchange,  # New: Multi-exchange support
    get_crudeoil_options_from_db, 
    find_token_by_symbol, 
    find_symbol_by_token,
    get_instrument_details_by_symbol,
    get_instrument_details_by_token,
    verify_db_status
)



# NOTE: get_crude_atm_strike and resolve_token moved to src/services/instrument_service.py

# ==================== Live Data Debugger ====================
_last_warning_ts = {'volume': 0, 'atr': 0, 'price': 0}
_DEBUG_INTERVAL_S = 60  # minimum seconds between similar warnings

def live_data_debugger(row, name='CE'):
    """Quick sanity checks for live OHLC row (last bar).
    Logs warnings if data seems invalid.
    """
    ts_now = time.time()
    # 1. Non-zero volume
    vol = row.get('volume')
    if (vol is None or vol == 0) and ts_now - _last_warning_ts['volume'] > _DEBUG_INTERVAL_S:
        logger.warning(f"[LIVE-DEBUG] {name}: volume is zero ⇒ check data feed")
        _last_warning_ts['volume'] = ts_now
    # 2. ATR sanity
    atr = row.get('atr')
    if (atr is None or atr == 0) and ts_now - _last_warning_ts['atr'] > _DEBUG_INTERVAL_S:
        logger.warning(f"[LIVE-DEBUG] {name}: ATR is zero ⇒ price not changing")
        _last_warning_ts['atr'] = ts_now
    # 3. Price range sanity
    price = row.get('close') or row.get('open') or row.get('ltp')
    if price is not None and (price < 1000 or price > 100000):
        if ts_now - _last_warning_ts['price'] > _DEBUG_INTERVAL_S:
            logger.warning(f"[LIVE-DEBUG] {name}: price {price} seems out of range ⇒ check tick data")
            _last_warning_ts['price'] = ts_now


# 🚀 REFACTORED: CrudeATMWebSocket extracted to separate module for maintainability
from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket

# Instruments are now managed via PostgreSQL database only (CSV files removed)

# Note: CrudeATMWebSocket callbacks are set later after the functions are defined
# See _setup_websocket_callbacks() called before initialize_websocket()

# 🚀 NOTE: CustomJSONEncoder moved to utils.json_encoder
# Import above handles the class - keeping backward compatibility

# Initialize FastAPI app
app = FastAPI(
    title="Crude Oil Trading Bot",
    description="Real-time MCX trading system with options analytics",
    version="2.0.0"
)

# Setup CORS - 🔒 SECURITY: Use explicit origins, never wildcard with credentials
# Include common Vite dev ports (5173, 5174, 4173) for fallback
_cors_origins = os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:3000,http://localhost:5173,http://localhost:5174,http://localhost:4173').split(',')
_cors_origins = [origin.strip() for origin in _cors_origins if origin.strip()]

is_production = os.getenv('ENVIRONMENT') == 'production'
if is_production and not _cors_origins:
    _cors_origins = [
        "https://quantalgo.info",
        "https://www.quantalgo.info",
        "https://api.quantalgo.info",
    ]
    print("🔒 [FASTAPI] Production mode - CORS set to explicit origins")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# 🔭 OBSERVABILITY: Structured logging, Prometheus metrics, health checks
try:
    from src.core.observability import setup_observability
    setup_observability(
        app,
        service_name="quantalgo",
        version="9.0.0",
        enable_metrics=True,
        enable_logging=True,
        enable_health_checks=True,
        enable_middleware=True  # Request logging with correlation IDs
    )
    logger.info("✅ Observability stack initialized (logging, metrics, health)")
except ImportError as e:
    logger.warning(f"⚠️ Observability setup skipped: {e}")

# 🔍 TRACING: Add request tracing middleware for correlation IDs
app.add_middleware(TracingMiddleware, log_requests=True, log_responses=True)
logger.info("✅ Request tracing middleware added")

# 🔍 ERROR TRACKING: QuantAlgo's custom error tracking (like Sentry)
try:
    from src.middleware.error_tracking import setup_error_tracking
    setup_error_tracking(app)
except ImportError as e:
    logger.warning(f"⚠️ Error tracking middleware not available: {e}")

# 🔔 ERROR ALERTER: Telegram + Email paging for ERROR/CRITICAL
try:
    from src.services.error_alerter import setup_error_alerter
    setup_error_alerter()
    logger.info("✅ Error alerter initialized (Telegram + Email)")
except ImportError as e:
    logger.warning(f"⚠️ Error alerter not available: {e}")

# 🚨 ERROR HANDLING: Setup centralized exception handlers
setup_exception_handlers(app)

# 🐛 SENTRY: Initialize error tracking (if SENTRY_DSN is configured)
if init_sentry():
    logger.info("✅ Sentry error tracking enabled")
else:
    logger.info("ℹ️ Sentry not configured (set SENTRY_DSN to enable)")

# 🔐 SECRETS: Validate configuration on startup (non-blocking in dev)
try:
    secrets_result = validate_all_secrets(raise_on_critical=False)
    if secrets_result["disabled_features"]:
        logger.warning(f"⚠️ Disabled features due to missing secrets: {secrets_result['disabled_features']}")
except Exception as e:
    logger.error(f"Secrets validation error: {e}")

# Initialize Socket.IO AsyncServer
# 🚀 IMPORTED FROM CORE - DO NOT RE-INITIALIZE
# sio = socketio.AsyncServer(...) # Removed

# Mount Socket.IO to FastAPI
socket_app = socketio.ASGIApp(sio, app)

# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 SOCKET.IO EVENT HANDLERS - WebSocket-First Architecture
# ═══════════════════════════════════════════════════════════════════════════════

@sio.event
async def connect(sid, environ, auth=None):
    """Handle client connection with optional authentication"""
    # Try to authenticate if auth data is provided
    try:
        from src.core.ws_auth import authenticate_websocket, get_ws_user
        if auth:
            session = await authenticate_websocket(sid, auth, environ)
            if session:
                logger.info(f"🔌 Socket.IO authenticated: {sid} (user={session.user_id})")
            else:
                logger.info(f"🔌 Socket.IO connected (unauthenticated): {sid}")
        else:
            logger.info(f"🔌 Socket.IO connected (no auth): {sid}")
    except ImportError:
        logger.info(f"🔌 Socket.IO client connected: {sid}")
    
    # 🚀 CRITICAL: Send current session state to newly connected client
    # This ensures frontend knows if session is active after backend restart
    try:
        current_session = session_manager.get_session_sync()
        session_data = {
            'active': current_session.get('active', False),
            'exchange': current_session.get('exchange'),
            'instrument': current_session.get('instrument'),
            'started_at': current_session.get('started_at')
        }
        await sio.emit('session_update', session_data, room=sid)
        logger.info(f"📢 Sent session state to {sid}: active={session_data['active']}, instrument={session_data['instrument']}")
    except Exception as e:
        logger.warning(f"Failed to send session state on connect: {e}")

@sio.event
async def disconnect(sid):
    """Handle client disconnection - cleanup subscriptions"""
    logger.info(f"🔴 Socket.IO client disconnected: {sid}")
    # Remove from subscribers
    try:
        if '_ohlc_subscribers' in globals():
            with _subscribers_lock:
                if sid in _ohlc_subscribers:
                    del _ohlc_subscribers[sid]
        # Remove WebSocket session
        try:
            from src.core.ws_auth import remove_ws_session
            remove_ws_session(sid)
        except ImportError:
            pass
    except Exception as e:
        logger.debug(f"Cleanup error on disconnect: {e}")

@sio.event
async def subscribe_ohlc(sid, data):
    """
    🚀 Subscribe to OHLC updates for a specific interval.
    Sends initial candles immediately, then streams updates.
    
    Client sends: { interval: '30s' }
    Server responds with: initial_candles event
    """
    try:
        interval = data.get('interval', '1s') if isinstance(data, dict) else '1s'
        
        # Validate interval
        if interval not in _STREAM_INTERVAL_MAP:
            await sio.emit('error', {'message': f'Invalid interval: {interval}'}, room=sid)
            return
        
        # Track subscription
        with _subscribers_lock:
            _ohlc_subscribers[sid] = interval

        # Live ohlc_update MUST use the same interval the chart subscribed to.
        # Default stream is 1s — without this, history lands in 1min and live
        # ticks paint 1s (chart looks frozen after a few bars).
        global _stream_interval_key, _stream_interval_sec
        if interval in _STREAM_INTERVAL_MAP and _stream_interval_key != interval:
            _stream_interval_key = interval
            _stream_interval_sec = _STREAM_INTERVAL_MAP[interval]
            with _stream_lock:
                for k in _stream_candles.keys():
                    _stream_candles[k] = None
            logger.info(f"📊 Stream interval aligned to chart subscribe: {interval}")
        
        logger.info(f"📊 Client {sid} subscribed to OHLC interval: {interval}")
        
        # Hard gate: ensure ≥ CHART_MIN_CANDLES (default 200) for underlying,
        # and enough CE/PE today bars so option charts are not live-only stubs.
        cached = _get_cached_candles(interval if interval in ('1min', '1m') else '1min')
        hydrated = False
        before_fut = len(cached.get('fut') or [])
        before_ce = len(cached.get('ce') or [])
        before_pe = len(cached.get('pe') or [])
        min_bars = _chart_min_candles()
        # Options: need a meaningful today session (or whatever QuestDB has)
        min_opt = max(20, min(60, min_bars // 4))

        def _series_has_gap(series, max_gap_min: float = 3.0) -> bool:
            """True if consecutive 1m bars jump by more than max_gap_min (chart cliff)."""
            if not series or len(series) < 3:
                return False
            prev = None
            for b in series:
                ts = (b or {}).get('timestamp') or (b or {}).get('ts')
                if ts is None:
                    continue
                try:
                    if isinstance(ts, (int, float)):
                        tsf = float(ts)
                        if tsf > 1e12:
                            tsf /= 1000.0
                        dt = datetime.utcfromtimestamp(tsf)
                    else:
                        dt = pd.to_datetime(ts, utc=True).to_pydatetime().replace(tzinfo=None)
                    if prev is not None:
                        gap_m = (dt - prev).total_seconds() / 60.0
                        if gap_m > max_gap_min:
                            return True
                    prev = dt
                except Exception:
                    continue
            return False

        try:
            gap_fut = _series_has_gap(cached.get('fut') or [])
            need_history = (
                before_fut < min_bars
                or before_ce < min_opt
                or before_pe < min_opt
                or gap_fut
            )
            if gap_fut:
                logger.warning(
                    f"📊 Chart series has time gap (fut={before_fut}) — "
                    "forcing QuestDB backfill to remove cliff"
                )
            if need_history:
                logger.info(
                    f"📊 Cache thin for {interval} "
                    f"(fut={before_fut}/{min_bars} ce={before_ce}/{min_opt} "
                    f"pe={before_pe}/{min_opt}); running ensure_chart_history_ready..."
                )
                ws = getattr(app, 'ws', None)
                if ws is not None and hasattr(ws, 'ensure_chart_history_ready'):
                    hydrated = bool(
                        await asyncio.to_thread(
                            ws.ensure_chart_history_ready, min_bars
                        )
                    )
                    # Option legs: QuestDB/Angel seed if still thin after underlying gate
                    if hasattr(ws, '_seed_thin_option_chart_legs'):
                        try:
                            await asyncio.to_thread(
                                ws._seed_thin_option_chart_legs, 120, min_opt
                            )
                            hydrated = True
                        except Exception as opt_err:
                            logger.warning(f"Option chart leg seed failed: {opt_err}")
                else:
                    hydrated = bool(
                        await asyncio.to_thread(
                            _hydrate_ohlc_cache_from_questdb, '1min', max(300, min_bars + 60)
                        )
                    )
            cached_1m = _get_cached_candles('1min')
            after_fut = len(cached_1m.get('fut') or [])
            after_ce = len(cached_1m.get('ce') or [])
            after_pe = len(cached_1m.get('pe') or [])
            logger.info(
                f"📊 Chart history gate for {interval}: "
                f"fut {before_fut}→{after_fut} ce {before_ce}→{after_ce} "
                f"pe {before_pe}→{after_pe} (need fut>={min_bars} opt>={min_opt}, "
                f"ensured={hydrated})"
            )
            if after_fut < min_bars:
                und = _resolve_chart_underlying_type(getattr(app, 'ws', None) or object())
                logger.error(
                    f"❌ Chart still thin after history gate "
                    f"(fut={after_fut} < {min_bars}, underlying type={und}). "
                    f"Session started with incomplete chart history."
                )
        except Exception as hydrate_err:
            logger.error(f"OHLC cache hydrate / history gate failed: {hydrate_err}")
            cached_1m = _get_cached_candles('1min')
        # Prefer the subscribed interval when higher TFs were resampled from 1m
        req_iv = interval if interval in _ohlc_cache else '1min'
        cached = _get_cached_candles(req_iv)
        if not (cached.get('fut') or cached.get('spot')):
            cached = _get_cached_candles('1min')
            req_iv = '1min'

        def _enrich_indicator_records(records):
            """Attach EMA/MACD/VWAP so the chart paints before client-side warm-up."""
            if not records:
                return []
            try:
                df = pd.DataFrame(records)
                if df.empty:
                    return records
                df = add_indicators_to_ohlc(df)
                # JSON-safe: NaN → None — keep enough for ≥1 session on 1m
                return json.loads(df.tail(1500).to_json(orient='records', date_format='iso'))
            except Exception as enrich_err:
                logger.debug(f"OHLC indicator enrich skipped: {enrich_err}")
                return records

        cached['fut'] = _enrich_indicator_records(cached.get('fut', []))
        cached['ce'] = _enrich_indicator_records(cached.get('ce', []))
        cached['pe'] = _enrich_indicator_records(cached.get('pe', []))
        cached['spot'] = _enrich_indicator_records(cached.get('spot', []))

        payload = {
            'interval': req_iv,
            'fut': cached.get('fut', []),
            'ce': cached.get('ce', []),
            'pe': cached.get('pe', []),
            'spot': cached.get('spot', []),
            'count': {
                'fut': len(cached.get('fut', [])),
                'ce': len(cached.get('ce', [])),
                'pe': len(cached.get('pe', [])),
            }
        }

        # Send initial candles to the subscriber
        await sio.emit('initial_candles', payload, room=sid)
        logger.info(
            f"📊 Sent initial_candles to {sid}: "
            f"FUT={payload['count']['fut']}, CE={payload['count']['ce']}, "
            f"PE={payload['count']['pe']} (hydrated={hydrated})"
        )

        # If we just filled a thin cache, push the richer history to peers on same interval
        richer = (
            payload['count']['fut'] > before_fut
            or payload['count']['ce'] > before_ce
            or payload['count']['pe'] > before_pe
        )
        if hydrated and richer:
            with _subscribers_lock:
                peers = [
                    peer for peer, iv in _ohlc_subscribers.items()
                    if iv == interval and peer != sid
                ]
            for peer in peers:
                try:
                    await sio.emit('initial_candles', payload, room=peer)
                except Exception:
                    pass        
    except Exception as e:
        logger.error(f"Error in subscribe_ohlc: {e}")
        await sio.emit('error', {'message': str(e)}, room=sid)

@sio.event
async def unsubscribe_ohlc(sid, data):
    """Unsubscribe from OHLC updates"""
    try:
        with _subscribers_lock:
            if sid in _ohlc_subscribers:
                interval = _ohlc_subscribers.pop(sid)
                logger.info(f"📊 Client {sid} unsubscribed from OHLC interval: {interval}")
    except Exception as e:
        logger.debug(f"Error in unsubscribe_ohlc: {e}")

@sio.event
async def ping(sid, data):
    """Handle ping for connection health check"""
    await sio.emit('pong', {'timestamp': time.time()}, room=sid)

# Initialize global paper trader for API + strategies
try:
    paper_balance = float(os.getenv('PAPER_TRADE_START_BALANCE', '500000'))
except ValueError:
    paper_balance = 500000.0

app.paper_trader = PaperTrader(initial_balance=paper_balance, sio=sio)
logger.info(f"✅ Paper trader initialized with balance ₹{paper_balance:,.2f}")

# 🚀 Initialize profit bias from Postgres strategy_settings (default OFF)
# Also ensures app_config exists so Settings toggles persist on VPS.
app.profit_bias_enabled = False
try:
    from src.core.app_config_store import load_strategy_settings
    _pb_settings = load_strategy_settings(seed_if_missing=True)
    app.profit_bias_enabled = bool(_pb_settings.get('profit_bias_enabled', False))
    logger.info(
        f"✅ Profit bias filter: {'ENABLED' if app.profit_bias_enabled else 'DISABLED'} (from DB)"
    )
except Exception as _pb_err:
    logger.warning(f"Profit bias load from DB failed (default OFF): {_pb_err}")
    app.profit_bias_enabled = False

# 🚀 Initialize signal journey tracker
from src.core.signal_journey_tracker import init_tracker
app.signal_tracker = init_tracker(max_history=500)
logger.info("✅ Signal journey tracker initialized (max_history=500)")

# Serve frontend dist for logo and other assets when accessing backend directly
BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIST = BASE_DIR.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend_assets")
    
    # Serve logo directly
    @app.get("/QA_Logo_PNG.png")
    async def serve_logo():
        logo_path = FRONTEND_DIST / "QA_Logo_PNG.png"
        if logo_path.exists():
            return FileResponse(logo_path)
        return JSONResponse({"error": "Logo not found"}, status_code=404)

# 🚀 Register API routers (modular endpoints)
app.include_router(auth.router)
app.include_router(brokers.router)
app.include_router(paper_trading.router)
app.include_router(lifecycle_audit.router)
app.include_router(system.router)
app.include_router(session.router)
app.include_router(admin.router)  # Admin dashboard for user session management

# Register health check router (legacy endpoints)
from src.api.routes_health import router as health_router
app.include_router(health_router)

# Register monitoring router (Prometheus metrics + enhanced health checks)
try:
    from src.api.routes.monitoring import router as monitoring_router
    app.include_router(monitoring_router, tags=["Monitoring"])
    logger.info("✅ Monitoring router registered: /metrics, /api/v2/health")
except ImportError as e:
    logger.warning(f"⚠️ Monitoring router not available: {e}")

# 🚀 NEW: Register extracted route modules
from src.api.routes import strategy, ohlc, signals as signals_routes
app.include_router(strategy.router, tags=["Strategy"])
app.include_router(ohlc.router, tags=["OHLC Data"])
app.include_router(signals_routes.router, tags=["Signals"])

# 🚀 NEW: Register analytics router (ML insights, trade analytics, historical data)
from src.api.routes_analytics import router as analytics_router
app.include_router(analytics_router, tags=["Analytics"])

# 🐛 ERROR LOG VIEWER: Admin routes for viewing application errors
app.include_router(error_logs.router, tags=["Admin - Error Logs"])

# 📊 OPERATIONS DASHBOARD: System health, trading metrics, and analytics
app.include_router(ops_dashboard.router, tags=["Operations Dashboard"])

# ⚙️ STRATEGY CONFIG: PostgreSQL-based config management with history
try:
    from src.api.routes.strategy_config import router as strategy_config_router
    app.include_router(strategy_config_router, tags=["Strategy Config"])
    logger.info("✅ Strategy Config router registered: /api/config/*")
except ImportError as e:
    logger.warning(f"⚠️ Strategy Config router not available: {e}")

# 🔍 ERROR TRACKER: QuantAlgo's custom Sentry-like error tracking
try:
    from src.api.routes.error_tracker import router as error_tracker_router
    app.include_router(error_tracker_router, tags=["Error Tracker"])
    logger.info("✅ Error Tracker router registered: /api/errors/*")
except ImportError as e:
    logger.warning(f"⚠️ Error Tracker router not available: {e}")

try:
    from src.core.order_lifecycle_audit import ensure_lifecycle_table
    ensure_lifecycle_table()
except Exception as _life_err:
    logger.warning(f"order_lifecycle_events ensure skipped: {_life_err}")

logger.info("✅ API routers registered: auth, brokers, paper_trading, system, session, admin, health, monitoring, strategy, ohlc, signals, analytics, error_logs, ops_dashboard, error_tracker, config, lifecycle")

# Centralised signal monitor keeps the latest CE/PE diagnostics lightweight
signal_monitor = SignalMonitor(emit_socketio=False)
app.signal_monitor = signal_monitor
# NOTE: /api/signals/monitor route moved to src/api/routes/signals.py


# 🐛 SETUP ERROR LOG HANDLER: Store errors in Redis for admin UI
try:
    from src.core.error_log_handler import setup_error_logging
    import redis as redis_lib
    
    # Create Redis client for error logging
    redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    redis_client = redis_lib.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2)
    
    # Store Redis client on app for access in routes
    app.redis_client = redis_client
    
    # Setup error handler (captures ERROR and CRITICAL logs)
    error_handler = setup_error_logging(redis_client, max_errors=500)
    if error_handler:
        logger.info("✅ Error log handler initialized - errors will be stored for admin viewing")
    else:
        logger.warning("⚠️ Error log handler not available - logs will not be stored")
except Exception as e:
    logger.warning(f"⚠️ Failed to setup error log handler: {e}")
    app.redis_client = None


def _build_system_health_snapshot():
    """Get system health status for monitoring dashboard."""
    import psutil
    import redis as redis_lib

    health = {
        'timestamp': datetime.now().isoformat(),
        'components': {},
        'metrics': {}
    }

    # Check if live trading is enabled
    is_live_trading = False
    if hasattr(app, 'ws') and app.ws:
        if hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            is_live_trading = getattr(app.ws.live_engine, 'is_live_trading', False)

    health['components']['trading_engine'] = {
        'status': 'operational' if hasattr(app, 'ws') and app.ws else 'down',
        'live_trading': is_live_trading
    }

    # Add separate live_trading component for frontend health display
    live_status = 'operational' if is_live_trading else 'down'
    health['components']['live_trading'] = {
        'status': live_status
    }
    logger.info(f"🏥 Health: live_trading={live_status}, is_live={is_live_trading}")

    ws_active = False
    if hasattr(app, 'ws') and app.ws:
        # Prefer real connection flags — object existence alone is not "operational"
        ws_active = bool(getattr(app.ws, 'ws_connected', False))

    health['components']['websocket'] = {
        'status': 'operational' if ws_active else 'down'
    }

    health['components']['market_data'] = {
        'status': 'operational' if ws_active else 'down'
    }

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
        health['components']['postgresql'] = {'status': 'down'}

    try:
        import requests
        questdb_host = os.getenv('QUESTDB_HTTP_HOST', 'localhost')
        questdb_port = os.getenv('QUESTDB_HTTP_PORT', '9000')
        if str(questdb_host).startswith('http://') or str(questdb_host).startswith('https://'):
            questdb_base = str(questdb_host).rstrip('/')
        else:
            questdb_base = f"http://{questdb_host}:{questdb_port}"
        resp = requests.get(f"{questdb_base}/exec?query=SELECT%201", timeout=2)
        health['components']['questdb'] = {'status': 'operational' if resp.ok else 'down'}
    except Exception:
        health['components']['questdb'] = {'status': 'down'}

    try:
        redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        r = redis_lib.Redis.from_url(redis_url, decode_responses=True, socket_connect_timeout=0.5)
        r.ping()
        health['components']['redis'] = {'status': 'operational'}
    except Exception as exc:
        logger.warning(f"Redis health check failed: {exc}")
        health['components']['redis'] = {'status': 'down'}

    ticks_processed = 0
    ticks_per_sec = 0.0

    try:
        if REDIS_LIB_AVAILABLE:
            r = redis_lib.Redis(
                host=os.getenv('REDIS_HOST', 'localhost'),
                port=int(os.getenv('REDIS_PORT', '6379')),
                decode_responses=True,
                socket_connect_timeout=0.5
            )

            active_stream = 'tick_stream'
            stream_exists = r.exists(active_stream)
            logger.info(f"🔍 Health check: tick_stream exists={stream_exists}")

            if stream_exists:
                current_ticks = r.xlen(active_stream)
                ticks_processed = int(current_ticks)
                logger.info(f"🔍 Health check: tick_stream length={current_ticks}")

                now_ts = time.time()
                last_len = getattr(app, '_health_last_stream_len', None)
                last_time = getattr(app, '_health_last_time_stream', None)
                if last_len is not None and last_time is not None:
                    dt = now_ts - float(last_time)
                    if dt > 0:
                        dlen = int(current_ticks) - int(last_len)
                        ticks_per_sec = round(max(0.0, dlen / dt), 2)
                        logger.info(f"🔍 Health check: TPS={ticks_per_sec} (delta={dlen} over {dt:.1f}s)")
                app._health_last_stream_len = int(current_ticks)
                app._health_last_time_stream = now_ts
            else:
                logger.warning("⚠️ Health check: tick_stream does NOT exist in Redis!")
    except Exception as e:
        logger.warning(f"Error reading Redis tick stream: {e}")

    health['metrics']['ticks_processed'] = ticks_processed
    health['metrics']['ticks_per_second'] = ticks_per_sec

    try:
        health['metrics']['cpu_percent'] = psutil.cpu_percent(interval=0.1)
        health['metrics']['memory_percent'] = psutil.virtual_memory().percent
    except Exception as exc:
        logger.debug(f"psutil metrics unavailable: {exc}")

    if hasattr(app, 'ws') and hasattr(app.ws, 'avg_latency_ms'):
        health['metrics']['latency_ms'] = round(getattr(app.ws, 'avg_latency_ms', 0), 2)
    else:
        health['metrics']['latency_ms'] = 0

    return health


_system_health_cache = {'ts': 0.0, 'data': None}
_system_health_cache_lock = threading.Lock()
_SYSTEM_HEALTH_CACHE_TTL = 5.0


@app.get('/api/system_health')
def api_system_health():
    """Get system health status for monitoring dashboard (cached for 5s)."""
    try:
        now = time.time()
        with _system_health_cache_lock:
            if _system_health_cache['data'] is not None and (now - _system_health_cache['ts']) < _SYSTEM_HEALTH_CACHE_TTL:
                return JSONResponse(content=_system_health_cache['data'])
        snapshot = _build_system_health_snapshot()
        with _system_health_cache_lock:
            _system_health_cache['data'] = snapshot
            _system_health_cache['ts'] = time.time()
        return JSONResponse(content=snapshot)
    except Exception as e:
        logger.error(f"Error getting system health: {e}", exc_info=True)
        return JSONResponse(
            content={
                'error': str(e),
                'status': 'error'
            },
            status_code=500
        )


def _read_today_paper_log_stats() -> dict:
    """Compute today's realized paper-trade stats from backend/logs/paper-orders-YYYYMMDD.jsonl."""
    from pathlib import Path
    log_path = Path(__file__).parent / 'logs' / f"paper-orders-{datetime.now().strftime('%Y%m%d')}.jsonl"
    pnls = []
    if log_path.exists():
        try:
            with open(log_path, 'r', encoding='utf-8', errors='ignore') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    if str(rec.get('side', '')).upper() == 'SELL':
                        val = rec.get('net_pnl', rec.get('pnl'))
                        if val is not None:
                            pnls.append(float(val))
        except Exception as exc:
            logger.debug(f"Could not read paper log stats: {exc}")
    total = len(pnls)
    wins = sum(1 for p in pnls if p > 0)
    total_pnl = round(sum(pnls), 2)
    return {
        'trades_today': total,
        'win_rate': round((wins / total * 100.0), 1) if total > 0 else 0.0,
        'pnl_today': total_pnl,
        'best_trade': round(max(pnls), 2) if pnls else 0.0,
        'worst_trade': round(min(pnls), 2) if pnls else 0.0,
        'avg_trade_pnl': round(total_pnl / total, 2) if total > 0 else 0.0,
    }


@app.get('/api/health/trading-stats')
def api_trading_stats():
    """Get trading performance metrics for System Health dashboard (single source: paper log in paper mode)."""
    try:
        ws = getattr(app, 'ws', None)
        is_live = bool(ws and getattr(ws, 'live_engine', None) and getattr(ws.live_engine, 'is_live_trading', False))

        stats = {
            'trades_today': 0,
            'win_rate': 0.0,
            'pnl_today': 0.0,
            'signals_total': 0,
            'signals_accepted': 0,
            'signals_rejected': 0,
            'best_trade': 0.0,
            'worst_trade': 0.0,
            'avg_trade_pnl': 0.0,
        }

        if not is_live:
            stats.update(_read_today_paper_log_stats())
        elif ws and hasattr(ws, 'live_engine') and ws.live_engine:
            gt = getattr(ws.live_engine, 'global_trader', None)
            if gt:
                trades_count = getattr(gt, 'total_trades_today', getattr(gt, 'trades_today', 0))
                wins = getattr(gt, 'winning_trades', 0)
                stats['trades_today'] = trades_count
                stats['pnl_today'] = round(float(getattr(gt, 'daily_pnl', 0.0)), 2)
                if trades_count > 0:
                    stats['win_rate'] = round((wins / trades_count * 100.0), 1)

        # Aggregate CE/PE strategy signal stats (there is no single ws.strategy)
        if ws:
            total = accepted = rejected = 0
            for name in ('strategy_ce', 'strategy_pe'):
                strat = getattr(ws, name, None)
                sig = getattr(strat, 'signal_stats', None) if strat else None
                if isinstance(sig, dict):
                    total += int(sig.get('total', 0) or 0)
                    accepted += int(sig.get('accepted', 0) or 0)
                    rejected += int(sig.get('rejected', 0) or 0)
            stats['signals_total'] = total
            stats['signals_accepted'] = accepted
            stats['signals_rejected'] = rejected

        return JSONResponse(content={'success': True, 'stats': stats})
    except Exception as e:
        logger.error(f"Error getting trading stats: {e}", exc_info=True)
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)


@app.get('/api/health/api-limits')
def api_rate_limits():
    """Get API rate limit monitoring for Angel One"""
    try:
        import psutil
        
        limits = {
            'angel_api': {
                'calls_per_second': 0,
                'calls_today': 0,
                'daily_limit': 100000,
                'percentage_used': 0.0,
                'throttled_requests': 0,
            },
            'websocket': {
                'messages_per_second': 0,
                'reconnections_today': 0,
                'last_disconnect': None,
            },
            'disk_usage': {
                'total_gb': 0,
                'used_gb': 0,
                'free_gb': 0,
                'percentage': 0.0,
            }
        }
        
        # Get disk usage
        try:
            disk = psutil.disk_usage('/')
            limits['disk_usage'] = {
                'total_gb': round(disk.total / (1024**3), 2),
                'used_gb': round(disk.used / (1024**3), 2),
                'free_gb': round(disk.free / (1024**3), 2),
                'percentage': round(disk.percent, 1),
            }
        except Exception as e:
            logger.debug(f"Could not get disk usage: {e}")
        
        # Get WebSocket stats
        ws = getattr(app, 'ws', None)
        if ws:
            if hasattr(ws, 'tick_count'):
                limits['websocket']['messages_per_second'] = getattr(ws, 'ticks_per_second', 0)
            if hasattr(ws, 'reconnection_count'):
                limits['websocket']['reconnections_today'] = ws.reconnection_count
        
        return JSONResponse(content={'success': True, 'limits': limits})
    except Exception as e:
        logger.error(f"Error getting API limits: {e}", exc_info=True)
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)


@app.get('/api/health/alerts')
def api_health_alerts():
    """Get system health alerts and errors"""
    try:
        import os
        from pathlib import Path
        
        alerts = {
            'errors_last_hour': 0,
            'errors_last_24h': 0,
            'critical_errors': 0,
            'warnings': [],
            'info': [],
        }
        
        # Read recent errors from log file
        try:
            log_file = Path(__file__).parent / 'logs' / 'mcx.log'
            if log_file.exists():
                from datetime import datetime, timedelta
                now = datetime.now()
                one_hour_ago = now - timedelta(hours=1)
                one_day_ago = now - timedelta(hours=24)
                
                with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()[-1000:]  # Last 1000 lines
                    
                for line in lines:
                    if 'ERROR' in line or 'CRITICAL' in line:
                        # Simple timestamp parsing
                        try:
                            timestamp_str = line.split('|')[0].strip() if '|' in line else line[:23]
                            # Count errors (simplified - in production, parse timestamps properly)
                            if 'CRITICAL' in line:
                                alerts['critical_errors'] += 1
                            if 'ERROR' in line:
                                alerts['errors_last_24h'] += 1
                        except:
                            pass
        except Exception as e:
            logger.debug(f"Could not read log file: {e}")
        
        # Check WebSocket connection status
        ws = getattr(app, 'ws', None)
        if ws:
            if hasattr(ws, 'reconnection_count') and ws.reconnection_count > 0:
                alerts['warnings'].append({
                    'severity': 'warning',
                    'message': f'WebSocket reconnected {ws.reconnection_count} time(s) today'
                })
        
        # Check circuit breaker status
        if ws and hasattr(ws, 'live_engine') and ws.live_engine:
            gt = ws.live_engine.global_trader
            if gt:
                cb_status = gt.get_circuit_breaker_status()
                if cb_status.get('active'):
                    alerts['warnings'].append({
                        'severity': 'critical',
                        'message': f'Circuit Breaker Active - {cb_status.get("remaining_seconds", 0)}s remaining'
                    })
        
        # Add info messages
        if alerts['errors_last_24h'] == 0:
            alerts['info'].append({
                'severity': 'success',
                'message': 'No errors in last 24 hours'
            })
        
        return JSONResponse(content={'success': True, 'alerts': alerts})
    except Exception as e:
        logger.error(f"Error getting health alerts: {e}", exc_info=True)
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)


def _transform_option_snapshot_to_df(snapshot: dict) -> pd.DataFrame | None:
    """Convert option-chain worker snapshot rows into analyzer-ready DataFrame."""
    try:
        rows = snapshot.get('rows') or []
        expiry_str = snapshot.get('expiry')
        if not rows or not expiry_str:
            return None

        try:
            expiry_dt = datetime.strptime(str(expiry_str), '%d%b%Y').date()
        except Exception:
            expiry_dt = datetime.now().date()

        records = []
        for row in rows:
            strike_raw = row.get('Strike') or row.get('strike')
            if strike_raw is None:
                continue
            try:
                strike_val = float(strike_raw)
            except Exception:
                continue

            ce_ltp = row.get('CE LTP') or row.get('CE_LTP') or row.get('CE Ltp')
            ce_oi = row.get('CE OI') or row.get('CE_OI') or row.get('CE Oi')
            pe_ltp = row.get('PE LTP') or row.get('PE_LTP') or row.get('PE Ltp')
            pe_oi = row.get('PE OI') or row.get('PE_OI') or row.get('PE Oi')

            def append_leg(opt_type: str, ltp_val, oi_val):
                try:
                    price = float(ltp_val)
                except (TypeError, ValueError):
                    price = 0.0
                try:
                    oi_number = int(oi_val)
                except (TypeError, ValueError):
                    oi_number = 0
                records.append({
                    'strike': strike_val,
                    'ltp': price,
                    'type': opt_type,
                    'expiry': expiry_dt,
                    'oi': oi_number
                })

            append_leg('CE', ce_ltp, ce_oi)
            append_leg('PE', pe_ltp, pe_oi)

        if not records:
            return None

        df = pd.DataFrame(records)
        return df[df['ltp'] > 0].reset_index(drop=True)
    except Exception as exc:
        logger.debug(f"Option snapshot transform failed: {exc}")
        return None


def _start_profit_report_monitor():
    """Start unified background thread that enriches SignalMonitor & frontend with profit analytics."""
    _ensure_profit_monitor_running(app)


def _stop_profit_report_monitor():
    """Stop unified profit monitor thread cleanly."""
    _stop_profit_analytics_monitor()


# === Optional File Watcher (only when start_watcher module is installed and dedicated dir is configured) ===
if start_watcher:
    try:
        watcher_path = os.getenv('WATCH_PATH', '').strip()
        if watcher_path and os.path.isdir(watcher_path):
            abs_watch = os.path.abspath(watcher_path)
            has_repo_markers = os.path.isdir(os.path.join(abs_watch, 'node_modules')) or os.path.isdir(
                os.path.join(abs_watch, '.git')
            )
            if has_repo_markers:
                logger.info(
                    f"⏭️ Skipping recursive file watcher on repo root ({abs_watch}); set WATCH_PATH to a dedicated folder if needed"
                )
            else:
                _nm_instance = NotificationManager()
                start_watcher(path=abs_watch, notifier=_nm_instance, socketio=sio, recursive=True)
                logger.info(f"📂 Watchdog started on {abs_watch}")
    except Exception as e:
        logger.error(f"Failed to start file watcher: {e}")

# Initialize WebSocket immediately after FastAPI app creation
logger.info(f"🟢 Socket.IO AsyncServer initialized with async mode")
# This ensures app.ws is always available for all API endpoints
def initialize_websocket():
    """Initialize WebSocket connection"""
    try:
        if hasattr(app, 'ws') and getattr(app, 'ws', None):
            logger.info("🔁 WebSocket already initialized; skipping duplicate start")
            return app.ws
        logger.info("🔌 Initializing WebSocket connection...")
        
        # 📥 DAILY INSTRUMENT UPDATE - Critical for live trading
        logger.info("📥 Ensuring daily instrument data is current...")
        if ensure_instruments_updated():
            logger.info("✅ Instrument data verified and ready for trading")
        else:
            logger.warning("⚠️ Instrument data update failed - continuing with existing data")
        
        ws = CrudeATMWebSocket(app, signal_monitor, sio, API_KEY, CLIENT_CODE, PASSWORD, TOTP_SECRET)
        app.ws = ws
        
        # 🔮 Wire data_manager to paper_trader for ML training data collection
        if hasattr(ws, 'data_manager') and hasattr(app, 'paper_trader'):
            from src.trading.paper_trader import set_data_manager
            set_data_manager(ws.data_manager)
            logger.info("🔮 Data manager wired to paper_trader for ML data collection")
        
        # Start WebSocket in background thread
        def start_websocket():
            try:
                ws.start()
                logger.info("✅ WebSocket started successfully")
            except Exception as e:
                logger.error(f"❌ WebSocket startup error: {e}")
                logger.error(traceback.format_exc())
        
        ws_thread = threading.Thread(target=start_websocket, daemon=True)
        ws_thread.start()
        
        # Wait a moment for connection to establish
        time.sleep(2)
        return ws
    except Exception as e:
        logger.error(f"Failed to initialize WebSocket: {e}")
        logger.error(traceback.format_exc())
        return None


def initialize_websocket_for_session(symbol_manager):
    """
    Initialize WebSocket connection for a specific instrument session.
    
    This is called by /api/session/start to start trading with a selected instrument.
    
    Args:
        symbol_manager: SolidSymbolManager instance with instrument config
        
    Returns:
        CrudeATMWebSocket instance or None on failure
    """
    try:
        # Stop any existing WebSocket THOROUGHLY to avoid 429 rate limits
        if hasattr(app, 'ws') and getattr(app, 'ws', None):
            logger.info("🔄 Stopping existing WebSocket before starting new session")
            try:
                # Fence zombie ticks BEFORE close — prevents cross-instrument paper marks
                setattr(app.ws, '_session_alive', False)
                if hasattr(app.ws, '_clear_strategy_trade_state'):
                    app.ws._clear_strategy_trade_state(reason='instrument_switch')
                # Use cleanup method to properly close and wait for rate limits
                if hasattr(app.ws, 'cleanup_before_connect'):
                    app.ws.cleanup_before_connect()
                else:
                    app.ws.close()
                    time.sleep(3)  # Wait for Angel One to release connection slot
            except Exception as e:
                logger.warning(f"Error closing existing WebSocket: {e}")
            app.ws = None
            # Extra wait to ensure Angel One releases the connection
            logger.info("⏳ Waiting for Angel One to release connection slot...")
            time.sleep(2)

        # Drop prior-instrument FUT candles/gate so bias cannot leak across sessions
        try:
            reset_fut_direction_gate(
                reason=f"instrument_switch:{getattr(symbol_manager, 'instrument_name', '?')}"
            )
        except Exception as e:
            logger.warning(f"FUT gate reset on instrument switch failed: {e}")

        # Drop NIFTY (etc.) stream OHLC so Subscribe initial_candles is CRUDE-only
        try:
            _clear_stream_ohlc_caches(
                reason=f"instrument_switch:{getattr(symbol_manager, 'instrument_name', '?')}"
            )
        except Exception as e:
            logger.warning(f"Stream OHLC clear on instrument switch failed: {e}")
        
        logger.info(f"🔌 Initializing WebSocket for {symbol_manager.instrument_name} on {symbol_manager.exchange}")
        
        # 📥 DAILY INSTRUMENT UPDATE - Critical for live trading
        logger.info("📥 Ensuring daily instrument data is current...")
        if ensure_instruments_updated():
            logger.info("✅ Instrument data verified and ready for trading")
        else:
            logger.warning("⚠️ Instrument data update failed - continuing with existing data")
        
        # Create WebSocket instance
        ws = CrudeATMWebSocket(app, signal_monitor, sio, API_KEY, CLIENT_CODE, PASSWORD, TOTP_SECRET)
        
        # Use the set_symbol_manager method to configure for this instrument
        ws.set_symbol_manager(symbol_manager)
        
        app.ws = ws
        
        # 🔮 Wire data_manager to paper_trader for ML training data collection
        if hasattr(ws, 'data_manager') and hasattr(app, 'paper_trader'):
            from src.trading.paper_trader import set_data_manager
            set_data_manager(ws.data_manager)
            logger.info("🔮 Data manager wired to paper_trader for ML data collection")
        
        # Start WebSocket in background thread
        def start_websocket():
            try:
                success = ws.start()
                if success:
                    logger.info(f"✅ WebSocket started for {symbol_manager.instrument_name}")
                else:
                    logger.warning(f"⚠️ WebSocket connection pending/failed for {symbol_manager.instrument_name} - will auto-reconnect")
            except Exception as e:
                logger.error(f"❌ WebSocket startup error: {e}")
                logger.error(traceback.format_exc())
        
        ws_thread = threading.Thread(target=start_websocket, daemon=True, name=f"WS-{symbol_manager.instrument_name}")
        ws_thread.start()
        
        # Wait a moment for connection to establish
        time.sleep(2)

        # Option-chain subscribe is owned by Phase 2 step 3 only
        # (_phase2_history_then_subscribe). Starting OC here raced Angel
        # getCandleData and caused "exceeding access rate" → empty CE/PE history.
        logger.info(
            f"📡 WS started for {symbol_manager.instrument_name} — "
            f"OC subscribe deferred until ATM history → CE/PE live"
        )
        
        return ws
        
    except Exception as e:
        logger.error(f"Failed to initialize WebSocket for session: {e}")
        logger.error(traceback.format_exc())
        return None


def stop_websocket_session():
    """
    Stop the current WebSocket session.
    
    This is called by /api/session/stop to end the trading session.
    """
    try:
        if hasattr(app, 'ws') and getattr(app, 'ws', None):
            instrument = getattr(app.ws, 'instrument_name', 'unknown')
            logger.info(f"🛑 Stopping WebSocket session for {instrument}")
            # Fence zombie ticks immediately (before close returns)
            try:
                setattr(app.ws, '_session_alive', False)
            except Exception:
                pass
            # Drop stale strategy OPEN so next launch is not stuck on "position already open"
            try:
                if hasattr(app.ws, '_clear_strategy_trade_state'):
                    app.ws._clear_strategy_trade_state(reason='session_stop')
            except Exception as clear_err:
                logger.warning(f"Strategy trade_state clear on stop failed: {clear_err}")
            try:
                app.ws.close()
            except Exception as e:
                logger.warning(f"Error closing WebSocket: {e}")
            app.ws = None
            try:
                _clear_stream_ohlc_caches(reason=f"session_stop:{instrument}")
            except Exception as cache_err:
                logger.warning(f"Stream OHLC clear on stop failed: {cache_err}")
            logger.info("✅ WebSocket session stopped")
            return True
        else:
            logger.info("No active WebSocket to stop")
            return True
    except Exception as e:
        logger.error(f"Error stopping WebSocket session: {e}")
        return False


def shutdown_trading_on_auth_logout(reason: str = 'auth_logout') -> dict:
    """
    Tear down the live trading WebSocket when the user signs out.

    Auth logout used to only end the login cookie — NIFTY/CRUDE WS kept ticking,
    which caused cross-instrument paper STOP_LOSS after re-login + new instrument.
    Always force-stop; square-off paper if we can.
    """
    result = {'ws_stopped': False, 'session_cleared': False, 'squared_off': False, 'reason': reason}
    try:
        # Best-effort paper square-off so we don't leave orphan marks
        try:
            if _paper_trader_active() and getattr(app, 'paper_trader', None):
                positions = dict(getattr(app.paper_trader, 'positions', {}) or {})
                if positions:
                    logger.warning(
                        f"🛑 {reason}: squaring {len(positions)} paper position(s) before WS stop"
                    )
                    for sym, pos in list(positions.items()):
                        try:
                            px = float(pos.get('current_price') or pos.get('avg_price') or 0)
                            qty = int(pos.get('qty') or 0)
                            if qty > 0 and px > 0:
                                app.paper_trader.execute_signal(
                                    'SELL', sym, px, qty, reason=f'AUTH_LOGOUT_{reason.upper()}'
                                )
                                result['squared_off'] = True
                        except Exception as sell_err:
                            logger.warning(f"Paper square-off failed for {sym}: {sell_err}")
        except Exception as sq_err:
            logger.warning(f"{reason}: paper square-off skipped: {sq_err}")

        result['ws_stopped'] = bool(stop_websocket_session())

        try:
            from src.core.session_manager import session_manager
            sess = getattr(session_manager, '_current_session', None)
            if isinstance(sess, dict):
                sess['active'] = False
                sess['started_at'] = None
            result['session_cleared'] = True
        except Exception as sm_err:
            logger.debug(f"{reason}: session_manager clear skipped: {sm_err}")

        try:
            from src.api.routes.session import _stop_option_chain_worker, set_session_state
            _stop_option_chain_worker()
            set_session_state(active=False)
        except Exception:
            pass

        logger.info(f"✅ Trading teardown on {reason}: {result}")
    except Exception as e:
        logger.error(f"shutdown_trading_on_auth_logout failed: {e}")
    return result

def _setup_websocket_callbacks():
    """Setup CrudeATMWebSocket callbacks for mcx.py integration functions."""
    global _gate_meta, paper_trade_stats, paper_trade_positions, paper_trade_lock
    CrudeATMWebSocket.set_callbacks(
        execute_paper_trade=execute_paper_trade_signal,
        update_stream_ohlc=_update_stream_ohlc,
        process_fut_tick=_process_fut_tick_for_gate,
        gate_meta=_gate_meta,
        paper_trade_stats=paper_trade_stats,
        paper_trade_positions=paper_trade_positions,
        paper_trade_lock=paper_trade_lock,
        resolve_token=resolve_token,
        get_crude_atm_strike=get_crude_atm_strike,
        add_indicators_to_ohlc=add_indicators_to_ohlc,
        get_mcx_instruments_from_db=get_mcx_instruments_from_db,
        get_instruments_by_exchange=get_instruments_by_exchange,  # New: Multi-exchange support
        update_paper_trade_positions=update_paper_trade_positions
    )
    logger.info("✅ CrudeATMWebSocket callbacks configured")

# Startup/shutdown hooks ensure background services start once per process

@app.on_event('startup')
async def on_startup() -> None:
    logger.info("🚦 FastAPI startup: initializing background services")
    # Route thread-originated Socket.IO emits onto this server loop (non-blocking, no cross-loop writes)
    try:
        from src.utils.websocket_helpers import bind_emit_loop
        bind_emit_loop(asyncio.get_running_loop())
    except Exception as _bind_err:
        logger.warning(f"⚠️ Could not bind socket emit loop: {_bind_err}")

    # Silence Windows Proactor ConnectionResetError (10054) from abrupt client disconnects
    try:
        from src.core.asyncio_noise import install_asyncio_silence
        install_asyncio_silence(asyncio.get_running_loop())
    except Exception as _noise_err:
        logger.warning(f"⚠️ Could not install asyncio noise handler: {_noise_err}")
    
    # Strategy config SSOT: ensure tables + seed/backfill (incl. entry_quality)
    try:
        from src.core.strategy_config_manager import config_manager
        if config_manager.ensure_ready(seed=True):
            _eq = config_manager.get_category('entry_quality', use_cache=False) or {}
            logger.info(
                f"✅ strategy_config ready (entry_quality enabled={_eq.get('enabled')}, "
                f"keys={len(_eq)})"
            )
        else:
            logger.warning("⚠️ strategy_config ensure/seed incomplete — JSON fallback may apply")
    except Exception as _sc_err:
        logger.warning(f"⚠️ strategy_config ensure on startup failed: {_sc_err}")

    # 🔥 EPHEMERAL ARCHITECTURE: Clear ALL operational state on restart
    # Philosophy: Backend restart = Everything starts fresh
    # - Clear trading session (user must explicitly restart)
    # - Clear live data cache (prevents stale price bugs)
    # - Clear option chain cache (prevents wrong ATM selection)
    # - Keep auth sessions intact (login tokens)
    session_manager.clear_on_startup()
    
    # 📡 Notify all connected frontends about backend restart
    # This triggers frontend to clear caches and show restart message
    try:
        await sio.emit('backend_restarted', {
            'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat(),
            'message': 'Backend restarted - all trading sessions cleared',
            'action': 'clear_cache_and_restart_session'
        })
        logger.info("📡 Broadcast backend restart notification to frontends")
    except Exception as e:
        logger.debug(f"Could not broadcast restart (no clients connected): {e}")
    
    _start_profit_report_monitor()
    _ensure_profit_monitor_running(app)
    _setup_websocket_callbacks()  # Setup callbacks before WebSocket init
    
    # 🚀 DYNAMIC INSTRUMENT SELECTION: WebSocket now starts via /api/session/start
    # Position reconciliation runs deterministically inside CrudeATMWebSocket.login()
    # whenever the user starts a session (no blind 30s timeout race on Welcome page).
    logger.info("⏳ WebSocket not auto-started. User must select instrument from Welcome page.")
    if getattr(app, 'ws', None) and getattr(app.ws, 'broker', None) and getattr(app.ws, 'live_engine', None):
        try:
            app.ws.live_engine.global_trader.sync_with_broker(app.ws.broker)
        except Exception as e:
            logger.warning(f"⚠️ Startup position reconciliation error: {e}")
    else:
        logger.info("🔄 Broker position reconciliation armed (runs automatically on /api/session/start)")
    
    # 🚀 RELAY: Start background task to relay option chain updates from NSE server
    # NSE server (port 8081) publishes to Redis pub/sub, we relay to frontend via SocketIO
    _start_option_chain_relay()
    
    # 🕐 SCHEDULER: Start automated scheduled operations (v9.3)
    try:
        from src.services.scheduler import get_scheduler
        scheduler = get_scheduler()
        scheduler.set_app_reference(app)
        scheduler.start()
        logger.info("🕐 Trading scheduler started")
    except Exception as e:
        logger.warning(f"⚠️ Failed to start scheduler: {e}")

# 🚀 RELAY: Background thread to subscribe to Redis pub/sub and relay option chain updates
_option_chain_relay_stop = threading.Event()

def _start_option_chain_relay():
    """Start background thread to relay option chain updates from NSE server to frontend."""
    def _relay_loop():
        import time
        logger.info("🔄 Starting option chain relay (NSE server → frontend)...")
        
        # Wait for Redis to be available
        redis_client = None
        for attempt in range(10):
            try:
                url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
                redis_client = redis_lib.Redis.from_url(url, decode_responses=True, socket_timeout=5)
                redis_client.ping()
                logger.info("✅ Option chain relay: Redis connected")
                break
            except Exception as e:
                logger.warning(f"⚠️ Option chain relay: Redis not ready (attempt {attempt+1}/10): {e}")
                time.sleep(2)
        
        if not redis_client:
            logger.error("❌ Option chain relay: Could not connect to Redis, relay disabled")
            return
        
        # Subscribe to option chain updates channel
        try:
            pubsub = redis_client.pubsub()
            pubsub.subscribe('option_chain_updates')
            logger.info("✅ Option chain relay: Subscribed to 'option_chain_updates' channel")
            
            while not _option_chain_relay_stop.is_set():
                try:
                    message = pubsub.get_message(timeout=1.0)
                    if message and message['type'] == 'message':
                        # Relay to frontend via SocketIO
                        data = message['data']
                        if isinstance(data, str):
                            import json
                            chain_data = json.loads(data)
                            # Never push NIFTY (etc.) while session is CRUDEOIL / another instrument
                            try:
                                sess = session_manager.get_session_sync()
                                sess_inst = (sess.get('instrument') or '').upper() if sess else ''
                                data_inst = (
                                    chain_data.get('instrument')
                                    or (chain_data.get('stats') or {}).get('instrument')
                                    or ''
                                ).upper()
                                if sess_inst and data_inst and sess_inst != data_inst:
                                    continue
                            except Exception:
                                pass
                            # Emit to all connected clients
                            import asyncio
                            try:
                                asyncio.run(sio.emit('option_chain_update', chain_data))
                                logger.debug(f"📡 Relayed option chain: {len(chain_data.get('rows', []))} rows")
                            except Exception as emit_err:
                                logger.debug(f"SocketIO emit error: {emit_err}")
                except Exception as msg_err:
                    logger.debug(f"Option chain relay message error: {msg_err}")
                    time.sleep(0.1)
                    
        except Exception as e:
            logger.error(f"❌ Option chain relay error: {e}")
        finally:
            try:
                pubsub.close()
            except:
                pass
            logger.info("🛑 Option chain relay stopped")
    
    relay_thread = threading.Thread(target=_relay_loop, daemon=True, name="OptionChain-Relay")
    relay_thread.start()

def _stop_option_chain_relay():
    """Stop the option chain relay thread."""
    _option_chain_relay_stop.set()


@app.on_event('shutdown')
async def on_shutdown() -> None:
    logger.info("🛑 FastAPI shutdown: stopping background services")
    _stop_profit_report_monitor()
    _stop_profit_analytics_monitor()
    _stop_option_chain_relay()  # 🚀 Stop option chain relay
    
    # 🕐 Stop scheduler (v9.3)
    try:
        from src.services.scheduler import get_scheduler
        scheduler = get_scheduler()
        scheduler.stop()
        logger.info("🕐 Trading scheduler stopped")
    except Exception as e:
        logger.warning(f"⚠️ Error stopping scheduler: {e}")
    
    try:
        if hasattr(app, 'ws') and app.ws:
            app.ws.close()
    except Exception as exc:
        logger.warning(f"Error closing WebSocket during shutdown: {exc}")

# --- Health and readiness endpoints ---
@app.get('/healthz')
async def healthz():
    """Basic liveness check."""
    return {'status': 'ok', 'time': datetime.utcnow().isoformat() + 'Z'}

@app.get('/readyz')
async def readyz():
    """Readiness check: verifies WebSocket, data manager, and optional services."""
    ready = True
    details = {}
    try:
        ws_ok = hasattr(app, 'ws') and app.ws is not None
        details['ws_initialized'] = bool(ws_ok)
        if ws_ok:
            # infer connection by recent tick/uptime if available
            connected = False
            # Prefer explicit diagnostic flag when present
            if hasattr(app.ws, 'ws_connected'):
                connected = bool(getattr(app.ws, 'ws_connected'))
            elif hasattr(app.ws, 'websocket') and app.ws.websocket:
                connected = True
            elif hasattr(app.ws, 'ws') and app.ws.ws:
                connected = True
            elif hasattr(app.ws, 'client') and app.ws.client:
                connected = True
            details['ws_connected'] = connected
            # Additional diagnostics
            details['ws_last_event'] = getattr(app.ws, 'ws_last_event', None)
            details['ticks_received'] = getattr(app.ws, 'ticks_received', 0)
            details['last_tick_type'] = getattr(app.ws, 'last_tick_type', None)
            last_tick_ts = getattr(app.ws, 'last_tick_ts', None)
            if last_tick_ts:
                try:
                    details['last_tick_age_s'] = round(time.time() - float(last_tick_ts), 3)
                except Exception:
                    details['last_tick_age_s'] = None
            ready = ready and ws_ok
        # Data pipeline presence (optional)
        if ws_ok and hasattr(app.ws, 'optimized_handler'):
            details['optimized_handler'] = True
        if ws_ok and hasattr(app.ws, 'data_manager'):
            details['data_manager'] = True
        # Instrument readiness
        if ws_ok:
            expiry = getattr(app.ws, 'expiry', None)
            # JSON-safe: datetime.date is not serializable by std json
            if hasattr(expiry, 'isoformat'):
                expiry = expiry.isoformat()
            elif expiry is not None and not isinstance(expiry, (str, int, float, bool)):
                expiry = str(expiry)
            details['instruments'] = {
                'atm_strike': getattr(app.ws, 'atm_strike', None),
                'expiry': expiry,
                'tokens_resolved': bool(getattr(app.ws, 'tokens', []) and len(getattr(app.ws, 'tokens')) >= 3),
                'market_data_available': getattr(app.ws, 'is_market_data_available', False),
            }
    except Exception as e:
        details['error'] = str(e)
        ready = False
    code = 200 if ready else 503
    return JSONResponse(content={'ready': ready, 'details': details}, status_code=code)

@app.get('/debug/cache_state')
async def debug_cache_state():
    """Debug endpoint to inspect in-memory OHLC cache state."""
    try:
        if not hasattr(app, 'ws') or not app.ws:
            return JSONResponse(content={'error': 'WebSocket not initialized'}, status_code=503)
        
        # Check market hours (MCX: 9:00 AM - 11:30 PM IST, Monday-Friday)
        now = _now_ist()
        is_weekend = now.weekday() >= 5  # 5=Saturday, 6=Sunday
        market_open_time = now.replace(hour=9, minute=0, second=0, microsecond=0)
        market_close_time = now.replace(hour=23, minute=30, second=0, microsecond=0)
        is_market_hours = market_open_time <= now <= market_close_time
        
        market_status = {
            'is_weekend': is_weekend,
            'is_market_hours': is_market_hours and not is_weekend,
            'day': now.strftime('%A'),
            'message': '🟢 Market Open' if (is_market_hours and not is_weekend) else 
                      '🔴 Weekend - Market Closed' if is_weekend else 
                      '🟡 Outside Trading Hours (9 AM - 11:30 PM IST)'
        }
        
        state = {}
        
        # Check for OptimizedDataManager (has cache_lock and ohlc_cache)
        if hasattr(app.ws, 'data_manager') and hasattr(app.ws.data_manager, 'cache_lock'):
            dm = app.ws.data_manager
            with dm.cache_lock:
                for key, cache in dm.ohlc_cache.items():
                    if cache:
                        timestamps = sorted(cache.keys())
                        # Format timestamps without timezone suffix for cleaner display
                        state[key] = {
                            'bar_count': len(cache),
                            'oldest': timestamps[0].strftime('%Y-%m-%d %H:%M:%S') if timestamps else None,
                            'newest': timestamps[-1].strftime('%Y-%m-%d %H:%M:%S') if timestamps else None,
                            'sample_bars': [ts.strftime('%Y-%m-%d %H:%M:%S') for ts in timestamps[-5:]]
                        }
        # Check for Redis tick manager
        elif hasattr(app.ws, 'redis_tick_manager'):
            rtm = app.ws.redis_tick_manager
            for token in getattr(app.ws, 'tokens', []):
                try:
                    recent = rtm.get_recent_ticks(str(token), limit=5)
                    if recent:
                        state[f'token_{token}'] = {
                            'tick_count': len(recent),
                            'latest_timestamp': recent[-1].get('timestamp') if recent else None
                        }
                except Exception:
                    pass
        else:
            return JSONResponse(content={'error': 'No cache manager found (neither OptimizedDataManager nor Redis)'}, status_code=503)
            
        # Format timestamp without timezone suffix for cleaner display
        server_time = _now_ist().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]  # Remove microseconds, keep milliseconds
        return {
            'market_status': market_status,
            'cache_state': state, 
            'server_time_ist': server_time
        }
    except Exception as e:
        return JSONResponse(content={'error': str(e)}, status_code=500)

# NOTE: add_indicators_to_ohlc moved to src/core/indicators.py

# NOTE: Timezone helpers moved to src/utils/timezone_helpers.py
# NOTE: /chart route moved to src/api/routes/legacy_views.py

@app.get("/api/info")
async def get_contract_info(request: Request):
    """API-friendly contract information.

    Reuses the richer `/info` logic so that both endpoints stay in sync and
    clients always receive full fut/CE/PE metadata.
    """
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={
            "error": "WebSocket not initialized",
            "fut": {},
            "futures": {},
            "ce": {},
            "pe": {}
        }, status_code=500)

    try:
        # Reuse the existing /info implementation which already
        # performs dynamic lookups and fallbacks.
        base_info = await info(request)

        # If /info returned a JSONResponse with an error, propagate it.
        if isinstance(base_info, JSONResponse):
            return base_info

        # /info returns a plain dict: { 'fut': {...}, 'ce': {...}, 'pe': {...}, 'account': {...} }
        if not isinstance(base_info, dict):
            logger.warning(f"/info returned unexpected type: {type(base_info)}")
            return JSONResponse(content={"error": "Unexpected info payload"}, status_code=500)

        fut_info = base_info.get('fut') or base_info.get('futures') or {}
        ce_info = base_info.get('ce') or {}
        pe_info = base_info.get('pe') or {}

        return {
            "fut": fut_info,
            "futures": fut_info,  # backward compatibility
            "ce": ce_info,
            "pe": pe_info,
            "account": base_info.get('account', {})
        }
    except Exception as e:
        logger.error(f"Error getting contract info (/api/info): {e}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={"error": str(e)}, status_code=500)


@app.get("/api/fallback-status")
async def get_fallback_status():
    """
    🚨 FALLBACK STATUS API - Always know if app is running on CONCRETE or DEGRADED code!
    
    Returns:
        - is_fallback: bool - True if ANY fallback code is active
        - mode: 'CONCRETE' or 'DEGRADED'  
        - reasons: list of fallback reasons
        - All details about which managers are active
    
    Use this endpoint to monitor production health!
    If mode is 'DEGRADED', investigate immediately!
    """
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={
            "is_fallback": True,
            "mode": "DEGRADED",
            "reasons": ["WebSocket not initialized"],
            "error": "WebSocket not initialized"
        }, status_code=500)
    
    try:
        status = app.ws.get_fallback_status()
        
        # Add HTTP status based on fallback state
        if status.get('is_fallback'):
            # Return 200 but with warning headers
            return JSONResponse(
                content=status,
                headers={"X-Fallback-Warning": "DEGRADED_MODE_ACTIVE"}
            )
        return status
        
    except Exception as e:
        logger.error(f"Error getting fallback status: {e}")
        return JSONResponse(content={
            "is_fallback": True,
            "mode": "UNKNOWN",
            "reasons": [f"Error checking status: {str(e)}"],
            "error": str(e)
        }, status_code=500)


@app.get("/ohlc")
@app.get("/api/ohlc")
async def ohlc(request: Request):
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    
    interval = request.query_params.get("interval", "1s")  # Default to 1 second for high-frequency
    # Support full intraday history via full_day=true without requiring a numeric limit
    full_day = str(request.query_params.get('full_day', 'false')).lower() == 'true'
    limit_arg = request.query_params.get('limit')
    def _interval_to_seconds(key: str) -> int:
        m = {
            '1s': 1,
            '5s': 5,
            '10s': 10,
            '30s': 30,
            '1min': 60,
            '3min': 180,
            '5min': 300,
            '15min': 900,
            '30min': 1800,
            '1hour': 3600,
            '1h': 3600,
        }
        return m.get(key, 60)
    if limit_arg is not None:
        try:
            limit = int(limit_arg)
        except Exception:
            limit = 100
    elif full_day:
        try:
            ist = pytz.timezone('Asia/Kolkata')
            now = datetime.now(ist)
            day_start = now.replace(hour=9, minute=0, second=0, microsecond=0)
            # If before 09:00, use previous day 09:00 to include overnight prep
            if now < day_start:
                day_start = (now - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
            seconds = max(1, int((now - day_start).total_seconds()))
            step = _interval_to_seconds(interval)
            # Cap to avoid excessive payloads, but allow full intraday at fine granularity
            limit = min(15000, max(200, math.ceil(seconds / max(1, step))))
        except Exception:
            limit = 1000
    else:
        # Default performance-friendly view
        limit = 100  # Number of bars to return
    
    # Ensure the requested interval is valid
    if interval not in ["1s", "5s", "10s", "30s", "1min", "3min", "5min", "15min", "30min", "1hour", "1h"]:
        return JSONResponse(content={"error": f"Invalid interval: {interval}"}, status_code=400)

    logger.info(f"Getting OHLC data with interval: {interval}, limit: {limit}")
    
    try:
        # NEW: Use optimized handler for fast OHLC data
        if hasattr(app.ws, 'data_manager') or hasattr(app.ws, 'optimized_handler'):
            # Get dynamic symbol and contract types from session - NO SILENT FALLBACKS!
            current_symbol = None
            contract_types = None
            
            if hasattr(app.ws, 'symbol_manager') and app.ws.symbol_manager:
                sm = app.ws.symbol_manager
                current_symbol = getattr(sm, 'instrument_name', None)  # Fixed: was 'symbol_name'
                # Get contract types from token_type_map (handles SPOT vs FUT)
                if hasattr(sm, 'get_token_type_map'):
                    ttm = sm.get_token_type_map()
                    if ttm:
                        contract_types = list(set(ttm.values()))  # ['SPOT', 'CE', 'PE'] or ['FUT', 'CE', 'PE']
                        logger.info(f"📊 OHLC using dynamic contract types: {contract_types}")
            
            # 🔊 LOUD FAIL if no session/symbol_manager
            if not current_symbol or not contract_types:
                logger.error(f"🚨 OHLC FAILED: No active session! current_symbol={current_symbol}, contract_types={contract_types}")
                return JSONResponse(
                    content={"error": "No active session. Please start a session first.", "code": "NO_SESSION"},
                    status_code=400
                )
            
            # Map SPOT to 'fut' key for frontend compatibility (underlying price)
            result = {'fut': [], 'ce': [], 'pe': []}
            
            # PRIMARY: Try data manager in-memory cache first (fastest)
            if hasattr(app.ws, 'data_manager'):
                logger.info(f"Using data manager for OHLC data (symbol: {current_symbol})...")
                for contract_type in contract_types:
                    try:
                        # If user requested full day, prefer QuestDB time-ranged query when available
                        full_ohlc_df = pd.DataFrame()
                        if full_day:
                            try:
                                ist = pytz.timezone('Asia/Kolkata')
                                now = datetime.now(ist)
                                day_start = now.replace(hour=9, minute=0, second=0, microsecond=0)
                                if now < day_start:
                                    day_start = (now - timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
                                # Use DataManager's QuestDB path if available
                                if hasattr(app.ws.data_manager, 'get_ohlc_data'):
                                    full_ohlc_df = app.ws.data_manager.get_ohlc_data(
                                        symbol=current_symbol, contract_type=contract_type,
                                        interval=interval, limit=min(15000, limit),
                                        start_time=day_start, end_time=now
                                    )
                            except Exception as _qerr:
                                logger.warning(f"QuestDB full_day query failed for {contract_type}: {_qerr}")
                                full_ohlc_df = pd.DataFrame()

                        # Fallback to in-memory fast cache (resampled) if QuestDB not used or failed
                        if full_ohlc_df is None or full_ohlc_df.empty:
                            logger.info(f"📊 {contract_type}: Using in-memory cache (QuestDB empty/failed)")
                            full_ohlc_df = app.ws.data_manager.get_fast_ohlc(current_symbol, contract_type, limit=1000, interval=interval)
                        else:
                            logger.info(f"📊 {contract_type}: Using QuestDB data ({len(full_ohlc_df)} bars)")
                        
                        if not full_ohlc_df.empty:
                            logger.info(f"📊 Calculating RSI with {len(full_ohlc_df)} data points")
                            logger.info(f"📊 Calculating ATR with {len(full_ohlc_df)} data points")
                            
                            # Add indicators to the FULL dataset
                            full_ohlc_df = add_indicators_to_ohlc(full_ohlc_df)
                            
                            # Now take only the last 'limit' rows for display
                            ohlc_df = full_ohlc_df.tail(limit)
                            
                            # Convert to JSON format
                            ohlc_data = []
                            for idx, row in ohlc_df.iterrows():
                                ohlc_data.append({
                                    'timestamp': _to_ist_iso(idx) if hasattr(idx, 'isoformat') else _to_ist_iso(str(idx)),
                                    'ts': _to_ist_epoch_ms(idx),
                                    'open': float(row['open']) if not pd.isna(row['open']) else 0,
                                    'high': float(row['high']) if not pd.isna(row['high']) else 0,
                                    'low': float(row['low']) if not pd.isna(row['low']) else 0,
                                    'close': float(row['close']) if not pd.isna(row['close']) else 0,
                                    'volume': int(row['volume']) if not pd.isna(row['volume']) else 0,
                                    'oi': int(row['oi']) if not pd.isna(row['oi']) else 0,
                                    'fast_ema': float(row.get('fast_ema', 0)) if not pd.isna(row.get('fast_ema')) else 0,
                                    'slow_ema': float(row.get('slow_ema', 0)) if not pd.isna(row.get('slow_ema')) else 0,
                                    'vwap': float(row.get('vwap', 0)) if not pd.isna(row.get('vwap')) else 0,
                                    'rsi': float(row.get('rsi', 50)) if not pd.isna(row.get('rsi', 50)) else 50,
                                     'atr': float(row.get('atr', 0)) if not pd.isna(row.get('atr')) else 0,
                                     'macd': float(row.get('macd', 0)) if not pd.isna(row.get('macd')) else 0,
                                     'macd_signal': float(row.get('macd_signal', 0)) if not pd.isna(row.get('macd_signal')) else 0
                                })
                            
                            # Map SPOT to 'fut' key for frontend compatibility (underlying asset)
                            result_key = 'fut' if contract_type.upper() == 'SPOT' else contract_type.lower()
                            result[result_key] = ohlc_data
                            logger.info(f"Data Manager: {contract_type} OHLC has {len(full_ohlc_df)} data points (key: {result_key})")
                    except Exception as e:
                        logger.error(f"Error getting {contract_type} data from data manager: {e}")
                        logger.error(traceback.format_exc())
                
                # 🔧 FIX: If data_manager returned partial data (e.g., no 'fut' but has 'ce'/'pe'),
                # supplement with aggregate_ohlc() which reads directly from Redis stream
                if not result.get('fut') and hasattr(app.ws, 'aggregate_ohlc'):
                    try:
                        logger.info("📊 Data Manager missing 'fut' data, supplementing from aggregate_ohlc...")
                        agg_fut, agg_ce, agg_pe = app.ws.aggregate_ohlc(interval=interval)
                        if not agg_fut.empty:
                            agg_fut = add_indicators_to_ohlc(agg_fut)
                            result['fut'] = _serialize_ohlc_df(agg_fut, limit=limit)
                            logger.info(f"✅ Supplemented 'fut' with {len(result['fut'])} bars from aggregate_ohlc")
                        if not result.get('ce') and not agg_ce.empty:
                            agg_ce = add_indicators_to_ohlc(agg_ce)
                            result['ce'] = _serialize_ohlc_df(agg_ce, limit=limit)
                        if not result.get('pe') and not agg_pe.empty:
                            agg_pe = add_indicators_to_ohlc(agg_pe)
                            result['pe'] = _serialize_ohlc_df(agg_pe, limit=limit)
                    except Exception as agg_err:
                        logger.warning(f"aggregate_ohlc supplement failed: {agg_err}")
                        
                # If we got data from data manager, return it
                total_points = sum(len(v) for v in result.values())
                if total_points > 0:
                    logger.info(f"Returning data from Data Manager - Total points: {total_points}")
                    # Normalize timestamps to IST ISO
                    try:
                        result = {k: [
                            ({**rec, 'timestamp': _to_ist_iso(rec['timestamp'])} if 'timestamp' in rec else rec)
                            for rec in (v or [])
                        ] for k, v in result.items()}
                    except Exception as _norm_err:
                        logger.warning(f"Timestamp normalization (data manager) failed: {_norm_err}")
                    # Attach server-side time meta for diagnostics
                    try:
                        ist = pytz.timezone('Asia/Kolkata')
                        last_tick_time = None
                        last_tick_age = None
                        # Base on internal last_tick_ts if present
                        if hasattr(app.ws, 'last_tick_ts') and app.ws.last_tick_ts:
                            last_tick_time = datetime.fromtimestamp(app.ws.last_tick_ts, ist)
                            last_tick_age = max(0.0, time.time() - app.ws.last_tick_ts)
                        # Derive from latest OHLC data if internal marker missing or stale
                        def _last_ts_of(series):
                            try:
                                return series[-1].get('timestamp') if series else None
                            except Exception:
                                return None
                        last_candidates = [
                            _last_ts_of(result.get('fut') or []),
                            _last_ts_of(result.get('ce') or []),
                            _last_ts_of(result.get('pe') or []),
                        ]
                        last_candidates = [s for s in last_candidates if s]
                        latest_iso = max(last_candidates) if last_candidates else None
                        if latest_iso:
                            try:
                                latest_dt = datetime.fromisoformat(latest_iso)
                                # If no internal tick time or this is newer, prefer data timestamp
                                if (last_tick_time is None) or (latest_dt > last_tick_time):
                                    last_tick_time = latest_dt if latest_dt.tzinfo else ist.localize(latest_dt)
                                    last_tick_age = max(0.0, (_now_ist() - last_tick_time).total_seconds())
                            except Exception:
                                pass

                        result['meta'] = {
                            'server_time_ist': _now_ist().isoformat(),
                            'last_tick_ist': last_tick_time.isoformat() if last_tick_time else None,
                            'last_tick_age_seconds': last_tick_age,
                            'first': {
                                'fut': result.get('fut', [{}])[0].get('timestamp') if result.get('fut') else None,
                                'ce': result.get('ce', [{}])[0].get('timestamp') if result.get('ce') else None,
                                'pe': result.get('pe', [{}])[0].get('timestamp') if result.get('pe') else None,
                            }
                        }
                    except Exception:
                        pass
                    return result
            
            # SECONDARY: Try optimized handler
            if hasattr(app.ws, 'optimized_handler'):
                logger.info("Trying optimized handler for OHLC data...")
                # Pass the interval to the optimized handler
                handler_ohlc = app.ws.optimized_handler.get_ohlc_data(interval=interval)
                
                for symbol, ohlc_data in handler_ohlc.items():
                    if ohlc_data and isinstance(ohlc_data, dict):
                        # Convert handler OHLC dict to DataFrame
                        df_data = []
                        for timestamp, candle in sorted(ohlc_data.items()):
                            df_data.append({
                                'timestamp': pd.to_datetime(timestamp),
                                'open': candle.get('open', 0),
                                'high': candle.get('high', 0),
                                'low': candle.get('low', 0),
                                'close': candle.get('close', 0),
                                'volume': candle.get('volume', 0),
                                'oi': 0
                            })
                        
                        if df_data:
                            ohlc_df = pd.DataFrame(df_data).tail(limit)
                            ohlc_df = ohlc_df.set_index('timestamp')
                            
                            # Add indicators
                            ohlc_df = add_indicators_to_ohlc(ohlc_df)
                            
                            # Convert to JSON format
                            json_ohlc_data = []
                            for idx, row in ohlc_df.iterrows():
                                json_ohlc_data.append({
                                    'timestamp': _to_ist_iso(idx) if hasattr(idx, 'isoformat') else _to_ist_iso(str(idx)),
                                    'ts': _to_ist_epoch_ms(idx),
                                    'open': float(row['open']) if not pd.isna(row['open']) else 0,
                                    'high': float(row['high']) if not pd.isna(row['high']) else 0,
                                    'low': float(row['low']) if not pd.isna(row['low']) else 0,
                                    'close': float(row['close']) if not pd.isna(row['close']) else 0,
                                    'volume': int(row['volume']) if not pd.isna(row['volume']) else 0,
                                    'oi': int(row['oi']) if not pd.isna(row['oi']) else 0,
                                    'fast_ema': float(row.get('fast_ema', 0)) if not pd.isna(row.get('fast_ema')) else 0,
                                    'slow_ema': float(row.get('slow_ema', 0)) if not pd.isna(row.get('slow_ema')) else 0,
                                    'vwap': float(row.get('vwap', 0)) if not pd.isna(row.get('vwap')) else 0,
                                    'rsi': float(row.get('rsi', 50)) if not pd.isna(row.get('rsi', 50)) else 50,
                                     'atr': float(row.get('atr', 0)) if not pd.isna(row.get('atr')) else 0,
                                     'macd': float(row.get('macd', 0)) if not pd.isna(row.get('macd')) else 0,
                                     'macd_signal': float(row.get('macd_signal', 0)) if not pd.isna(row.get('macd_signal')) else 0
                                })
                            
                            # Map symbol to contract type
                            if '_FUT' in symbol.upper():
                                result['fut'] = json_ohlc_data
                                logger.info(f"Optimized Handler: FUT OHLC has {len(json_ohlc_data)} data points for symbol {symbol}")
                            elif '_CE' in symbol.upper():
                                result['ce'] = json_ohlc_data
                                logger.info(f"Optimized Handler: CE OHLC has {len(json_ohlc_data)} data points for symbol {symbol}")
                            elif '_PE' in symbol.upper():
                                result['pe'] = json_ohlc_data
                                logger.info(f"Optimized Handler: PE OHLC has {len(json_ohlc_data)} data points for symbol {symbol}")
            
                # If we got data from optimized handler, return it
                total_points = sum(len(v) for v in result.values())
                if total_points > 0:
                    logger.info(f"Returning data from Optimized Handler - Total points: {total_points}")
                    # Normalize timestamps to IST ISO
                    try:
                        result = {k: [
                            ({**rec, 'timestamp': _to_ist_iso(rec['timestamp'])} if 'timestamp' in rec else rec)
                            for rec in (v or [])
                        ] for k, v in result.items()}
                    except Exception as _norm_err:
                        logger.warning(f"Timestamp normalization (optimized handler) failed: {_norm_err}")
                    try:
                        ist = pytz.timezone('Asia/Kolkata')
                        last_tick_time = None
                        last_tick_age = None
                        if hasattr(app.ws, 'last_tick_ts') and app.ws.last_tick_ts:
                            last_tick_time = datetime.fromtimestamp(app.ws.last_tick_ts, ist)
                            last_tick_age = max(0.0, time.time() - app.ws.last_tick_ts)
                        def _last_ts_of(series):
                            try:
                                return series[-1].get('timestamp') if series else None
                            except Exception:
                                return None
                        last_candidates = [
                            _last_ts_of(result.get('fut') or []),
                            _last_ts_of(result.get('ce') or []),
                            _last_ts_of(result.get('pe') or []),
                        ]
                        last_candidates = [s for s in last_candidates if s]
                        latest_iso = max(last_candidates) if last_candidates else None
                        if latest_iso:
                            try:
                                latest_dt = datetime.fromisoformat(latest_iso)
                                if (last_tick_time is None) or (latest_dt > last_tick_time):
                                    last_tick_time = latest_dt if latest_dt.tzinfo else ist.localize(latest_dt)
                                    last_tick_age = max(0.0, (_now_ist() - last_tick_time).total_seconds())
                            except Exception:
                                pass
                        result['meta'] = {
                            'server_time_ist': _now_ist().isoformat(),
                            'last_tick_ist': last_tick_time.isoformat() if last_tick_time else None,
                            'last_tick_age_seconds': last_tick_age,
                            'first': {
                                'fut': result.get('fut', [{}])[0].get('timestamp') if result.get('fut') else None,
                                'ce': result.get('ce', [{}])[0].get('timestamp') if result.get('ce') else None,
                                'pe': result.get('pe', [{}])[0].get('timestamp') if result.get('pe') else None,
                            }
                        }
                    except Exception:
                        pass
                    return result
            
            # TERTIARY: Try legacy aggregate method as final fallback
            logger.info("Trying legacy aggregate method...")
            fut, ce, pe = app.ws.aggregate_ohlc(interval=interval)
            
            # Add indicators to legacy data
            if not fut.empty:
                fut = add_indicators_to_ohlc(fut)
            if not ce.empty:
                ce = add_indicators_to_ohlc(ce)
            if not pe.empty:
                pe = add_indicators_to_ohlc(pe)
                
            logger.info(f"Legacy OHLC Data sizes - Futures: {len(fut)}, CE: {len(ce)}, PE: {len(pe)}")
            
            # Return legacy data if available
            legacy_result = {
                'fut': _serialize_ohlc_df(fut, limit=limit) if not fut.empty else [],
                'ce': _serialize_ohlc_df(ce, limit=limit) if not ce.empty else [],
                'pe': _serialize_ohlc_df(pe, limit=limit) if not pe.empty else []
            }
            
            total_legacy_points = sum(len(v) for v in legacy_result.values())
            if total_legacy_points > 0:
                logger.info(f"Returning legacy data - Total points: {total_legacy_points}")
                try:
                    last_tick_age = None
                    last_tick_time = None
                    if hasattr(app.ws, 'last_tick_ts') and app.ws.last_tick_ts:
                        last_tick_time = datetime.fromtimestamp(app.ws.last_tick_ts, pytz.timezone('Asia/Kolkata'))
                        last_tick_age = max(0.0, time.time() - app.ws.last_tick_ts)
                    legacy_result['meta'] = {
                        'server_time_ist': _now_ist().isoformat(),
                        'last_tick_ist': last_tick_time.isoformat() if last_tick_time else None,
                        'last_tick_age_seconds': last_tick_age,
                        'first': {
                            'fut': legacy_result.get('fut', [{}])[0].get('timestamp') if legacy_result.get('fut') else None,
                            'ce': legacy_result.get('ce', [{}])[0].get('timestamp') if legacy_result.get('ce') else None,
                            'pe': legacy_result.get('pe', [{}])[0].get('timestamp') if legacy_result.get('pe') else None,
                        }
                    }
                except Exception:
                    pass
                return legacy_result
            
            # If no data found anywhere, return empty result with logging
            logger.warning("No OHLC data found in any source - returning empty result")
            try:
                ist = pytz.timezone('Asia/Kolkata')
                last_tick_time = None
                last_tick_age = None
                if hasattr(app.ws, 'last_tick_ts') and app.ws.last_tick_ts:
                    last_tick_time = datetime.fromtimestamp(app.ws.last_tick_ts, ist)
                    last_tick_age = max(0.0, time.time() - app.ws.last_tick_ts)
                # Use latest available bar time as fallback
                def _last_ts_of(series):
                    try:
                        return series[-1].get('timestamp') if series else None
                    except Exception:
                        return None
                last_candidates = [
                    _last_ts_of(result.get('fut') or []),
                    _last_ts_of(result.get('ce') or []),
                    _last_ts_of(result.get('pe') or []),
                ]
                last_candidates = [s for s in last_candidates if s]
                latest_iso = max(last_candidates) if last_candidates else None
                if latest_iso:
                    try:
                        latest_dt = datetime.fromisoformat(latest_iso)
                        if (last_tick_time is None) or (latest_dt > last_tick_time):
                            last_tick_time = latest_dt if latest_dt.tzinfo else ist.localize(latest_dt)
                            last_tick_age = max(0.0, (_now_ist() - last_tick_time).total_seconds())
                    except Exception:
                        pass
                result['meta'] = {
                    'server_time_ist': _now_ist().isoformat(),
                    'last_tick_ist': last_tick_time.isoformat() if last_tick_time else None,
                    'last_tick_age_seconds': last_tick_age
                }
            except Exception:
                pass
            return result
            
    except Exception as e:
        logger.error(f"Error in OHLC: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/info")
async def info(request: Request):
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    
    try:
        def to_jsonable(d):
            return {k: str(v) for k, v in d.items()}
        
        account = app.ws.get_account_summary()
        
        # 🚀 DYNAMIC INSTRUMENT: Use symbol_manager if available (for NIFTY, BANKNIFTY, etc.)
        if hasattr(app.ws, 'symbol_manager') and app.ws.symbol_manager:
            sm = app.ws.symbol_manager
            instrument_name = sm.instrument_name
            
            # Check if we're still in Phase 1 (awaiting live price)
            if sm.is_awaiting_live_price():
                # Return partial info for Phase 1
                spot_token = str(sm.get_spot_token()) if sm.use_index_spot else None
                return {
                    'phase': 1,
                    'awaiting_live_price': True,
                    'instrument': instrument_name,
                    'exchange': sm.exchange,
                    'fut': {'token': spot_token, 'symbol': f'{instrument_name} INDEX', 'expiry': 'SPOT'},
                    'ce': None,
                    'pe': None,
                    'message': 'Waiting for live tick to calculate ATM',
                    'account': to_jsonable(account) if account else {}
                }
            
            # For index instruments, show SPOT info instead of futures
            if sm.use_index_spot:
                fut_info = {
                    'token': str(sm.get_spot_token()),
                    'symbol': f'{instrument_name} INDEX',
                    'expiry': str(sm.expiry) if sm.expiry else 'SPOT',
                    'lotsize': str(sm.lot_size)  # Match frontend expectation (lotsize not lot_size)
                }
            else:
                futures_info = sm.get_futures_info()
                fut_info = {
                    'token': str(futures_info.get('token')),
                    'symbol': futures_info.get('symbol', f'{instrument_name}FUT'),
                    'expiry': str(futures_info.get('expiry', sm.expiry)),
                    'lotsize': str(sm.lot_size)  # Match frontend expectation
                }
            
            ce_data = sm.get_ce_info()
            pe_data = sm.get_pe_info()
            
            ce_info = {
                'token': str(ce_data.get('token')),
                'symbol': ce_data.get('symbol'),
                'strike': float(ce_data.get('strike', 0)),
                'expiry': str(ce_data.get('expiry')),
                'lotsize': ce_data.get('lotsize', sm.lot_size),
                'optiontype': 'CE'
            }
            
            pe_info = {
                'token': str(pe_data.get('token')),
                'symbol': pe_data.get('symbol'),
                'strike': float(pe_data.get('strike', 0)),
                'expiry': str(pe_data.get('expiry')),
                'lotsize': pe_data.get('lotsize', sm.lot_size),
                'optiontype': 'PE'
            }
            
            logger.info(f"Info endpoint (dynamic) - {instrument_name}: FUT/SPOT={fut_info}, CE={ce_info}, PE={pe_info}")
            
            return {
                'fut': to_jsonable(fut_info),
                'ce': to_jsonable(ce_info),
                'pe': to_jsonable(pe_info),
                'account': to_jsonable(account) if account else {}
            }
        
        # 🚨 NO SYMBOL_MANAGER = NO SESSION = FAIL LOUD
        logger.error("🚨 /api/info FAILED: No symbol_manager! User must start session first.")
        return JSONResponse(
            content={"error": "No active session. Please start a session first.", "code": "NO_SESSION"},
            status_code=400
        )
        
        # ========== LEGACY PATH BELOW - DISABLED ==========
        # This code is kept for reference but should NOT execute
        # The above return statement prevents reaching here
        '''
        # Legacy path: Get actual info from WebSocket or provide fallback
        # Use dynamic instrument_name instead of hardcoded CRUDEOIL
        instr_name = getattr(app.ws, 'instrument_name', 'CRUDEOIL')
        lot_size = getattr(app.ws, 'lot_size', 100) if hasattr(app.ws, 'symbol_manager') else 100
        
        fut_info = app.ws.fut_info if app.ws.fut_info else {}
        ce_info = app.ws.ce_info if app.ws.ce_info else {}
        pe_info = app.ws.pe_info if app.ws.pe_info else {}
        
        # If info is empty, try to get from current subscription
        if not fut_info and hasattr(app.ws, 'tokens') and len(app.ws.tokens) >= 1:
            fut_token = app.ws.tokens[0]
            fut_info = {
                'token': fut_token,
                'symbol': f'{instr_name}{app.ws.expiry}FUT' if hasattr(app.ws, 'expiry') else f'{instr_name}FUT',
                'expiry': app.ws.expiry if hasattr(app.ws, 'expiry') else 'N/A',
                'lot_size': str(lot_size)
            }
            
        if not ce_info and hasattr(app.ws, 'tokens') and len(app.ws.tokens) >= 2:
            ce_token = app.ws.tokens[1]
            strike_val = _normalize_strike_to_rupees(app.ws.atm_strike) if hasattr(app.ws, 'atm_strike') and app.ws.atm_strike else 0
            ce_info = {
                'token': ce_token,
                'symbol': f'{instr_name}{app.ws.expiry}{strike_val}CE' if hasattr(app.ws, 'expiry') and strike_val else f'{instr_name}CE',
                'expiry': app.ws.expiry if hasattr(app.ws, 'expiry') else 'N/A',
                'strike': strike_val,
                'lot_size': str(lot_size)
            }
            
        if not pe_info and hasattr(app.ws, 'tokens') and len(app.ws.tokens) >= 3:
            pe_token = app.ws.tokens[2]
            strike_val = _normalize_strike_to_rupees(app.ws.atm_strike) if hasattr(app.ws, 'atm_strike') and app.ws.atm_strike else 0
            pe_info = {
                'token': pe_token,
                'symbol': f'{instr_name}{app.ws.expiry}{strike_val}PE' if hasattr(app.ws, 'expiry') and strike_val else f'{instr_name}PE',
                'expiry': app.ws.expiry if hasattr(app.ws, 'expiry') else 'N/A',
                'strike': strike_val,
                'lot_size': str(lot_size)
            }
        
        # Final fallback - only for legacy CRUDEOIL mode when no symbol_manager
        if (not fut_info or not ce_info or not pe_info) and instr_name == 'CRUDEOIL':
            try:
                # Get current ATM strike and expiry (legacy CRUDEOIL path)
                current_atm_strike, current_spot_price, current_expiry = get_crude_atm_strike()
                
                if current_atm_strike and current_expiry:
                    # Get tokens dynamically from instrument file
                    if not fut_info:
                        fut_token = resolve_token(instr_name, None, current_expiry)
                        if fut_token:
                            fut_info = {
                                'token': fut_token, 
                                'symbol': f'{instr_name}{current_expiry}FUT',
                                'expiry': current_expiry,
                                'lot_size': str(lot_size)
                            }
                    
                    if not ce_info:
                        ce_token = resolve_token(instr_name, current_atm_strike, current_expiry, "CE")
                        if ce_token:
                            ce_info = {
                                'token': ce_token,
                                'symbol': f'{instr_name}{current_expiry}{_normalize_strike_to_rupees(current_atm_strike)}CE',
                                'expiry': current_expiry,
                                'strike': str(_normalize_strike_to_rupees(current_atm_strike)),
                                'lot_size': str(lot_size)
                            }
                    
                    if not pe_info:
                        pe_token = resolve_token(instr_name, current_atm_strike, current_expiry, "PE")
                        if pe_token:
                            pe_info = {
                                'token': pe_token,
                                'symbol': f'{instr_name}{current_expiry}{_normalize_strike_to_rupees(current_atm_strike)}PE',
                                'expiry': current_expiry,
                                'strike': str(_normalize_strike_to_rupees(current_atm_strike)),
                                'lot_size': str(lot_size)
                            }
                        
            except Exception as e:
                logger.error(f"Error getting dynamic instrument info: {e}")
                # Only if dynamic lookup completely fails, provide basic structure
                if not fut_info:
                    fut_info = {'token': 'N/A', 'symbol': 'N/A', 'expiry': 'N/A', 'lot_size': '100'}
                if not ce_info:
                    ce_info = {'token': 'N/A', 'symbol': 'N/A', 'expiry': 'N/A', 'strike': 'N/A', 'lot_size': '100'}
                if not pe_info:
                    pe_info = {'token': 'N/A', 'symbol': 'N/A', 'expiry': 'N/A', 'strike': 'N/A', 'lot_size': '100'}
        
        logger.info(f"Info endpoint - FUT: {fut_info}, CE: {ce_info}, PE: {pe_info}")
        
        return {
            'fut': to_jsonable(fut_info),
            'ce': to_jsonable(ce_info),
            'pe': to_jsonable(pe_info),
            'account': account
        }
        '''
        # ========== END LEGACY PATH ==========
        
    except Exception as e:
        logger.error(f"Error in info: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/strategy_status")
@app.get("/api/strategy_status")
async def strategy_status(request: Request):
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    try:
        status = app.ws.get_strategy_status()
        # Log the full status for debugging
        logger.info(f"Full strategy status response: {json.dumps(status, default=str)}")
        
        # Verify CE indicators
        if status['ce']['indicators']:
            logger.info("CE Indicators present:")
            for k, v in status['ce']['indicators'].items():
                logger.info(f"  {k}: {v}")
        else:
            logger.warning("No CE indicators found")
            
        # Verify PE indicators
        if status['pe']['indicators']:
            logger.info("PE Indicators present:")
            for k, v in status['pe']['indicators'].items():
                logger.info(f"  {k}: {v}")
        else:
            logger.warning("No PE indicators found")
            
        return status
    except Exception as e:
        logger.error(f"Error in strategy_status: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/redis_tick_buffer_status")
async def redis_tick_buffer_status(request: Request):
    """🚀 NEW: Get Redis tick buffer status and statistics"""
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    
    try:
        status = app.ws.get_redis_tick_buffer_status()
        return status
    except Exception as e:
        logger.error(f"Error in redis_tick_buffer_status: {str(e)}")
        return JSONResponse(content={
            "available": False,
            "status": f"Error: {str(e)}",
            "error": str(e)
        }, status_code=500)

@app.get("/api/strategy/profit-bias")
async def get_profit_bias_setting(request: Request):
    """Get current profit bias filter setting (runtime + DB-backed)."""
    try:
        enabled = getattr(app, 'profit_bias_enabled', False)
        return JSONResponse(content={"enabled": enabled, "persisted": True})
    except Exception as e:
        logger.error(f"Error getting profit bias setting: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.post("/api/strategy/profit-bias")
async def update_profit_bias_setting(request: Request):
    """Update profit bias filter and persist into app_config.strategy_settings."""
    try:
        data = await request.json()
        enabled = bool(data.get('enabled', False))

        app.profit_bias_enabled = enabled
        status = "ENABLED" if enabled else "DISABLED"

        # Persist into strategy_settings so it survives restarts
        try:
            from src.core.app_config_store import save_strategy_settings
            save_strategy_settings(
                {'profit_bias_enabled': enabled},
                updated_by=(request.client.host if request.client else 'api'),
                merge=True,
            )
            logger.info(f"🔧 Profit bias filter: {status} (persisted to DB)")
        except Exception as db_err:
            logger.error(f"Profit bias saved in memory but DB persist failed: {db_err}")
            return JSONResponse(content={
                "success": True,
                "profit_bias_enabled": enabled,
                "persisted": False,
                "message": f"Profit bias filter {status} (runtime only — DB persist failed)",
            })

        return JSONResponse(content={
            "success": True,
            "profit_bias_enabled": enabled,
            "persisted": True,
            "message": f"Profit bias filter {status}",
        })
    except Exception as e:
        logger.error(f"Error updating profit bias setting: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/api/signals/journey")
async def get_signal_journeys(request: Request, limit: int = 50):
    """Get recent signal journeys with filter steps"""
    try:
        from src.core.signal_journey_tracker import get_tracker
        tracker = get_tracker()
        journeys = tracker.get_recent_journeys(limit=limit)
        return JSONResponse(content={
            "success": True,
            "journeys": journeys,
            "count": len(journeys)
        })
    except Exception as e:
        logger.error(f"Error getting signal journeys: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/api/signals/blocking-stats")
async def get_blocking_stats(request: Request):
    """Get statistics on what's blocking signals"""
    try:
        from src.core.signal_journey_tracker import get_tracker
        tracker = get_tracker()
        stats = tracker.get_blocking_stats()
        summary = tracker.get_today_summary()
        
        return JSONResponse(content={
            "success": True,
            "blocking_stats": stats,
            "summary": summary
        })
    except Exception as e:
        logger.error(f"Error getting blocking stats: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/api/signals/recent-blocks")
async def get_recent_blocks(request: Request, limit: int = 20):
    """Get recent blocked signals with details"""
    try:
        from src.core.signal_journey_tracker import get_tracker
        tracker = get_tracker()
        blocks = tracker.get_recent_blocks(limit=limit)
        
        return JSONResponse(content={
            "success": True,
            "blocked_signals": blocks,
            "count": len(blocks)
        })
    except Exception as e:
        logger.error(f"Error getting recent blocks: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/api/signals/filter-health")
async def get_filter_health(request: Request):
    """Get current health/status of all filters"""
    try:
        # Gather current filter states
        health = {
            "timestamp": datetime.now().isoformat(),
            "filters": []
        }
        
        # Strategy analyser toggles — same source as Settings → Strategy
        strategy_settings = {}
        try:
            from src.core.app_config_store import load_strategy_settings
            strategy_settings = load_strategy_settings(seed_if_missing=True)
        except Exception as e:
            logger.warning(f"Could not fetch strategy settings from DB: {e}")
        
        # Risk limits — use live_engine caps; P&L from PaperTrader in paper, engine in live
        max_trades = 50
        loss_limit = 25000.0
        trades_today = 0
        daily_pnl = 0.0
        open_positions = 0
        is_live_mode = False
        _le = _get_live_engine()
        if _le is not None:
            max_trades = int(getattr(_le, 'max_trades_per_day', max_trades) or max_trades)
            loss_limit = float(getattr(_le, 'daily_loss_limit', loss_limit) or loss_limit)
            is_live_mode = bool(getattr(_le, 'is_live_trading', False))
            if is_live_mode:
                trades_today = int(getattr(_le, 'trades_today', 0) or 0)
                daily_pnl = float(getattr(_le, 'daily_pnl', 0) or 0)
                open_positions = len(getattr(_le, 'active_positions', {}) or {})

        if not is_live_mode and hasattr(app, 'paper_trader') and app.paper_trader is not None:
            pt = app.paper_trader
            stats = getattr(pt, 'stats', {}) or {}
            daily_pnl = float(stats.get('total_pnl', 0) or 0)
            open_positions = len(getattr(pt, 'positions', {}) or {})
            trades_today = int(stats.get('trades_today', 0) or 0)

        health["filters"].append({
            "name": "Risk Limits",
            "status": "active",
            "details": {
                "mode": "live" if is_live_mode else "paper",
                "daily_trades": f"{trades_today}/{max_trades}",
                "open_positions": open_positions,
                "daily_pnl": f"₹{daily_pnl:,.0f}/₹{loss_limit:,.0f} limit"
            }
        })
        
        # Defaults match Settings UI (ON) when DB seeded — not False.
        # Real gate = time persistence (elapsed >= required), not min_confirmations count.
        confirmation_required = bool(strategy_settings.get('confirmation_required', True))
        persistence_required_s = None
        persistence_elapsed_s = None
        try:
            ws = getattr(app, 'ws', None)
            for strat in (
                getattr(ws, 'strategy_ce', None) if ws else None,
                getattr(ws, 'strategy_pe', None) if ws else None,
            ):
                if strat is None:
                    continue
                req = getattr(strat, '_required_persistence_seconds', None)
                el = getattr(strat, '_signal_persistence_seconds', None)
                if req is not None:
                    try:
                        req_f = float(req)
                        if persistence_required_s is None or req_f > float(persistence_required_s):
                            persistence_required_s = round(req_f, 1)
                    except (TypeError, ValueError):
                        pass
                if el is not None:
                    try:
                        el_f = float(el)
                        if persistence_elapsed_s is None or el_f > float(persistence_elapsed_s or 0):
                            persistence_elapsed_s = round(el_f, 1)
                    except (TypeError, ValueError):
                        pass
        except Exception:
            pass
        if persistence_required_s is None:
            try:
                from src.core.strategy_config_manager import config_manager
                ap = config_manager.get_category('adaptive_persistence') or {}
                persistence_required_s = float(
                    ap.get('base_persistence_seconds')
                    or ap.get('default_seconds')
                    or 15
                )
            except Exception:
                persistence_required_s = 15.0

        conf_details = {
            "enabled": confirmation_required,
            "mode": "time_persistence",
            "required_seconds": persistence_required_s if confirmation_required else 0,
        }
        if confirmation_required and persistence_elapsed_s is not None and persistence_elapsed_s > 0:
            conf_details["elapsed_seconds"] = persistence_elapsed_s
        health["filters"].append({
            "name": "Signal Confirmation",
            "status": "active" if confirmation_required else "disabled",
            "details": conf_details,
        })
        
        trend_alignment = bool(strategy_settings.get('trend_alignment', True))
        health["filters"].append({
            "name": "Trend Alignment Filter",
            "status": "active" if trend_alignment else "disabled",
            "details": {
                "enabled": trend_alignment,
                "ema_check": "EMA trend filter" if trend_alignment else "off"
            }
        })
        
        use_greeks = bool(strategy_settings.get('use_greeks', True))
        health["filters"].append({
            "name": "Greeks Analysis",
            "status": "active" if use_greeks else "disabled",
            "details": {
                "enabled": use_greeks,
                "metrics": "Delta, Theta, Vega" if use_greeks else "disabled"
            }
        })
        
        # Prefer DB; fall back to runtime app flag
        profit_bias_enabled = bool(
            strategy_settings.get('profit_bias_enabled', getattr(app, 'profit_bias_enabled', False))
        )
        health["filters"].append({
            "name": "Profit Bias Filter",
            "status": "active" if profit_bias_enabled else "disabled",
            "details": {
                "enabled": profit_bias_enabled,
                "pcr_based": profit_bias_enabled
            }
        })
        
        # WebSocket
        ws_connected = False
        if hasattr(app, 'ws') and app.ws:
            # Use the proper attribute from CrudeATMWebSocket
            ws_connected = getattr(app.ws, 'ws_connected', False)
            
        health["filters"].append({
            "name": "WebSocket Connection",
            "status": "active" if ws_connected else "warning",
            "details": {
                "connected": ws_connected,
                "reconnects": getattr(app.ws, '_ws_reconnect_count', 0) if hasattr(app, 'ws') and app.ws else 0
            }
        })
        
        return JSONResponse(content={
            "success": True,
            "health": health
        })
    except Exception as e:
        logger.error(f"Error getting filter health: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

@app.get("/strategy_params")
async def get_strategy_params(request: Request):
    """Get current strategy parameters (Postgres SSOT via live strategy — no reload on GET)."""
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    
    # Do NOT reload on every GET — that could fight live Postgres SSOT / in-memory state.
    # Use POST /api/config or /api/reload_strategy_params for explicit reload.
    try:
        current_params = app.ws.strategy_ce.get_params()
        return JSONResponse(content=current_params)
    except Exception as e:
        logger.error(f"❌ Failed to get strategy params: {e}")
        return JSONResponse(content={"error": "Failed to load strategy parameters"}, status_code=500)

@app.post("/strategy_params")
async def update_strategy_params(request: Request):
    """Update strategy parameters"""
    if not hasattr(app, 'ws') or not app.ws:
        return JSONResponse(content={"error": "WebSocket not initialized"}, status_code=500)
    
    # Require API key only for mutating POST
    api_key = request.headers.get('X-API-Key') or request.query_params.get('api_key')
    expected = getattr(config, 'API_KEY', None)
    if expected and api_key != expected:
        return JSONResponse(content={'error': 'unauthorized'}, status_code=401)
    if not expected:
        remote = request.client.host if request.client else '127.0.0.1'
        if remote not in ('127.0.0.1', '::1'):
            return JSONResponse(content={'error': 'unauthorized'}, status_code=401)
    
    params = await request.json()
    logger.info(f"Received strategy parameter update: {params}")
    
    # Use the proper update_parameters method for both strategies
    for strat in [app.ws.strategy_ce, app.ws.strategy_pe]:
        strat.update_parameters(params)
    
    logger.info("Strategy parameters updated successfully")
    return JSONResponse(content={"status": "ok"})



# NOTE: /dashboard and / routes moved to src/api/routes/legacy_views.py

# Native /ws removed — React uses Socket.IO only (useSocketIO).
# useReconnectingWebSocket.js deleted with this endpoint.

# NOTE: /trade, /paper_trade, /signals, /unified_dashboard routes moved to src/api/routes/legacy_views.py
# NOTE: /api/ohlc_data route moved to src/api/routes/ohlc.py

# Keep get_ohlc_data function here as it's used by other parts of the app
@app.get('/api/ohlc_data_legacy')
async def api_ohlc_data_legacy(interval: str = '1min', limit: int = 100):
    """🎯 API: OHLC Data for Charts (LEGACY - use /api/ohlc_data instead)"""
    try:
        # Get OHLC data from the existing endpoint logic
        ohlc_data = get_ohlc_data(interval=interval, limit=limit)

        # Normalize timestamps to IST ISO strings for consistent display on charts
        def _norm_list(arr):
            out = []
            for rec in arr or []:
                rec = dict(rec)
                ts = rec.get('timestamp')
                if ts is not None:
                    rec['timestamp'] = _to_ist_iso(ts)
                out.append(rec)
            return out

        ohlc_data = {
            'fut': _norm_list(ohlc_data.get('fut')),
            'ce': _norm_list(ohlc_data.get('ce')),
            'pe': _norm_list(ohlc_data.get('pe')),
        }
        
        return {
            'status': 'success',
            'data': ohlc_data,
            'interval': interval,
            'limit': limit,
            'timestamp': datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"❌ OHLC API error: {e}")
        return JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=500)


@app.get('/api/order_history')
async def api_order_history():
    """🎯 API: Consolidated Order History (Live + Paper)"""
    try:
        # Get live orders
        live_orders = []
        try:
            orders_data = get_live_orders()
            if orders_data and 'orders' in orders_data:
                live_orders = orders_data['orders'][:20]  # Last 20 orders
        except Exception as e:
            logger.warning(f"⚠️ Could not fetch live orders: {e}")
        
        # Get paper trades from trading manager
        paper_trades = []
        try:
            if hasattr(app, 'trading_manager') and app.trading_manager:
                paper_trades = app.trading_manager.get_recent_trades(limit=20)
        except Exception as e:
            logger.warning(f"⚠️ Could not fetch paper trades: {e}")
        
        return {
            'status': 'success',
            'data': {
                'live_orders': live_orders,
                'paper_trades': paper_trades,
                'total_live': len(live_orders),
                'total_paper': len(paper_trades)
            },
            'timestamp': datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"❌ Order History API error: {e}")
        return JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=500)


@app.get('/api/profit_report')
async def api_profit_report(request: Request):
    """Serve the latest cached Profit Analytics report without blocking.

    This endpoint never blocks signals or other UI elements; if no report is
    available yet, it returns a lightweight status message. A background thread
    computes and refreshes the cache periodically.
    """
    try:
        # Lazily ensure the monitor is running
        _ensure_profit_monitor_running(app)

        # Distinguish "no session" from "session warming" — otherwise UI spins forever
        try:
            sess = session_manager.get_session_sync() if session_manager else {}
        except Exception:
            sess = {}
        session_active = bool(sess.get('active')) or bool(getattr(getattr(app, 'ws', None), '_session_alive', False) and getattr(app, 'ws', None))
        instrument = sess.get('instrument') or getattr(getattr(app, 'ws', None), 'instrument_name', None)

        report = getattr(app, 'latest_profit_report', None)
        if not session_active:
            return JSONResponse(content={
                'status': 'no_session',
                'message': 'No trading session active. Start an instrument from Welcome to load Performance.',
                'summary': 'Start a session (e.g. CRUDEOIL) to begin analysis.',
                'trades': [],
                'top_profit_trades': [],
                'total_opportunities': 0,
                'generated_at': None,
                'instrument': instrument,
            }, status_code=200)
        if not report:
            return JSONResponse(content={
                'status': 'warming_up',
                'message': f'Waiting for {instrument or "session"} option chain ticks...',
                'summary': 'Option chain snapshot not ready yet (usually 30–90s after session start).',
                'trades': [],
                'top_profit_trades': [],
                'total_opportunities': 0,
                'generated_at': None,
                'instrument': instrument,
            }, status_code=200)

        # 🎯 Transform backend format to frontend expected format
        payload = dict(report)
        payload.setdefault('status', 'ok')
        
        # Map 'top_profit_trades' → 'trades' for frontend
        if 'top_profit_trades' in payload and 'trades' not in payload:
            payload['trades'] = payload['top_profit_trades']
        
        # Generate summary from market_sentiment if not present
        if 'summary' not in payload and 'market_sentiment' in payload:
            sentiment = payload['market_sentiment']
            total_opps = payload.get('total_opportunities', 0)
            summary_parts = []
            if sentiment.get('pcr'):
                pcr = sentiment['pcr']
                bias = 'Bullish' if pcr < 0.8 else ('Bearish' if pcr > 1.2 else 'Neutral')
                summary_parts.append(f"PCR: {pcr:.2f} ({bias})")
            if sentiment.get('iv_rank'):
                summary_parts.append(f"IV Rank: {sentiment['iv_rank']}")
            if total_opps > 0:
                summary_parts.append(f"{total_opps} opportunities found")
            payload['summary'] = " | ".join(summary_parts) if summary_parts else "Analyzing market opportunities..."
        
        # Add generated label for timestamp display
        if 'generated_at' in payload and payload['generated_at']:
            try:
                from datetime import datetime
                gen_time = datetime.fromisoformat(payload['generated_at'].replace('Z', '+00:00'))
                payload['generatedLabel'] = gen_time.strftime('%H:%M:%S')
            except:
                payload['generatedLabel'] = 'Just now'
        
        return payload
    except Exception as e:
        logger.error(f"Profit report API error: {e}")
        return JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=500)


# ---------------------------------------------------------------------------
# Trade endpoint consumed by UI Trade tab
# ---------------------------------------------------------------------------
@app.post('/api/trade', response_model=TradeResponse, responses={400: {"model": ErrorResponse}})
@require_api_key
async def api_trade(request: Request):
    """Place MARKET/LIMIT order via Broker wrapper and return order_id or error."""
    try:
        data = await request.json() or {}
        logger.info(f"[API/TRADE] Received order request: {data}")

        # Validate using Pydantic model
        is_valid, result = validate_request_body(TradeRequest, data)
        if not is_valid:
            logger.error(f"[API/TRADE] Validation failed: {result}")
            return JSONResponse(content=result, status_code=400)
        
        trade_req: TradeRequest = result
        qty = trade_req.qty
        side = trade_req.side

        # obtain broker instance
        broker = getattr(app, 'broker', None)
        if broker is None:
            logger.error("[API/TRADE] Broker not initialized")
            return JSONResponse(content={'error': 'broker not initialised'}, status_code=500)

        logger.info(f"[API/TRADE] Placing order: symbol_token={trade_req.symbol_token}, trading_symbol={trade_req.trading_symbol}, side={side}, qty={qty}")
        
        order_resp = broker.place_order(
            symbol_token=trade_req.symbol_token,
            trading_symbol=trade_req.trading_symbol,
            side=side,
            qty=qty,
            order_type=trade_req.order_type,
            price=trade_req.price,
        )
        
        logger.info(f"[API/TRADE] Broker response: {order_resp}")
        
        # Add order to local tracking history
        order_tracking_data = {
            'order_id': order_resp.get('order_id', 'UNKNOWN'),
            'symbol_token': trade_req.symbol_token,
            'trading_symbol': trade_req.trading_symbol, 
            'side': side,
            'qty': qty,
            'order_type': trade_req.order_type,
            'price': trade_req.price,
            'source': 'MANUAL',
            'broker_response': order_resp
        }
        add_order_to_history(order_tracking_data)
        
        status_code = 200 if 'error' not in order_resp else 500
        return JSONResponse(content=order_resp, status_code=status_code)
        
    except Exception as e:
        logger.error(f"[API/TRADE] Unexpected error: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={'error': f'Internal server error: {str(e)}'}, status_code=500)

# =============================================================================
# HELPER FUNCTIONS FOR API ENDPOINTS
# =============================================================================

def get_ohlc_data(interval='1min', limit=100):
    """Get OHLC data for API endpoints using existing TradingManager aggregation."""
    try:
        # Get the trading manager instance
        trading_manager = getattr(app, 'trading_manager', None)
        if not trading_manager:
            logger.warning("No trading manager available for OHLC data")
            return {'fut': [], 'ce': [], 'pe': []}
        
        # Use the aggregate_ohlc method to get current OHLC data
        # Convert interval to match the internal format (e.g., '1min' -> '1T')
        internal_interval = interval.replace('min', 'T') if 'min' in interval else interval
        
        ohlc_fut, ohlc_ce, ohlc_pe = trading_manager.aggregate_ohlc(interval=internal_interval)
        
        # Convert DataFrames to dictionaries for JSON serialization
        def df_to_dict(df):
            if df.empty:
                return []
            # Take last 'limit' rows
            limited_df = df.tail(limit) if len(df) > limit else df
            # Convert to records format for charts
            return limited_df.to_dict('records')
        
        result = {
            'fut': df_to_dict(ohlc_fut),
            'ce': df_to_dict(ohlc_ce), 
            'pe': df_to_dict(ohlc_pe)
        }
        
        logger.info(f"Retrieved OHLC data - FUT: {len(result['fut'])}, CE: {len(result['ce'])}, PE: {len(result['pe'])} rows")
        return result
        
    except Exception as e:
        logger.error(f"Error getting OHLC data: {str(e)}")
        return {'fut': [], 'ce': [], 'pe': []}

def get_live_orders():
    """Get live orders from broker using existing broker interface."""
    try:
        # Get the broker instance from app
        broker = getattr(app, 'broker', None)
        if not broker:
            logger.warning("No broker instance available for live orders")
            return {'orders': [], 'message': 'No broker connected'}
        
        # Use the broker's get_order_book method
        order_book_response = broker.get_order_book()
        
        if order_book_response.get('status') and order_book_response.get('data'):
            orders = order_book_response['data']
            logger.info(f"Retrieved {len(orders)} live orders from broker")
            return {
                'orders': orders,
                'message': f'Retrieved {len(orders)} orders from broker',
                'timestamp': datetime.now().isoformat()
            }
        else:
            logger.warning(f"Failed to get live orders: {order_book_response.get('message', 'Unknown error')}")
            return {
                'orders': [],
                'message': order_book_response.get('message', 'No orders available'),
                'timestamp': datetime.now().isoformat()
            }
            
    except Exception as e:
        logger.error(f"Error getting live orders: {str(e)}")
        return {
            'orders': [],
            'message': f'Error: {str(e)}',
            'timestamp': datetime.now().isoformat()
        }

# =============================================================================
# ORDER TRACKING & HISTORY
# =============================================================================

# In-memory order tracking store
order_history = []
order_history_lock = threading.Lock()
_live_trading_state_lock = threading.Lock()

# =============================================================================
# REAL-TIME OHLC STREAMING AGGREGATOR (interval-accurate candles)
# =============================================================================
_STREAM_INTERVAL_MAP = {
    '1s': 1,
    '5s': 5,
    '10s': 10,
    '30s': 30,
    '1min': 60,
    '3min': 180,
    '5min': 300,
    '15min': 900,
    '30min': 1800,
    '1hour': 3600,
    '1h': 3600,
}
_stream_interval_key = '1s'  # Default to 1 second to match frontend
_stream_interval_sec = _STREAM_INTERVAL_MAP[_stream_interval_key]
_stream_candles = {
    'FUT': None,
    'CE': None,
    'PE': None,
}
_stream_lock = threading.Lock()

# ═══════════════════════════════════════════════════════════════════════════════
# 🚀 OHLC MEMORY CACHE - WebSocket-First Architecture
# ~1.5 trading days of 1m bars (MCX long session) + higher TF aggregates
# ═══════════════════════════════════════════════════════════════════════════════
from collections import deque

_OHLC_CACHE_SIZE = 1500  # Candles per interval per type (≥1 session + prior day)

# Initialize cache for all intervals and types
_ohlc_cache = {
    interval: {
        'FUT': deque(maxlen=_OHLC_CACHE_SIZE),
        'CE': deque(maxlen=_OHLC_CACHE_SIZE),
        'PE': deque(maxlen=_OHLC_CACHE_SIZE),
        'SPOT': deque(maxlen=_OHLC_CACHE_SIZE),  # For indices like NIFTY
    }
    for interval in _STREAM_INTERVAL_MAP.keys()
}
_ohlc_cache_lock = threading.Lock()
# Which instrument currently owns the shared OHLC buckets (prevents CRUDE→NIFTY bleed)
_ohlc_cache_instrument = None

# Track subscribed clients per interval
_ohlc_subscribers = {}  # { sid: interval }
_subscribers_lock = threading.Lock()

def _clear_stream_ohlc_caches(reason: str = '') -> None:
    """Drop in-memory stream buckets + OHLC cache so NIFTY bars never seed CRUDE charts."""
    global _stream_candles, _ohlc_cache_instrument
    with _stream_lock:
        for k in list(_stream_candles.keys()):
            _stream_candles[k] = None
    with _ohlc_cache_lock:
        for interval in _ohlc_cache:
            for tick_type in _ohlc_cache[interval]:
                _ohlc_cache[interval][tick_type].clear()
        _ohlc_cache_instrument = None
    logger.info(f"🧹 Cleared stream OHLC caches ({reason or 'unspecified'})")


def _set_ohlc_cache_instrument(instrument: str) -> None:
    """Mark which session instrument owns the shared chart cache."""
    global _ohlc_cache_instrument
    with _ohlc_cache_lock:
        _ohlc_cache_instrument = (instrument or '').strip().upper() or None


def get_ohlc_cache_instrument() -> str:
    with _ohlc_cache_lock:
        return _ohlc_cache_instrument or ''


def _add_candle_to_cache(interval: str, tick_type: str, candle: dict):
    """Add a closed candle to the memory cache (reject zero/invalid prices — spike guard)."""
    try:
        c = float((candle or {}).get('close') or 0)
        o = float((candle or {}).get('open') or 0)
        if c <= 0 or o <= 0:
            return
    except (TypeError, ValueError):
        return
    with _ohlc_cache_lock:
        if interval in _ohlc_cache and tick_type in _ohlc_cache[interval]:
            _ohlc_cache[interval][tick_type].append(candle)

def _ist_session_open_cutoff_utc():
    """UTC datetime for today's NSE/FO open (09:15 IST). Used to drop yesterday option bars."""
    try:
        import pytz
        from datetime import datetime as _dt
        ist = pytz.timezone('Asia/Kolkata')
        now = _dt.now(ist)
        open_ist = now.replace(hour=9, minute=15, second=0, microsecond=0)
        return open_ist.astimezone(pytz.UTC)
    except Exception:
        return None


def _filter_bars_since_session_open(bars: list) -> list:
    """Drop candles before today's 09:15 IST (yesterday→today option premium cliffs)."""
    if not bars:
        return []
    cutoff = _ist_session_open_cutoff_utc()
    if cutoff is None:
        return list(bars)
    kept = []
    for b in bars:
        ts = (b or {}).get('timestamp') or (b or {}).get('ts') or (b or {}).get('time')
        if ts is None:
            kept.append(b)
            continue
        try:
            if isinstance(ts, (int, float)):
                # ms vs seconds
                tsf = float(ts)
                if tsf > 1e12:
                    tsf = tsf / 1000.0
                dt = datetime.utcfromtimestamp(tsf).replace(tzinfo=pytz.UTC)
            else:
                dt = pd.to_datetime(ts, utc=True).to_pydatetime()
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=pytz.UTC)
            if dt >= cutoff:
                kept.append(b)
        except Exception:
            kept.append(b)
    return kept


def _get_cached_candles(interval: str) -> dict:
    """Get all cached candles for an interval"""
    with _ohlc_cache_lock:
        if interval not in _ohlc_cache:
            return {'fut': [], 'ce': [], 'pe': [], 'spot': []}
        
        fut_data = list(_ohlc_cache[interval].get('FUT', []))
        spot_data = list(_ohlc_cache[interval].get('SPOT', []))
        
        # 🚀 For indices like NIFTY, SPOT is the underlying - merge into 'fut' for frontend
        # If we have SPOT data but no FUT data, use SPOT as 'fut'
        if not fut_data and spot_data:
            fut_data = spot_data

        # Ship today-since-open only. Yesterday bars inflate counts so the history
        # gate skips hydrate, then live ticks paint a 15:30→11:xx diagonal gap.
        fut_data = _filter_bars_since_session_open(fut_data)
        spot_data = _filter_bars_since_session_open(spot_data)
        ce_data = _filter_bars_since_session_open(list(_ohlc_cache[interval].get('CE', [])))
        pe_data = _filter_bars_since_session_open(list(_ohlc_cache[interval].get('PE', [])))
        
        return {
            'fut': fut_data,
            'ce': ce_data,
            'pe': pe_data,
            'spot': spot_data,
        }


def seed_stream_ohlc_cache_from_1m_rows(
    tick_type: str,
    rows,
    source: str = 'history',
    interval: str = '1min',
):
    """Write tick-built bars into the Socket.IO chart cache (FUT/CE/PE/SPOT).

    Runtime Angel/broker dual-path is refused. Cold-start source
    ``angel_cold_start`` is allowed only when ensure_chart_history_ready
    has already written those bars into QuestDB SSOT (or is seeding both).
    """
    ttype = str(tick_type or '').upper()
    src = str(source or 'history').strip().lower()
    iv = str(interval or '1min').strip() or '1min'
    if src in ('angel', 'broker', 'getcandledata'):
        logger.warning(
            f"📈 Chart OHLC seed refused broker source={source!r} for {ttype} "
            "(use angel_cold_start only via ensure_chart_history_ready)"
        )
        return {'ok': False, 'error': 'broker_ohlc_refused', 'source': source}
    if ttype not in ('FUT', 'SPOT', 'CE', 'PE'):
        return {'ok': False, 'error': f'bad tick_type {tick_type}'}
    if iv not in _ohlc_cache:
        return {'ok': False, 'error': f'bad interval {interval}'}

    def _ts(value):
        if value is None:
            return None
        if isinstance(value, datetime):
            return value
        if hasattr(value, 'to_pydatetime'):
            try:
                return value.to_pydatetime()
            except Exception:
                pass
        s = str(value).strip().replace('Z', '')
        if not s:
            return None
        for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                return datetime.strptime(s[:26], fmt)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(s[:26])
        except ValueError:
            return None

    parsed = []
    for raw in rows or []:
        if not isinstance(raw, dict):
            continue
        ts = _ts(raw.get('ts') or raw.get('timestamp') or raw.get('time') or raw.get('datetime'))
        try:
            o = float(raw.get('o', raw.get('open')))
            h = float(raw.get('h', raw.get('high')))
            l = float(raw.get('l', raw.get('low')))
            c = float(raw.get('c', raw.get('close')))
            v = float(raw.get('v', raw.get('volume', 0.0)) or 0.0)
        except (TypeError, ValueError):
            continue
        # Reject zero/negative prices — these paint the vertical spike to ~0
        if ts is None or not (c > 0 and o > 0 and h > 0 and l > 0):
            continue
        bar_start = ts.replace(second=0, microsecond=0) if iv == '1min' else ts
        ts_iso = bar_start.isoformat()
        parsed.append({
            'ts': ts_iso,
            'timestamp': ts_iso,
            'open': o,
            'high': max(h, o, c),
            'low': min(l, o, c),
            'close': c,
            'volume': v,
            'oi': int(raw.get('oi') or 0),
        })

    by_key = {}
    for b in parsed:
        by_key[b['ts']] = b
    bars = [by_key[k] for k in sorted(by_key.keys())][-_OHLC_CACHE_SIZE:]
    if not bars:
        logger.info(f"📈 Chart OHLC seed skipped empty ({source}) {ttype}/{iv}")
        return {'ok': False, 'n': 0}

    with _ohlc_cache_lock:
        bucket = _ohlc_cache.get(iv, {}).get(ttype)
        if bucket is None:
            return {'ok': False, 'error': f'missing bucket {ttype}/{iv}'}
        existing_n = len(bucket)
        # History/QuestDB/Angel cold-start: MERGE by minute so mid-session holes
        # (stream pause → cliff at 11:25→13:10) get filled even if count isn't bigger.
        # Redis rebuilds stay count-guarded so a short rebuild can't wipe live series.
        merge_sources = ('questdb', 'history', 'angel_cold_start', 'questdb_gapfill')
        if src in merge_sources and existing_n > 0:
            by_ts = {}
            for b in bucket:
                key = str((b or {}).get('ts') or (b or {}).get('timestamp') or '')
                if key:
                    by_ts[key] = b
            for b in bars:
                key = str((b or {}).get('ts') or (b or {}).get('timestamp') or '')
                if key:
                    by_ts[key] = b  # incoming history wins on same minute
            merged = [by_ts[k] for k in sorted(by_ts.keys())][-_OHLC_CACHE_SIZE:]
            if len(merged) <= existing_n and len(bars) < existing_n:
                logger.info(
                    f"📈 Chart OHLC merge kept {ttype}/{iv}: "
                    f"have={existing_n} incoming={len(bars)} merged={len(merged)}"
                )
                return {'ok': False, 'n': existing_n, 'skipped': 'not_richer'}
            bucket.clear()
            bucket.extend(merged)
            bars = merged
        else:
            # Never replace a longer live series with a shorter Redis rebuild
            if existing_n > 0 and len(bars) <= existing_n:
                logger.info(
                    f"📈 Chart OHLC seed kept richer {ttype}/{iv}: "
                    f"have={existing_n} new={len(bars)}"
                )
                return {'ok': False, 'n': existing_n, 'skipped': 'not_richer'}
            bucket.clear()
            bucket.extend(bars)
        # Index chart uses SPOT as underlying — mirror into FUT when FUT is thinner
        if ttype == 'SPOT':
            fut = _ohlc_cache.get(iv, {}).get('FUT')
            if fut is not None and len(fut) < len(bars):
                fut.clear()
                fut.extend(bars)

    # Keep higher TFs in sync so 5m/15m/1h charts are not empty after instrument start
    if iv in ('1min', '1m') and source in ('angel_cold_start', 'questdb', 'history'):
        try:
            _resample_1m_into_higher_intervals(ttype)
        except Exception as resample_err:
            logger.debug(f"Higher-TF resample skipped: {resample_err}")

    logger.info(f"📈 Chart OHLC seeded ({source}) {ttype}/{iv}: n={len(bars)}")
    return {'ok': True, 'n': len(bars), 'tick_type': ttype, 'interval': iv}


def _resample_1m_into_higher_intervals(tick_type: str) -> None:
    """Build 3m/5m/15m/30m/1h caches from the 1m bucket for this tick type."""
    ttype = str(tick_type or '').upper()
    if ttype not in ('FUT', 'SPOT', 'CE', 'PE'):
        return
    higher = (
        ('3min', 3),
        ('5min', 5),
        ('15min', 15),
        ('30min', 30),
        ('1hour', 60),
        ('1h', 60),
    )
    with _ohlc_cache_lock:
        src = list(_ohlc_cache.get('1min', {}).get(ttype) or [])
    if len(src) < 2:
        return

    def _parse_ts(bar):
        raw = bar.get('ts') or bar.get('timestamp') or bar.get('time')
        if isinstance(raw, datetime):
            return raw.replace(second=0, microsecond=0)
        s = str(raw or '').strip().replace('Z', '')
        for fmt in ('%Y-%m-%dT%H:%M:%S.%f', '%Y-%m-%dT%H:%M:%S', '%Y-%m-%d %H:%M:%S'):
            try:
                return datetime.strptime(s[:26], fmt).replace(second=0, microsecond=0)
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(s[:26]).replace(second=0, microsecond=0)
        except ValueError:
            return None

    parsed = []
    for bar in src:
        ts = _parse_ts(bar)
        if ts is None:
            continue
        try:
            o = float(bar['open']); h = float(bar['high']); l = float(bar['low']); c = float(bar['close'])
            v = float(bar.get('volume') or 0)
        except (TypeError, ValueError, KeyError):
            continue
        if c <= 0 or o <= 0:
            continue
        parsed.append((ts, o, h, l, c, v, int(bar.get('oi') or 0)))
    if not parsed:
        return

    for iv_key, minutes in higher:
        if iv_key not in _ohlc_cache:
            continue
        buckets = {}
        for ts, o, h, l, c, v, oi in parsed:
            # Floor to interval boundary (minute-of-day)
            total_min = ts.hour * 60 + ts.minute
            floored = total_min - (total_min % minutes)
            key = ts.replace(hour=floored // 60, minute=floored % 60, second=0, microsecond=0)
            b = buckets.get(key)
            if b is None:
                buckets[key] = {
                    'ts': key.isoformat(),
                    'timestamp': key.isoformat(),
                    'open': o, 'high': h, 'low': l, 'close': c,
                    'volume': v, 'oi': oi,
                }
            else:
                b['high'] = max(b['high'], h)
                b['low'] = min(b['low'], l)
                b['close'] = c
                b['volume'] = float(b.get('volume') or 0) + v
                b['oi'] = oi
        bars = [buckets[k] for k in sorted(buckets.keys())][-_OHLC_CACHE_SIZE:]
        with _ohlc_cache_lock:
            dest = _ohlc_cache.get(iv_key, {}).get(ttype)
            if dest is None:
                continue
            dest.clear()
            dest.extend(bars)
            if ttype == 'SPOT':
                fut = _ohlc_cache.get(iv_key, {}).get('FUT')
                if fut is not None and len(fut) < len(bars):
                    fut.clear()
                    fut.extend(bars)
        logger.info(f"📈 Resampled {ttype}/1min → {iv_key}: n={len(bars)}")


def _chart_min_candles() -> int:
    """Hard gate: chart/session history must reach this many 1m bars before ready."""
    try:
        n = int(os.getenv('CHART_MIN_CANDLES', '200'))
    except (TypeError, ValueError):
        n = 200
    return max(50, min(n, 500))


def _resolve_chart_underlying_type(ws) -> str:
    """Return the QuestDB tick `type` for the chart underlying (FUT or SPOT).

    Must match instruments.json `underlying_source` / symbol_manager — NIFTY indexes
    write SPOT; MCX commodities write FUT. Hardcoding FUT is what made NIFTY charts
    look "fine yesterday on CRUDE" and empty today.
    """
    src = str(getattr(ws, '_underlying_source', None) or '').strip().upper()
    if src in ('FUT', 'SPOT'):
        return src
    sm = getattr(ws, 'symbol_manager', None)
    if sm is not None and bool(getattr(sm, 'use_index_spot', False)):
        return 'SPOT'
    return 'FUT'


def _hydrate_ohlc_cache_from_questdb(interval: str, minutes_back: int = 240) -> bool:
    """Fill thin chart cache from QuestDB mcx_ticks only (single path, no fallbacks).

    SSOT for durable chart history is QuestDB. If this returns thin/empty, fix ILP writes.
    Underlying type comes from session (SPOT for indices, FUT for MCX) — never assume FUT.
    """
    ws = getattr(app, 'ws', None) if 'app' in globals() else None
    if ws is None:
        logger.error("Chart hydrate refused — app.ws not ready")
        return False

    iv = str(interval or '1min')
    if iv not in ('1min', '1m'):
        logger.error(
            f"Chart hydrate refused for interval={iv} — "
            "QuestDB mcx_ticks→1m is the only supported chart hydrate"
        )
        return False

    instrument = (
        str(getattr(ws, 'instrument_name', None) or _current_session_instrument() or '')
        .strip()
        .upper()
    )
    if not instrument:
        logger.error("Chart hydrate refused — instrument_name empty")
        return False

    underlying = _resolve_chart_underlying_type(ws)
    # Only the session underlying + option legs — do not query the wrong sibling
    # (FUT when source is SPOT) and treat empty as a hard ERROR.
    hydrate_types = (underlying, 'CE', 'PE')

    # CE/PE ticks are stored as symbol=NIFTY (index name) for ALL strikes.
    # Without token filter, ATM roll mixes 25850CE (~₹80) with 25950CE (~₹38) → chart spike.
    def _leg_token(ttype: str) -> str:
        t = str(ttype or '').upper()
        info = None
        if t == 'CE':
            info = getattr(ws, 'ce_info', None) or {}
        elif t == 'PE':
            info = getattr(ws, 'pe_info', None) or {}
        elif t in ('SPOT', 'FUT'):
            # Prefer explicit spot/fut info when present
            info = getattr(ws, 'spot_info', None) or getattr(ws, 'fut_info', None) or {}
        tok = str((info or {}).get('token') or '').strip()
        if tok:
            return tok
        # Fallback: token_type_map reverse lookup
        for k, v in (getattr(ws, 'token_type_map', None) or {}).items():
            if str(v).upper() == t:
                return str(k)
        return ''

    host = os.getenv('QUESTDB_HTTP_HOST', os.getenv('QUESTDB_HOST', 'localhost'))
    port = os.getenv('QUESTDB_HTTP_PORT', '9000')
    if str(host).startswith('http://') or str(host).startswith('https://'):
        base = str(host).rstrip('/')
    else:
        base = f"http://{host}:{port}"

    logger.info(
        f"📊 Chart hydrate QuestDB path: symbol={instrument} underlying={underlying} "
        f"types={list(hydrate_types)} minutes_back={minutes_back}"
    )

    seeded_any = False
    underlying_rows = 0
    for ttype in hydrate_types:
        token_filter = ''
        # Prefer today-since-open lookback so yesterday bars don't fake a "full" chart
        lookback_m = int(minutes_back)
        try:
            import pytz
            from datetime import datetime as _dt
            _ist = pytz.timezone('Asia/Kolkata')
            _now = _dt.now(_ist)
            _open = _now.replace(hour=9, minute=15, second=0, microsecond=0)
            if _now >= _open:
                lookback_m = max(30, int((_now - _open).total_seconds() / 60) + 5)
            else:
                lookback_m = 30
        except Exception:
            lookback_m = min(lookback_m, 400)

        if ttype in ('CE', 'PE'):
            leg_tok = _leg_token(ttype)
            if not leg_tok:
                logger.warning(
                    f"QuestDB chart hydrate skip {ttype}: ATM token unknown "
                    f"(would mix strikes and spike the chart)"
                )
                continue
            # Escape single quotes in token (numeric tokens are fine)
            safe_tok = leg_tok.replace("'", "''")
            token_filter = f" AND token = '{safe_tok}' "
            logger.info(
                f"📊 Chart hydrate {ttype} filtered to ATM token={leg_tok} "
                f"today-only lookback={lookback_m}m"
            )
        else:
            logger.info(
                f"📊 Chart hydrate {ttype} today-only lookback={lookback_m}m"
            )

        sql = (
            "SELECT timestamp, first(ltp) AS open, max(ltp) AS high, "
            "min(ltp) AS low, last(ltp) AS close, last(volume) AS volume "
            f"FROM mcx_ticks WHERE symbol = '{instrument}' AND type = '{ttype}' "
            f"{token_filter}"
            f"AND timestamp > dateadd('m', -{int(lookback_m)}, now()) "
            "SAMPLE BY 1m ALIGN TO CALENDAR ORDER BY timestamp"
        )
        try:
            resp = requests.get(f"{base}/exec", params={"query": sql}, timeout=8)
        except Exception as e:
            logger.error(f"QuestDB chart hydrate request failed for {ttype}: {e}")
            raise
        if resp.status_code != 200:
            logger.error(
                f"QuestDB chart hydrate HTTP {resp.status_code} for {ttype}: "
                f"{resp.text[:200]}"
            )
            raise RuntimeError(f"QuestDB chart hydrate HTTP {resp.status_code} for {ttype}")

        payload = resp.json()
        cols = [c.get('name') for c in (payload.get('columns') or [])]
        rows = payload.get('dataset') or []
        if not cols or not rows:
            # Underlying empty = hard ERROR. CE/PE empty early session = warn only.
            if ttype == underlying:
                logger.error(
                    f"QuestDB chart hydrate empty for {instrument}/{ttype} "
                    f"(underlying={underlying}, minutes_back={minutes_back}). "
                    f"Fix ILP writes for this type — chart will stay thin."
                )
            else:
                logger.warning(
                    f"QuestDB chart hydrate empty for {instrument}/{ttype} "
                    f"(minutes_back={minutes_back})"
                )
            continue

        if ttype == underlying:
            underlying_rows = len(rows)

        df = pd.DataFrame(rows, columns=cols)
        res = seed_stream_ohlc_cache_from_1m_rows(
            ttype,
            df.to_dict('records'),
            source='questdb',
            interval=iv,
        )
        # ok=True (wrote bars) OR skipped not_richer (cache already better) both count
        if res.get('ok') or res.get('skipped') == 'not_richer':
            seeded_any = True
            if res.get('ok'):
                logger.info(
                    f"📈 QuestDB chart seeded {ttype}/{iv}: n={res.get('n')} "
                    f"symbol={instrument} underlying={underlying}"
                )
            else:
                logger.info(
                    f"📈 QuestDB chart hydrate kept richer {ttype}/{iv}: "
                    f"cache={res.get('n')} questdb_rows={len(rows)} "
                    f"symbol={instrument}"
                )

    # Only fail hard when QuestDB returned no underlying bars (real ILP gap).
    # "Kept richer" above is success — do not scream about ILP in that case.
    if underlying_rows == 0:
        logger.error(
            f"❌ Chart underlying hydrate failed: {instrument}/{underlying} "
            f"rows=0. ILP must write type={underlying}."
        )
        return False
    if not seeded_any:
        logger.error(
            f"❌ Chart underlying hydrate failed: {instrument}/{underlying} "
            f"rows={underlying_rows} but cache seed refused."
        )
        return False
    return True

def _floor_time_to_interval(dt: datetime, interval_sec: int) -> datetime:
    epoch = int(dt.timestamp())
    floored = epoch - (epoch % interval_sec)
    return datetime.fromtimestamp(floored, tz=dt.tzinfo)

def _current_session_instrument() -> str:
    try:
        if hasattr(app, 'ws') and app.ws and getattr(app.ws, 'instrument_name', None):
            return str(app.ws.instrument_name).upper()
    except Exception:
        pass
    return ''


def _update_stream_ohlc(tick_type: str, ltp: float, volume: float, tick_time: datetime, oi: int = 0):
    """Update in-memory OHLC for tick_type and return candle dict.
    Returns closed candle when bucket rolls, or in-progress candle for longer intervals.
    """
    global _stream_candles
    try:
        if tick_type not in ('FUT', 'CE', 'PE', 'SPOT'):
            return None
        instrument = _current_session_instrument()
        with _stream_lock:
            bucket_start = _floor_time_to_interval(tick_time, _stream_interval_sec)
            state = _stream_candles.get(tick_type)
            if state is None:
                _stream_candles[tick_type] = state = {
                    'start': bucket_start,
                    'open': ltp,
                    'high': ltp,
                    'low': ltp,
                    'close': ltp,
                    'volume': volume or 0.0,
                    'oi': oi or 0,  # 📊 Track OI
                    'tick_count': 1,
                }
                # Emit in-progress immediately so CE/PE charts paint on first live tick
                # (1min buckets otherwise stay empty until close / every-10-ticks)
                in_progress_ts = bucket_start.isoformat()
                return {
                    'type': 'fut' if tick_type == 'SPOT' else tick_type,
                    'interval': _stream_interval_key,
                    'closed': False,
                    'instrument': instrument,
                    'candle': {
                        'ts': in_progress_ts,
                        'timestamp': in_progress_ts,
                        'open': ltp,
                        'high': ltp,
                        'low': ltp,
                        'close': ltp,
                        'volume': volume or 0.0,
                        'oi': oi or 0,
                    }
                }
            # If we moved to a new bucket, close previous and start new
            if bucket_start > state['start']:
                candle_ts = state['start'].isoformat()
                # Return structure that frontend expects: {type, interval, candle}
                candle_data = {
                    'ts': candle_ts,
                    'timestamp': candle_ts,
                    'open': state['open'],
                    'high': state['high'],
                    'low': state['low'],
                    'close': state['close'],
                    'volume': state['volume'],
                    'oi': state['oi'],  # 📊 Include OI in closed candle
                }
                closed = {
                    'type': 'fut' if tick_type == 'SPOT' else tick_type,  # Map SPOT to 'fut' for frontend
                    'interval': _stream_interval_key,  # e.g. '1s', '5s', '1min'
                    'closed': True,  # 🚀 Mark as closed candle
                    'instrument': instrument,
                    'candle': candle_data
                }
                
                # 🚀 Add to memory cache for instant delivery on subscribe
                _add_candle_to_cache(_stream_interval_key, tick_type, candle_data)
                
                # Start new bucket with current tick (last_in_progress_emit=0 → next tick paints bar)
                _stream_candles[tick_type] = {
                    'start': bucket_start,
                    'open': ltp,
                    'high': ltp,
                    'low': ltp,
                    'close': ltp,
                    'volume': volume or 0.0,
                    'oi': oi or 0,  # 📊 Track OI
                    'tick_count': 1,
                    'last_in_progress_emit': 0.0,
                }
                return closed
            # Update current bucket
            state['close'] = ltp
            if ltp > state['high']:
                state['high'] = ltp
            if ltp < state['low']:
                state['low'] = ltp
            # Update OI (use latest value)
            if oi:
                state['oi'] = oi
            # If provided volume appears incremental per tick, accumulate. Otherwise keep last.
            try:
                vol = float(volume or 0.0)
                if vol >= 0:
                    state['volume'] += vol
            except Exception:
                pass
            state['tick_count'] = state.get('tick_count', 0) + 1

            # Emit in-progress so the forming candle follows ticks (not stuck until close).
            # Time-throttle (~4 Hz) avoids flooding Socket.IO on liquid index ticks.
            try:
                now_ts = tick_time.timestamp()
            except Exception:
                now_ts = time.time()
            last_emit = float(state.get('last_in_progress_emit') or 0.0)
            first_in_bucket = state['tick_count'] <= 2
            if first_in_bucket or (now_ts - last_emit) >= 0.25:
                state['last_in_progress_emit'] = now_ts
                in_progress_ts = state['start'].isoformat()
                return {
                    'type': 'fut' if tick_type == 'SPOT' else tick_type,
                    'interval': _stream_interval_key,
                    'closed': False,
                    'instrument': instrument,
                    'candle': {
                        'ts': in_progress_ts,
                        'timestamp': in_progress_ts,
                        'open': state['open'],
                        'high': state['high'],
                        'low': state['low'],
                        'close': state['close'],
                        'volume': state['volume'],
                        'oi': state['oi'],
                    }
                }
            return None
    except Exception as e:
        logger.debug(f"Stream OHLC update error: {e}")
        return None

# =============================================================================
# FUTURES DIRECTION GATE (1m/5m EMA alignment, VWAP band, ATR band)
# =============================================================================
# Maintain independent 1m and 5m candles for FUT and compute gate
_fut_lock = threading.Lock()
_fut_candle_state_1m = None
_fut_candle_state_5m = None
_fut_1m = []  # list of dicts {ts, o,h,l,c,v}
_fut_5m = []
_gate_direction = None  # 'LONG' | 'SHORT' | None
_gate_meta = {}
_gate_cfg_cache = {
    'mtime': None,
    'cfg': None
}


def reset_fut_direction_gate(reason: str = 'instrument_switch'):
    """
    Clear FUT candle buffers + gate direction on instrument/session switch.

    Without this, CRUDEOIL LONG/SHORT bias (and 1m/5m history) can leak into
    the next instrument's FUT direction gate and block valid BUYs.
    """
    global _fut_1m, _fut_5m, _gate_direction, _fut_candle_state_1m, _fut_candle_state_5m
    with _fut_lock:
        _fut_1m = []
        _fut_5m = []
        _fut_candle_state_1m = None
        _fut_candle_state_5m = None
        _gate_direction = None
        _gate_meta.clear()
        _gate_meta['reset_reason'] = reason or 'instrument_switch'
        _gate_meta['direction'] = None
    logger.info(f"🔄 FUT direction gate cleared ({reason or 'instrument_switch'})")

# Risk config cache for paper-trade exits (strict, no fallbacks)
_risk_cfg_cache = {
    'mtime': None,
    'cfg': None
}

def _update_fut_interval(state, interval_sec, ltp, vol, ts):
    bucket_start = _floor_time_to_interval(ts, interval_sec)
    if state is None:
        return {
            'start': bucket_start,
            'o': ltp, 'h': ltp, 'l': ltp, 'c': ltp,
            'v': float(vol or 0.0)
        }, None
    # new bucket?
    if bucket_start > state['start']:
        closed = {
            'ts': state['start'] + timedelta(seconds=interval_sec),
            'o': state['o'], 'h': state['h'], 'l': state['l'], 'c': state['c'], 'v': state['v']
        }
        new_state = {
            'start': bucket_start,
            'o': ltp, 'h': ltp, 'l': ltp, 'c': ltp,
            'v': float(vol or 0.0)
        }
        return new_state, closed
    # update
    state['c'] = ltp
    if ltp > state['h']:
        state['h'] = ltp
    if ltp < state['l']:
        state['l'] = ltp
    try:
        v = float(vol or 0.0)
        if v >= 0:
            state['v'] += v
    except Exception:
        pass
    return state, None

def _ema(values, span):
    if not values:
        return None
    s = pd.Series(values)
    span = max(1, min(span, len(s)))
    return float(s.ewm(span=span, adjust=False).mean().iloc[-1])

def _normalize_gate_cfg(gate: dict) -> dict:
    required_keys = [
        'enabled', 'ema_fast_1m', 'ema_slow_1m', 'ema_fast_5m', 'ema_slow_5m',
        'vwap_min_dist', 'vwap_max_dist', 'atr_min_pct', 'atr_max_pct'
    ]
    missing = [k for k in required_keys if k not in gate]
    if missing:
        raise KeyError(f"Missing direction_gate keys: {missing}")
    return {
        'enabled': bool(gate['enabled']),
        'ema_fast_1m': int(gate['ema_fast_1m']),
        'ema_slow_1m': int(gate['ema_slow_1m']),
        'ema_fast_5m': int(gate['ema_fast_5m']),
        'ema_slow_5m': int(gate['ema_slow_5m']),
        'vwap_min_dist': float(gate['vwap_min_dist']),
        'vwap_max_dist': float(gate['vwap_max_dist']),
        'atr_min_pct': float(gate['atr_min_pct']),
        'atr_max_pct': float(gate['atr_max_pct']),
    }


def _normalize_risk_cfg(rm: dict) -> dict:
    required = [
        'stop_loss_percentage', 'target_percentage', 'trailing_sl_percentage',
        'trailing_sl_distance', 'partial_exit_percentage', 'partial_exit_target',
        'daily_loss_cap', 'max_trades_per_day', 'atr_multiplier_trending',
        'atr_multiplier_ranging', 'min_stop_distance_percentage'
    ]
    missing = [k for k in required if k not in rm]
    if missing:
        raise KeyError(f"Missing risk_management keys: {missing}")
    return {
        'stop_loss_percentage': float(rm['stop_loss_percentage']),
        'target_percentage': float(rm['target_percentage']),
        'trailing_sl_percentage': float(rm['trailing_sl_percentage']),
        'trailing_sl_distance': float(rm['trailing_sl_distance']),
        'partial_exit_percentage': float(rm['partial_exit_percentage']),
        'partial_exit_target': float(rm['partial_exit_target']),
        'daily_loss_cap': float(rm['daily_loss_cap']),
        'max_trades_per_day': int(rm['max_trades_per_day']),
        'atr_multiplier_trending': float(rm['atr_multiplier_trending']),
        'atr_multiplier_ranging': float(rm['atr_multiplier_ranging']),
        'min_stop_distance_percentage': float(rm['min_stop_distance_percentage'])
    }


def _get_gate_cfg():
    """Load direction gate from PostgreSQL config_manager (SSOT), JSON fallback."""
    try:
        from src.core.strategy_config_manager import config_manager
        gate = config_manager.get_category('direction_gate', use_cache=True) or {}
        if gate:
            cfg = _normalize_gate_cfg(gate)
            _gate_cfg_cache['cfg'] = cfg
            _gate_cfg_cache['mtime'] = time.time()
            return cfg
    except Exception as e:
        logger.debug(f"Gate config DB load failed, trying JSON: {e}")

    cfg_path = Path('src/config/strategy_params.json')
    if not cfg_path.exists():
        raise FileNotFoundError("src/config/strategy_params.json not found")
    mtime = cfg_path.stat().st_mtime
    if _gate_cfg_cache['cfg'] is None or _gate_cfg_cache['mtime'] != mtime:
        data = json.loads(cfg_path.read_text())
        if 'direction_gate' not in data or data.get('direction_gate') is None:
            raise KeyError("'direction_gate' section missing in strategy_params.json")
        cfg = _normalize_gate_cfg(data['direction_gate'])
        _gate_cfg_cache['cfg'] = cfg
        _gate_cfg_cache['mtime'] = mtime
    return _gate_cfg_cache['cfg']


def _get_risk_cfg():
    """Load risk management from PostgreSQL config_manager (SSOT), JSON fallback."""
    try:
        from src.core.strategy_config_manager import config_manager
        rm = config_manager.get_category('risk_management', use_cache=True) or {}
        if rm:
            cfg = _normalize_risk_cfg(rm)
            _risk_cfg_cache['cfg'] = cfg
            _risk_cfg_cache['mtime'] = time.time()
            return cfg
    except Exception as e:
        logger.debug(f"Risk config DB load failed, trying JSON: {e}")

    cfg_path = Path('src/config/strategy_params.json')
    if not cfg_path.exists():
        raise FileNotFoundError("strategy_params.json not found for risk config")
    mtime = cfg_path.stat().st_mtime
    if _risk_cfg_cache['cfg'] is None or _risk_cfg_cache['mtime'] != mtime:
        data = json.loads(cfg_path.read_text())
        if 'risk_management' not in data or data.get('risk_management') is None:
            raise KeyError("'risk_management' section missing in strategy_params.json")
        cfg = _normalize_risk_cfg(data['risk_management'])
        _risk_cfg_cache['cfg'] = cfg
        _risk_cfg_cache['mtime'] = mtime
    return _risk_cfg_cache['cfg']

def _atr_from_candles(candles, period=14):
    if len(candles) < 2:
        return None
    df = pd.DataFrame(candles)
    high_low = df['h'] - df['l']
    high_close = (df['h'] - df['c'].shift()).abs()
    low_close = (df['l'] - df['c'].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.rolling(window=min(period, len(tr))).mean().iloc[-1]
    return float(atr)

def _vwap_from_candles(candles):
    if not candles:
        return None
    df = pd.DataFrame(candles)
    tp = (df['h'] + df['l'] + df['c']) / 3.0
    vol = df['v'].fillna(0.0)
    cum_v = vol.cumsum()
    # avoid div by zero
    cum_v[cum_v == 0] = np.nan
    vwap = (tp * vol).cumsum() / cum_v
    return float(vwap.iloc[-1]) if not np.isnan(vwap.iloc[-1]) else None

def _evaluate_fut_gate():
    global _gate_direction, _gate_meta
    # Need minimum history
    if len(_fut_1m) < 22 or len(_fut_5m) < 22:
        _gate_direction = None
        return
    try:
        gate_cfg = _get_gate_cfg()
    except Exception as e:
        # Disable gate when config is invalid/missing; surface error for UI/debug
        _gate_direction = None
        _gate_meta.clear()
        _gate_meta.update({'config_error': str(e), 'direction': None})
        return
    if not gate_cfg.get('enabled', True):
        _gate_direction = None
        return
    closes_1m = [c['c'] for c in _fut_1m]
    closes_5m = [c['c'] for c in _fut_5m]
    ema5_1m = _ema(closes_1m, gate_cfg['ema_fast_1m'])
    ema21_1m = _ema(closes_1m, gate_cfg['ema_slow_1m'])
    ema5_5m = _ema(closes_5m, gate_cfg['ema_fast_5m'])
    ema21_5m = _ema(closes_5m, gate_cfg['ema_slow_5m'])
    last_close = closes_1m[-1]
    vwap = _vwap_from_candles(_fut_1m)
    atr = _atr_from_candles(_fut_1m, period=14)
    vwap_dist = None
    if vwap:
        vwap_dist = abs(last_close - vwap) / vwap
    # Bands from config
    vwap_min, vwap_max = gate_cfg['vwap_min_dist'], gate_cfg['vwap_max_dist']
    atr_min, atr_max = gate_cfg['atr_min_pct'], gate_cfg['atr_max_pct']
    atr_pct = None
    if atr and last_close:
        atr_pct = atr / last_close
    # Alignment checks
    bullish = (
        (ema5_1m is not None and ema21_1m is not None and ema5_1m > ema21_1m)
        and (ema5_5m is not None and ema21_5m is not None and ema5_5m > ema21_5m)
    )
    bearish = (
        (ema5_1m is not None and ema21_1m is not None and ema5_1m < ema21_1m)
        and (ema5_5m is not None and ema21_5m is not None and ema5_5m < ema21_5m)
    )
    vwap_in_band = (vwap_dist is not None) and (vwap_min <= vwap_dist <= vwap_max)
    # Strong trend: price well beyond VWAP max band — keep EMA directional bias
    # instead of nulling the gate (which allowed counter-trend BUYs).
    strong_trend = (vwap_dist is not None) and (vwap_dist > vwap_max)
    vwap_allows = vwap_in_band or strong_trend
    atr_ok = (atr_pct is not None) and (atr_min <= atr_pct <= atr_max)
    bias_reason = None
    if bullish and atr_ok and vwap_allows:
        _gate_direction = 'LONG'
        bias_reason = 'strong_trend' if strong_trend and not vwap_in_band else 'in_band'
    elif bearish and atr_ok and vwap_allows:
        _gate_direction = 'SHORT'
        bias_reason = 'strong_trend' if strong_trend and not vwap_in_band else 'in_band'
    else:
        _gate_direction = None
    # Mutate in place so CrudeATMWebSocket._gate_meta (same dict ref) stays live
    _gate_meta.clear()
    _gate_meta.update({
        'ema5_1m': ema5_1m, 'ema21_1m': ema21_1m,
        'ema5_5m': ema5_5m, 'ema21_5m': ema21_5m,
        'vwap': vwap, 'vwap_dist': vwap_dist,
        'atr': atr, 'atr_pct': atr_pct,
        'last_close': last_close,
        'vwap_in_band': vwap_in_band,
        'strong_trend': bool(strong_trend),
        'bias_reason': bias_reason,
        'direction': _gate_direction
    })

def _process_fut_tick_for_gate(ltp: float, volume: float, tick_time: datetime):
    """Update 1m and 5m futures candles and recompute gate if a candle closes."""
    global _fut_candle_state_1m, _fut_candle_state_5m, _fut_1m, _fut_5m
    try:
        with _fut_lock:
            _fut_candle_state_1m, closed1 = _update_fut_interval(_fut_candle_state_1m, 60, ltp, volume, tick_time)
            _fut_candle_state_5m, closed5 = _update_fut_interval(_fut_candle_state_5m, 300, ltp, volume, tick_time)
            changed = False
            if closed1:
                _fut_1m.append(closed1)
                if len(_fut_1m) > 300:
                    _fut_1m = _fut_1m[-300:]
                changed = True
            if closed5:
                _fut_5m.append(closed5)
                if len(_fut_5m) > 300:
                    _fut_5m = _fut_5m[-300:]
                changed = True
            if changed:
                _evaluate_fut_gate()
    except Exception as e:
        logger.debug(f"Futures gate update failed: {e}")

def _ensure_logs_dir():
    try:
        logs_dir = Path('logs')
        logs_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass

def _append_jsonl(filepath: Path, obj: dict):
    try:
        _ensure_logs_dir()
        with filepath.open('a', encoding='utf-8') as f:
            f.write(json.dumps(obj, default=str) + "\n")
    except Exception:
        # Avoid crashing on IO errors; logging already configured
        logger.debug("Failed to append jsonl")

def add_order_to_history(order_data: dict):
    """Add order to local history for tracking."""
    # Use precise IST timestamp with milliseconds for exact order placement time
    timestamp = _now_ist_str_ms()
    
    # Determine order status and rejection reason from broker response
    broker_response = order_data.get('broker_response', {})
    if 'error' in broker_response:
        order_status = 'REJECTED'
        rejection_reason = broker_response.get('error', 'Unknown error')
    elif broker_response.get('order_id'):
        order_status = 'PLACED'  # Successfully submitted to broker
        rejection_reason = None
    else:
        order_status = 'PENDING'
        rejection_reason = None
    
    order_entry = {
        'timestamp': timestamp,
        'order_id': order_data.get('order_id', 'UNKNOWN'),
        'symbol': order_data.get('trading_symbol', ''),
        'symbol_token': order_data.get('symbol_token', ''),
        'side': order_data.get('side', ''),
        'qty': order_data.get('qty', 0),
        'order_type': order_data.get('order_type', 'MARKET'),
        'price': order_data.get('price', None),
        'status': order_status,
        'rejection_reason': rejection_reason,
        'source': order_data.get('source', 'MANUAL'),  # MANUAL or AUTO
        'broker_response': broker_response
    }
    # Thread-safe append and bounded memory
    with order_history_lock:
        order_history.append(order_entry)
        if len(order_history) > 100:
            order_history.pop(0)
    
    # Persist to JSONL for audit
    try:
        day_file = Path('logs') / f"orders-{_today_ist_yyyymmdd()}.jsonl"
        _append_jsonl(day_file, order_entry)
    except Exception:
        pass

    # Notify UI via Socket.IO
    try:
        sio.start_background_task(sio.emit, 'order_update', order_entry)
    except Exception:
        logger.debug("Failed to emit order_update")
    
    if rejection_reason:
        logger.warning(f"Order REJECTED: {order_entry['order_id']} - {order_entry['symbol']} {order_entry['side']} {order_entry['qty']} - Reason: {rejection_reason}")
    else:
        logger.info(f"Added order to history: {order_entry['order_id']} - {order_entry['symbol']} {order_entry['side']} {order_entry['qty']} - Status: {order_status}")

def _build_orders_payload(limit: int = 50):
    """Return merged broker + local order history."""
    broker = getattr(app, 'broker', None)
    live_orders = []

    if broker:
        logger.info("Fetching live order book from broker...")
        try:
            order_book_response = broker.get_order_book()
            if order_book_response.get('status') and order_book_response.get('data'):
                live_orders = order_book_response['data']
                logger.info(f"Retrieved {len(live_orders)} live orders from broker")
            else:
                logger.warning(f"Failed to get order book: {order_book_response.get('message', 'Unknown error')}")
        except Exception as broker_error:
            logger.error(f"Broker error when fetching orders: {str(broker_error)}")
    else:
        logger.warning("No broker instance available - returning local orders only")

    merged_orders = []

    for live_order in live_orders:
        try:
            raw_timestamp = f"{live_order.get('orderdate', '')} {live_order.get('ordertime', '')}".strip()
            formatted_timestamp = raw_timestamp
            if raw_timestamp:
                try:
                    parsed_time = datetime.strptime(raw_timestamp, '%d-%b-%Y %H:%M:%S')
                    formatted_timestamp = parsed_time.strftime('%Y-%m-%d %H:%M:%S')
                except ValueError:
                    formatted_timestamp = raw_timestamp
            else:
                formatted_timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

            merged_orders.append({
                'timestamp': formatted_timestamp,
                'order_id': live_order.get('orderid', 'UNKNOWN'),
                'symbol': live_order.get('tradingsymbol', ''),
                'symbol_token': live_order.get('symboltoken', ''),
                'side': live_order.get('transactiontype', ''),
                'qty': int(live_order.get('quantity', 0)) if live_order.get('quantity') else 0,
                'order_type': live_order.get('ordertype', 'MARKET'),
                'price': float(live_order.get('price', 0)) if live_order.get('price') else None,
                'status': live_order.get('orderstatus', 'UNKNOWN'),
                'rejection_reason': live_order.get('text', None) if live_order.get('orderstatus') == 'rejected' else None,
                'source': 'BROKER_LIVE',
                'broker_response': live_order
            })
        except Exception as order_parse_error:
            logger.error(f"Error parsing live order: {str(order_parse_error)}")

    try:
        for local_order in reversed(order_history):
            found_in_live = any(lo.get('orderid') == local_order['order_id'] for lo in live_orders)
            if not found_in_live:
                merged_orders.append(local_order)
    except Exception as local_error:
        logger.error(f"Error processing local orders: {str(local_error)}")

    try:
        merged_orders.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
    except Exception as sort_error:
        logger.error(f"Error sorting orders: {str(sort_error)}")

    merged_orders = merged_orders[:max(1, limit)]

    return {
        'orders': merged_orders,
        'total_live': len(live_orders),
        'total_local': len(order_history)
    }


@app.get('/api/orders')
def api_orders():
    """Get comprehensive order history with status from broker + local tracking."""
    try:
        payload = _build_orders_payload()
        payload['success'] = True
        logger.info(f"Returning {len(payload['orders'])} total orders (live + local)")
        return payload
        
    except Exception as e:
        logger.error(f"Error in api_orders: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={'error': str(e)}, status_code=500)


def _build_live_trade_summary(order_limit: int = 25):
    """Compose full live trade snapshot for v2 API consumers."""
    status, risk_controls, meta = _build_live_trading_status()
    positions_payload = _build_live_positions_payload()
    orders_payload = _build_orders_payload(limit=order_limit)
    try:
        system_health = _build_system_health_snapshot()
    except Exception as exc:
        logger.warning(f"Falling back on minimal health snapshot: {exc}")
        system_health = {'components': {}, 'metrics': {}, 'timestamp': datetime.now().isoformat()}

    # 🔄 Calculate day's P&L from positions + daily realized P&L from closed trades
    positions_list = positions_payload.get('positions', [])
    
    # Get daily realized P&L from broker (persists after positions are closed)
    daily_realized_from_closed = 0.0
    broker = getattr(app, 'broker', None)
    if broker and hasattr(broker, 'get_daily_realized_pnl'):
        daily_realized_from_closed = broker.get_daily_realized_pnl()
    
    # Unrealized = open positions, Realized = open position P&L + closed trades P&L
    total_unrealized = sum(float(p.get('unrealized_pnl', 0)) for p in positions_list)
    open_position_realized = sum(float(p.get('realized_pnl', 0)) for p in positions_list)
    total_realized = open_position_realized + daily_realized_from_closed
    
    status['daily_pnl'] = total_unrealized + total_realized
    status['unrealized_pnl'] = total_unrealized
    status['realized_pnl'] = total_realized

    telemetry = {
        'ticks_per_second': system_health.get('metrics', {}).get('ticks_per_second'),
        'latency_ms': system_health.get('metrics', {}).get('latency_ms'),
        'cpu_percent': system_health.get('metrics', {}).get('cpu_percent'),
        'last_position_refresh': positions_payload.get('timestamp'),
        'last_order': meta.get('last_order')
    }

    return {
        'status': status,
        'risk_controls': risk_controls,
        'meta': meta,
        'positions': positions_payload.get('positions', []),
        'current_prices': positions_payload.get('current_prices', {}),
        'orders': orders_payload.get('orders', []),
        'order_stats': {
            'total_live': orders_payload.get('total_live', 0),
            'total_local': orders_payload.get('total_local', 0)
        },
        'system_health': system_health,
        'telemetry': telemetry
    }

@app.get('/api/broker-status')
def api_broker_status():
    """Get broker API rate limit status and health."""
    try:
        broker = getattr(app, 'broker', None)
        if not broker:
            return {
                'status': 'no_broker',
                'message': 'Broker not initialized'
            }
        
        # Get rate limiter status
        order_book_status = {
            'can_proceed': broker.order_book_limiter.can_proceed(),
            'wait_time': broker.order_book_limiter.wait_time(),
            'calls_made': len(broker.order_book_limiter.calls),
            'max_calls': broker.order_book_limiter.max_calls,
            'time_window': broker.order_book_limiter.time_window
        }
        
        order_place_status = {
            'can_proceed': broker.order_place_limiter.can_proceed(),
            'wait_time': broker.order_place_limiter.wait_time(),
            'calls_made': len(broker.order_place_limiter.calls),
            'max_calls': broker.order_place_limiter.max_calls,
            'time_window': broker.order_place_limiter.time_window
        }
        
        cache_status = {
            'has_cache': broker._order_book_cache is not None,
            'cache_age': time.time() - broker._order_book_cache_time if broker._order_book_cache_time > 0 else 0,
            'cache_ttl': broker._order_book_cache_ttl
        }
        
        # WebSocket order update status
        websocket_status = {
            'enabled': broker.order_ws is not None,
            'connected': broker.order_ws is not None and hasattr(broker.order_ws, 'wsapp') and broker.order_ws.wsapp is not None,
            'live_orders_count': len(broker.live_orders) if hasattr(broker, 'live_orders') else 0,
            'last_update': max([order_info['timestamp'] for order_info in broker.live_orders.values()]) if broker.live_orders else None
        }
        
        return {
            'status': 'ok',
            'dry_run': broker.dry_run,
            'order_book_limiter': order_book_status,
            'order_place_limiter': order_place_status,
            'cache_status': cache_status,
            'websocket_status': websocket_status,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
    except Exception as e:
        logger.error(f"Error in api_broker_status: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.get('/api/funds')
def api_funds():
    """Get account funds and margin information."""
    try:
        broker = getattr(app, 'broker', None)
        if not broker:
            return {
                'status': 'no_broker',
                'message': 'Broker not initialized'
            }
        
        funds_response = broker.get_funds()
        if funds_response.get('status'):
            funds_data = funds_response.get('data', {})
            return {
                'status': 'ok',
                'funds': {
                    'available_cash': float(funds_data.get('availablecash', 0)),
                    'utilized_margin': float(funds_data.get('utilisedmargin', 0)),
                    'available_margin': float(funds_data.get('availablemargin', 0)),
                    'total_margin': float(funds_data.get('totalmargin', 0))
                },
                'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
        else:
            return {
                'status': 'error',
                'message': funds_response.get('message', 'Failed to get funds')
            }
            
    except Exception as e:
        logger.error(f"Error in api_funds: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.post('/api/check_funds')
@require_api_key
async def api_check_funds(request: Request):
    """Check if sufficient funds are available for a specific order."""
    try:
        broker = getattr(app, 'broker', None)
        if not broker:
            return {
                'status': 'no_broker',
                'message': 'Broker not initialized'
            }
        
        data = await request.json() or {}
        symbol_token = data.get('symbol_token', '')
        qty = int(data.get('qty', 1))
        estimated_price = data.get('price')
        
        if estimated_price:
            estimated_price = float(estimated_price)
        
        fund_check = broker.check_sufficient_funds(symbol_token, qty, estimated_price)
        
        return {
            'status': 'ok',
            'fund_check': fund_check,
            'timestamp': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        
    except Exception as e:
        logger.error(f"Error in api_check_funds: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

# =============================================================================
# PAPER TRADING API ENDPOINTS
# =============================================================================

# Paper trade state management - VIRTUAL MONEY ONLY
paper_trade_orders = []
paper_trade_balance = 500000.0  # 🚀 INCREASED VIRTUAL BALANCE FOR COMPREHENSIVE TESTING
paper_trade_positions = {}
paper_trade_lock = threading.Lock()
paper_trade_orders_lock = threading.Lock()
paper_trade_enabled = True  # Auto-trading with strategy signals
paper_trade_stats = {
    'total_pnl': 0.0,       # Realized P&L (closed trades)
    'unrealized_pnl': 0.0,  # Unrealized P&L (open positions)
    'trades_today': 0,      # Completed (closed) trades
    'entries_today': 0,     # Number of entries (BUY signals)
    'win_count': 0,
    'loss_count': 0,
    'win_rate': 0.0,
    'open_positions': 0     # Current open position count
}

def _get_current_option_prices():
    """Get current CE and PE prices from WebSocket strategy data."""
    ce_price, pe_price = None, None
    try:
        if hasattr(app, 'ws') and app.ws:
            ws = app.ws
            if hasattr(ws, 'strategy_ce') and not ws.strategy_ce.data.empty:
                ce_price = float(ws.strategy_ce.data['ltp'].iloc[-1]) if 'ltp' in ws.strategy_ce.data.columns else None
            if hasattr(ws, 'strategy_pe') and not ws.strategy_pe.data.empty:
                pe_price = float(ws.strategy_pe.data['ltp'].iloc[-1]) if 'ltp' in ws.strategy_pe.data.columns else None
    except Exception as e:
        logger.debug(f"Failed to get option prices: {e}")
    return ce_price, pe_price

def _paper_trader_active():
    return hasattr(app, 'paper_trader') and app.paper_trader is not None

def _paper_trader_snapshot():
    global paper_trade_balance, paper_trade_positions, paper_trade_stats, paper_trade_orders
    if not _paper_trader_active():
        return
    trader = app.paper_trader
    with paper_trade_lock:
        paper_trade_balance = trader.balance
        # Update positions in-place to preserve callback reference
        paper_trade_positions.clear()
        paper_trade_positions.update(trader.get_positions())
        # Update stats in-place to preserve callback reference
        paper_trade_stats.update(trader.stats)
        paper_trade_orders = trader.get_orders()

_paper_trader_snapshot()

# 🚀 WEBSOCKET: Throttled paper trade update emit (PaperTrader only)
_last_paper_trade_emit = 0
_PAPER_TRADE_EMIT_INTERVAL = 2  # seconds

def _emit_paper_trade_update_native():
    """Throttled paper_trade_update built from the native PaperTrader's own state."""
    global _last_paper_trade_emit
    now = time.time()
    if now - _last_paper_trade_emit < _PAPER_TRADE_EMIT_INTERVAL:
        return
    _last_paper_trade_emit = now
    try:
        trader = app.paper_trader
        positions_list = [
            {
                'symbol': symbol,
                'qty': pos.get('qty', 0),
                'avg_price': pos.get('avg_price', 0),
                'current_price': pos.get('current_price', 0),
                'pnl': pos.get('pnl', 0),
            }
            for symbol, pos in trader.get_positions().items()
        ]
        orders = trader.get_orders()
        stats = dict(trader.stats)
        unrealized = sum(float(p.get('pnl', 0) or 0) for p in positions_list)
        realized = float(stats.get('total_pnl', 0) or 0)
        stats['realized_pnl'] = realized
        stats['unrealized_pnl'] = unrealized
        stats['total_pnl'] = realized
        stats['net_pnl'] = realized + unrealized
        update_data = {
            'positions': positions_list,
            'orders': orders[-20:],
            'stats': stats,
            'balance': trader.balance,
            'timestamp': _now_ist_str(),
        }
        safe_emit_from_thread(sio, 'paper_trade_update', update_data)
    except Exception as e:
        logger.debug(f"Failed to emit native paper_trade_update: {e}")


def execute_paper_trade_signal(signal, symbol, price, qty=100, reason=None, signal_snapshot=None):
    """Execute paper trade via native PaperTrader only."""
    if not _paper_trader_active():
        logger.error("[PAPER TRADE] PaperTrader unavailable")
        return None
    if not getattr(app.paper_trader, 'enabled', True) and str(signal).upper() == 'BUY':
        return None
    trader = app.paper_trader
    order_id = trader.execute_signal(signal, symbol, price, qty, reason=reason, signal_snapshot=signal_snapshot)
    if order_id:
        _paper_trader_snapshot()
    return order_id

def update_paper_trade_positions(ce_price=None, pe_price=None, ce_symbol=None, pe_symbol=None):
    """Update current prices and P&L for paper trade positions AND live broker positions.

    ce_symbol / pe_symbol are REQUIRED for safe marks when multiple instruments can
    be open (or a zombie NIFTY WS is still ticking after a CRUDE switch). Without
    them, a PE tick from another instrument can STOP_LOSS the wrong position.
    """
    # Also update live broker positions with real-time tick prices
    try:
        live_broker = getattr(app, 'broker', None)
        if not live_broker:
            live_broker = getattr(getattr(app, 'ws', None), 'broker', None)
        if live_broker and hasattr(live_broker, 'update_position_prices'):
            from src.core.exit_rules import infer_option_leg
            broker_positions = live_broker.get_positions() if hasattr(live_broker, 'get_positions') else []
            for pos in broker_positions:
                symbol = pos.get('symbol', '')
                if not symbol:
                    continue
                leg = infer_option_leg(symbol)
                if leg == 'CE' and ce_price and (ce_symbol is None or symbol == ce_symbol):
                    live_broker.update_position_prices(symbol, ce_price)
                elif leg == 'PE' and pe_price and (pe_symbol is None or symbol == pe_symbol):
                    live_broker.update_position_prices(symbol, pe_price)
    except Exception as e:
        logger.debug(f"[LIVE TRADE] Broker position price update: {e}")

    if not _paper_trader_active():
        return
    try:
        # If caller omitted symbols, bind to the active session ATM legs only
        if ce_symbol is None or pe_symbol is None:
            ws = getattr(app, 'ws', None)
            if ws is not None:
                if ce_symbol is None and ce_price is not None:
                    ce_symbol = (getattr(ws, 'ce_info', None) or {}).get('symbol')
                if pe_symbol is None and pe_price is not None:
                    pe_symbol = (getattr(ws, 'pe_info', None) or {}).get('symbol')
        app.paper_trader.update_prices(
            ce_price=ce_price,
            pe_price=pe_price,
            ce_symbol=ce_symbol,
            pe_symbol=pe_symbol,
        )
        _paper_trader_snapshot()
        _emit_paper_trade_update_native()
    except Exception as e:
        logger.error(f"[PAPER TRADE] Error updating PaperTrader: {e}")

# ============================================================================
# PAPER TRADE routes — mode SSOT: /api/trading/mode
# Orders/positions/stats SSOT: /api/v2/paper_trade/* + PaperTrader
# /api/paper_trade* below are legacy aliases for mode/toggle/stats only.
# ============================================================================
def _trading_mode_status_payload():
    """Shared trading-mode status (paper vs live)."""
    is_live = False
    broker_connected = False
    if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine') and app.ws.live_engine:
        is_live = bool(getattr(app.ws.live_engine, 'is_live_trading', False))
        broker_connected = bool(getattr(getattr(app.ws, 'broker', None), 'smart_api', None) or getattr(app.ws, 'broker', None))
    paper_enabled = not is_live
    balance = paper_trade_balance
    if _paper_trader_active():
        balance = float(getattr(app.paper_trader, 'balance', balance) or balance)
    return {
        'success': True,
        'enabled': paper_enabled,
        'is_live_trading': is_live,
        'broker_connected': broker_connected,
        'balance': balance,
        'mode': 'live' if is_live else 'paper'
    }


@app.get('/api/trading/mode')
def api_trading_mode_get():
    """Canonical trading mode endpoint (paper | live)."""
    return _trading_mode_status_payload()


@app.post('/api/trading/mode')
async def api_trading_mode_post(request: Request):
    """Set trading mode via {mode:'paper'|'live'} or legacy {enabled:bool paper}."""
    data = await request.json()
    if 'mode' in data:
        mode = str(data.get('mode', 'paper')).lower()
        enabled = mode != 'live'
    else:
        enabled = bool(data.get('enabled', True))
    # Reuse existing paper_trade POST body contract
    class _Req:
        async def json(self_inner):
            return {'enabled': enabled}
    return await api_paper_trade_post(_Req())


@app.get('/api/paper_trade')
def api_paper_trade_get():
    """
    Get current trading mode status (legacy alias of /api/trading/mode).
    
    🚨 SINGLE SOURCE OF TRUTH: Returns live_engine.is_live_trading as authoritative.
    """
    return _trading_mode_status_payload()

@app.post('/api/paper_trade')
async def api_paper_trade_post(request: Request):
    """
    Set trading mode (paper/live).
    
    🚨 SINGLE SOURCE OF TRUTH: Uses live_engine.is_live_trading as the authoritative flag.
    paper_trade_stats['enabled'] is kept in sync for backward compatibility.
    
    🔄 MODE SWITCH BEHAVIOR:
    - Square off any open position in old mode
    - Reset trade state for fresh signals
    - Start fresh in new mode
    """
    try:
        data = await request.json()
        enabled = data.get('enabled', True)  # enabled=True means PAPER mode
        want_live = not enabled  # User wants live trading
        
        # Get current mode before switching
        current_live = False
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            current_live = app.ws.live_engine.is_live_trading
        
        mode_changing = (want_live != current_live)
        
        # 🛡️ BROKER VALIDATION: Cannot enable live without broker
        if want_live:
            if not hasattr(app, 'ws') or not app.ws:
                logger.error("❌ Cannot enable LIVE mode - WebSocket not initialized")
                return JSONResponse(content={
                    'success': False,
                    'error': 'Session not started. Please start a session first.',
                    'enabled': True,  # Force paper mode
                    'mode': 'paper'
                }, status_code=400)
            
            if not hasattr(app.ws, 'broker') or not app.ws.broker:
                logger.error("❌ Cannot enable LIVE mode - Broker not connected")
                return JSONResponse(content={
                    'success': False,
                    'error': 'Broker not connected. Please check your credentials.',
                    'enabled': True,
                    'mode': 'paper'
                }, status_code=400)
            
            # Verify broker has valid session (uses broker.get_funds() which auto-refreshes expired JWT)
            try:
                if hasattr(app.ws.broker, 'get_funds'):
                    rms = app.ws.broker.get_funds()
                    if not rms or rms.get('status') == False or not rms.get('data'):
                        logger.error("❌ Cannot enable LIVE mode - Broker session invalid")
                        return JSONResponse(content={
                            'success': False,
                            'error': 'Broker session expired and auto-refresh failed. Please re-login.',
                            'enabled': True,
                            'mode': 'paper'
                        }, status_code=400)
                elif hasattr(app.ws.broker, 'smart_api') and app.ws.broker.smart_api:
                    rms = app.ws.broker.smart_api.rmsLimit()
                    if not rms or rms.get('status') == False or not rms.get('data'):
                        logger.error("❌ Cannot enable LIVE mode - Broker session invalid")
                        return JSONResponse(content={
                            'success': False,
                            'error': 'Broker session expired. Please re-login.',
                            'enabled': True,
                            'mode': 'paper'
                        }, status_code=400)
            except Exception as broker_err:
                logger.error(f"❌ Broker validation failed: {broker_err}")
                return JSONResponse(content={
                    'success': False,
                    'error': f'Broker validation failed: {str(broker_err)}',
                    'enabled': True,
                    'mode': 'paper'
                }, status_code=400)
        
        # 🔄 SQUARE OFF & RESET on mode change
        squared_off = False
        broker_exit_success = True
        if mode_changing and hasattr(app, 'ws') and app.ws:
            logger.info(f"🔄 Mode switching: {'PAPER' if current_live else 'LIVE'} → {'LIVE' if want_live else 'PAPER'}")

            # PAPER → LIVE: flatten PaperTrader SSOT (same as /api/live_trading/start)
            if want_live and _paper_trader_active():
                try:
                    try:
                        positions_snapshot = list((app.paper_trader.get_positions() or {}).items())
                    except Exception:
                        positions_snapshot = list(getattr(app.paper_trader, 'positions', {}).items())
                    if positions_snapshot:
                        logger.warning(
                            f"🚪 Mode switch: exiting {len(positions_snapshot)} paper positions via PaperTrader"
                        )
                    for symbol, position in positions_snapshot:
                        qty = int(position.get('qty') or position.get('quantity') or 0)
                        if qty <= 0:
                            continue
                        px = float(position.get('current_price') or position.get('avg_price') or 0)
                        if px <= 0:
                            continue
                        try:
                            app.paper_trader.manual_order('SELL', symbol, px, qty)
                        except Exception as exit_err:
                            logger.error(f"❌ Paper square-off on mode switch failed for {symbol}: {exit_err}")
                    _paper_trader_snapshot()
                    try:
                        _emit_paper_trade_update_native()
                    except Exception:
                        pass
                except Exception as pt_err:
                    logger.error(f"❌ PaperTrader square-off on mode switch failed: {pt_err}")
            
            # Square off any open position
            if hasattr(app.ws, 'live_engine') and app.ws.live_engine:
                live_engine = app.ws.live_engine
                trader = getattr(live_engine, 'global_trader', None)
                
                if trader and trader.current_trade is not None:
                    option_type = trader.current_trade
                    logger.info(f"🔄 Squaring off open {option_type} position before mode switch")
                    
                    # 🚨 CRITICAL: If switching FROM LIVE mode, place broker SELL order first!
                    if current_live and hasattr(app.ws, 'broker') and app.ws.broker:
                        logger.warning(f"🚨 LIVE position detected - Placing broker SELL order for {option_type}")
                        try:
                            # Get current price for exit
                            current_price = None
                            if option_type == 'CE' and hasattr(app.ws, 'ce_info'):
                                current_price = app.ws.ce_info.get('ltp', 0)
                            elif option_type == 'PE' and hasattr(app.ws, 'pe_info'):
                                current_price = app.ws.pe_info.get('ltp', 0)
                            
                            if current_price and current_price > 0:
                                # Execute broker exit
                                exit_result = live_engine.execute_live_trade(
                                    option_type=option_type,
                                    signal='EXIT',
                                    current_price=current_price,
                                    reason='MODE_SWITCH_SQUARE_OFF'
                                )
                                if exit_result:
                                    logger.info(f"✅ Broker SELL order placed for {option_type} @ ₹{current_price}")
                                    broker_exit_success = True
                                else:
                                    logger.error(f"❌ Failed to place broker SELL order for {option_type}")
                                    broker_exit_success = False
                            else:
                                logger.warning(f"⚠️ No current price available for {option_type}, skipping broker exit")
                                broker_exit_success = False
                        except Exception as broker_exit_err:
                            logger.error(f"❌ Broker exit failed: {broker_exit_err}")
                            broker_exit_success = False
                    
                    try:
                        # Reset trade state (always do this regardless of broker exit)
                        trader.reset_trade()
                        squared_off = True
                        logger.info("✅ Position state reset for mode switch")
                    except Exception as sq_err:
                        logger.warning(f"⚠️ Square off warning: {sq_err}")
                
                # Reset strategy states for fresh signals
                if hasattr(app.ws, 'strategy_ce') and app.ws.strategy_ce:
                    app.ws.strategy_ce.reset_state()
                    logger.info("🔄 CE strategy state reset")
                if hasattr(app.ws, 'strategy_pe') and app.ws.strategy_pe:
                    app.ws.strategy_pe.reset_state()
                    logger.info("🔄 PE strategy state reset")
                
                # Clear active positions tracking
                live_engine.active_positions.clear()
                live_engine.entry_prices.clear()
                # Clear fund-suspension latch on intentional mode change
                live_engine._live_entries_suspended = False
                live_engine._live_entries_suspend_reason = None
                live_engine._daily_loss_exceeded = False
                live_engine._daily_profit_reached = False
                logger.info("🔄 Active positions cleared")
        
        # 🎯 SET THE SINGLE SOURCE OF TRUTH
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            app.ws.live_engine.is_live_trading = want_live
            logger.info(f"🎯 live_engine.is_live_trading = {want_live}")
        
        # Keep paper_trade_stats in sync for backward compatibility
        paper_trade_stats['enabled'] = enabled
        
        mode = 'LIVE' if want_live else 'PAPER'
        logger.info(f"[TRADING MODE] Set to: {mode} (is_live_trading={want_live}, paper_enabled={enabled})")
        
        # Build response message
        msg = f"Trading mode set to {mode}"
        if squared_off:
            if current_live and not broker_exit_success:
                msg += " (⚠️ broker exit may have failed - check positions manually!)"
            else:
                msg += " (positions squared off)"
        
        return {
            'success': True,
            'enabled': enabled,
            'is_live_trading': want_live,
            'mode': mode.lower(),
            'squared_off': squared_off,
            'broker_exit_success': broker_exit_success if squared_off and current_live else None,
            'message': msg
        }
    except Exception as e:
        logger.error(f"[PAPER TRADE] Error setting mode: {e}")
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)

@app.get('/api/paper_trade/stats')
def api_paper_trade_stats():
    """Get paper trade statistics."""
    if _paper_trader_active():
        _paper_trader_snapshot()
    return {
        'success': True,
        'enabled': paper_trade_enabled,
        'stats': paper_trade_stats,
        'balance': paper_trade_balance,
        'positions_count': len(paper_trade_positions),
        'orders_count': len(paper_trade_orders)
    }

@app.get('/api/paper_stats')
def api_paper_stats():
    """
    Unified streak/stats API (paper primary; live streak override when live).
    Prefer /api/trading/mode for mode and Socket paper_trade_update for P&L.
    Kept for Dashboard streak hydrate.
    """
    # First sync paper trader stats
    if _paper_trader_active():
        _paper_trader_snapshot()
    
    # Base stats from paper trading
    stats = dict(paper_trade_stats)
    
    # Check if live trading is active and merge its streak data
    try:
        if hasattr(app, 'ws_manager') and app.ws_manager:
            for symbol_key, ws_instance in getattr(app.ws_manager, '_instances', {}).items():
                if hasattr(ws_instance, 'live_engine') and ws_instance.live_engine:
                    live_engine = ws_instance.live_engine
                    # Check if live trading is enabled
                    if getattr(live_engine, 'is_live_trading', False):
                        # Get streak from GlobalTradingManager
                        if hasattr(live_engine, 'global_trader'):
                            streak_info = live_engine.global_trader.get_streak_info()
                            # Override with live trading streak data
                            stats.update({
                                'current_streak': streak_info.get('current_streak', 0),
                                'max_win_streak': streak_info.get('max_win_streak', 0),
                                'max_loss_streak': streak_info.get('max_loss_streak', 0),
                                'streak_type': streak_info.get('streak_type', 'none'),
                                'is_hot': streak_info.get('is_hot', False),
                                'is_cold': streak_info.get('is_cold', False),
                                'trading_mode': 'LIVE'
                            })
                            logger.debug(f"📊 Using LIVE trading streak: {streak_info}")
                            break
    except Exception as e:
        logger.debug(f"Could not get live trading streak: {e}")
    
    # Ensure streak fields exist (default to paper trading or zero)
    if 'current_streak' not in stats:
        stats['current_streak'] = stats.get('current_streak', 0)
    if 'streak_type' not in stats:
        stats['streak_type'] = stats.get('streak_type', 'none')
    if 'max_win_streak' not in stats:
        stats['max_win_streak'] = stats.get('max_win_streak', 0)
    if 'max_loss_streak' not in stats:
        stats['max_loss_streak'] = stats.get('max_loss_streak', 0)
    if 'trading_mode' not in stats:
        stats['trading_mode'] = 'PAPER'
    
    return {
        'success': True,
        'stats': stats,
        'balance': paper_trade_balance,
        'positions_count': len(paper_trade_positions),
        'orders_count': len(paper_trade_orders)
    }

@app.post('/api/paper_trade/toggle')
@require_api_key
async def api_paper_trade_toggle(request: Request):
    """Toggle paper trade auto-execution on/off."""
    global paper_trade_enabled
    
    data = await request.json() or {}
    paper_trade_enabled = bool(data.get('enabled', True))
    if _paper_trader_active():
        app.paper_trader.enabled = paper_trade_enabled
    
    logger.info(f"Paper trade auto-execution {'enabled' if paper_trade_enabled else 'disabled'}")
    return {
        'success': True,
        'enabled': paper_trade_enabled,
        'message': f"Paper trade auto-execution {'enabled' if paper_trade_enabled else 'disabled'}"
    }

@app.get('/api/paper_trade/orders')
def api_paper_trade_orders():
    """Get paper trade order history."""
    if _paper_trader_active():
        _paper_trader_snapshot()
    with paper_trade_lock:
        orders_snapshot = paper_trade_orders[-50:]
        balance_snapshot = paper_trade_balance
        stats_snapshot = dict(paper_trade_stats)
    return {
        'success': True,
        'orders': orders_snapshot,  # Last 50 orders
        'balance': balance_snapshot,
        'stats': stats_snapshot
    }

@app.get('/api/paper_trade/positions')
def api_paper_trade_positions():
    """Get paper trade positions with live P&L."""
    # Update prices before returning to ensure live P&L
    try:
        ce_price, pe_price = _get_current_option_prices()
        ws = getattr(app, 'ws', None)
        ce_sym = (getattr(ws, 'ce_info', None) or {}).get('symbol') if ws else None
        pe_sym = (getattr(ws, 'pe_info', None) or {}).get('symbol') if ws else None
        if _paper_trader_active():
            app.paper_trader.update_prices(
                ce_price=ce_price, pe_price=pe_price,
                ce_symbol=ce_sym, pe_symbol=pe_sym,
            )
            _paper_trader_snapshot()
        else:
            update_paper_trade_positions(
                ce_price=ce_price, pe_price=pe_price,
                ce_symbol=ce_sym, pe_symbol=pe_sym,
            )
    except Exception as e:
        logger.warning(f"[PAPER TRADE] Price update failed: {e}")
        if _paper_trader_active():
            _paper_trader_snapshot()
    
    with paper_trade_lock:
        positions_snapshot = dict(paper_trade_positions)
        balance_snapshot = paper_trade_balance
        stats_snapshot = dict(paper_trade_stats)
        
        # Keep field meanings stable for the UI:
        # total_pnl / realized_pnl = closed trades only; unrealized_pnl = open positions.
        # Frontend adds them once for "today's total".
        unrealized_pnl = sum(float(p.get('pnl', 0)) for p in positions_snapshot.values())
        realized_pnl = float(stats_snapshot.get('total_pnl', 0) or 0)
        stats_snapshot['unrealized_pnl'] = unrealized_pnl
        stats_snapshot['realized_pnl'] = realized_pnl
        stats_snapshot['total_pnl'] = realized_pnl
        stats_snapshot['net_pnl'] = realized_pnl + unrealized_pnl
        
    return {
        'success': True,
        'positions': positions_snapshot,
        'balance': balance_snapshot,
        'stats': stats_snapshot
    }


# =============================================================================
# 🧠 ADAPTIVE WEIGHT LEARNING ENDPOINTS
# =============================================================================

@app.get('/api/adaptive_weights')
def api_get_adaptive_weights():
    """Get adaptive signal weight learning statistics (live overlay on config weights)."""
    try:
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        learner = get_adaptive_learner(create_if_missing=True)
        if not learner:
            return {'success': False, 'error': 'AdaptiveWeightLearner not available'}

        stats = learner.get_stats()
        return {'success': True, **stats}
    except Exception as e:
        logger.error(f"Failed to get adaptive weights: {e}")
        return {'success': False, 'error': str(e)}


@app.post('/api/adaptive_weights/toggle')
def api_toggle_adaptive_learning(enabled: bool = True):
    """Enable or disable adaptive weight learning."""
    try:
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        learner = get_adaptive_learner(create_if_missing=True)
        if learner:
            learner.set_learning_enabled(enabled)
            return {'success': True, 'learning_enabled': enabled}
        return {'success': False, 'error': 'Learner not available'}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/adaptive_weights/reset')
def api_reset_adaptive_weights():
    """Reset adaptive weights to defaults (config/DEFAULT_WEIGHTS)."""
    try:
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        learner = get_adaptive_learner(create_if_missing=True)
        if learner:
            learner.reset_learning()
            return {
                'success': True,
                'message': 'Weights reset to defaults',
                'weights': learner.get_weights(),
            }
        return {'success': False, 'error': 'Learner not available'}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.get('/api/learning/promotion')
def api_learning_promotion_status():
    """Learning promotion pipeline status (propose → shadow → promote)."""
    try:
        from src.engines.learning_promotion import get_promotion_store
        return {'success': True, **get_promotion_store().status()}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/learning/propose')
def api_learning_propose(min_samples: int = 40):
    """Create PROPOSED weights from learner if sample gates pass (Principle Zero)."""
    try:
        from src.engines.learning_promotion import get_promotion_store
        prop = get_promotion_store().propose_from_learner(min_samples=min_samples)
        if not prop:
            return {'success': False, 'error': 'propose blocked (thin samples / risk / learner)'}
        return {'success': True, 'proposal': prop.to_dict()}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/learning/approve/{proposal_id}')
def api_learning_approve(proposal_id: str):
    try:
        from src.engines.learning_promotion import get_promotion_store
        prop = get_promotion_store().approve(proposal_id)
        if not prop:
            return {'success': False, 'error': 'approve failed'}
        return {'success': True, 'proposal': prop.to_dict()}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/learning/shadow/{proposal_id}')
def api_learning_shadow(proposal_id: str):
    """Start shadow mode — compare without changing fills."""
    try:
        from src.engines.learning_promotion import get_promotion_store
        prop = get_promotion_store().start_shadow(proposal_id)
        if not prop:
            return {'success': False, 'error': 'shadow start failed'}
        return {'success': True, 'proposal': prop.to_dict()}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/learning/promote/{proposal_id}')
def api_learning_promote(proposal_id: str):
    """Human promote — only path that sets apply_to_live (law 7)."""
    try:
        from src.engines.learning_promotion import get_promotion_store
        prop = get_promotion_store().promote(proposal_id)
        if not prop:
            return {'success': False, 'error': 'promote failed'}
        return {'success': True, 'proposal': prop.to_dict()}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.post('/api/learning/rollback')
def api_learning_rollback(proposal_id: str = None):
    try:
        from src.engines.learning_promotion import get_promotion_store
        return get_promotion_store().rollback(proposal_id)
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.get('/api/analytics/p_target')
def api_p_target(days: int = 14, instrument: str = ""):
    """Live/offline P(target before SL) + soft boost preview."""
    try:
        from src.core.p_target_modifier import compute_p_target, soft_threshold_boost
        stats = compute_p_target(days=days, instrument=instrument)
        boost, meta = soft_threshold_boost(days=days, instrument=instrument)
        return {'success': True, 'stats': stats, 'soft_boost': boost, 'meta': meta}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.get('/api/analytics/decision_replay')
def api_decision_replay_list(limit: int = 20):
    try:
        from src.core.decision_replay import list_recent_for_replay
        return {'success': True, 'trades': list_recent_for_replay(limit)}
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.get('/api/analytics/decision_replay/{trade_id}')
def api_decision_replay(trade_id: int):
    try:
        from src.core.decision_replay import replay_trade
        return replay_trade(trade_id=trade_id)
    except Exception as e:
        return {'success': False, 'error': str(e)}


# =============================================================================
# 🎛️ DYNAMIC PARAMETER OPTIMIZER ENDPOINTS
# =============================================================================

@app.get('/api/dynamic_params')
def api_get_dynamic_params(instrument: str = "MCX_CRUDEOIL"):
    """
    🎛️ Get current dynamically optimized parameters for an instrument.
    
    Parameters are auto-adjusted based on:
    - Current IV environment (low/medium/high/extreme)
    - Market regime (trending/volatile/ranging)
    - Time of day (opening/closing hours)
    - Performance (winning/losing streaks)
    - Volume conditions
    
    Query params:
        instrument: MCX_CRUDEOIL, NFO_NIFTY, NFO_BANKNIFTY, etc.
    """
    try:
        from src.engines.dynamic_param_optimizer import get_optimizer
        
        optimizer = get_optimizer(instrument)
        stats = optimizer.get_stats()
        
        return {
            'success': True,
            'instrument': instrument,
            **stats
        }
        
    except Exception as e:
        logger.error(f"Failed to get dynamic params: {e}")
        return {
            'success': False,
            'error': str(e)
        }


@app.post('/api/dynamic_params/update_state')
def api_update_dynamic_params_state(
    instrument: str = "MCX_CRUDEOIL",
    iv: float = None,
    regime: str = None,
    winning_streak: int = None,
    losing_streak: int = None,
    daily_pnl: float = None,
    volume_vs_avg: float = None
):
    """
    Update market state for dynamic parameter optimization.
    
    This is typically called automatically by the WebSocket handler,
    but can be called manually for testing or overrides.
    """
    try:
        from src.engines.dynamic_param_optimizer import get_optimizer
        
        optimizer = get_optimizer(instrument)
        
        update_data = {}
        if iv is not None:
            update_data['iv'] = iv
        if regime is not None:
            update_data['regime'] = regime
        if winning_streak is not None:
            update_data['winning_streak'] = winning_streak
        if losing_streak is not None:
            update_data['losing_streak'] = losing_streak
        if daily_pnl is not None:
            update_data['daily_pnl'] = daily_pnl
        if volume_vs_avg is not None:
            update_data['volume_vs_avg'] = volume_vs_avg
        
        if update_data:
            optimizer.update_from_dict(update_data)
        
        params = optimizer.get_optimized_params()
        
        return {
            'success': True,
            'instrument': instrument,
            'updated_fields': list(update_data.keys()),
            'optimized_params': {
                'entry_threshold_ce': params.entry_threshold_ce,
                'entry_threshold_pe': params.entry_threshold_pe,
                'persistence_seconds': params.persistence_seconds,
                'stop_loss_pct': params.stop_loss_pct,
                'target_pct': params.target_pct,
                'position_size_mult': params.position_size_mult,
            },
            'adjustments': params.adjustments_applied
        }
        
    except Exception as e:
        logger.error(f"Failed to update dynamic params state: {e}")
        return {'success': False, 'error': str(e)}


@app.post('/api/dynamic_params/reset')
def api_reset_dynamic_params(instrument: str = "MCX_CRUDEOIL"):
    """
    🔄 Reset calibration for an instrument.
    
    This clears the signal score history and forces the optimizer
    to re-learn thresholds from fresh data.
    
    Use when:
    - Thresholds are too low/high
    - Market character has changed significantly
    - After major strategy updates
    """
    try:
        from src.engines.dynamic_param_optimizer import reset_optimizer, get_optimizer
        
        reset_optimizer(instrument)
        optimizer = get_optimizer(instrument)
        stats = optimizer.get_stats()
        
        return {
            'success': True,
            'message': f'Calibration reset for {instrument}',
            'new_calibration': stats['calibration']
        }
        
    except Exception as e:
        logger.error(f"Failed to reset dynamic params: {e}")
        return {'success': False, 'error': str(e)}


@app.get('/api/instrument_params')
def api_get_instrument_params():
    """
    Get all instrument-specific parameter overrides from config.
    Shows the base parameters for each supported instrument.
    """
    try:
        import json
        from pathlib import Path
        
        config_path = Path(__file__).parent / 'src' / 'config' / 'strategy_params.json'
        
        if config_path.exists():
            with open(config_path) as f:
                config = json.load(f)
                
            overrides = config.get('instrument_overrides', {})
            
            # Remove comment keys
            overrides = {k: v for k, v in overrides.items() if not k.startswith('_')}
            
            return {
                'success': True,
                'instruments': list(overrides.keys()),
                'overrides': overrides
            }
        else:
            return {
                'success': False,
                'error': 'Config file not found'
            }
            
    except Exception as e:
        return {'success': False, 'error': str(e)}


@app.get('/get_notification_settings')
def get_notification_settings():
    """Get notification settings for the dashboard."""
    # Default notification settings
    default_settings = {
        'telegram': {
            'enabled': False,
            'token': '',
            'chat_id': ''
        },
        'email': {
            'enabled': False,
            'user': '',
            'pass': ''
        }
    }
    
    try:
        # Try to read from config file if it exists
        import os
        config_path = os.path.join(os.path.dirname(__file__), 'config', 'notification_settings.json')
        if os.path.exists(config_path):
            with open(config_path, 'r') as f:
                import json
                settings = json.load(f)
                return settings
    except Exception as e:
        logger.warning(f"Error loading notification settings: {e}")
    
    return default_settings

def _build_live_positions_payload():
    """Collect live and paper position snapshots with pricing context.
    
    Hybrid approach:
    1. First check broker's position tracking (WebSocket + one-time API sync)
    2. Fallback to internal trader state
    3. Show paper positions if no live positions
    """
    positions = []

    # Get current prices for P&L calculation
    ce_price = None
    pe_price = None

    try:
        trading_manager = getattr(app, 'trading_manager', None)
        if trading_manager:
            if hasattr(trading_manager, 'ohlc_ce') and not trading_manager.ohlc_ce.empty:
                ce_price = float(trading_manager.ohlc_ce['close'].iloc[-1])
            if hasattr(trading_manager, 'ohlc_pe') and not trading_manager.ohlc_pe.empty:
                pe_price = float(trading_manager.ohlc_pe['close'].iloc[-1])
    except Exception as exc:
        logger.warning(f"Error getting current prices: {exc}")

    live_engine = _get_live_engine()
    trader = getattr(live_engine, 'global_trader', None) if live_engine else None
    broker = getattr(trader, 'broker', None) if trader else None
    
    # Fallback to app.broker if not found via trader
    if not broker:
        broker = getattr(app, 'broker', None)
    
    # Priority 1: Check broker's hybrid position tracking (WebSocket + API sync)
    if broker and hasattr(broker, 'get_positions'):
        try:
            broker_positions = broker.get_positions()

            # If the strategy thinks we're in a trade but broker positions are empty,
            # do a one-time forced refresh to reconcile state.
            if (not broker_positions) and trader and trader.current_trade is not None:
                try:
                    broker_positions = broker.get_positions(force_refresh=True)
                    logger.info(f"🔄 Forced broker positions refresh returned {len(broker_positions) if broker_positions else 0} positions")
                    
                    # 🚨 AUTO-RECONCILE: If broker STILL has no positions after refresh,
                    # clear the phantom local state to prevent ghost positions
                    if not broker_positions and trader.current_trade is not None:
                        logger.warning(f"🚨 AUTO-RECONCILE: Broker has no positions but local state shows {trader.current_trade} - Clearing phantom state!")
                        old_trade = trader.current_trade
                        trader.current_trade = None
                        trader.trade_entry_price = None
                        trader.trade_entry_time = None
                        if live_engine:
                            live_engine.active_positions.clear()
                            live_engine.entry_prices.clear()
                        logger.warning(f"🧹 Cleared phantom trade: {old_trade}")
                        
                except TypeError:
                    # Older implementations may not accept force_refresh
                    if hasattr(broker, 'refresh_positions'):
                        refreshed = broker.refresh_positions()
                        if refreshed:
                            broker_positions = broker.get_positions()
                except Exception as refresh_exc:
                    logger.debug(f"Forced broker positions refresh failed: {refresh_exc}")
            
            # Check if any position has missing avg_price - need to refresh from API
            needs_refresh = False
            for pos in broker_positions:
                if pos.get('quantity', 0) != 0 and (not pos.get('avg_price') or pos.get('avg_price') == 0):
                    needs_refresh = True
                    logger.warning(f"⚠️ Position {pos.get('symbol')} has avg_price=0, needs refresh")
                    break
            
            # Force refresh from broker API if we have positions but missing prices
            if needs_refresh and hasattr(broker, 'refresh_positions'):
                logger.info("🔄 Detected positions with missing prices, refreshing from broker API...")
                refresh_success = broker.refresh_positions()
                if refresh_success:
                    broker_positions = broker.get_positions()
                    logger.info(f"✅ Refreshed {len(broker_positions)} positions from broker API")
                else:
                    logger.warning("❌ Position refresh failed")
            
            for pos in broker_positions:
                symbol = pos.get('symbol', '')
                option_type = pos.get('option_type', 'CE' if 'CE' in symbol else 'PE')
                
                # Prefer broker LTP for positions. Shared CE/PE feed can be stale/mismatched.
                current_price = pos.get('ltp', 0)
                if not current_price:
                    if option_type == 'CE' and ce_price:
                        current_price = ce_price
                        try:
                            broker.update_position_prices(symbol, ce_price)
                        except Exception:
                            pass
                    elif option_type == 'PE' and pe_price:
                        current_price = pe_price
                        try:
                            broker.update_position_prices(symbol, pe_price)
                        except Exception:
                            pass
                
                qty = pos.get('quantity', 0)
                if qty == 0:
                    continue
                
                avg_price = pos.get('avg_price', 0)
                
                # Calculate unrealized P&L if we have both prices
                unrealized_pnl = pos.get('unrealized_pnl', 0)
                if current_price and avg_price and qty != 0:
                    # For long position: (current - avg) * qty
                    # For short position: (avg - current) * abs(qty)
                    unrealized_pnl = (current_price - avg_price) * qty
                    
                positions.append({
                    'symbol': symbol,
                    'option_type': option_type,
                    'quantity': qty,
                    'avg_price': avg_price,
                    'current_price': current_price,
                    'unrealized_pnl': unrealized_pnl,
                    'realized_pnl': pos.get('realized_pnl', 0),
                    'duration': 'N/A',  # TODO: Calculate from _last_update
                    'entry_time': 'Broker Sync',
                    'action': 'BUY' if qty > 0 else 'SELL',
                    'status': 'LIVE',
                    '_source': pos.get('_source', 'broker')
                })
                
            if positions:
                logger.info(f"📊 Found {len(positions)} positions from broker tracking")
        except Exception as e:
            logger.warning(f"Error getting broker positions: {e}")

    # Priority 2: Fallback to internal trader state (if no broker positions)
    if not positions and trader and trader.current_trade is not None:
        current_price = None
        if trader.current_trade == "CE" and ce_price:
            current_price = ce_price
        elif trader.current_trade == "PE" and pe_price:
            current_price = pe_price

        unrealized_pnl = 0.0
        if current_price and trader.trade_entry_price:
            try:
                unrealized_pnl = trader.get_current_trade_pnl(current_price)
            except Exception:
                unrealized_pnl = 0.0

        duration_str = trader.get_trade_duration() if hasattr(trader, 'get_trade_duration') else None

        positions.append({
            'symbol': trader.trade_symbol or f"CRUDEOIL14AUG255750{trader.current_trade}",
            'option_type': trader.current_trade,
            'quantity': trader.trade_quantity,
            'avg_price': trader.trade_entry_price,
            'current_price': current_price,
            'unrealized_pnl': unrealized_pnl,
            'duration': duration_str,
            'entry_time': datetime.fromtimestamp(trader.trade_entry_time).strftime('%Y-%m-%d %H:%M:%S') if trader.trade_entry_time else None,
            'action': trader.trade_type,
            'status': 'OPEN'
        })

    # Priority 3: Show paper positions if no live positions
    if not positions and paper_trade_positions:
        for symbol, pos in paper_trade_positions.items():
            qty_val = pos.get('qty') if 'qty' in pos else pos.get('quantity', 0)
            if not qty_val:
                continue

            option_type = "CE" if "CE" in symbol else "PE" if "PE" in symbol else "FUT"

            current_price = None
            if option_type == "CE" and ce_price:
                current_price = ce_price
            elif option_type == "PE" and pe_price:
                current_price = pe_price

            avg_price_val = pos.get('avg_price', 0)
            unrealized_pnl = 0.0
            if current_price and avg_price_val and qty_val:
                unrealized_pnl = (current_price - avg_price_val) * qty_val

            positions.append({
                'symbol': symbol,
                'option_type': option_type,
                'quantity': qty_val,
                'avg_price': avg_price_val,
                'current_price': current_price,
                'unrealized_pnl': unrealized_pnl,
                'duration': pos.get('duration', 'N/A'),
                'entry_time': pos.get('entry_time', 'N/A'),
                'action': pos.get('side', 'BUY'),
                'status': 'PAPER'
            })

    return {
        'positions': positions,
        'current_prices': {
            'ce_price': ce_price,
            'pe_price': pe_price
        },
        'timestamp': datetime.now().isoformat()
    }


@app.get('/api/live_positions')
def api_live_positions():
    """Get live active trading positions with real-time P&L."""
    try:
        payload = _build_live_positions_payload()
        payload['success'] = True
        logger.info(f"Returning {len(payload['positions'])} active positions")
        return payload
        
    except Exception as e:
        logger.error(f"Error getting live positions: {str(e)}")
        return JSONResponse(content={
            'success': False,
            'error': str(e),
            'positions': []
        }, status_code=500)

@app.post('/api/paper_trade/place_order')
@require_api_key
async def api_paper_trade_place_order(request: Request):
    """Place VIRTUAL order in paper trade mode - simulation only."""
    global paper_trade_balance, paper_trade_positions
    
    try:
        data = await request.json() or {}
        logger.info(f"[PAPER TRADE] Virtual order request: {data}")

        # Validate using Pydantic model
        is_valid, result = validate_request_body(PaperTradeRequest, data)
        if not is_valid:
            return JSONResponse(content=result, status_code=400)
        
        trade_req: PaperTradeRequest = result
        qty = trade_req.qty
        side = trade_req.side

        # PAPER mode ONLY - simulate the order with virtual money
        order_id = f"PAPER-MANUAL-{int(time.time())}-{random.randint(100, 999)}"

        if not _paper_trader_active():
            return JSONResponse(
                content={'error': 'PaperTrader not initialized — legacy paper ledger disabled'},
                status_code=503,
            )

        # Infer LTP when price omitted — never invent random option prices
        estimated_price = trade_req.price
        symbol_name = trade_req.trading_symbol
        if not estimated_price and hasattr(app, 'ws') and app.ws:
            symbol_upper = str(symbol_name or '').upper()
            info = None
            if symbol_upper == 'CE' or symbol_upper.endswith('CE'):
                info = getattr(app.ws, 'ce_info', None)
            elif symbol_upper == 'PE' or symbol_upper.endswith('PE'):
                info = getattr(app.ws, 'pe_info', None)
            if info and info.get('ltp'):
                estimated_price = float(info['ltp'])
                symbol_name = info.get('symbol') or symbol_name

        if not estimated_price:
            return JSONResponse(
                content={'error': 'Price required when market LTP is unavailable'},
                status_code=400,
            )

        estimated_price = float(estimated_price)
        order_id = app.paper_trader.manual_order(side, symbol_name, estimated_price, qty)
        if order_id:
            _paper_trader_snapshot()
            try:
                _emit_paper_trade_update_native()
            except Exception:
                pass
            return {
                'order_id': order_id,
                'simulated': True,
                'status': 'FILLED',
                'price': estimated_price,
                'new_balance': app.paper_trader.balance,
                'message': 'Virtual order executed successfully',
            }
        return JSONResponse(content={'error': 'Virtual order rejected'}, status_code=400)
        
    except Exception as e:
        logger.error(f"[PAPER TRADE] Error: {str(e)}")
        logger.error(traceback.format_exc())
        return JSONResponse(content={'error': f'Internal server error: {str(e)}'}, status_code=500)

@app.post('/api/paper_trade/reset')
@require_api_key
def api_paper_trade_reset():
    """Reset paper trade virtual state."""
    global paper_trade_balance, paper_trade_positions, paper_trade_orders
    
    if _paper_trader_active():
        app.paper_trader.reset(new_balance=500000.0)
        _paper_trader_snapshot()
    else:
        with paper_trade_lock:
            paper_trade_balance = 500000.0  # 🚀 RESET TO HIGHER BALANCE
            paper_trade_positions = {}
            paper_trade_orders = []
    
    logger.info("Paper trade virtual state reset to ₹5,00,000")
    return {
        'success': True,
        'balance': paper_trade_balance,
        'message': 'Paper trade virtual state reset to ₹5,00,000'
    }

@app.post('/api/chart/ensure_history')
async def api_chart_ensure_history(request: Request):
    """Force chart history gate (QuestDB → repair → Angel SPOT/FUT → ≥200 bars)."""
    try:
        min_bars = _chart_min_candles()
        try:
            body = await request.json()
            if isinstance(body, dict) and body.get('min_bars') is not None:
                min_bars = max(50, min(int(body['min_bars']), 500))
        except Exception:
            pass
        ws = getattr(app, 'ws', None)
        if ws is None or not hasattr(ws, 'ensure_chart_history_ready'):
            return JSONResponse(
                content={'success': False, 'error': 'websocket session not active'},
                status_code=503,
            )
        ok = await asyncio.to_thread(ws.ensure_chart_history_ready, min_bars)
        cached = _get_cached_candles('1min')
        n = len(cached.get('fut') or [])
        return {
            'success': bool(ok),
            'ready': bool(ok),
            'fut_bars': n,
            'min_bars': min_bars,
            'ce_bars': len(cached.get('ce') or []),
            'pe_bars': len(cached.get('pe') or []),
        }
    except Exception as e:
        logger.error(f"api_chart_ensure_history failed: {e}", exc_info=True)
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)


@app.post('/api/stream_interval')
async def api_set_stream_interval(request: Request):
    """Set streaming OHLC interval used for ohlc_update aggregation."""
    global _stream_interval_key, _stream_interval_sec
    try:
        data = await request.json()
        if not data:
            return JSONResponse(content={'success': False, 'error': 'Missing request body'}, status_code=400)
        
        key = str(data.get('interval', '5s'))
        if key not in _STREAM_INTERVAL_MAP:
            return JSONResponse(content={'success': False, 'error': 'invalid interval', 'allowed': list(_STREAM_INTERVAL_MAP.keys())}, status_code=400)
        prev = _stream_interval_key
        _stream_interval_key = key
        _stream_interval_sec = _STREAM_INTERVAL_MAP[key]
        # Only reset live buckets when interval actually changes (avoid wiping mid-session)
        if prev != key:
            with _stream_lock:
                for k in _stream_candles.keys():
                    _stream_candles[k] = None
        return {'success': True, 'interval': key, 'seconds': _stream_interval_sec, 'changed': prev != key}
    except json.JSONDecodeError as e:
        logger.error(f"Invalid JSON in stream interval request: {e}")
        return JSONResponse(content={'success': False, 'error': 'Invalid JSON'}, status_code=400)
    except Exception as e:
        logger.error(f"Error setting stream interval: {e}")
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)

def _get_live_engine():
    """Return the active live trading engine if available."""
    try:
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            return app.ws.live_engine
    except Exception:
        pass

    live_engine = getattr(app, 'live_engine', None)
    if live_engine:
        return live_engine
    return None


def _build_live_trading_status():
    """Aggregate live trading status details for API consumers."""
    engine = _get_live_engine()
    status = {}

    if engine and hasattr(engine, 'get_status'):
        try:
            status = engine.get_status() or {}
        except Exception as exc:
            logger.warning(f"Live engine status retrieval failed: {exc}")

    # Enrich with guard rails
    is_live = status.get('is_live_trading')
    if is_live is None and engine and hasattr(engine, 'is_live_trading'):
        is_live = bool(engine.is_live_trading)
    status['is_live_trading'] = bool(is_live)

    if 'can_trade' not in status and engine and hasattr(engine, 'can_trade'):
        try:
            status['can_trade'] = bool(engine.can_trade())
        except Exception as can_err:
            logger.warning(f"can_trade() failed during status build: {can_err}")
            status['can_trade'] = False
            status['can_trade_error'] = str(can_err)

    # Get account funds from broker (uses cached value, minimal API calls)
    # Default these keys so the UI has stable fields even if RMS fails.
    status.setdefault('current_capital', None)
    status.setdefault('account_balance', None)
    status.setdefault('available_margin', None)
    try:
        broker = getattr(getattr(app, 'ws', None), 'broker', None) or getattr(app, 'broker', None)
        if broker and hasattr(broker, 'get_funds_cached'):
            funds = broker.get_funds_cached()
            if funds and funds.get('status'):
                funds_data = funds.get('data', {})
                available_cash = float(funds_data.get('availablecash', 0))
                available_margin = float(funds_data.get('availablemargin', 0))
                status['current_capital'] = available_cash
                status['account_balance'] = float(funds_data.get('net', available_cash))
                # 💡 Angel Broking sometimes returns 0 for availablemargin even when cash is available
                # For F&O trading, available cash IS the margin - use it as fallback
                status['available_margin'] = available_margin if available_margin > 0 else available_cash
    except Exception as exc:
        logger.debug(f"Failed to get broker funds: {exc}")

    # Day P&L: broker only in LIVE mode; paper uses PaperTrader SSOT
    try:
        if status.get('is_live_trading'):
            trader = getattr(engine, 'global_trader', None) if engine else None
            broker = getattr(trader, 'broker', None) if trader else None
            if not broker:
                broker = getattr(getattr(app, 'ws', None), 'broker', None) or getattr(app, 'broker', None)

            if broker and hasattr(broker, 'get_positions'):
                positions = broker.get_positions()
                total_unrealized = 0.0
                total_realized = 0.0
                if hasattr(broker, 'get_daily_realized_pnl'):
                    try:
                        total_realized = float(broker.get_daily_realized_pnl() or 0.0)
                    except Exception:
                        total_realized = 0.0

                for pos in positions or []:
                    total_unrealized += float(pos.get('unrealized_pnl', 0) or 0)
                    try:
                        total_realized += float(pos.get('realized_pnl', 0) or 0)
                    except Exception:
                        pass

                status['daily_pnl'] = total_unrealized + total_realized
                status['unrealized_pnl'] = total_unrealized
                status['realized_pnl'] = total_realized
        elif _paper_trader_active():
            pt_stats = getattr(app.paper_trader, 'stats', {}) or {}
            status['daily_pnl'] = float(pt_stats.get('total_pnl', 0) or 0)
            status['unrealized_pnl'] = float(pt_stats.get('unrealized_pnl', 0) or 0)
            status['realized_pnl'] = float(pt_stats.get('realized_pnl', 0) or 0)
    except Exception as exc:
        logger.warning(f"Failed to calculate day P&L: {exc}")

    # Attach guard-rail metrics if available
    gt = getattr(engine, 'global_trader', None) if engine else None
    cb_active = False
    try:
        if gt and hasattr(gt, 'get_circuit_breaker_status'):
            cb_active = bool((gt.get_circuit_breaker_status() or {}).get('active'))
    except Exception:
        cb_active = False
    rail_metrics = {
        'trades_today': getattr(engine, 'trades_today', None) if engine else None,
        'max_trades_per_day': getattr(engine, 'max_trades_per_day', None) if engine else None,
        'daily_loss_limit': getattr(engine, 'daily_loss_limit', None) if engine else None,
        'daily_pnl_limit': getattr(engine, 'daily_loss_limit', None) if engine else None,  # alias
        'cooldown_active': cb_active,
        'entries_suspended': bool(getattr(engine, '_live_entries_suspended', False)) if engine else False,
    }

    # Latest order context for UI badges
    last_order = None
    try:
        with order_history_lock:
            if order_history:
                last_order = order_history[-1]
    except Exception as exc:
        logger.debug(f"Failed to access order history: {exc}")

    meta = {
        'last_order': last_order,
        'timestamp': datetime.now().isoformat(),
        'engine_online': bool(engine)
    }

    return status, rail_metrics, meta


@app.get('/api/trading_state')
def api_trading_state():
    """Get current global trading state with detailed metrics."""
    try:
        status, rail_metrics, meta = _build_live_trading_status()
        is_live_trading = status.get('is_live_trading', False)

        logger.info(f"📊 Trading State API - Live Trading: {is_live_trading}")
        
        # Honest fields only — no invented win_rate / ₹0.00 strings
        gt = None
        try:
            eng = _get_live_engine()
            gt = getattr(eng, 'global_trader', None) if eng else None
        except Exception:
            gt = None
        current_trade = getattr(gt, 'current_trade', None) if gt else None
        return {
            'success': True,
            'is_live_trading': is_live_trading,
            'current_position': current_trade or status.get('current_position'),
            'entry_price': getattr(gt, 'trade_entry_price', None) if gt else status.get('entry_price'),
            'unrealized_pnl': status.get('unrealized_pnl'),
            'position_duration': status.get('position_duration'),
            'daily_pnl': status.get('daily_pnl'),
            'total_trades': status.get('trades_today', status.get('total_trades')),
            'win_rate': status.get('win_rate'),  # null unless engine computes it
            'ce_signal': status.get('ce_signal'),
            'pe_signal': status.get('pe_signal'),
            'can_trade': status.get('can_trade', False),
            'trade_history': status.get('trade_history') or [],
            'timestamp': meta['timestamp'],
            'status': 'LIVE' if is_live_trading else 'PAPER',
            'risk_controls': rail_metrics,
        }
        
    except Exception as e:
        logger.error(f"Error in api_trading_state: {str(e)}")
        return {
            'success': False,
            'is_live_trading': False,  # Safe fallback
            'error': str(e),
            'fallback_data': {
                'current_position': 'ERROR',
                'entry_price': '₹0.00',
                'unrealized_pnl': '₹0.00',
                'daily_pnl': '₹0.00',
                'ce_signal': 0.0,
                'pe_signal': 0.0
            }
        }

@app.get('/api/debug_trading_state')
def debug_trading_state():
    """Get detailed debug info for trading state"""
    try:
        debug_info = {
            'live_engine_exists': hasattr(app.ws, 'live_engine'),
            'broker_exists': hasattr(app.ws, 'broker') and app.ws.broker is not None,
            'global_trader_state': None,
            'active_positions': {},
            'can_trade_flags': {}
        }
        
        if hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            debug_info['global_trader_state'] = {
                'current_trade': app.ws.live_engine.global_trader.current_trade,
                'can_start_new_trade': app.ws.live_engine.global_trader.can_start_new_trade(),
                'trades_today': app.ws.live_engine.trades_today,
                'max_trades_per_day': app.ws.live_engine.max_trades_per_day,
                'daily_pnl': app.ws.live_engine.daily_pnl,
                'is_live_trading': app.ws.live_engine.is_live_trading
            }
            debug_info['active_positions'] = dict(app.ws.live_engine.active_positions)
            debug_info['can_trade_flags'] = {
                'is_live_trading': app.ws.live_engine.is_live_trading,
                'trades_today': f"{app.ws.live_engine.trades_today}/{app.ws.live_engine.max_trades_per_day}",
                'daily_pnl': app.ws.live_engine.daily_pnl,
                'can_trade': app.ws.live_engine.can_trade()
            }
        
        return debug_info
    except Exception as e:
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.get('/api/global_trader_state')
def get_global_trader_state():
    """🔍 DEBUG: Get current global trader state to diagnose blocking issues"""
    try:
        if hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            gt = app.ws.live_engine.global_trader
            return {
                'current_trade': gt.current_trade,
                'trade_entry_price': gt.trade_entry_price,
                'trade_entry_time': gt.trade_entry_time,
                'trade_type': gt.trade_type,
                'trade_symbol': gt.trade_symbol,
                'can_start_new_trade': gt.can_start_new_trade(),
                'circuit_breaker': gt.get_circuit_breaker_status(),
                'daily_pnl': gt.daily_pnl,
                'total_trades_today': gt.total_trades_today,
                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
            }
        else:
            return JSONResponse(content={'error': 'Live engine not available'}, status_code=400)
    except Exception as e:
        logger.error(f"Error getting global trader state: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.post('/api/reset_global_trader')
@require_api_key
def reset_global_trader():
    """🚨 EMERGENCY: Reset global trader state to clear any stuck positions"""
    try:
        if hasattr(app.ws, 'live_engine') and app.ws.live_engine:
            # Store old state for logging
            old_trade = app.ws.live_engine.global_trader.current_trade
            old_positions = len(app.ws.live_engine.active_positions)
            
            # Force reset global trader state
            app.ws.live_engine.global_trader.current_trade = None
            app.ws.live_engine.global_trader.trade_entry_price = None
            app.ws.live_engine.global_trader.trade_entry_time = None
            app.ws.live_engine.global_trader.trade_type = None
            
            # Clear active positions if needed
            app.ws.live_engine.active_positions.clear()
            app.ws.live_engine.entry_prices.clear()
            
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
        else:
            return JSONResponse(content={'error': 'Live engine not available'}, status_code=400)
            
    except Exception as e:
        logger.error(f"Error resetting global trader: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.post('/api/emergency_exit')
@require_api_key
async def api_emergency_exit(request: Request):
    """Emergency exit all positions (live broker order + paper positions + strategy reset)."""
    try:
        if not hasattr(app, 'ws') or not app.ws:
            return JSONResponse(content={'error': 'WebSocket not initialized'}, status_code=500)

        ws = app.ws
        live_engine = getattr(ws, 'live_engine', None)
        gt = getattr(live_engine, 'global_trader', None) if live_engine else None
        exited = []

        # 1. Exit global/live position using real LTP (never a hardcoded fallback)
        if gt and gt.current_trade:
            opt_type = gt.current_trade
            current_price = None
            if opt_type == 'CE' and not ws.ohlc_ce.empty:
                current_price = float(ws.ohlc_ce['close'].iloc[-1])
            elif opt_type == 'PE' and not ws.ohlc_pe.empty:
                current_price = float(ws.ohlc_pe['close'].iloc[-1])
            if not current_price or current_price <= 0:
                current_price = float(gt.trade_entry_price or 0)

            # Place real broker SELL order if live trading is enabled
            is_live_exit = bool(getattr(live_engine, 'is_live_trading', False))
            if is_live_exit:
                dispatched = live_engine.execute_live_trade(opt_type, 'EXIT', current_price, reason='EMERGENCY_EXIT')
                if dispatched:
                    for t in list(getattr(live_engine, '_active_order_threads', [])):
                        t.join(timeout=5.0)
                if gt.current_trade is not None:
                    logger.error(f"❌ EMERGENCY EXIT FAILED at broker for {opt_type} - position still open!")
                    return JSONResponse(
                        content={'success': False, 'error': f'Broker rejected or failed emergency exit for {opt_type}; position remains open'},
                        status_code=502,
                    )
                exited.append({'type': opt_type, 'price': current_price, 'mode': 'LIVE'})
            else:
                gt.exit_trade(current_price, "EMERGENCY_EXIT")
                exited.append({'type': opt_type, 'price': current_price, 'mode': 'GLOBAL'})

        # 2. Close any open native paper trader positions
        if _paper_trader_active() and hasattr(app, 'paper_trader') and app.paper_trader:
            for sym, pos in list(app.paper_trader.positions.items()):
                qty = pos.get('qty', 0)
                if qty > 0:
                    px = float(pos.get('current_price') or pos.get('avg_price') or 0)
                    if sym.upper().endswith('CE') and not ws.ohlc_ce.empty:
                        px = float(ws.ohlc_ce['close'].iloc[-1])
                    elif sym.upper().endswith('PE') and not ws.ohlc_pe.empty:
                        px = float(ws.ohlc_pe['close'].iloc[-1])
                    if px > 0:
                        app.paper_trader.execute_signal('SELL', sym, px, qty, reason='EMERGENCY_EXIT')
                        exited.append({'symbol': sym, 'qty': qty, 'price': px, 'mode': 'PAPER'})

        # 3. Reset strategy trade states to IDLE
        for strat_attr in ('strategy_ce', 'strategy_pe'):
            strat = getattr(ws, strat_attr, None)
            if strat:
                strat.trade_state = 'IDLE'
                strat.entry_price = None
                strat.entry_time = None

        logger.info(f"🚨 EMERGENCY EXIT executed: {exited}")
        return {
            'success': True,
            'message': 'Emergency exit completed' if exited else 'No active position to exit',
            'exited_positions': exited
        }

    except Exception as e:
        logger.error(f"Error in emergency exit: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)







@app.get('/api/strategy_params_schema')
async def api_strategy_params_schema(request: Request):
    """Return JSON schema + current values for strategy parameters from config system."""
    try:
        # Get fresh parameters from strategy config system - NO HARDCODING
        if hasattr(app, 'ws') and app.ws:
            current_params = app.ws.strategy_ce.get_params()
        else:
            # Fallback: create temporary strategy to get params
            temp_strategy = HighWinRateStrategy(contract_hub=None)
            current_params = temp_strategy.get_params()
            
        schema = []
        for key, val in current_params.items():
            schema.append({
                'name': key,
                'type': type(val).__name__,
                'default': val,
                'current': val
            })
        return {'params': schema}
    except Exception as e:
        logger.error(f"❌ Failed to get strategy params schema: {e}")
        return JSONResponse(content={'error': 'Failed to load strategy parameters schema'}, status_code=500)


@app.post('/api/update_strategy_params')
@require_api_key
async def api_update_strategy_params(request: Request):
    """Update strategy parameters using the proper config system."""
    global sio
    try:
        raw_params = await request.json()
        
        # Validate using Pydantic model (partial updates supported)
        is_valid, result = validate_request_body(StrategyParamsUpdate, raw_params)
        if not is_valid:
            return JSONResponse(content=result, status_code=400)
        
        params_update: StrategyParamsUpdate = result
        new_params = params_update.get_non_null_params()  # Only updated fields
        
        if not new_params:
            return JSONResponse(content={'error': 'No valid parameters provided'}, status_code=400)
        
        # Use the proper strategy config system instead of duplicate parameter management
        if hasattr(app, 'ws') and app.ws:
            # Update parameters for both strategies using their config system
            for strat in [app.ws.strategy_ce, app.ws.strategy_pe]:
                strat.update_parameters(new_params)
        else:
            # Fallback: write Postgres SSOT, export JSON backup only
            try:
                from src.core.strategy_config_manager import config_manager
                for category, values in new_params.items():
                    if isinstance(values, dict) and category in config_manager.CATEGORIES:
                        config_manager.update_category(category, values, updated_by='api/update_strategy_params')
                snapshot = config_manager.get_full_config(use_cache=False) or {}
                config_file = Path('src/config/strategy_params.json')
                config_file.write_text(json.dumps(snapshot, indent=2))
            except Exception as db_err:
                logger.error(f"Strategy DB update failed: {db_err}")
                return JSONResponse(content={'error': str(db_err)}, status_code=500)
        
        # Get the updated parameters from config system for response
        if hasattr(app, 'ws') and app.ws:
            updated_params = app.ws.strategy_ce.get_params()
        else:
            temp_strategy = HighWinRateStrategy(contract_hub=None)
            updated_params = temp_strategy.get_params()
        
        # Broadcast via SocketIO if available
        try:
            sio.start_background_task(sio.emit, 'strategy_params_updated', updated_params, broadcast=True)
        except Exception:
            pass
        return {'success': True, 'updated': updated_params}
    except Exception as e:
        app.logger.error(f"Error updating params: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.post('/api/reload_strategy_params')
@require_api_key
def api_reload_strategy_params():
    """Force reload strategy parameters from JSON file using proper config system"""
    try:
        success = reload_strategy_params()
        if success:
            # Get the reloaded parameters from config system
            if hasattr(app, 'ws') and app.ws:
                current_params = app.ws.strategy_ce.get_params()
            else:
                temp_strategy = HighWinRateStrategy(contract_hub=None)
                current_params = temp_strategy.get_params()
            return {'success': True, 'params': current_params}
        else:
            return {'success': False, 'error': 'Failed to reload parameters'}
    except Exception as e:
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)

@app.post('/api/update_instruments')
@require_api_key
def api_update_instruments():
    """Manually trigger daily instrument update"""
    try:
        logger.info("📥 Manual instrument update requested...")
        success = ensure_instruments_updated()
        
        if success:
            # Get updated counts
            import psycopg2
            from datetime import date
            
            DB_CONFIG = {
                'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
                'user': os.getenv('DB_USER', 'postgres'),
                'password': os.getenv('DB_PASSWORD', 'postgres'),
                'host': os.getenv('DB_HOST', 'localhost'),
                'port': os.getenv('DB_PORT', '5432'),
            }
            
            conn = psycopg2.connect(**DB_CONFIG)
            cur = conn.cursor()
            today = date.today()
            
            # Get counts
            cur.execute("SELECT COUNT(*) FROM instruments WHERE updated_date = %s", (today,))
            total_count = cur.fetchone()[0]
            
            cur.execute("SELECT COUNT(*) FROM instruments WHERE updated_date = %s AND exch_seg = 'MCX'", (today,))
            mcx_count = cur.fetchone()[0]
            
            cur.close()
            conn.close()
            
            return {
                'success': True, 
                'message': 'Instruments updated successfully',
                'total_instruments': total_count,
                'mcx_instruments': mcx_count,
                'update_date': str(today)
            }
        else:
            return {'success': False, 'error': 'Failed to update instruments'}
            
    except Exception as e:
        logger.error(f"Error in manual instrument update: {e}")
        return JSONResponse(content={'success': False, 'error': str(e)}, status_code=500)

@app.post('/api/prepare_historical_data_run')
@require_api_key
def api_prepare_historical_data_run():
    """Prepare historical data from collected raw data"""
    try:
        # Run the data preparation script
        import subprocess
        import sys
        
        script_path = Path('backtest/prepare_historical_data.py')
        if not script_path.exists():
            return JSONResponse(content={'error': 'Data preparation script not found'}, status_code=404)
        
        # Run the preparation script
        result = subprocess.run([
            sys.executable, str(script_path)
        ], capture_output=True, text=True, cwd=str(script_path.parent))
        
        if result.returncode == 0:
            return {
                'success': True,
                'message': 'Historical data prepared successfully',
                'output': result.stdout
            }
        else:
            return JSONResponse(content={
                'error': f'Data preparation failed: {result.stderr}',
                'output': result.stdout
            }, status_code=500)
            
    except Exception as e:
        app.logger.error(f"Error in api_prepare_historical_data: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.get('/api/collection_progress/{task_id}')
async def api_collection_progress(task_id: str):
    """Get progress of data collection task"""
    try:
        # Check if there are log files to read
        log_dir = Path('backtest/logs')
        if log_dir.exists():
            log_files = list(log_dir.glob('crude_data_*.log'))
            if log_files:
                # Read the most recent log file
                latest_log = max(log_files, key=lambda x: x.stat().st_mtime)
                try:
                    with open(latest_log, 'r') as f:
                        lines = f.readlines()
                        recent_logs = lines[-20:]  # Get last 20 lines
                        
                    # Parse logs for progress info
                    logs = []
                    for line in recent_logs:
                        if line.strip():
                            # Extract timestamp and message
                            parts = line.strip().split(' - ', 2)
                            if len(parts) >= 3:
                                timestamp = parts[0]
                                level = parts[1]
                                message = parts[2]
                                logs.append({
                                    'timestamp': timestamp,
                                    'level': level,
                                    'message': message
                                })
                    
                    # Simulate completion based on log content
                    completed = any('Final Data Collection Summary' in log['message'] for log in logs)
                    percentage = 100 if completed else 50
                    
                    return JSONResponse(content={
                        'task_id': task_id,
                        'percentage': percentage,
                        'completed': completed,
                        'logs': logs
                    })
                except Exception as e:
                    app.logger.warning(f"Error reading log file: {str(e)}")
        
        # Default response if no logs available
        return JSONResponse(content={
            'task_id': task_id,
            'percentage': 0,
            'completed': False,
            'logs': []
        })
        
    except Exception as e:
        app.logger.error(f"Error in api_collection_progress: {str(e)}")
        return JSONResponse(content={'error': str(e)}, status_code=500)

@app.get('/favicon.ico')
async def favicon(request: Request):
    return '', 204

@app.get('/available_intervals')
async def available_intervals(request: Request):
    # Return the intervals that are pre-calculated by the optimized handler
    if hasattr(app, 'ws') and hasattr(app.ws, 'supported_intervals'):
        return app.ws.supported_intervals
    return ["1s", "5s", "10s", "30s", "1min", "5min", "15min", "1h"]

@app.post('/test_backtest_params')
@require_api_key
async def test_backtest_params(request: Request):
    """Test endpoint to debug parameter processing"""
    try:
        data = await request.json()
        
        # Process strategy parameters (same logic as run_backtest)
        strategy_params = data.get('strategy_params', {})
        processed_params = {}
        
        # Extract values from the UI format {value: X, enabled: Y}
        for key, param in strategy_params.items():
            if isinstance(param, dict) and 'value' in param:
                processed_params[key] = param['value']
                processed_params[f"use_{key.replace('_period', '')}"] = param.get('enabled', True)
            else:
                processed_params[key] = param
        
        # # Force-enable all indicators (for safety)
        # for name in ['fast_ema', 'slow_ema', 'rsi', 'atr', 'vwap']:
        #     processed_params[f'use_{name}'] = True
        # Add missing default parameters
        processed_params.update({
            'rsi_oversold': 30,
            'rsi_overbought': 70,
            'volume_surge_factor': 2.0,
            'atr_volatility_factor': 1.5
        })
        
        return {
            'success': True,
            'original_params': strategy_params,
            'processed_params': processed_params,
            'param_types': {k: str(type(v)) for k, v in processed_params.items()}
        }
        
    except Exception as e:
        return JSONResponse(content={'error': str(e)}, status_code=500)


@app.get('/performance')
async def performance(request: Request):
    """Lightweight performance dashboard focused on trading metrics"""
    try:
        stats = {}
        
        # --- System Status (Priority 1) ---
        stats['trading_engine_status'] = 'offline'
        stats['trading_engine_active'] = False
        stats['live_trading_enabled'] = False
        
        try:
            # Check if WebSocket and components are running
            if hasattr(app, 'ws') and app.ws:
                stats['trading_engine_status'] = 'online'
                stats['trading_engine_active'] = True
                
                # Check live trading status
                if hasattr(app.ws, 'live_engine') and hasattr(app.ws.live_engine, 'is_live_trading'):
                    stats['live_trading_enabled'] = app.ws.live_engine.is_live_trading
                
                # Alternative check for strategy
                if hasattr(app.ws, 'strategy') and app.ws.strategy:
                    strategy = app.ws.strategy
                    stats['live_trading_enabled'] = getattr(strategy, 'live_trading', False)
        except Exception as e:
            logger.warning(f"Error checking trading engine status: {e}")
            stats['trading_engine_status'] = 'error'

        # --- WebSocket & Data Flow (Priority 2) ---
        stats['websocket_active'] = False
        stats['websocket_connected'] = False
        stats['market_data_available'] = False
        stats['ticks_processed'] = 0
        stats['ticks_per_sec'] = 0.0
        
        if hasattr(app, 'ws') and app.ws:
            stats['websocket_active'] = True
            
            # Quick WebSocket status - check if WebSocket object exists and is active
            try:
                # Check multiple possible WebSocket connection attributes
                connected = False
                if hasattr(app.ws, 'websocket') and app.ws.websocket:
                    connected = True
                elif hasattr(app.ws, 'ws') and app.ws.ws:
                    connected = True
                elif hasattr(app.ws, 'client') and app.ws.client:
                    connected = True
                
                stats['websocket_connected'] = connected
                
                if connected and hasattr(app.ws, 'connect_time'):
                    stats['websocket_uptime_seconds'] = time.time() - app.ws.connect_time
            except (AttributeError, TypeError):
                pass  # WebSocket not initialized yet - this is expected
            
            # 🔧 Redis Tick Stream Analysis (real-time and robust)
            try:
                # Use Redis streams instead of optimized_handler for accurate tick data
                if REDIS_LIB_AVAILABLE:
                    import redis as redis_lib
                    r = redis_lib.Redis(
                        host=os.getenv('REDIS_HOST', 'localhost'),
                        port=int(os.getenv('REDIS_PORT', '6379')),
                        decode_responses=True,
                        socket_connect_timeout=0.5
                    )
                    
                    # Check the ACTIVE tick stream (not the stale one)
                    active_stream = 'tick_stream'  # This is where live ticks are flowing
                    stale_stream = 'market:ticks'  # This is stale (July 29th data)
                    
                    # Get current tick count from active stream
                    if r.exists(active_stream):
                        current_ticks = r.xlen(active_stream)
                        
                        # Report live stream length as ticks processed
                        stats['ticks_processed'] = int(current_ticks)
                        
                        # Calculate real-time ticks per second using stream length delta
                        now_ts = time.time()
                        last_len = getattr(app, '_tps_last_stream_len', None)
                        last_time = getattr(app, '_tps_last_time_stream', None)
                        if last_len is None or last_time is None:
                            stats['ticks_per_sec'] = 0.0
                        else:
                            dt = now_ts - float(last_time)
                            if dt > 0:
                                dlen = int(current_ticks) - int(last_len)
                                stats['ticks_per_sec'] = round(max(0.0, dlen / dt), 2)
                            else:
                                stats['ticks_per_sec'] = 0.0
                        # Update trackers
                        app._tps_last_stream_len = int(current_ticks)
                        app._tps_last_time_stream = now_ts
                        
                        # Check data freshness - get latest entry timestamp
                        latest_entries = r.xrevrange(active_stream, count=1)
                        if latest_entries:
                            entry_id, fields = latest_entries[0]
                            # Extract timestamp from Redis stream ID (milliseconds)
                            stream_timestamp_ms = int(entry_id.split('-')[0])
                            stream_time = datetime.fromtimestamp(stream_timestamp_ms / 1000)
                            data_age_seconds = (datetime.now() - stream_time).total_seconds()
                            
                            # Market data is available if ticks are fresh (< 60 seconds old)
                            stats['market_data_available'] = data_age_seconds < 60
                            stats['latest_tick_age_seconds'] = data_age_seconds
                            
                            # WebSocket connection status based on data freshness
                            if data_age_seconds < 30:  # Very fresh data = WebSocket connected
                                stats['websocket_connected'] = True
                            elif data_age_seconds < 60:  # Somewhat fresh = likely connected but slow
                                stats['websocket_connected'] = True
                            else:  # Stale data = likely disconnected
                                stats['websocket_connected'] = False
                        else:
                            stats['market_data_available'] = False
                            stats['websocket_connected'] = False
                    else:
                        # No active stream found
                        stats['ticks_processed'] = 0
                        stats['ticks_per_sec'] = 0.0
                        stats['market_data_available'] = False
                        stats['websocket_connected'] = False
                else:
                    # Fallback to optimized handler if Redis not available
                    if hasattr(app.ws, 'optimized_handler') and hasattr(app.ws.optimized_handler, 'get_performance_stats'):
                        handler_stats = app.ws.optimized_handler.get_performance_stats()
                        stats['ticks_processed'] = handler_stats.get('ticks_processed', 0)
                        stats['avg_latency_ms'] = handler_stats.get('avg_latency_ms')
                        stats['tick_queue_size'] = handler_stats.get('tick_queue_size')
                        
                        # Simple ticks per second calculation
                        current_ticks = stats['ticks_processed']
                        now_ts = time.time()
                        if not hasattr(app, '_tps_last_ticks'):
                            app._tps_last_ticks = current_ticks
                            app._tps_last_time = now_ts
                            stats['ticks_per_sec'] = 0.0
                        else:
                            dt = now_ts - app._tps_last_time
                            if dt > 0:
                                d_ticks = current_ticks - app._tps_last_ticks
                                stats['ticks_per_sec'] = d_ticks / dt
                            app._tps_last_ticks = current_ticks
                            app._tps_last_time = now_ts
                        
                        # Market data availability - if ticks are flowing, WebSocket must be connected
                        stats['market_data_available'] = stats['ticks_per_sec'] > 0
                        
                        # Fallback: If market data is flowing but connection not detected, assume connected
                        if not stats['websocket_connected'] and stats['market_data_available']:
                            stats['websocket_connected'] = True
            except Exception as e:
                logger.warning(f"Tick stream analysis failed: {e}")
                stats['ticks_processed'] = 0
                stats['ticks_per_sec'] = 0.0
                stats['market_data_available'] = False

        # --- Database Status (Quick checks) ---
        stats['postgres_available'] = False
        stats['questdb_available'] = False
        stats['redis_available'] = False
        
        if PSYCOPG2_AVAILABLE:
            try:
                # Use env config with sensible defaults
                pg_host = os.getenv('DB_HOST', 'localhost')
                pg_port = int(os.getenv('DB_PORT', '5432'))
                pg_user = os.getenv('DB_USER', 'postgres')
                pg_password = os.getenv('DB_PASSWORD', 'postgres')
                pg_db = os.getenv('DB_NAME', 'quantalgo_db')

                conn = psycopg2.connect(
                    host=pg_host,
                    port=pg_port,
                    user=pg_user,
                    password=pg_password,
                    dbname=pg_db,
                    connect_timeout=1  # Quick timeout
                )
                conn.close()
                stats['postgres_available'] = True
            except (psycopg2.OperationalError, psycopg2.Error) as pg_err:
                logger.debug(f"PostgreSQL health check failed: {pg_err}")
        
        # Quick QuestDB check - test HTTP endpoint
        try:
            import requests
            q_host = os.getenv('QUESTDB_HTTP_HOST', os.getenv('QUESTDB_HOST', 'localhost'))
            q_port = int(os.getenv('QUESTDB_HTTP_PORT', os.getenv('QUESTDB_PORT', '9000')))
            response = requests.get(f'http://{q_host}:{q_port}/imp', timeout=1)
            # QuestDB returns 405 for GET on /imp, which means it's running
            if response.status_code in [200, 405]:
                stats['questdb_available'] = True
        except requests.RequestException as qdb_err:
            logger.debug(f"QuestDB health check failed: {qdb_err}")
        
        # Quick Redis check (try env host, then localhost fallback for host-run setups)
        if REDIS_LIB_AVAILABLE:
            import redis as redis_lib
            env_host = os.getenv('REDIS_HOST', 'localhost')
            env_port = int(os.getenv('REDIS_PORT', '6379'))
            tried_localhost = False
            for host in (env_host, 'localhost'):
                if host == env_host or not tried_localhost:
                    try:
                        r = redis_lib.Redis(host=host, port=env_port, socket_connect_timeout=0.5)
                        r.ping()
                        stats['redis_available'] = True
                        if host != env_host:
                            logger.info(f"performance: Redis available via fallback host={host}")
                        break
                    except Exception:
                        if host == 'localhost':
                            tried_localhost = True
                        continue

        return stats
        
    except Exception as e:
        logger.error(f"Error getting performance stats: {str(e)}")
        return JSONResponse(content={"error": str(e)}, status_code=500)

# Root and /dashboard routes are defined earlier in the file.
# Removed duplicate definitions that caused endpoint conflict.

# Option Chain page — legacy Jinja removed; SPA lives at /option-chain
@app.get('/option_chain')
async def option_chain(request: Request):
    """Redirect old template URL to React SPA route."""
    return RedirectResponse(url='/option-chain', status_code=307)

# 🔥 NSE Option Chain Cache - prevents multiple concurrent requests
_nse_chain_cache: dict = {"data": None, "timestamp": 0, "instrument": None}
_NSE_CACHE_TTL = 1.0  # Cache for 1 second - fast enough for live trading
_nse_fetch_lock = asyncio.Lock()  # Prevent concurrent proxy calls

# API: Option Chain data - UNIFIED for ALL instruments
@app.get('/api/option_chain')
async def api_option_chain(request: Request):
    """
    Return LIVE option chain for current session instrument.
    
    Routing:
    - MCX (CRUDEOIL, NATURALGAS, etc.): Use local Redis cache + LiveBuilder
    - NSE/BSE (NIFTY, BANKNIFTY, SENSEX, BANKEX): Forward to option_chain_nse.py on port 8081
    """
    try:
        import json, os, httpx, time
        
        # 🎯 Get current session instrument - NO DEFAULTS, session required!
        current_instrument = None
        current_exchange = None
        underlying_price = None
        
        # Check session state (required - no defaults)
        try:
            from src.api.routes.session import get_current_session
            session = get_current_session()
            if session and session.get('active'):
                current_instrument = session.get('instrument')
                current_exchange = session.get('exchange')
                logger.info(f"📊 Session state: {current_instrument} on {current_exchange}")
        except Exception as e:
            logger.warning(f"Session state not available: {e}")
        
        # 🚫 NO SESSION = NO DATA (user must select instrument from Welcome page)
        if not current_instrument or not current_exchange:
            logger.info("📊 Option chain requested but no active session")
            return {
                'error': 'no_session',
                'message': 'No active trading session. Go to Welcome page to select an instrument.',
                'rows': [],
                'stats': {},
                'fut_ltp': None
            }
        
        # Get underlying price from WebSocket
        if hasattr(app, 'ws') and app.ws:
            underlying_price = getattr(app.ws, '_current_underlying_price', None) or getattr(app.ws, '_live_spot_price', None)
        
        logger.info(f"📊 Option chain for {current_instrument} on {current_exchange} (LTP: {underlying_price})")
        
        # 🔀 ROUTING:
        # - Active trading session WS → Redis / LiveOptionChainBuilder (ONE Angel socket).
        # - No session WS → optional proxy to option_chain_nse :8081 (browse-only).
        # Never open a second Angel smart-stream while the main session is live (429 limit).
        NSE_BSE_INSTRUMENTS = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX'}
        NSE_BSE_EXCHANGES = {'NFO', 'NSE', 'BFO', 'BSE'}
        session_ws_live = bool(
            hasattr(app, 'ws') and app.ws
            and getattr(app.ws, 'ws_connected', False)
            and getattr(app.ws, '_session_alive', True)
        )
        is_nse_bse = (
            current_instrument.upper() in NSE_BSE_INSTRUMENTS
            or current_exchange.upper() in NSE_BSE_EXCHANGES
        )
        
        if is_nse_bse and session_ws_live:
            logger.info(
                f"📡 Session WS live — building {current_instrument} chain from Redis "
                f"(skip NSE worker Angel socket)"
            )
            # Ensure Phase-2 OC tokens are subscribed on the SAME Angel WS
            try:
                if hasattr(app.ws, '_schedule_option_chain_subscribe'):
                    app.ws._schedule_option_chain_subscribe(strikes_around_atm=15)
            except Exception as heal_err:
                logger.debug(f"OC subscribe ensure skipped: {heal_err}")
        elif is_nse_bse:
            # 🔥 Check cache first (no lock needed for read)
            cache_age = time.time() - _nse_chain_cache["timestamp"]
            if (_nse_chain_cache["data"] and 
                _nse_chain_cache["instrument"] == current_instrument and 
                cache_age < _NSE_CACHE_TTL):
                return _nse_chain_cache["data"]
            
            # 🔥 Use lock to prevent concurrent proxy calls (causes timeouts)
            async with _nse_fetch_lock:
                # Double-check cache after acquiring lock
                cache_age = time.time() - _nse_chain_cache["timestamp"]
                if (_nse_chain_cache["data"] and 
                    _nse_chain_cache["instrument"] == current_instrument and 
                    cache_age < _NSE_CACHE_TTL):
                    return _nse_chain_cache["data"]
                
                nse_base = (
                    os.getenv('NSE_OPTION_CHAIN_URL', 'http://localhost:8081')
                    .rstrip('/')
                )
                logger.info(f"🔀 Fetching {current_instrument} from NSE server ({nse_base})")
                try:
                    import httpx
                    # 🔧 FIX: Increased timeout - switch can be slow, chain fetch should be fast
                    async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=5.0)) as client:
                        # Only switch if instrument changed (switch is heavy - starts workers)
                        if _nse_chain_cache.get("instrument") != current_instrument:
                            logger.info(f"🔄 Switching NSE server to {current_instrument}...")
                            switch_resp = await client.post(f"{nse_base}/api/switch/{current_instrument}")
                            if switch_resp.status_code not in (200, 304):
                                logger.warning(f"⚠️ Switch response: {switch_resp.status_code}")
                            else:
                                logger.info(f"✅ NSE server switched to {current_instrument}")
                        
                        # Get the option chain
                        chain_resp = await client.get(f"{nse_base}/api/option_chain")
                        
                        if chain_resp.status_code == 200:
                            chain_data = chain_resp.json()
                            logger.info(f"✅ NSE chain: {len(chain_data.get('rows', []))} strikes")
                            # 🔥 Cache the result
                            _nse_chain_cache["data"] = chain_data
                            _nse_chain_cache["timestamp"] = time.time()
                            _nse_chain_cache["instrument"] = current_instrument
                            return chain_data
                        else:
                            logger.warning(f"⚠️ NSE server returned {chain_resp.status_code}")
                        
                except httpx.ConnectError:
                    logger.warning(f"⚠️ NSE/BSE option chain server not reachable at {nse_base}")
                    return JSONResponse(
                        content={
                            'error': 'nse_server_offline',
                            'message': f'NSE/BSE option chain server not reachable at {nse_base}',
                            'instrument': current_instrument,
                            'exchange': current_exchange
                        },
                        status_code=503
                    )
                except httpx.TimeoutException:
                    logger.error("❌ NSE proxy timeout (10s) - server too slow or not responding")
                    return JSONResponse(
                        content={
                            'error': 'nse_timeout',
                            'message': 'NSE server timeout - check option_chain_nse.py logs',
                            'instrument': current_instrument,
                            'exchange': current_exchange
                        },
                        status_code=504
                    )
                except Exception as proxy_err:
                    logger.error(f"❌ NSE proxy error: {type(proxy_err).__name__}: {proxy_err}")
                    return JSONResponse(
                        content={
                            'error': 'nse_proxy_error',
                            'message': f'NSE/BSE option chain error: {type(proxy_err).__name__}',
                            'instrument': current_instrument,
                            'exchange': current_exchange
                        },
                        status_code=500
                    )
        
        # 🔥 MCX: Check Redis cache (populated by Docker worker or LiveOptionChainBuilder)
        cached = await _get_cached_option_chain(current_instrument)
        use_cache = False
        if not isinstance(cached, JSONResponse) and isinstance(cached, dict) and cached.get('rows'):
            # Reject ATM-only skeletons so we keep rebuilding once more ticks arrive
            ticks_ok = int(cached.get('ticks_available') or 0)
            total_tok = int(cached.get('total_tokens') or 0)
            priced = sum(
                1 for r in (cached.get('rows') or [])
                if float(r.get('CE LTP') or 0) > 0 or float(r.get('PE LTP') or 0) > 0
            )
            if ticks_ok >= 6 or priced >= 3 or (total_tok and ticks_ok >= max(6, total_tok // 4)):
                use_cache = True
            else:
                logger.warning(
                    f"⚠️ Cached {current_instrument} chain thin "
                    f"(ticks={ticks_ok}/{total_tok}, priced={priced}) — rebuilding"
                )
                # Self-heal: ensure WS is subscribed to full chain
                try:
                    if hasattr(app, 'ws') and app.ws and hasattr(app.ws, '_schedule_option_chain_subscribe'):
                        app.ws._schedule_option_chain_subscribe(strikes_around_atm=15)
                except Exception as heal_err:
                    logger.debug(f"OC subscribe heal skipped: {heal_err}")

        if use_cache:
            logger.info(f"✅ Using cached option chain for {current_instrument}")
            return cached
        
        # 🔥 LiveOptionChainBuilder from Redis latest_ticks (needs WS option-chain subscribe)
        logger.warning(f"⚠️ No usable cached data for {current_instrument}, trying LiveOptionChainBuilder...")
        if underlying_price and underlying_price > 0:
            try:
                from src.data.live_option_chain import LiveOptionChainBuilder
                
                # Ensure nearby strikes are subscribed (fixes ATM-only page)
                try:
                    if hasattr(app, 'ws') and app.ws and hasattr(app.ws, '_schedule_option_chain_subscribe'):
                        app.ws._schedule_option_chain_subscribe(strikes_around_atm=15)
                except Exception:
                    pass

                builder = LiveOptionChainBuilder(current_instrument, current_exchange)
                chain = builder.build_chain(
                    underlying_price=underlying_price,
                    num_strikes=12
                )
                
                if chain.get('rows') and len(chain['rows']) > 0:
                    # Add fut_ltp for frontend compatibility
                    chain['fut_ltp'] = underlying_price
                    # Cache only when we have meaningful coverage
                    try:
                        ticks_ok = int(chain.get('ticks_available') or 0)
                        if ticks_ok >= 6:
                            import redis as _redis
                            _r = _redis.Redis.from_url(
                                os.getenv('REDIS_URL', 'redis://localhost:6379/0'),
                                decode_responses=True
                            )
                            _r.set(
                                f"{current_instrument.lower()}:option_chain",
                                json.dumps(chain),
                                ex=30
                            )
                    except Exception:
                        pass
                    logger.info(
                        f"✅ Live chain: {len(chain['rows'])} strikes, "
                        f"ticks={chain.get('ticks_available')}/{chain.get('total_tokens')}"
                    )
                    return chain
            except Exception as build_err:
                logger.error(f"❌ Live chain build failed: {build_err}")
        
        # 📦 Final: Return 503 - data not ready
        return JSONResponse(
            content={
                'error': 'data_not_ready',
                'message': f'Option chain worker not running for {current_instrument}. Start the worker.',
                'instrument': current_instrument,
                'exchange': current_exchange
            },
            status_code=503
        )
            
    except Exception as e:
        app.logger.error(f"api_option_chain: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)


@app.get('/api/option_chain/skeleton')
async def api_option_chain_skeleton(instrument: str = None, num_strikes: int = 40):
    """
    🚀 INSTANT option chain skeleton from PostgreSQL.
    
    Returns strikes, symbols, tokens, expiry - everything except live prices.
    Frontend can display this immediately while waiting for live data.
    
    Query params:
        instrument: NIFTY, BANKNIFTY, FINNIFTY, etc. (default: from session)
        num_strikes: Number of strikes to return (default: 40)
    """
    try:
        # Get instrument from session if not provided
        if not instrument:
            try:
                from src.api.routes.session import get_current_session
                session = get_current_session()
                if session and session.get('active'):
                    instrument = session.get('instrument', 'NIFTY')
                else:
                    instrument = 'NIFTY'  # Default for skeleton
            except Exception:
                instrument = 'NIFTY'
        
        instrument = instrument.upper()
        
        # Only for NSE/NFO instruments
        NSE_INSTRUMENTS = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX', 'MIDCPNIFTY'}
        if instrument not in NSE_INSTRUMENTS:
            return JSONResponse(
                content={
                    'error': 'not_nse_instrument',
                    'message': f'{instrument} is not an NSE instrument. Use /api/option_chain instead.',
                    'instrument': instrument
                },
                status_code=400
            )
        
        # Get skeleton from PostgreSQL
        from src.data.instrument_db_helper_final import get_nse_option_chain_skeleton
        skeleton = get_nse_option_chain_skeleton(instrument, num_strikes=num_strikes)
        
        if skeleton.get('error'):
            return JSONResponse(
                content={
                    'error': skeleton['error'],
                    'message': f'Failed to load skeleton for {instrument}',
                    'instrument': instrument
                },
                status_code=500
            )
        
        logger.info(f"📊 Skeleton served: {instrument} - {len(skeleton.get('rows', []))} strikes")
        return skeleton
        
    except Exception as e:
        logger.error(f"api_option_chain_skeleton: {e}", exc_info=True)
        return JSONResponse(content={'error': str(e)}, status_code=500)


async def _get_cached_option_chain(instrument: str):
    """Get cached option chain data from Redis - NO FALLBACKS"""
    import redis, json, os
    
    urls = []
    env_url = os.getenv("REDIS_URL")
    if env_url:
        urls.append(env_url)
    urls.extend(["redis://localhost:6379/0", "redis://127.0.0.1:6379/0"])

    for url in urls:
        try:
            r = redis.Redis.from_url(url, decode_responses=True, socket_connect_timeout=0.5)
            redis_key = f"{instrument.lower()}:option_chain"
            cached = r.get(redis_key)
            if cached:
                logger.info(f"📦 Option chain from Redis: {redis_key}")
                return json.loads(cached)
        except Exception as e:
            logger.debug(f"Redis connection failed: {e}")
            continue
    
    return JSONResponse(content={"error": "data_not_ready", "instrument": instrument}, status_code=503)


async def _build_nse_option_chain(instrument: str, exchange: str):
    """
    Build option chain for NSE/BSE instruments using Angel API data.
    
    Uses live tick data from Redis + Greeks calculation.
    """
    import json
    import redis
    import os
    from datetime import datetime
    
    try:
        # Get WebSocket state
        if not hasattr(app, 'ws') or not app.ws:
            return JSONResponse(content={"error": "Session not active"}, status_code=400)
        
        ws = app.ws
        atm_strike = getattr(ws, 'atm_strike', None)
        expiry = getattr(ws, 'expiry', None)
        underlying_price = getattr(ws, '_current_underlying_price', None)
        
        if not atm_strike:
            return JSONResponse(content={"error": "ATM not calculated yet - waiting for live tick"}, status_code=503)
        
        # Get symbol manager for instrument config
        symbol_manager = getattr(ws, 'symbol_manager', None)
        if not symbol_manager:
            return JSONResponse(content={"error": "Symbol manager not initialized"}, status_code=500)
        
        atm_interval = symbol_manager.atm_interval
        lot_size = symbol_manager.lot_size
        
        # Build strike range (ATM ± 10 strikes)
        strikes = [atm_strike + (i * atm_interval) for i in range(-10, 11)]
        
        # For now, return a basic structure with ATM CE/PE
        # Full chain would require fetching all strikes from DB
        rows = []
        
        # Get ATM CE and PE info
        ce_info = getattr(ws, 'ce_info', {})
        pe_info = getattr(ws, 'pe_info', {})
        
        # Get live prices from strategy if available
        ce_ltp = 0
        pe_ltp = 0
        if hasattr(ws, 'strategy_ce') and not ws.strategy_ce.data.empty:
            ce_ltp = float(ws.strategy_ce.data['ltp'].iloc[-1]) if 'ltp' in ws.strategy_ce.data.columns else 0
        if hasattr(ws, 'strategy_pe') and not ws.strategy_pe.data.empty:
            pe_ltp = float(ws.strategy_pe.data['ltp'].iloc[-1]) if 'ltp' in ws.strategy_pe.data.columns else 0
        
        # Calculate Greeks using unified engine
        try:
            from src.utils.option_chain_greeks import get_greeks_engine
            engine = get_greeks_engine()
            
            # Calculate time to expiry
            now = datetime.now()
            if isinstance(expiry, str):
                exp_dt = datetime.strptime(expiry, '%Y-%m-%d') if '-' in str(expiry) else datetime.strptime(str(expiry), '%d%b%Y')
            else:
                exp_dt = datetime.combine(expiry, datetime.min.time()) if expiry else now
            T = max((exp_dt - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
            
            # ATM CE row
            if ce_ltp > 0 and underlying_price:
                ce_greeks = engine.calculate(instrument, exchange, underlying_price, atm_strike, T, ce_ltp, 'CE')
                rows.append({
                    'Strike': atm_strike,
                    'CE_LTP': ce_ltp,
                    'CE_OI': 0,  # Would need to fetch from API
                    'CE_Volume': 0,
                    'CE_IV%': ce_greeks.get('iv', 0) if ce_greeks else 0,
                    'CE_Delta': ce_greeks.get('delta', 0) if ce_greeks else 0,
                    'CE_Gamma': ce_greeks.get('gamma', 0) if ce_greeks else 0,
                    'CE_Theta': ce_greeks.get('theta', 0) if ce_greeks else 0,
                    'CE_Vega': ce_greeks.get('vega', 0) if ce_greeks else 0,
                    'PE_LTP': pe_ltp,
                    'PE_OI': 0,
                    'PE_Volume': 0,
                    'PE_IV%': 0,
                    'PE_Delta': 0,
                    'PE_Gamma': 0,
                    'PE_Theta': 0,
                    'PE_Vega': 0,
                })
            
            # ATM PE row (if different calculation needed)
            if pe_ltp > 0 and underlying_price:
                pe_greeks = engine.calculate(instrument, exchange, underlying_price, atm_strike, T, pe_ltp, 'PE')
                if rows:
                    rows[0]['PE_IV%'] = pe_greeks.get('iv', 0) if pe_greeks else 0
                    rows[0]['PE_Delta'] = pe_greeks.get('delta', 0) if pe_greeks else 0
                    rows[0]['PE_Gamma'] = pe_greeks.get('gamma', 0) if pe_greeks else 0
                    rows[0]['PE_Theta'] = pe_greeks.get('theta', 0) if pe_greeks else 0
                    rows[0]['PE_Vega'] = pe_greeks.get('vega', 0) if pe_greeks else 0
                    
        except Exception as greeks_err:
            logger.warning(f"Greeks calculation failed: {greeks_err}")
        
        # Build response
        import time
        snapshot = {
            "expiry": str(expiry) if expiry else "N/A",
            "rows": rows,
            "stats": {
                "atm": atm_strike,
                "pcr": 1.0,  # Would need full chain to calculate
                "atm_pcr": 1.0,
                "support": atm_strike - (2 * atm_interval),
                "resistance": atm_strike + (2 * atm_interval),
                "trend": "NEUTRAL",
            },
            "ts": int(time.time()),
            "fut_ltp": underlying_price or 0,
            "instrument": instrument,
            "exchange": exchange,
            "note": "Limited data - Full chain requires Angel API subscription"
        }
        
        return snapshot
        
    except Exception as e:
        logger.error(f"_build_nse_option_chain error: {e}")
        import traceback
        logger.error(traceback.format_exc())
        raise

# Strategy / Performance — legacy Jinja templates removed (React SPA owns UI).
# Do NOT redirect /strategy → /strategy (same-path loop on API host).
@app.get("/strategy")
async def strategy(request: Request):
    """Legacy template route retired — use SPA /strategy via the web UI."""
    return JSONResponse(
        content={
            'success': False,
            'error': 'legacy_template_removed',
            'message': 'Use the React SPA at /strategy (not this API HTML route).',
            'spa_path': '/strategy',
        },
        status_code=410,
    )


@app.get("/performance_dashboard")
async def performance_dashboard(request: Request):
    """Legacy template route → SPA Performance page."""
    return RedirectResponse(url='/performance', status_code=307)

def _verify_registered_static_ip() -> tuple[bool, str]:
    """Verify outbound public IP matches the Angel One registered static IP before enabling live trading."""
    required_ip = os.getenv('ANGEL_STATIC_IP', '5.223.57.161').strip()
    if not required_ip:
        return False, "ANGEL_STATIC_IP is not configured"
    try:
        import urllib.request
        with urllib.request.urlopen('https://api.ipify.org', timeout=4) as resp:
            current_ip = resp.read().decode('utf-8').strip()
    except Exception as exc:
        return False, f"Could not verify outbound IP ({exc}); refusing live trading"
    if current_ip != required_ip:
        return False, f"Live trading blocked: outbound IP {current_ip} != registered static IP {required_ip}"
    return True, current_ip


# 🚀 LIVE TRADING API HELPERS 🚀
def _start_live_trading_sync():
    ip_ok, ip_msg = _verify_registered_static_ip()
    if not ip_ok:
        logger.error(f"🛑 {ip_msg}")
        return 403, {'error': ip_msg, 'live_trading': False}

    if not hasattr(app, 'ws') or not app.ws:
        logger.error("❌ WebSocket not initialized")
        return 400, {'error': 'WebSocket not initialized'}

    if not hasattr(app.ws, 'live_engine') or not app.ws.live_engine:
        logger.error("❌ Live engine not initialized")
        return 400, {'error': 'Live engine not initialized'}

    with _live_trading_state_lock:
        # Square off via PaperTrader SSOT (legacy dicts are mirrors only)
        if _paper_trader_active() and getattr(app.paper_trader, 'positions', None):
            try:
                positions_snapshot = list((app.paper_trader.get_positions() or {}).items())
            except Exception:
                positions_snapshot = list(getattr(app.paper_trader, 'positions', {}).items())
            if positions_snapshot:
                logger.warning(
                    f"🚪 EXITING {len(positions_snapshot)} PAPER POSITIONS via PaperTrader before live mode"
                )
            for symbol, position in positions_snapshot:
                qty = int(position.get('qty') or position.get('quantity') or 0)
                if qty <= 0:
                    continue
                px = float(position.get('current_price') or position.get('avg_price') or 0)
                if px <= 0:
                    continue
                try:
                    oid = app.paper_trader.manual_order('SELL', symbol, px, qty)
                    logger.info(f"📄 PAPER EXIT: {symbol} qty={qty} @ ₹{px:.2f} order={oid}")
                except Exception as exit_err:
                    logger.error(f"❌ Paper square-off failed for {symbol}: {exit_err}")
            _paper_trader_snapshot()
            try:
                _emit_paper_trade_update_native()
            except Exception:
                pass
            logger.warning("🧹 ALL PAPER POSITIONS EXITED VIA PaperTrader")
        else:
            with paper_trade_lock:
                paper_trade_positions.clear()

        live_engine = app.ws.live_engine
        global_trader = getattr(live_engine, 'global_trader', None)
        if global_trader:
            old_state = global_trader.current_trade
            global_trader.current_trade = None
            global_trader.trade_entry_price = None
            global_trader.trade_entry_time = None
            global_trader.trade_type = None
            logger.warning(f"🔄 CLEARED GLOBAL TRADER STATE: {old_state} → None (switching to live mode)")

        live_engine.active_positions.clear()
        live_engine.entry_prices.clear()
        live_engine.is_live_trading = True
        live_engine.trades_today = 0
        live_engine.daily_pnl = 0
        status_snapshot = live_engine.get_status()

    logger.info("🚀 LIVE TRADING STARTED!")
    logger.info(f"🔍 VERIFICATION: is_live_trading = {status_snapshot.get('is_live_trading')}")

    return 200, {
        'status': 'success',
        'message': 'Live trading started successfully',
        'live_status': status_snapshot
    }


def _stop_live_trading_sync():
    if not hasattr(app, 'ws') or not app.ws:
        return 400, {'error': 'WebSocket not initialized'}

    if not hasattr(app.ws, 'live_engine') or not app.ws.live_engine:
        return 400, {'error': 'Live engine not initialized'}

    with _live_trading_state_lock:
        app.ws.live_engine.is_live_trading = False
        status_snapshot = app.ws.live_engine.get_status()

    logger.info("🛑 LIVE TRADING STOPPED!")
    return 200, {
        'status': 'success',
        'message': 'Live trading stopped successfully',
        'live_status': status_snapshot
    }


def _gather_live_trading_status():
    if not hasattr(app, 'ws') or not app.ws:
        return 400, {'error': 'WebSocket not initialized'}

    if not hasattr(app.ws, 'live_engine') or not app.ws.live_engine:
        return 400, {'error': 'Live engine not initialized'}

    status = app.ws.live_engine.get_status()

    today = datetime.now().date()
    total_orders_today = 0
    successful_orders = 0
    daily_pnl = 0.0
    
    # 🔧 v10.0: Use broker's actual realized P&L instead of calculating from signal prices
    broker = getattr(app.ws, 'broker', None)
    broker_realized_pnl = 0.0
    if broker and hasattr(broker, 'get_daily_realized_pnl'):
        try:
            broker_realized_pnl = broker.get_daily_realized_pnl()
            logger.debug(f"💰 Broker realized P&L: ₹{broker_realized_pnl:.2f}")
        except Exception as e:
            logger.warning(f"Could not get broker realized P&L: {e}")

    with order_history_lock:
        snapshot = list(order_history)

    for order in snapshot:
        try:
            order_date = datetime.strptime(order['timestamp'], '%Y-%m-%d %H:%M:%S').date()
            if order_date != today:
                continue
            total_orders_today += 1
            if order.get('status', '').lower() in ['success', 'complete', 'executed']:
                successful_orders += 1
                if 'pnl' in order and order['pnl']:
                    daily_pnl += float(order['pnl'])
        except Exception as exc:
            logger.debug(f"Error parsing order timestamp: {exc}")
            continue

    win_rate = 0
    if total_orders_today > 0:
        win_rate = round((successful_orders / total_orders_today) * 100, 1)

    # 🔧 v10.0: Prioritize broker's actual realized P&L over signal-based calculations
    final_daily_pnl = broker_realized_pnl if broker_realized_pnl != 0 else (daily_pnl if daily_pnl != 0 else status.get('daily_pnl', 0))

    enhanced_status = {
        **status,
        'total_orders': total_orders_today,
        'successful_orders': successful_orders,
        'win_rate': win_rate,
        'daily_pnl': final_daily_pnl,
        'broker_realized_pnl': broker_realized_pnl,  # 🔧 Include for debugging
        'timestamp': datetime.now().isoformat()
    }

    return 200, enhanced_status


# LIVE TRADING API — canonical reads: /api/v2/live_trade/*
# Legacy /api/live_trading/{start,stop,status} kept as thin control aliases.
@app.post("/api/live_trading/start")
@require_api_key
async def start_live_trading():
    """Start live trading without blocking the event loop."""
    try:
        status_code, payload = await asyncio.to_thread(_start_live_trading_sync)
        return JSONResponse(content=payload, status_code=status_code)
    except Exception as e:
        logger.error(f"Error starting live trading: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)


@app.post("/api/live_trading/stop")
@require_api_key
async def stop_live_trading():
    """Stop live trading without blocking the event loop."""
    try:
        status_code, payload = await asyncio.to_thread(_stop_live_trading_sync)
        return JSONResponse(content=payload, status_code=status_code)
    except Exception as e:
        logger.error(f"Error stopping live trading: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)


@app.get("/api/live_trading/status")
async def live_trading_status(request: Request):
    """Get comprehensive live trading status with enhanced statistics."""
    try:
        status_code, payload = await asyncio.to_thread(_gather_live_trading_status)
        if status_code != 200:
            return JSONResponse(content=payload, status_code=status_code)
        return payload
    except Exception as e:
        logger.error(f"Error getting live trading status: {e}")
        return JSONResponse(content={'error': str(e)}, status_code=500)


@app.get('/api/v2/live_trade/summary')
def api_live_trade_summary_v2():
    """Unified payload for the Live Trade dashboard."""
    try:
        payload = _build_live_trade_summary()
        payload['success'] = True
        return payload
    except Exception as exc:
        logger.error(f"v2 summary failed: {exc}")
        return JSONResponse(content={'success': False, 'error': str(exc)}, status_code=500)


@app.get('/api/v2/live_trade/status')
def api_live_trade_status_v2():
    try:
        status, risk_controls, meta = _build_live_trading_status()
        return {
            'success': True,
            'status': status,
            'risk_controls': risk_controls,
            'meta': meta
        }
    except Exception as exc:
        logger.error(f"v2 status failed: {exc}")
        return JSONResponse(content={'success': False, 'error': str(exc)}, status_code=500)


@app.get('/api/v2/live_trade/positions')
def api_live_trade_positions_v2():
    try:
        payload = _build_live_positions_payload()
        payload['success'] = True
        return payload
    except Exception as exc:
        logger.error(f"v2 positions failed: {exc}")
        return JSONResponse(content={'success': False, 'error': str(exc)}, status_code=500)


@app.get('/api/v2/live_trade/orders')
def api_live_trade_orders_v2(limit: int = 25):
    try:
        payload = _build_orders_payload(limit=limit)
        payload['success'] = True
        return payload
    except Exception as exc:
        logger.error(f"v2 orders failed: {exc}")
        return JSONResponse(content={'success': False, 'error': str(exc)}, status_code=500)


@app.get('/api/v2/live_trade/system')
def api_live_trade_system_v2():
    try:
        return _build_system_health_snapshot()
    except Exception as exc:
        logger.error(f"v2 system health failed: {exc}")
        return JSONResponse(content={'success': False, 'error': str(exc)}, status_code=500)


@app.post('/api/v2/live_trade/start')
@require_api_key
async def start_live_trading_v2():
    """Idempotent wrapper around the legacy start endpoint for v2 clients."""
    return await start_live_trading()


@app.post('/api/v2/live_trade/stop')
@require_api_key
async def stop_live_trading_v2():
    """Idempotent wrapper around the legacy stop endpoint for v2 clients."""
    return await stop_live_trading()

if __name__ == "__main__":
    import signal
    
    def signal_handler(sig, frame):
        logger.info("Received shutdown signal...")
        print("\n🛑 Shutting down gracefully...")
        if hasattr(app, 'ws') and app.ws:
            app.ws.close()
        os._exit(0)
    
    # Register signal handlers for graceful shutdown
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info("=== Starting Crude Oil ATM WebSocket with OHLC & Strategy Signal ===")
    try:
        # 🚀 DYNAMIC INSTRUMENT SELECTION: WebSocket starts via /api/session/start
        # User must select instrument on Welcome page before trading starts
        if hasattr(app, 'ws') and app.ws:
            logger.info("✅ WebSocket already initialized and running")
        else:
            logger.info("⏳ WebSocket will start when user selects instrument via /api/session/start")
        
        # Run FastAPI app with Uvicorn for ASGI server
        logger.info("Starting Uvicorn ASGI server...")
        # Get port from environment or default to 8000 for production
        port = int(os.getenv("PORT", "8000"))
        
        print("🚀 Starting Crude Oil Trading Bot...")
        print(f"📊 Dashboard: http://127.0.0.1:{port}")
        print(f"📚 API Docs: http://127.0.0.1:{port}/docs")
        print(f"🔬 Backtest UI: http://127.0.0.1:{port}/backtest")
        print("⭐ Press Ctrl+C to stop")
        print("-" * 50)
        
        # Import uvicorn and run
        import uvicorn
        uvicorn.run(
            socket_app,  # Use the wrapped socket_app that includes Socket.IO
            host="0.0.0.0", 
            port=port,
            log_level="info"
        )
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        print("\n🛑 Server stopped by user")
        if hasattr(app, 'ws') and app.ws:
            app.ws.close()
    except Exception as e:
        logger.error(f"Error in main: {str(e)}")
        logger.error(traceback.format_exc())
        print(f"❌ Error: {e}")
        if hasattr(app, 'ws') and app.ws:
            app.ws.close()
        raise

# --- END FASTAPI APP AND ROUTES ---
