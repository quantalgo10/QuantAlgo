"""
CrudeATMWebSocket - Real-time WebSocket handler for MCX Crude Oil trading

This class manages:
- Angel One SmartAPI WebSocket connections
- Real-time tick data processing
- Strategy signal generation and execution
- Redis tick buffering for high-performance storage
- QuestDB OHLC data management
- Socket.IO broadcasting to frontend

Extracted from mcx.py for better modularity.
"""
import json
import logging
import math
import os
import time
import threading
import traceback
from collections import deque
from itertools import islice
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
import pyotp
import pytz

# 📊 Prometheus metrics integration
try:
    from src.core.metrics import get_metrics, PROMETHEUS_AVAILABLE
except ImportError:
    PROMETHEUS_AVAILABLE = False
    def get_metrics(): return None

# Module-level globals set dynamically by mcx.py via __init__
# These are assigned at runtime via globals() but declared here for Pylance
app: Any = None
signal_monitor: Any = None
sio: Any = None


def _now_ist() -> datetime:
    """Get current time in IST timezone."""
    return datetime.now(pytz.timezone('Asia/Kolkata'))


def live_data_debugger(row: dict, name: str = 'CE') -> None:
    """Quick sanity checks for live OHLC row (last bar).
    Logs warnings if data seems invalid.
    """
    # Throttle warnings to avoid log spam
    ts_now = time.time()
    cache_key = f'_live_debug_{name}'
    last_warn = getattr(live_data_debugger, cache_key, 0)
    if ts_now - last_warn < 60:  # Only warn once per minute per type
        return
    
    # 1. Non-zero volume
    vol = row.get('volume')
    if vol is None or vol == 0:
        logger.warning(f"[LIVE-DEBUG] {name}: volume is zero ⇒ check data feed")
        setattr(live_data_debugger, cache_key, ts_now)
    
    # 2. ATR sanity
    atr = row.get('atr')
    if atr is None or atr == 0:
        logger.warning(f"[LIVE-DEBUG] {name}: ATR is zero ⇒ price not changing")
        setattr(live_data_debugger, cache_key, ts_now)
    
    # 3. Price range sanity
    price = row.get('close') or row.get('open') or row.get('ltp')
    if price is not None and (price < 1000 or price > 100000):
        logger.warning(f"[LIVE-DEBUG] {name}: price {price} seems out of range ⇒ check tick data")
        setattr(live_data_debugger, cache_key, ts_now)

# SmartAPI imports (with fallback)
try:
    from SmartApi import SmartConnect
    from SmartApi.smartWebSocketV2 import SmartWebSocketV2
except Exception:
    SmartConnect = None
    SmartWebSocketV2 = None

# websocket-client / SmartAPI arity + Py3.11 Thread.isAlive shims
from src.utils.smartapi_ws_compat import apply_smartapi_ws_compat

apply_smartapi_ws_compat(SmartWebSocketV2)

# Local imports
from src.strategies.strategy import HighWinRateStrategy
from src.engines.live_engine import LiveTradingEngine
# SolidSymbolManager: Multi-exchange symbol manager (MCX, NFO, BFO)
from src.data.solid_symbol_manager import SolidSymbolManager
from src.utils.notifier import NotificationManager
from src.utils.websocket_helpers import safe_emit_from_thread
from src.brokers.angel_greeks import get_angel_greeks_api
from src.brokers.broker import Broker

# Optional imports with fallbacks
try:
    from src.data.database_manager import OptimizedDataManager
except ImportError:
    # Fallback: create a minimal stub
    class OptimizedDataManager:
        def __init__(self, questdb_host='localhost'):
            self.questdb_host = questdb_host
            self.running = False
            logger.warning("⚠️ Using stub OptimizedDataManager - database_manager not available")
        def start(self): pass
        def stop(self): pass
        def process_tick(self, tick): pass
        def add_tick(self, tick): pass
        def get_ohlc(self, *args, **kwargs): return []

try:
    from src.utils.optimized_websocket import OptimizedWebSocketHandler
except ImportError:
    # Fallback: create a minimal stub
    class OptimizedWebSocketHandler:
        def __init__(self):
            logger.warning("⚠️ Using stub OptimizedWebSocketHandler")
        def start(self): pass
        def stop(self): pass
        def set_supported_intervals(self, intervals): pass
        def process_market_data(self, data): pass

try:
    from src.data.redis_tick_buffer import HybridTickManager
    REDIS_TICK_BUFFER_AVAILABLE = True
except ImportError:
    HybridTickManager = None
    REDIS_TICK_BUFFER_AVAILABLE = False

# 🚀 FastTickProcessor for ultra-low latency tick processing
try:
    from src.data.fast_tick_processor import FastTickProcessor, FastTick
    FAST_TICK_PROCESSOR_AVAILABLE = True
except ImportError:
    FastTickProcessor = None
    FastTick = None
    FAST_TICK_PROCESSOR_AVAILABLE = False

logger = logging.getLogger(__name__)


def _normalize_strike_to_rupees(value):
    """Normalize instrument strike to rupees for display and matching.

    Handles common storage variants:
    - Paise (x100), e.g., 610000 -> 6100
    - Already rupees, e.g., 6100 -> 6100
    - Mis-scaled small decimals, e.g., 50.50 -> 5050
    Returns an int (rounded to nearest whole rupee).
    """
    try:
        if value is None:
            return None
        v = float(value)
        if v >= 10000:  # very likely paise
            v = v / 100.0
        elif v < 1000 and v >= 1:  # likely mis-scaled decimal (50.50)
            v = v * 100.0
        # else assume already rupees
        return int(round(v))
    except Exception:
        try:
            return int(round(float(str(value))))
        except Exception:
            return None


class CrudeATMWebSocket:
    """
    Real-time WebSocket handler for MCX Crude Oil trading.
    
    Manages Angel One SmartAPI WebSocket connections, tick processing,
    strategy signal generation, and order execution.
    """
    
    # Class-level callbacks for mcx.py integration (set after import)
    _execute_paper_trade_signal = None
    _update_stream_ohlc = None
    _process_fut_tick_for_gate = None
    _gate_meta = None
    _paper_trade_stats = None
    _paper_trade_positions = None
    _paper_trade_lock = None
    _resolve_token = None
    _get_crude_atm_strike = None
    _add_indicators_to_ohlc = None
    _get_mcx_instruments_from_db = None
    _get_instruments_by_exchange = None  # New: For multi-exchange support
    _update_paper_trade_positions = None
    
    @classmethod
    def set_callbacks(cls, execute_paper_trade=None, update_stream_ohlc=None, 
                      process_fut_tick=None, gate_meta=None, paper_trade_stats=None,
                      paper_trade_positions=None, paper_trade_lock=None,
                      resolve_token=None, get_crude_atm_strike=None,
                      add_indicators_to_ohlc=None, get_mcx_instruments_from_db=None,
                      get_instruments_by_exchange=None,  # New parameter
                      update_paper_trade_positions=None):
        """Set callback functions from mcx.py for integration."""
        if execute_paper_trade:
            cls._execute_paper_trade_signal = execute_paper_trade
        if update_stream_ohlc:
            cls._update_stream_ohlc = update_stream_ohlc
        if process_fut_tick:
            cls._process_fut_tick_for_gate = process_fut_tick
        if gate_meta is not None:
            cls._gate_meta = gate_meta
        if paper_trade_stats is not None:
            cls._paper_trade_stats = paper_trade_stats
        if paper_trade_positions is not None:
            cls._paper_trade_positions = paper_trade_positions
        if paper_trade_lock is not None:
            cls._paper_trade_lock = paper_trade_lock
        if resolve_token is not None:
            cls._resolve_token = resolve_token
        if get_crude_atm_strike is not None:
            cls._get_crude_atm_strike = get_crude_atm_strike
        if add_indicators_to_ohlc is not None:
            cls._add_indicators_to_ohlc = add_indicators_to_ohlc
        if get_mcx_instruments_from_db is not None:
            cls._get_mcx_instruments_from_db = get_mcx_instruments_from_db
        if get_instruments_by_exchange is not None:
            cls._get_instruments_by_exchange = get_instruments_by_exchange
        if update_paper_trade_positions is not None:
            cls._update_paper_trade_positions = update_paper_trade_positions

    @staticmethod
    def _build_redis_tick_config() -> dict:
        """Resolve Redis host/port/db for tick buffer. REDIS_URL wins over REDIS_HOST."""
        redis_url = (os.getenv('REDIS_URL') or '').strip()
        if redis_url:
            try:
                from urllib.parse import urlparse
                parsed = urlparse(redis_url)
                db_path = (parsed.path or '/0').lstrip('/') or '0'
                return {
                    'host': parsed.hostname or 'localhost',
                    'port': int(parsed.port or 6379),
                    'db': int(db_path.split('/')[0] or 0),
                    'password': parsed.password,
                    'decode_responses': True,
                    'socket_keepalive': True,
                    'socket_keepalive_options': {},
                }
            except Exception as parse_err:
                logger.warning(f"⚠️ Failed to parse REDIS_URL ({parse_err}); falling back to REDIS_HOST")
        return {
            'host': os.getenv('REDIS_HOST', 'localhost'),
            'port': int(os.getenv('REDIS_PORT', '6379') or 6379),
            'db': int(os.getenv('REDIS_DB', '0') or 0),
            'password': os.getenv('REDIS_PASSWORD') or None,
            'decode_responses': True,
            'socket_keepalive': True,
            'socket_keepalive_options': {},
        }

    def _get_tick_redis_client(self):
        """Redis client used for latest_ticks (HybridTickManager, else REDIS_URL)."""
        if self.redis_tick_manager:
            if hasattr(self.redis_tick_manager, 'redis_buffer') and hasattr(self.redis_tick_manager.redis_buffer, 'redis_client'):
                cli = getattr(self.redis_tick_manager.redis_buffer, 'redis_client', None)
                if cli is not None:
                    return cli
            if hasattr(self.redis_tick_manager, 'redis_client'):
                cli = getattr(self.redis_tick_manager, 'redis_client', None)
                if cli is not None:
                    return cli
        # Last resort: same URL LiveOptionChainBuilder reads from
        try:
            import redis as _redis
            url = (os.getenv('REDIS_URL') or '').strip()
            if not url:
                return None
            if not hasattr(self, '_fallback_redis_client') or self._fallback_redis_client is None:
                self._fallback_redis_client = _redis.Redis.from_url(url, decode_responses=True)
                self._fallback_redis_client.ping()
            return self._fallback_redis_client
        except Exception:
            return None
    
    def __init__(self, app, signal_monitor, sio, api_key, client_code, password, totp_secret):
        self.app = app
        self.signal_monitor = signal_monitor
        self.sio = sio
        self.api_key = api_key
        self.client_code = client_code
        self.password = password
        self.totp_secret = totp_secret
        globals()['app'] = app
        globals()['signal_monitor'] = signal_monitor
        globals()['sio'] = sio
        self.smartapi = None
        self.websocket = None
        self.atm_strike = None
        self.spot_price = None
        self.expiry = None
        self.tokens = []  # [fut_token, ce_token, pe_token]
        self.token_type_map = {}  # Map token to type (FUT/CE/PE)
        self.is_market_data_available = True  # Assume available initially, will be set to False if unavailable
        # Runtime diagnostics
        self.ws_connected = False
        self.ws_last_event = None  # 'open' | 'close' | 'error'
        self.last_tick_ts = None   # epoch seconds of last received tick
        self.last_tick_type = None # 'FUT' | 'CE' | 'PE'
        self.ticks_received = 0
        
        # 🔧 DYNAMIC: Track underlying price for strategy signal generation
        # Works for both MCX (futures price) and NSE (index/spot price)
        self._current_underlying_price = None  # Updated on FUT or SPOT tick
        
        # 🎯 CONFIG-DRIVEN: Which tick type updates underlying price
        # Read from instruments.json: "FUT" for MCX, "SPOT" for NSE indices
        # Default to both (FUT, SPOT) for backward compatibility
        self._underlying_source = None  # Set from config during session init
        self._chart_history_lock = threading.Lock()
        self.chart_history_ready = False
        self.chart_history_count = 0
        
        # 🚀 PERFORMANCE: Batch queues for async processing
        self.questdb_batch_queue = deque(maxlen=500)
        self.socketio_batch_queue = deque(maxlen=100)
        self.batch_workers_running = False
        
        # NEW: High-performance components
        self.optimized_handler = OptimizedWebSocketHandler()
        # Pre-calculated candle intervals
        self.supported_intervals = ["1s", "5s", "10s", "30s", "1min", "5min"]
        self.optimized_handler.set_supported_intervals(self.supported_intervals)

        # SSOT: OptimizedDataManager → QuestDB mcx_ticks (HTTP ILP). No UltraFast swap/fallback.
        logger.info("📊 Using OptimizedDataManager (QuestDB mcx_ticks SSOT + in-memory OHLC cache)")
        self.data_manager = OptimizedDataManager(questdb_host=os.getenv('QUESTDB_HTTP_HOST', 'localhost'))
        
        # 🚀 NEW: Redis tick buffer for high-performance tick processing
        # Prefer REDIS_URL (docker sets redis://redis:6379/0). REDIS_HOST from .env is often
        # localhost:6380 for host-run — that breaks tick writes inside the app container and
        # leaves LiveOptionChainBuilder (REDIS_URL) reading an empty latest_ticks forever.
        self.redis_tick_manager = None
        if REDIS_TICK_BUFFER_AVAILABLE:
            primary_config = self._build_redis_tick_config()
            redis_host = primary_config['host']
            try:
                self.redis_tick_manager = HybridTickManager(primary_config)
                logger.info(
                    f"✅ Redis tick buffer initialized (host={redis_host}:{primary_config['port']}/db{primary_config['db']})"
                )
            except Exception as e:
                # Fallback: if not already localhost, try localhost for host-run setups
                if redis_host not in ('localhost', '127.0.0.1'):
                    logger.warning(f"⚠️ Redis init failed on host '{redis_host}' ({e}); retrying with localhost…")
                    try:
                        fallback_config = dict(primary_config)
                        fallback_config['host'] = 'localhost'
                        fallback_config['port'] = int(os.getenv('REDIS_PORT', '6379') or 6379)
                        self.redis_tick_manager = HybridTickManager(fallback_config)
                        logger.info("✅ Redis tick buffer initialized (fallback host=localhost)")
                    except Exception as e2:
                        logger.error(f"❌ Redis tick buffer initialization failed on fallback: {e2}")
                        self.redis_tick_manager = None
                else:
                    logger.error(f"❌ Redis tick buffer initialization failed: {e}")
                    self.redis_tick_manager = None
        
        # Legacy components (for backward compatibility)
        self.tick_buffer = []  # Keep for compatibility
        self.ohlc_fut = pd.DataFrame()
        self.ohlc_ce = pd.DataFrame()
        self.ohlc_pe = pd.DataFrame()
        self.lock = threading.Lock()
        
        self.fut_info = {}
        
        # 🚀 DYNAMIC INSTRUMENT SELECTION - Check for external symbol_manager
        # MUST be set via initialize_websocket_for_session() - NO DEFAULTS!
        self.symbol_manager = None  # Will be set via initialize_websocket_for_session()
        self.instrument_name = None  # MUST be set - no silent defaults!
        self.exchange = None  # MUST be set - no silent defaults!
        # Session fence: flipped False on close/switch so zombie WS threads ignore ticks
        self._session_alive = True
        self._session_id = id(self)
        
        # 📊 FALLBACK TRACKING - Know when degraded mode is active
        self._using_fallback = False
        self._fallback_reasons = []
        
        # 🏗️ SOLID MANAGER - Will be set via set_symbol_manager() or initialized on first start()
        # DO NOT initialize SolidSymbolManager here - it will be set dynamically!
        self.solid_manager = None
        self.ce_info = None
        self.pe_info = None
        
        logger.info("🏗️ WebSocket initialized - Waiting for symbol_manager via set_symbol_manager()")
        
        # Initialize tokens/map as empty - will be set by symbol_manager
        self.tokens = []
        self.token_type_map = {}
        self._option_chain_tokens = set()
        self._option_chain_meta = {}
        
        # Strategy components - Initialize with current aggressive parameters
        self.strategy_ce = HighWinRateStrategy(contract_hub=None)
        self.strategy_pe = HighWinRateStrategy(contract_hub=None)
        
        # Apply aggressive parameters to both strategies
        self._apply_aggressive_parameters_to_strategies()
        
        self.latest_signal_ce = None
        self.latest_signal_pe = None
        self.latest_indicators_ce = {}
        self.latest_indicators_pe = {}
        self.latest_snapshot_ce = None
        self.latest_snapshot_pe = None
        self.signal_event_history = {
            'CE': deque(maxlen=200),
            'PE': deque(maxlen=200)
        }
        self._last_emitted_snapshot_key = {'CE': None, 'PE': None}
        # Broker instance will be initialised after login
        self.broker = None
        
        # 🚀 FAST TICK PROCESSOR - Ultra-low latency tick processing
        self.fast_tick_processor = None
        self._use_fast_processor = os.getenv('USE_FAST_TICK_PROCESSOR', '1') == '1'
        if self._use_fast_processor and FAST_TICK_PROCESSOR_AVAILABLE:
            logger.info("🚀 FastTickProcessor enabled - will initialize on session start")
        else:
            logger.info("📊 Using standard tick processing (FastTickProcessor disabled)")
        
        # 🫀 HEARTBEAT MONITOR - P0 Production Safety
        self._heartbeat_timeout = 30  # seconds - no tick = stale connection
        self._heartbeat_check_interval = 10  # check every 10 seconds
        self._heartbeat_thread = None
        self._heartbeat_stop_event = threading.Event()
        self._consecutive_heartbeat_failures = 0
        self._max_heartbeat_failures = 3  # reconnect after 3 consecutive failures
        
        # 📊 WebSocket Reconnection Metrics (v9.2)
        self._ws_reconnect_count = 0
        self._ws_last_reconnect_time = None
        self._ws_total_disconnects = 0
        self._ws_connection_start_time = None
        self._ws_uptime_seconds = 0
        
        # 🚫 Rate Limit Protection (429 handling)
        self._rate_limit_backoff = 5  # Initial backoff seconds
        self._rate_limit_max_backoff = 300  # Max 5 minutes
        self._rate_limit_hit_count = 0
        self._last_429_time = None
        self._reconnect_lock = threading.Lock()  # Prevent concurrent reconnects
    
    def get_fallback_status(self) -> dict:
        """
        🚨 FALLBACK STATUS - Always know if app is running on concrete or fallback code!
        
        Returns:
            dict with:
              - is_fallback: bool - True if ANY fallback code is active
              - reasons: list - All reasons for fallback
              - mode: str - 'CONCRETE' or 'DEGRADED'
        """
        return {
            'is_fallback': self._using_fallback,
            'reasons': self._fallback_reasons.copy(),
            'mode': 'DEGRADED' if self._using_fallback else 'CONCRETE',
            'instrument_name': self.instrument_name,
            'exchange': self.exchange,
            'symbol_manager_active': self.symbol_manager is not None,
            'solid_manager_active': self.solid_manager is not None,
        }

    def get_websocket_metrics(self) -> dict:
        """
        📊 WebSocket Connection Metrics (v9.2)
        
        Returns metrics about WebSocket connection health and stability.
        Useful for monitoring and alerting.
        """
        current_uptime = 0
        if self._ws_connection_start_time and self.ws_connected:
            current_uptime = time.time() - self._ws_connection_start_time
        
        total_uptime = self._ws_uptime_seconds + current_uptime
        
        return {
            'connected': self.ws_connected,
            'reconnect_count': self._ws_reconnect_count,
            'total_disconnects': self._ws_total_disconnects,
            'last_reconnect_time': self._ws_last_reconnect_time,
            'current_session_uptime_seconds': round(current_uptime, 1),
            'total_uptime_seconds': round(total_uptime, 1),
            'last_tick_time': getattr(self, '_last_tick_time', None),
            'heartbeat_failures': self._consecutive_heartbeat_failures,
            'is_market_data_available': self.is_market_data_available,
        }

    def set_symbol_manager(self, symbol_manager):
        """
        Set a dynamic symbol manager for trading a different instrument.
        
        This is called by initialize_websocket_for_session() to configure
        the WebSocket for a specific instrument before starting.
        
        TWO-PHASE APPROACH:
        - For indices (NIFTY, BANKNIFTY): CE/PE not available yet, will be set after first tick
        - For commodities with cached price: CE/PE available immediately
        
        Args:
            symbol_manager: SolidSymbolManager instance configured for the instrument
        """
        logger.info(f"🔄 Setting symbol manager for {symbol_manager.instrument_name} on {symbol_manager.exchange}")
        
        self.symbol_manager = symbol_manager
        self.instrument_name = symbol_manager.instrument_name
        self.exchange = symbol_manager.exchange
        
        # 🎛️ Update strategies with correct instrument for dynamic param optimization
        if self.strategy_ce:
            self.strategy_ce.set_instrument(self.exchange, self.instrument_name)
        if self.strategy_pe:
            self.strategy_pe.set_instrument(self.exchange, self.instrument_name)
        logger.info(f"🎛️ Strategy instrument set to {self.exchange}_{self.instrument_name}")
        
        # Check if manager is awaiting live price (TWO-PHASE for indices)
        if symbol_manager.is_awaiting_live_price():
            logger.info(f"⏳ TWO-PHASE: {self.instrument_name} awaiting live tick for ATM calculation")
            logger.info(f"   Phase 1 tokens: {symbol_manager.get_phase1_tokens()}")
            
            # Set placeholder info - will be updated after first tick
            self.ce_info = None
            self.pe_info = None
            self.atm_strike = None
            self.expiry = None
            
            # Disable solid_manager to use symbol_manager
            self.solid_manager = None
            
            logger.info(f"✅ Phase 1 configured - waiting for live tick to finalize")
        else:
            # Full initialization (MCX with cached price, or already finalized)
            try:
                self.ce_info = dict(symbol_manager.get_ce_info())
                self.pe_info = dict(symbol_manager.get_pe_info())
                opts_exchange = getattr(symbol_manager, 'options_exchange', None) if getattr(symbol_manager, 'use_index_spot', False) else self.exchange
                self.ce_info.setdefault('exchange', opts_exchange or self.exchange)
                self.pe_info.setdefault('exchange', opts_exchange or self.exchange)
                self.atm_strike = symbol_manager.atm_strike
                self.expiry = symbol_manager.expiry
                self._option_chain_tokens = set()
                self._option_chain_meta = {}
                
                # Disable solid_manager to use symbol_manager
                self.solid_manager = None
                
                logger.info(f"✅ Symbol manager fully set:")
                logger.info(f"   Instrument: {self.instrument_name}")
                logger.info(f"   Exchange: {self.exchange}")
                logger.info(f"   ATM Strike: {self.atm_strike}")
                logger.info(f"   Expiry: {self.expiry}")
                logger.info(f"   CE: {self.ce_info.get('symbol')} (Token: {self.ce_info.get('token')})")
                logger.info(f"   PE: {self.pe_info.get('symbol')} (Token: {self.pe_info.get('token')})")
                
            except Exception as e:
                logger.error(f"❌ Failed to set symbol manager: {e}")
                raise
        
        # 🚀 Initialize FastTickProcessor for this session
        self._init_fast_tick_processor()

    def _init_fast_tick_processor(self):
        """Initialize FastTickProcessor for ultra-low latency tick processing"""
        if not self._use_fast_processor or not FAST_TICK_PROCESSOR_AVAILABLE:
            return
        
        try:
            # Get Redis client from existing manager
            redis_client = None
            if self.redis_tick_manager:
                if hasattr(self.redis_tick_manager, 'redis_buffer') and hasattr(self.redis_tick_manager.redis_buffer, 'redis_client'):
                    redis_client = self.redis_tick_manager.redis_buffer.redis_client
                elif hasattr(self.redis_tick_manager, 'redis_client'):
                    redis_client = self.redis_tick_manager.redis_client
                elif hasattr(self.redis_tick_manager, 'primary'):
                    redis_client = self.redis_tick_manager.primary
            
            # Create FastTickProcessor
            self.fast_tick_processor = FastTickProcessor(
                redis_client=redis_client,
                socketio=self.sio,
                instrument_name=self.instrument_name
            )
            
            # Register tokens
            token_type_map = self.symbol_manager.get_token_type_map()
            self.fast_tick_processor.register_tokens(token_type_map)
            
            # Set strategy callback for HOT PATH
            self.fast_tick_processor.set_strategy_callback(self._fast_strategy_callback)
            
            # Set price callback for ATM tracking
            self.fast_tick_processor.set_price_callback(self._fast_price_callback)
            
            # Start cold path worker
            self.fast_tick_processor.start()
            
            logger.info(f"🚀 FastTickProcessor initialized for {self.instrument_name}")
            logger.info(f"   Tokens: {token_type_map}")
            
        except Exception as e:
            logger.error(f"❌ FastTickProcessor init failed: {e}")
            logger.error(traceback.format_exc())
            self.fast_tick_processor = None
    
    def _fast_strategy_callback(self, tick_type: str, ltp: float, tick):
        """
        HOT PATH callback from FastTickProcessor.
        Called synchronously for every tick - MUST BE FAST!
        """
        # Update current price tracking - CONFIG-DRIVEN
        # If _underlying_source is set (from instruments.json), only update on matching tick type
        # Otherwise, update on both FUT and SPOT for backward compatibility
        if self._underlying_source:
            if tick_type == self._underlying_source:
                self._current_underlying_price = ltp
        elif tick_type in ('FUT', 'SPOT'):
            self._current_underlying_price = ltp
        
        # Update latest prices for strategy
        if tick_type == 'CE':
            self.latest_indicators_ce['ltp'] = ltp
        elif tick_type == 'PE':
            self.latest_indicators_pe['ltp'] = ltp
    
    def _fast_price_callback(self, tick_type: str, ltp: float):
        """
        Price update callback for ATM tracking and quick access.
        """
        # This can be used for ATM shift detection, etc.
        pass

    def _subscribe_phase2(self):
        """
        After ATM is known: resolve CE/PE tokens, then run history → subscribe → OC
        off the tick thread (Angel getCandleData must not block live WS callbacks).
        """
        if not self.symbol_manager:
            logger.error("❌ Cannot subscribe Phase 2: No symbol manager")
            return

        try:
            phase2_tokens = self.symbol_manager.get_phase2_tokens()
            logger.info(f"📋 Phase 2 tokens: {phase2_tokens}")

            token_exchange_map = self.symbol_manager.get_token_exchange_map()
            EXCHANGE_TYPES = {'MCX': 5, 'NFO': 2, 'NSE': 1, 'BSE': 3, 'BFO': 4}

            token_list = []
            for token in phase2_tokens:
                exch = token_exchange_map.get(str(token), self.exchange)
                exchange_type = EXCHANGE_TYPES.get(exch, 2)  # Default NFO for options
                token_list.append({
                    "exchangeType": exchange_type,
                    "tokens": [str(token)]
                })

            # Resolve token maps first so history knows CE/PE — subscribe happens after history
            all_tokens = self.symbol_manager.get_all_tokens()
            self.tokens = [str(t) for t in all_tokens]
            self.token_type_map = self.symbol_manager.get_token_type_map()

            logger.info(f"🎯 Phase 2 ATM CE/PE ready — history then subscribe: {token_list}")
            logger.info(f"📋 All tokens now: {self.tokens}")
            logger.info(f"📋 Token type map: {self.token_type_map}")

            if getattr(self, '_phase2_pipeline_started', False):
                logger.warning("⚠️ Phase 2 pipeline already started — skip duplicate")
                return
            self._phase2_pipeline_started = True

            threading.Thread(
                target=self._phase2_history_then_subscribe,
                args=(token_list,),
                daemon=True,
                name=f"P2-HistSub-{getattr(self, 'instrument_name', 'UNK')}",
            ).start()

        except Exception as e:
            logger.error(f"❌ Phase 2 subscription failed: {e}")
            logger.error(traceback.format_exc())

    def _phase2_history_min_bars(self) -> int:
        """Bars required in strategy.data before Phase-2 CE/PE subscribe (default 20)."""
        try:
            n = int(os.getenv('PHASE2_HISTORY_MIN_BARS', '20'))
        except (TypeError, ValueError):
            n = 20
        return max(10, min(n, 60))

    def _phase2_history_then_subscribe(self, token_list):
        """
        Ideal warm-up order (VPS-safe):
          1) Redis/QuestDB + Angel getCandleData for ATM CE/PE only (IST window)
          2) Gate: do not subscribe until CE+PE have enough bars (or deadline)
          3) Subscribe CE + PE live ticks
          4) Option-chain ATM±N last (same API key — keep after history)
        """
        try:
            # Block deferred Angel path — we pull history now, before WS option subscribe
            self._angel_bootstrap_deferred = True

            # Quiet window after WS login so getCandleData is not immediately rate-limited
            try:
                prewait = float(os.getenv('PHASE2_ANGEL_PREWAIT_SEC', '15'))
            except (TypeError, ValueError):
                prewait = 15.0
            prewait = max(0.0, min(prewait, 60.0))
            if prewait > 0:
                logger.info(
                    f"⏳ Phase 2 prewait {prewait:.0f}s before Angel history "
                    f"(clear WS/login rate limit)..."
                )
                time.sleep(prewait)

            min_bars = self._phase2_history_min_bars()
            try:
                max_wait = float(os.getenv('PHASE2_HISTORY_GATE_SEC', '180'))
            except (TypeError, ValueError):
                max_wait = 180.0
            max_wait = max(30.0, min(max_wait, 300.0))

            logger.info(
                f"📚 Phase 2 step 1/3: CE/PE candle history before live subscribe "
                f"(gate>={min_bars} bars, max_wait={max_wait:.0f}s)..."
            )
            gate_deadline = time.time() + max_wait
            attempt = 0
            while True:
                attempt += 1
                try:
                    self._bootstrap_indicator_candles(defer_angel=False)
                except Exception as e:
                    logger.warning(f"⚠️ Phase 2 history bootstrap attempt {attempt} failed: {e}")

                ce_n = self._strategy_candle_count(self.strategy_ce)
                pe_n = self._strategy_candle_count(self.strategy_pe)
                if ce_n >= min_bars and pe_n >= min_bars:
                    logger.info(
                        f"✅ Phase 2 history gate passed — CE={ce_n} PE={pe_n} "
                        f"(need {min_bars})"
                    )
                    try:
                        self._fanout_chart_candles()
                    except Exception:
                        pass
                    break

                remaining = gate_deadline - time.time()
                if remaining <= 0:
                    logger.error(
                        f"❌ Phase 2 history gate TIMEOUT — CE={ce_n} PE={pe_n} "
                        f"< {min_bars}; subscribing live anyway + scheduling retry"
                    )
                    self._schedule_bootstrap_retry_if_needed(delay_sec=60.0)
                    break

                # Force another Angel pass (skip local-enough short-circuit)
                sleep_s = min(25.0, max(8.0, remaining / 4.0))
                logger.warning(
                    f"⏳ Phase 2 history gate: CE={ce_n} PE={pe_n} < {min_bars} — "
                    f"retry Angel in {sleep_s:.0f}s ({remaining:.0f}s left)"
                )
                time.sleep(sleep_s)
                try:
                    self._run_angel_candle_bootstrap()
                except Exception as e:
                    logger.warning(f"⚠️ Phase 2 gated Angel retry failed: {e}")

            if not self.websocket:
                logger.error("❌ Phase 2 step 2/3: no websocket — cannot subscribe CE/PE")
                return

            logger.info("📡 Phase 2 step 2/3: subscribe ATM CE + PE...")
            self.websocket.subscribe("token1", 3, token_list)
            logger.info(f"✅ Phase 2 CE/PE subscribed — {self.instrument_name} live")
            self._publish_streaming_subscription_metrics()

            # OC last: give historical API a breath after getCandleData
            try:
                oc_gap = float(os.getenv('PHASE2_OC_GAP_SEC', '8'))
            except (TypeError, ValueError):
                oc_gap = 8.0
            if oc_gap > 0:
                time.sleep(max(0.0, min(oc_gap, 30.0)))

            logger.info("📊 Phase 2 step 3/3: option-chain ATM±N subscribe...")
            self._schedule_option_chain_subscribe()

            global sio
            if sio:
                safe_emit_from_thread(sio, 'subscription_status', {
                    'status': 'complete',
                    'instrument': self.instrument_name,
                    'atm': self.atm_strike,
                    'ce_token': self.ce_info.get('token') if self.ce_info else None,
                    'pe_token': self.pe_info.get('token') if self.pe_info else None,
                    'phase': 2,
                    'ce_bars': self._strategy_candle_count(self.strategy_ce),
                    'pe_bars': self._strategy_candle_count(self.strategy_pe),
                })
        except Exception as e:
            logger.error(f"❌ Phase 2 history→subscribe pipeline failed: {e}")
            logger.error(traceback.format_exc())
            # Best-effort: still try to get live CE/PE even if history blew up
            try:
                if self.websocket and token_list and not getattr(self, '_phase2_subscribed', False):
                    self.websocket.subscribe("token1", 3, token_list)
                    self._phase2_subscribed = True
                    self._schedule_option_chain_subscribe()
            except Exception as sub_err:
                logger.error(f"❌ Phase 2 fallback subscribe also failed: {sub_err}")
        else:
            self._phase2_subscribed = True

    def _apply_aggressive_parameters_to_strategies(self):
        """Apply current parameters from config to both CE and PE strategies - NO HARDCODING"""
        logger.info("🚀 Applying config parameters to strategies...")
        
        # Get fresh parameters from config file - SINGLE SOURCE OF TRUTH
        try:
            # Use the strategy's own config loading method to ensure consistency
            config_params = self.strategy_ce.get_params()
            
            for strategy in [self.strategy_ce, self.strategy_pe]:
                # Apply parameters directly from config - NO HARDCODED FALLBACKS
                strategy.fast_ema_period_base = config_params['fast_ema_period']
                strategy.slow_ema_period_base = config_params['slow_ema_period']
                strategy.fast_ema_period = strategy.fast_ema_period_base
                strategy.slow_ema_period = strategy.slow_ema_period_base
                
                # Apply RSI settings from config
                strategy.rsi_period = config_params['rsi_period']
                
                # Apply ATR and VWAP periods from config
                strategy.atr_period = config_params['atr_period']
                strategy.vwap_period = config_params['vwap_period']
                
                # Set volume surge factor from config
                strategy.volume_surge_factor = config_params['volume_surge_factor']
                
                logger.info(f"✅ Strategy configured from CONFIG: Fast EMA={strategy.fast_ema_period}, Slow EMA={strategy.slow_ema_period}, RSI={strategy.rsi_period}")
            
            logger.info("🚀 Config parameters applied successfully - NO HARDCODING!")
            
        except Exception as e:
            logger.error(f"❌ Failed to apply config parameters to strategies: {e}")
            raise  # Fail fast if config cannot be loaded
        
        # 🚀 INITIALIZE LIVE TRADING ENGINE 🚀
        self.live_engine = LiveTradingEngine(self)

        # Share global trader with paper module so auto-exits update the same lock/P&L
        if getattr(app, 'paper_trader', None) is not None:
            app.paper_trader.global_trader = self.live_engine.global_trader
        
        # 🚀 INITIALIZE SIGNAL EXECUTOR - Single source of truth for signal processing
        from src.core.signal_executor import SignalExecutor
        self.signal_executor = SignalExecutor(
            live_engine=self.live_engine,
            paper_trader=getattr(app, 'paper_trader', None),
            ce_info=self.ce_info if hasattr(self, 'ce_info') else None,
            pe_info=self.pe_info if hasattr(self, 'pe_info') else None,
            app_ref=app,
            sio=sio
        )
        logger.info("✅ SignalExecutor initialized - single source of truth for signal processing")
        
        # 🤖 Initialize Telegram Bot Controller EARLY (before other components)
        try:
            from utils.notifier import get_bot_controller, start_telegram_bot
            self.telegram_bot = start_telegram_bot(trading_engine=self.live_engine, ws_handler=self)
            logger.info("🤖 Telegram bot started with trading engine connected")
        except Exception as e:
            logger.warning(f"⚠️ Telegram bot initialization failed: {e}")
            self.telegram_bot = None
        
        # Note: Strategy evaluation runs in on_data() on active trading tokens only
        # (self.tokens), avoiding duplicate tick evaluation and preventing option-chain
        # strike mixing across non-ATM contracts.
        logger.info("✅ Single-pass strategy evaluation active in on_data() for ATM trading tokens")
        
    # === Trade management additions ===
    # Cooldown removed per signal-first approach
        self.current_day = datetime.now(pytz.timezone('Asia/Kolkata')).date()  # track trading day
        
        # Redis-only tick storage (no CSV files)
        self.tick_buffer = []  # Minimal compatibility buffer only
        
        # Initialize notification manager
        self.notifier = NotificationManager()
        
        # 🔗 Connect notifier to SignalExecutor (initialized earlier)
        if hasattr(self, 'signal_executor'):
            self.signal_executor.notifier = self.notifier
            logger.info("✅ Notifier connected to SignalExecutor")
        
        # atexit.register(self._save_tick_buffer)  # Disabled - using Redis tick buffer
        
        # 🤖 Telegram Bot already initialized earlier with live_engine
        
        # QuestDB is REQUIRED (red-hand: no continue-without-persistence)
        self.data_manager.start()
        self.optimized_handler.start()
        logger.info("✅ Optimized components started successfully")

    def _session_candle_dir(self):
        """Per-instrument candle cache — never share NIFTY CE.csv with CRUDEOIL."""
        from pathlib import Path
        root = Path(__file__).resolve().parents[2] / "data" / "session_candles"
        instr = (getattr(self, 'instrument_name', None) or 'UNKNOWN').upper()
        exch = (getattr(self, 'exchange', None) or 'UNK').upper()
        return root / f"{exch}_{instr}"

    def _resolve_token_type_map(self) -> dict:
        """Return token→type map; refresh from symbol_manager when local map is empty."""
        token_map = dict(getattr(self, 'token_type_map', None) or {})
        if token_map:
            return token_map
        sm = getattr(self, 'symbol_manager', None)
        if sm is not None and hasattr(sm, 'get_token_type_map'):
            try:
                refreshed = sm.get_token_type_map() or {}
                if refreshed:
                    self.token_type_map = dict(refreshed)
                    return dict(refreshed)
            except Exception as e:
                logger.debug(f"token_type_map refresh failed: {e}")
        return {}

    def _repair_questdb_from_redis_stream(self, max_entries: int = 50000) -> int:
        """Replay today's Redis ticks into QuestDB mcx_ticks (fix broken ILP writes).

        Same ticks that should have been persisted live. Not an alternate market-data source.
        Soft-skips (return 0) when instruments/Redis are not ready — never ERROR for that race.
        """
        if not getattr(self, 'data_manager', None) or not hasattr(self.data_manager, 'process_tick'):
            logger.info("⏭️ QuestDB repair skipped: data_manager not ready")
            return 0
        rtm = getattr(self, 'redis_tick_manager', None)
        redis_client = None
        if rtm is not None:
            if hasattr(rtm, 'redis_buffer') and hasattr(rtm.redis_buffer, 'redis_client'):
                redis_client = rtm.redis_buffer.redis_client
            elif hasattr(rtm, 'redis_client'):
                redis_client = rtm.redis_client
        if redis_client is None:
            logger.info("⏭️ QuestDB repair skipped: Redis client not ready")
            return 0
        token_map = self._resolve_token_type_map()
        if not token_map:
            # Gate often races instrument subscribe — Angel seed follows; do not raise/ERROR.
            logger.info(
                "⏭️ QuestDB repair skipped: token_type_map empty (instruments not ready yet)"
            )
            return 0

        instr = (getattr(self, 'instrument_name', None) or 'CRUDEOIL').upper()
        entries = list(reversed(redis_client.xrevrange('tick_stream', count=int(max_entries))))
        written = 0
        for _eid, fields in entries:
            raw = fields.get('data') if isinstance(fields, dict) else None
            if not raw:
                continue
            try:
                tick = json.loads(raw) if isinstance(raw, str) else raw
            except (TypeError, ValueError):
                continue
            token = str(tick.get('token') or '')
            if token not in token_map:
                continue
            ttype = str(token_map.get(token) or tick.get('type') or '').upper()
            if ttype not in ('FUT', 'CE', 'PE', 'SPOT'):
                continue
            try:
                ltp = float(tick.get('price') or 0)
                if ltp <= 0 and tick.get('last_traded_price') not in (None, ''):
                    ltp = float(tick.get('last_traded_price')) / 100.0
            except (TypeError, ValueError):
                continue
            if ltp <= 0:
                continue
            ts = tick.get('exchange_timestamp') or tick.get('timestamp')
            try:
                if isinstance(ts, (int, float)) or (isinstance(ts, str) and str(ts).replace('.', '', 1).isdigit()):
                    ts_f = float(ts)
                    # ms vs seconds
                    if ts_f > 1e12:
                        ts_f = ts_f / 1000.0
                    tick_time = datetime.utcfromtimestamp(ts_f).replace(tzinfo=pytz.UTC)
                else:
                    tick_time = pd.to_datetime(ts, utc=True)
            except Exception:
                continue
            try:
                vol = int(float(tick.get('volume_trade_for_the_day') or tick.get('volume') or 0))
            except (TypeError, ValueError):
                vol = 0
            try:
                oi = int(float(tick.get('oi') or tick.get('open_interest') or 0))
            except (TypeError, ValueError):
                oi = 0
            row = {
                'symbol': instr,
                'type': ttype,
                'ltp': ltp,
                'volume': vol,
                'oi': oi,
                'open': float(tick.get('open') or ltp),
                'high': float(tick.get('high') or ltp),
                'low': float(tick.get('low') or ltp),
                'timestamp': tick_time,
                'token': token,
            }
            self.data_manager.process_tick(row)
            written += 1
        # Allow batch writer to flush
        time.sleep(1.5)
        return written

    def _chart_min_candles(self) -> int:
        try:
            n = int(os.getenv('CHART_MIN_CANDLES', '200'))
        except (TypeError, ValueError):
            n = 200
        return max(50, min(n, 500))

    @staticmethod
    def _angel_index_token_aliases(token: str):
        """WS feed tokens vs Angel getCandleData/REST tokens for index spot.

        Live SmartAPI WS often uses short ids (26000); historical candles need
        the 999xxxxx REST id. Try both so chart cold-start does not hang on empty.
        """
        t = str(token or '').strip()
        aliases = {
            '26000': ('26000', '99926000'),
            '99926000': ('99926000', '26000'),
            '26009': ('26009', '99926009'),
            '99926009': ('99926009', '26009'),
            '26037': ('26037', '99926037'),
            '99926037': ('99926037', '26037'),
            '99919000': ('99919000', '999001'),
            '999001': ('999001', '99919000'),
            '99919012': ('99919012', '999003'),
            '999003': ('999003', '99919012'),
        }
        if t in aliases:
            return list(aliases[t])
        return [t] if t else []

    def _chart_fut_count(self) -> int:
        """Underlying chart bars (FUT bucket, or SPOT mirrored into fut for indexes)."""
        try:
            import mcx as mcx_mod
            cached = mcx_mod._get_cached_candles('1min')
            n_fut = len(cached.get('fut') or [])
            n_spot = len(cached.get('spot') or [])
            return max(n_fut, n_spot)
        except Exception:
            return 0

    def _chart_leg_count(self, leg: str) -> int:
        """1m bars for CE/PE/SPOT/FUT chart pane."""
        try:
            import mcx as mcx_mod
            cached = mcx_mod._get_cached_candles('1min')
            return len(cached.get(str(leg or '').lower()) or [])
        except Exception:
            return 0

    def _seed_thin_option_chart_legs(self, minutes_back: int = 120, min_bars: int = 80) -> None:
        """ATM roll leaves new CE/PE tokens with ~10 QuestDB bars — Angel-fill those panes.

        Does not block chart PASS (underlying already warm). CE looked 'broken' vs PE
        because PE had older same-token history and CE did not.
        """
        if not self._angel_historical_bootstrap_enabled():
            return
        if not getattr(self, 'smartapi', None):
            logger.info("⏭️ Thin CE/PE chart seed deferred — SmartAPI not ready")
            return
        types_available = {str(v).upper() for v in (getattr(self, 'token_type_map', None) or {}).values()}
        thin = [
            leg for leg in ('CE', 'PE')
            if leg in types_available and self._chart_leg_count(leg) < int(min_bars)
        ]
        if not thin:
            return
        logger.info(
            f"📥 Angel-filling thin option chart legs {thin} "
            f"(CE={self._chart_leg_count('CE')}, PE={self._chart_leg_count('PE')}, need≥{min_bars})"
        )
        prev_min = os.environ.get('ANGEL_BOOTSTRAP_MINUTES')
        prev_gap = os.environ.get('ANGEL_BOOTSTRAP_GAP_SEC')
        prev_backoff = os.environ.get('ANGEL_BOOTSTRAP_BACKOFF_SEC')
        os.environ['ANGEL_BOOTSTRAP_MINUTES'] = str(int(minutes_back))
        os.environ['ANGEL_BOOTSTRAP_GAP_SEC'] = os.getenv('CHART_ANGEL_GAP_SEC', '5')
        os.environ['ANGEL_BOOTSTRAP_BACKOFF_SEC'] = os.getenv('CHART_ANGEL_BACKOFF_SEC', '5')
        try:
            # NEVER force prior session for CE/PE — option premiums gap overnight
            # (yesterday ₹55 → today ₹22) and paint a vertical cliff on the chart.
            self.bootstrap_historical_data(
                token_types=tuple(thin),
                minutes_back=int(minutes_back),
                persist_to_questdb=True,
                seed_chart_cache=True,
                force_prior_session=False,
            )
            logger.info(
                f"✅ After thin-leg Angel seed: CE={self._chart_leg_count('CE')} "
                f"PE={self._chart_leg_count('PE')}"
            )
            self._fanout_chart_candles()
        except Exception as e:
            logger.warning(f"Thin option chart seed failed: {e}")
        finally:
            if prev_min is None:
                os.environ.pop('ANGEL_BOOTSTRAP_MINUTES', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_MINUTES'] = prev_min
            if prev_gap is None:
                os.environ.pop('ANGEL_BOOTSTRAP_GAP_SEC', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_GAP_SEC'] = prev_gap
            if prev_backoff is None:
                os.environ.pop('ANGEL_BOOTSTRAP_BACKOFF_SEC', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_BACKOFF_SEC'] = prev_backoff

    def _persist_1m_bars_to_questdb(self, df, ttype: str, token: str) -> int:
        """Write Angel/history 1m OHLC into QuestDB mcx_ticks (SSOT fill).

        Hydrate uses SAMPLE BY on ltp, so each bar is written as 4 micro-ticks
        (open/high/low/close) inside the minute.
        """
        if df is None or getattr(df, 'empty', True):
            return 0
        if not getattr(self, 'data_manager', None) or not hasattr(self.data_manager, 'process_tick'):
            logger.error("data_manager.process_tick required to persist chart history into QuestDB")
            return 0
        instr = (getattr(self, 'instrument_name', None) or '').upper()
        if not instr:
            return 0
        ttype_u = str(ttype).upper()
        written = 0
        ist = pytz.timezone('Asia/Kolkata')
        for _, row in df.iterrows():
            try:
                ts = pd.to_datetime(row['timestamp'])
                if ts.tzinfo is None:
                    ts = ist.localize(ts)
                ts_utc = ts.astimezone(pytz.UTC)
                base = ts_utc.replace(second=0, microsecond=0)
                o = float(row['open'])
                h = float(row['high'])
                l = float(row['low'])
                c = float(row['close'])
                vol = int(float(row.get('volume', 0) or 0))
                if c <= 0:
                    continue
                for i, px in enumerate((o, h, l, c)):
                    tick_time = base + timedelta(milliseconds=i * 50)
                    self.data_manager.process_tick({
                        'symbol': instr,
                        'type': ttype_u,
                        'ltp': float(px),
                        'volume': vol,
                        'oi': 0,
                        'open': o,
                        'high': h,
                        'low': l,
                        'timestamp': tick_time,
                        'token': str(token or ''),
                    })
                    written += 1
            except Exception as e:
                logger.debug(f"persist 1m bar skipped: {e}")
                continue
        return written

    def ensure_chart_history_ready(self, min_bars: int = None) -> bool:
        """Block chart readiness until ≥ min_bars 1m underlying candles exist.

        Order:
          1) Hydrate from QuestDB
          2) Redis tick_stream → QuestDB repair + hydrate
          3) Wait for SmartAPI → Angel getCandleData for UNDERLYING first
             (today + prior session) → seed chart cache + QuestDB
          4) PASS on chart-cache count (Angel seed), not QuestDB alone
        """
        need = int(min_bars if min_bars is not None else self._chart_min_candles())
        need = max(50, min(need, 500))
        if not hasattr(self, '_chart_history_lock') or self._chart_history_lock is None:
            self._chart_history_lock = threading.Lock()

        with self._chart_history_lock:
            return self._ensure_chart_history_ready_locked(need)

    def _ensure_chart_history_ready_locked(self, need: int) -> bool:
        import mcx as mcx_mod
        instr = str(getattr(self, 'instrument_name', None) or '').strip().upper()
        cache_instr = ''
        if hasattr(mcx_mod, 'get_ohlc_cache_instrument'):
            try:
                cache_instr = str(mcx_mod.get_ohlc_cache_instrument() or '').upper()
            except Exception:
                cache_instr = ''

        # Another waiter may have filled the cache while we queued on the lock —
        # but only accept it if it belongs to THIS instrument (no CRUDE→NIFTY bleed).
        n0 = self._chart_fut_count()
        if n0 >= need and (not instr or not cache_instr or cache_instr == instr):
            self.chart_history_ready = True
            self.chart_history_count = n0
            if instr and hasattr(mcx_mod, '_set_ohlc_cache_instrument'):
                try:
                    mcx_mod._set_ohlc_cache_instrument(instr)
                except Exception:
                    pass
            try:
                self._seed_thin_option_chart_legs(minutes_back=120, min_bars=80)
            except Exception as seed_err:
                logger.warning(f"Cached-pass CE/PE chart fill skipped: {seed_err}")
            self._fanout_chart_candles()
            return True
        if n0 > 0 and instr and cache_instr and cache_instr != instr:
            logger.warning(
                f"🧹 Chart cache owned by {cache_instr} but session is {instr} — clearing before seed"
            )
            try:
                mcx_mod._clear_stream_ohlc_caches(reason=f"instrument_mismatch:{cache_instr}->{instr}")
            except Exception as e:
                logger.warning(f"Forced OHLC clear failed: {e}")

        # ≥1 trading session of 1m bars (NSE ~375); prior session added via force_prior_session
        try:
            minutes_back = int(os.getenv('CHART_HISTORY_MINUTES', str(max(400, need + 60))))
        except (TypeError, ValueError):
            minutes_back = max(400, need + 60)
        # Allow up to ~1.5 calendar days of 1m history for MCX / overnight
        minutes_back = max(need, min(minutes_back, 1500))

        if hasattr(mcx_mod, '_resolve_chart_underlying_type'):
            underlying = mcx_mod._resolve_chart_underlying_type(self)
        else:
            underlying = str(getattr(self, '_underlying_source', None) or 'FUT').upper()
            if underlying not in ('FUT', 'SPOT'):
                underlying = 'FUT'

        def _hydrate():
            return bool(mcx_mod._hydrate_ohlc_cache_from_questdb('1min', minutes_back))

        logger.info(
            f"📚 Chart history gate START — need={need} bars, "
            f"underlying={underlying}, minutes_back={minutes_back}, instrument={instr}"
        )
        self.chart_history_ready = False
        self.chart_history_count = 0

        def _mark_pass(n_bars: int, how: str) -> bool:
            self.chart_history_ready = True
            self.chart_history_count = n_bars
            if instr and hasattr(mcx_mod, '_set_ohlc_cache_instrument'):
                try:
                    mcx_mod._set_ohlc_cache_instrument(instr)
                except Exception:
                    pass
            # Underlying warm ≠ CE/PE warm after ATM roll — fill thin option panes
            try:
                self._seed_thin_option_chart_legs(minutes_back=min(120, minutes_back), min_bars=80)
            except Exception as seed_err:
                logger.warning(f"Post-pass CE/PE chart fill skipped: {seed_err}")
            logger.info(f"✅ Chart history gate PASS {how} (fut={n_bars} ≥ {need})")
            self._fanout_chart_candles()
            return True

        try:
            _hydrate()
        except Exception as e:
            logger.error(f"Chart gate QuestDB hydrate failed: {e}")
        n = self._chart_fut_count()
        if n >= need:
            return _mark_pass(n, 'from QuestDB')

        # Wait for instruments — repair is a no-op until token_type_map is populated
        if not self._resolve_token_type_map():
            for _ in range(20):
                if self._resolve_token_type_map():
                    break
                time.sleep(0.5)

        try:
            repaired = self._repair_questdb_from_redis_stream()
            if repaired > 0:
                logger.info(f"🔧 Chart gate Redis→QuestDB repair wrote {repaired} ticks")
                time.sleep(1.5)
                _hydrate()
                n = self._chart_fut_count()
                if n >= need:
                    return _mark_pass(n, 'after repair')
            else:
                logger.info("🔧 Chart gate Redis→QuestDB repair: nothing to write (map/stream empty)")
        except Exception as e:
            # Unexpected only — readiness skips return 0 above and never reach here
            logger.warning(f"Chart gate Redis→QuestDB repair issue: {e}")

        if not self._angel_historical_bootstrap_enabled():
            logger.error(
                f"❌ Chart history gate FAIL (fut={n} < {need}) and "
                f"ENABLE_HISTORICAL_BOOTSTRAP=false — cannot Angel cold-start"
            )
            self.chart_history_count = n
            return False

        # Wait for SmartAPI (gate often races login)
        for i in range(30):
            if getattr(self, 'smartapi', None) and self.token_type_map:
                break
            time.sleep(1.0)
        if not getattr(self, 'smartapi', None):
            logger.error("❌ Chart history gate: SmartAPI not ready after 30s")
            self.chart_history_count = self._chart_fut_count()
            return False

        types_available = {str(v).upper() for v in (self.token_type_map or {}).values()}
        if underlying not in types_available:
            logger.error(
                f"❌ Chart history gate: underlying type {underlying} not in token map "
                f"{sorted(types_available)} — cannot fetch Angel history"
            )
            self.chart_history_count = n
            return False

        # UNDERLYING FIRST — chart needs SPOT/FUT, not CE/PE
        logger.info(
            f"📥 Chart Angel cold-start UNDERLYING={underlying} first "
            f"({minutes_back}m + prior session)..."
        )
        prev_min = os.environ.get('ANGEL_BOOTSTRAP_MINUTES')
        prev_gap = os.environ.get('ANGEL_BOOTSTRAP_GAP_SEC')
        prev_backoff = os.environ.get('ANGEL_BOOTSTRAP_BACKOFF_SEC')
        # Chart gate must finish before UI paints — keep Angel quiet windows short
        os.environ['ANGEL_BOOTSTRAP_MINUTES'] = str(minutes_back)
        os.environ['ANGEL_BOOTSTRAP_GAP_SEC'] = os.getenv('CHART_ANGEL_GAP_SEC', '5')
        os.environ['ANGEL_BOOTSTRAP_BACKOFF_SEC'] = os.getenv('CHART_ANGEL_BACKOFF_SEC', '5')
        try:
            self.bootstrap_historical_data(
                token_types=(underlying,),
                minutes_back=minutes_back,
                persist_to_questdb=True,
                seed_chart_cache=True,
                force_prior_session=True,
            )
            n = self._chart_fut_count()
            logger.info(f"📊 After underlying Angel seed: fut={n} (need {need})")

            # Optional CE/PE for option panes (do not block chart PASS).
            # Today-only — prior-session option premiums cause yesterday→today cliffs.
            extra = [t for t in ('CE', 'PE') if t in types_available]
            if extra and n >= need:
                try:
                    self.bootstrap_historical_data(
                        token_types=tuple(extra),
                        minutes_back=min(120, minutes_back),
                        persist_to_questdb=True,
                        seed_chart_cache=True,
                        force_prior_session=False,
                    )
                except Exception as e:
                    logger.warning(f"CE/PE chart seed skipped: {e}")
            elif n < need:
                logger.warning(
                    f"Underlying still thin ({n}); retrying Angel {underlying} once..."
                )
                time.sleep(5.0)
                self.bootstrap_historical_data(
                    token_types=(underlying,),
                    minutes_back=minutes_back,
                    persist_to_questdb=True,
                    seed_chart_cache=True,
                    force_prior_session=True,
                )
                n = self._chart_fut_count()
        except Exception as e:
            logger.error(f"❌ Chart Angel cold-start failed: {e}", exc_info=True)
            n = self._chart_fut_count()
        finally:
            if prev_min is None:
                os.environ.pop('ANGEL_BOOTSTRAP_MINUTES', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_MINUTES'] = prev_min
            if prev_gap is None:
                os.environ.pop('ANGEL_BOOTSTRAP_GAP_SEC', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_GAP_SEC'] = prev_gap
            if prev_backoff is None:
                os.environ.pop('ANGEL_BOOTSTRAP_BACKOFF_SEC', None)
            else:
                os.environ['ANGEL_BOOTSTRAP_BACKOFF_SEC'] = prev_backoff

        # Prefer richer Angel cache; hydrate must not wipe it (seed skips not_richer)
        try:
            _hydrate()
        except Exception:
            pass
        n = self._chart_fut_count()
        self.chart_history_count = n
        if n >= need:
            self.chart_history_ready = True
            if instr and hasattr(mcx_mod, '_set_ohlc_cache_instrument'):
                try:
                    mcx_mod._set_ohlc_cache_instrument(instr)
                except Exception:
                    pass
            logger.info(f"✅ Chart history gate PASS after Angel cold-start (fut={n} ≥ {need})")
            self._fanout_chart_candles()
            return True

        logger.error(
            f"❌ Chart history gate FAIL — fut={n} < {need} after QuestDB/repair/Angel. "
            f"UI must not pretend the chart is warm."
        )
        self._fanout_chart_candles()  # still push whatever we have
        return False

    def _fanout_chart_candles(self) -> None:
        """Push current 1m cache to subscribed chart clients."""
        global sio
        try:
            import mcx as mcx_mod
            cached = mcx_mod._get_cached_candles('1min')
            payload = {
                'interval': '1min',
                'fut': list(cached.get('fut') or []),
                'ce': list(cached.get('ce') or []),
                'pe': list(cached.get('pe') or []),
                'spot': list(cached.get('spot') or []),
                'count': {
                    'fut': len(cached.get('fut') or []),
                    'ce': len(cached.get('ce') or []),
                    'pe': len(cached.get('pe') or []),
                },
            }
            with mcx_mod._subscribers_lock:
                peers = [
                    sid for sid, iv in mcx_mod._ohlc_subscribers.items()
                    if iv == '1min'
                ]
            if peers and sio is not None:
                safe_emit_from_thread(sio, 'initial_candles', payload)
            logger.info(
                f"📡 Chart candles fan-out (subscribers={len(peers)}) "
                f"FUT={payload['count']['fut']} CE={payload['count']['ce']} "
                f"PE={payload['count']['pe']}"
            )
        except Exception as e:
            logger.error(f"Chart candles fan-out failed: {e}", exc_info=True)

    def _schedule_chart_hydrate_after_questdb_repair(self) -> None:
        """After QuestDB repair, run the full chart history gate (≥200 bars)."""

        def _run():
            try:
                time.sleep(2.0)
                ok = self.ensure_chart_history_ready(self._chart_min_candles())
                if ok:
                    self._fanout_chart_candles()
            except Exception as e:
                logger.error(f"Post-repair chart history gate failed: {e}", exc_info=True)

        threading.Thread(
            target=_run, daemon=True, name="ChartHistoryGateAfterRepair"
        ).start()

    def _seed_strategy_frames(self, frames, source: str) -> int:
        seeded = 0
        for ttype, strategy in (('CE', self.strategy_ce), ('PE', self.strategy_pe)):
            df = frames.get(ttype)
            if df is None or getattr(df, 'empty', True) or strategy is None or not hasattr(strategy, 'bootstrap_candles'):
                continue
            if strategy.bootstrap_candles(df):
                seeded += 1
                logger.info(f"✅ Seeded {ttype} with {len(df)} candles from {source}")
        return seeded

    def _maybe_persist_strategy_candles(self) -> None:
        """Every 60s, write the live CE/PE candle frames so a later restart today can reload them."""
        import time
        now = time.time()
        if now - getattr(self, '_last_candle_persist', 0) < 60:
            return
        self._last_candle_persist = now
        from datetime import datetime
        from src.data.tick_candle_builder import save_candle_frame
        day = datetime.now().strftime('%Y-%m-%d')
        root = self._session_candle_dir()
        for ttype, strategy in (('CE', self.strategy_ce), ('PE', self.strategy_pe)):
            df = getattr(strategy, 'data', None) if strategy is not None else None
            if df is None or len(df) < 5 or 'timestamp' not in getattr(df, 'columns', []):
                continue
            try:
                save_candle_frame(root / day / f'{ttype}.csv', df)
            except Exception as e:
                logger.debug(f"Candle persist skipped for {ttype}: {e}")

    def _bootstrap_candles_from_recorded_ticks(self, minutes_back: int = 60, max_entries: int = 50000) -> int:
        """
        Seed CE/PE from candles this app already has. No Angel call.

        Order: today's saved candle files, then today's ticks in Redis.
        Yesterday's candles are not loaded. They would make today's VWAP wrong.
        Returns the number of CE/PE strategies seeded.
        """
        from datetime import datetime
        from src.data.tick_candle_builder import candles_for_types, load_candle_frame, ticks_from_entries

        day = datetime.now().strftime('%Y-%m-%d')
        root = self._session_candle_dir()
        saved = {ttype: load_candle_frame(root / day / f'{ttype}.csv') for ttype in ('CE', 'PE')}
        seeded = self._seed_strategy_frames(saved, f'saved {day}')
        if seeded:
            return seeded

        redis_client = None
        if self.redis_tick_manager:
            if hasattr(self.redis_tick_manager, 'redis_buffer') and hasattr(self.redis_tick_manager.redis_buffer, 'redis_client'):
                redis_client = self.redis_tick_manager.redis_buffer.redis_client
            elif hasattr(self.redis_tick_manager, 'redis_client'):
                redis_client = self.redis_tick_manager.redis_client
        if redis_client is None or not self.token_type_map:
            logger.info("⏭️ No saved candles for today and no Redis ticks (live warm-up)")
            return 0

        entries = list(reversed(redis_client.xrevrange('tick_stream', count=max_entries)))
        today = datetime.now().date()
        today_ticks = [t for t in ticks_from_entries(entries) if t['time'].date() == today and t['token'] in self.token_type_map]
        if not today_ticks:
            logger.info("ℹ️ No ticks from today in Redis. Waiting for the live session (yesterday is not used).")
            return 0
        latest = max(t['time'] for t in today_ticks)
        candles = candles_for_types(entries, self.token_type_map, minutes_back=minutes_back, now=latest)
        seeded = self._seed_strategy_frames(candles, 'today ticks')
        if seeded:
            from src.data.tick_candle_builder import save_candle_frame
            for ttype, df in candles.items():
                if ttype in ('CE', 'PE'):
                    save_candle_frame(root / day / f'{ttype}.csv', df)
        return seeded

    @staticmethod
    def _strategy_candle_count(strategy) -> int:
        data = getattr(strategy, 'data', None) if strategy is not None else None
        try:
            return int(len(data)) if data is not None else 0
        except Exception:
            return 0

    def _needs_macd_candle_bootstrap(self, min_bars: int = 26) -> bool:
        """True if CE or PE still lacks enough 1m bars for MACD(12,26,9)."""
        return (
            self._strategy_candle_count(self.strategy_ce) < min_bars
            or self._strategy_candle_count(self.strategy_pe) < min_bars
        )

    def _angel_historical_bootstrap_enabled(self) -> bool:
        # Default ON: lean CE/PE getCandleData (~40m) so MACD is ready in seconds.
        # Opt out with ENABLE_HISTORICAL_BOOTSTRAP=false.
        return os.getenv('ENABLE_HISTORICAL_BOOTSTRAP', 'true').strip().lower() in (
            '1', 'true', 'yes', 'on'
        )

    def _bootstrap_candles_from_questdb(self, minutes_back: int = 90) -> int:
        """
        Seed CE/PE 1m bars from QuestDB mcx_ticks (no Angel).
        On VPS this is the reliable backfill when getCandleData is rate-limited.
        Must use mcx_ticks (SSOT) — tick_data table does not exist → HTTP 400.
        """
        try:
            import requests
        except ImportError:
            return 0
        if not self.token_type_map:
            return 0

        instrument = str(getattr(self, 'instrument_name', None) or '').strip().upper()
        if not instrument:
            logger.warning("QuestDB candle bootstrap skipped — instrument_name empty")
            return 0

        host = os.getenv('QUESTDB_HTTP_HOST', os.getenv('QUESTDB_HOST', 'questdb'))
        port = os.getenv('QUESTDB_HTTP_PORT', '9000')
        if str(host).startswith('http://') or str(host).startswith('https://'):
            base = str(host).rstrip('/')
        else:
            base = f"http://{host}:{port}"

        # Option premiums: prefer today since cash open (avoid yesterday cliffs)
        lookback_default = int(minutes_back)
        try:
            ist = pytz.timezone('Asia/Kolkata')
            now_ist = datetime.now(ist)
            open_ist = now_ist.replace(hour=9, minute=15, second=0, microsecond=0)
            if now_ist >= open_ist:
                lookback_default = max(30, int((now_ist - open_ist).total_seconds() / 60) + 5)
        except Exception:
            pass

        frames = {}
        for token, ttype in list(self.token_type_map.items()):
            ttype_u = str(ttype).upper()
            if ttype_u not in ('CE', 'PE') or not token:
                continue
            safe_tok = str(token).replace("'", "''")
            lookback_m = lookback_default
            # Filter by ATM token — symbol alone mixes all strikes into one chart
            sql = (
                "SELECT timestamp, first(ltp) AS open, max(ltp) AS high, "
                "min(ltp) AS low, last(ltp) AS close, last(volume) AS volume "
                f"FROM mcx_ticks WHERE symbol = '{instrument}' AND type = '{ttype_u}' "
                f"AND token = '{safe_tok}' "
                f"AND timestamp > dateadd('m', -{int(lookback_m)}, now()) "
                "SAMPLE BY 1m ALIGN TO CALENDAR ORDER BY timestamp"
            )
            try:
                resp = requests.get(
                    f"{base}/exec",
                    params={"query": sql},
                    timeout=8,
                )
                if resp.status_code != 200:
                    logger.warning(
                        f"QuestDB candle query HTTP {resp.status_code} for {ttype_u}: "
                        f"{(resp.text or '')[:160]}"
                    )
                    continue
                payload = resp.json()
                cols = [c.get('name') for c in (payload.get('columns') or [])]
                rows = payload.get('dataset') or []
                if not cols or not rows:
                    logger.info(
                        f"📦 QuestDB mcx_ticks empty for {ttype_u} token={token} "
                        f"lookback={lookback_m}m"
                    )
                    continue
                df = pd.DataFrame(rows, columns=cols)
                if 'timestamp' not in df.columns or 'close' not in df.columns:
                    continue
                df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, errors='coerce')
                for c in ('open', 'high', 'low', 'close', 'volume'):
                    if c in df.columns:
                        df[c] = pd.to_numeric(df[c], errors='coerce')
                df = df.dropna(subset=['timestamp', 'close'])
                if df.empty:
                    continue
                frames[ttype_u] = df
                logger.info(
                    f"📦 QuestDB mcx_ticks returned {len(df)} x 1m bars for "
                    f"{ttype_u} token={token}"
                )
            except Exception as e:
                logger.warning(f"QuestDB candle bootstrap failed for {ttype_u}: {e}")

        if not frames:
            return 0

        seeded = self._seed_strategy_frames(frames, 'questdb')
        # Also fill Socket.IO chart cache + push to open dashboards
        try:
            import mcx as mcx_mod
            for ttype_u, df in frames.items():
                rows = []
                for _, row in df.iterrows():
                    rows.append({
                        'timestamp': row['timestamp'],
                        'open': float(row['open']),
                        'high': float(row['high']),
                        'low': float(row['low']),
                        'close': float(row['close']),
                        'volume': float(row.get('volume', 0) or 0),
                    })
                mcx_mod.seed_stream_ohlc_cache_from_1m_rows(
                    ttype_u,
                    rows,
                    source='questdb',
                    interval='1min',
                )
            self._fanout_chart_candles()
        except Exception as seed_err:
            logger.warning(f"QuestDB→chart cache seed/fanout failed: {seed_err}")
        return seeded
    def _run_angel_candle_bootstrap(self):
        """Angel history only — call from a background thread after rate-limit window."""
        if not self._angel_historical_bootstrap_enabled():
            logger.info("⏭️ Angel historical bootstrap disabled (ENABLE_HISTORICAL_BOOTSTRAP=false)")
            return
        if not self._needs_macd_candle_bootstrap(26):
            logger.info(
                f"✅ Candles enough for MACD "
                f"(CE={self._strategy_candle_count(self.strategy_ce)}, "
                f"PE={self._strategy_candle_count(self.strategy_pe)}) — skipping Angel history"
            )
            return
        types = set((self.token_type_map or {}).values())
        if 'CE' not in types and 'PE' not in types:
            logger.info("⏳ CE/PE tokens not ready yet — Angel candle bootstrap skipped")
            return
        logger.info("🔄 Filling CE/PE candles via Angel getCandleData (short window)...")
        self.bootstrap_historical_data(token_types=('CE', 'PE'))

    def _schedule_deferred_angel_bootstrap(self, delay_sec: float = None):
        """
        Catch on VPS: same Angel API key serves WS + option-chain + getCandleData.
        Calling history in Phase-2 gets 'exceeding access rate'. Wait, then fetch.

        Only schedule once CE/PE exist — early startup (SPOT-only) must not set the
        deferred flag or Phase-2 will never fetch Angel history.
        """
        types = {str(v).upper() for v in (self.token_type_map or {}).values()}
        if 'CE' not in types and 'PE' not in types:
            logger.info("⏳ CE/PE not ready — Angel bootstrap not scheduled yet")
            return
        if getattr(self, '_angel_bootstrap_deferred', False):
            return
        if not self._angel_historical_bootstrap_enabled():
            return
        if not self._needs_macd_candle_bootstrap(26):
            return
        try:
            delay = float(delay_sec if delay_sec is not None else os.getenv('ANGEL_BOOTSTRAP_DELAY_SEC', '30'))
        except (TypeError, ValueError):
            delay = 30.0
        delay = max(10.0, min(delay, 120.0))
        self._angel_bootstrap_deferred = True

        def _run():
            try:
                logger.info(f"🔁 Deferred Angel candle bootstrap starting (waited {delay:.0f}s for rate-limit clear)...")
                self._run_angel_candle_bootstrap()
            except Exception as e:
                logger.warning(f"⚠️ Deferred Angel bootstrap failed: {e}")

        threading.Timer(delay, _run).start()
        logger.info(f"⏳ Angel getCandleData scheduled in {delay:.0f}s (avoid Phase-2 rate limit)")

    def _bootstrap_indicator_candles(self, defer_angel: bool = False):
        """
        Hybrid warm-up for strategy indicators:
          1) Today's saved CSV / Redis ticks (no Angel)
          2) QuestDB 1m bars for CE/PE tokens (no Angel) — VPS back-data path
          3) Angel getCandleData — immediate (Phase-2 history-first) OR deferred
             (startup before CE/PE exist / non-Phase-2 paths)
        """
        try:
            self._bootstrap_candles_from_recorded_ticks()
        except Exception as e:
            logger.warning(f"⚠️ Recorded-tick bootstrap failed: {e}")

        if self._needs_macd_candle_bootstrap(26):
            try:
                seeded = self._bootstrap_candles_from_questdb()
                if seeded:
                    logger.info(f"✅ QuestDB seeded {seeded} CE/PE strategies")
            except Exception as e:
                logger.warning(f"⚠️ QuestDB bootstrap failed: {e}")

        if not self._needs_macd_candle_bootstrap(26):
            logger.info(
                f"✅ Local/QuestDB candles enough for MACD "
                f"(CE={self._strategy_candle_count(self.strategy_ce)}, "
                f"PE={self._strategy_candle_count(self.strategy_pe)})"
            )
            return

        if defer_angel:
            self._schedule_deferred_angel_bootstrap()
            return

        self._run_angel_candle_bootstrap()

    def _fetch_angel_candles_with_retry(self, historical_params: dict, token_type: str, max_attempts: int = 6):
        """
        getCandleData with backoff. VPS hits Angel rate limit when Phase-2
        subscribe + option-chain + CE/PE history share one API key (local quieter).

        Empty SUCCESS is retryable — on UTC VPS a wrong clock window used to look
        like permanent empty; after IST fix we still retry (rate-limit aftershock).
        """
        last_err = None
        saw_rate_limit = False
        try:
            base_backoff = float(os.getenv('ANGEL_BOOTSTRAP_BACKOFF_SEC', '8'))
        except (TypeError, ValueError):
            base_backoff = 8.0
        base_backoff = max(4.0, min(base_backoff, 30.0))

        for attempt in range(1, max_attempts + 1):
            rate_limited = False
            try:
                hist_data = self.smartapi.getCandleData(historical_params)
                if hist_data and hist_data.get('data'):
                    return hist_data
                msg = None
                status = None
                if isinstance(hist_data, dict):
                    msg = hist_data.get('message') or hist_data.get('errorcode')
                    status = hist_data.get('status')
                denied = isinstance(msg, str) and (
                    'access rate' in msg.lower() or 'access denied' in msg.lower()
                )
                rate_limited = denied
                if rate_limited:
                    saw_rate_limit = True
                logger.warning(
                    f"⚠️ Angel candle empty for {token_type} "
                    f"(attempt {attempt}/{max_attempts}, status={status!r}, detail={msg!r})"
                )
            except Exception as e:
                last_err = e
                err_s = str(e)
                rate_limited = 'access rate' in err_s.lower() or 'access denied' in err_s.lower()
                if rate_limited:
                    saw_rate_limit = True
                logger.warning(
                    f"⚠️ Angel candle fetch failed for {token_type} "
                    f"(attempt {attempt}/{max_attempts}): {e}"
                )
            if attempt < max_attempts:
                # Rate-limit needs long quiet; empty after rate-limit also waits longer
                if rate_limited or saw_rate_limit:
                    sleep_s = min(90.0, base_backoff * (2 ** (attempt - 1)))
                else:
                    sleep_s = min(30.0, base_backoff * attempt * 0.5)
                logger.info(
                    f"⏳ Angel candle backoff {sleep_s:.0f}s before {token_type} "
                    f"retry {attempt + 1}/{max_attempts} (rate_limited={rate_limited})"
                )
                time.sleep(sleep_s)
        if last_err and not saw_rate_limit:
            raise last_err
        return None

    def _angel_history_windows(self, minutes: int, exchange: str, force_prior_session: bool = False):
        """
        Angel getCandleData timestamps are IST. Always build windows in Asia/Kolkata.
        Near session open (or when force_prior_session for chart ≥200 bars), also pull
        the previous weekday session so history is not limited to "since app start".
        """
        ist = pytz.timezone('Asia/Kolkata')
        end = _now_ist()
        if end.tzinfo is None:
            end = ist.localize(end)
        else:
            end = end.astimezone(ist)
        # Clamp primary window to today's cash/FO open when possible (cleaner Angel range)
        market_open = end.replace(hour=9, minute=15, second=0, microsecond=0)
        if str(exchange).upper() in ('MCX',):
            market_open = end.replace(hour=9, minute=0, second=0, microsecond=0)
        start = end - timedelta(minutes=int(minutes))
        if end >= market_open and start < market_open:
            start = market_open
        windows = [(start, end)]

        minutes_since_open = (end - market_open).total_seconds() / 60.0 if end >= market_open else -1
        # Chart gate / early session: today alone may be thin → add prior session
        if force_prior_session or 0 <= minutes_since_open < 90 or minutes_since_open < 0:
            prev = end - timedelta(days=1)
            while prev.weekday() >= 5:  # Sat/Sun
                prev -= timedelta(days=1)
            if str(exchange).upper() in ('MCX',):
                p_start = prev.replace(hour=9, minute=0, second=0, microsecond=0)
                p_end = prev.replace(hour=23, minute=30, second=0, microsecond=0)
            else:
                p_start = prev.replace(hour=9, minute=15, second=0, microsecond=0)
                p_end = prev.replace(hour=15, minute=30, second=0, microsecond=0)
            windows.append((p_start, p_end))
        return windows

    def _schedule_bootstrap_retry_if_needed(self, delay_sec: float = 90.0):
        """Second chance after rate-limit / empty first Angel pass (longer delay)."""
        if getattr(self, '_bootstrap_retry_scheduled', False):
            return
        if not self._needs_macd_candle_bootstrap(26):
            return
        self._bootstrap_retry_scheduled = True
        try:
            delay = float(os.getenv('ANGEL_BOOTSTRAP_RETRY_SEC', str(delay_sec)))
        except (TypeError, ValueError):
            delay = delay_sec
        delay = max(60.0, min(delay, 300.0))

        def _retry():
            try:
                if not self._needs_macd_candle_bootstrap(26):
                    return
                logger.info("🔁 Deferred Angel candle bootstrap retry (after rate-limit / empty first pass)...")
                self._run_angel_candle_bootstrap()
            except Exception as e:
                logger.warning(f"⚠️ Deferred bootstrap retry failed: {e}")

        threading.Timer(delay, _retry).start()
        logger.info(f"⏳ Scheduled candle bootstrap retry in {delay:.0f}s")

    def bootstrap_historical_data(
        self,
        token_types=('CE', 'PE'),
        minutes_back: int = None,
        persist_to_questdb: bool = False,
        seed_chart_cache: bool = False,
        force_prior_session: bool = False,
    ):
        """
        Angel 1m history for indicator warm-up and optional chart cold-start.

        Default: CE/PE only. Pass SPOT/FUT for chart underlying. When
        persist_to_questdb=True, bars are written into QuestDB mcx_ticks (SSOT)
        so chart hydrate stays QuestDB-only at runtime.
        """
        try:
            if not self.smartapi:
                logger.warning("⚠️ SmartAPI not initialized, skipping historical data bootstrap")
                return

            if not self.token_type_map:
                logger.warning("⚠️ Token type map not populated yet, skipping historical data bootstrap")
                return

            wanted = {str(t).upper() for t in (token_types or ('CE', 'PE'))}
            try:
                minutes = int(os.getenv('ANGEL_BOOTSTRAP_MINUTES', str(minutes_back or 90)))
            except (TypeError, ValueError):
                minutes = int(minutes_back or 90)
            # Chart gate needs ≥1 session; allow up to ~1.5d of 1m for cold-start
            minutes = max(30, min(minutes, 1500))

            exchange = "MCX"
            if self.symbol_manager:
                exchange = getattr(self.symbol_manager, 'exchange', 'MCX')

            windows = self._angel_history_windows(
                minutes, exchange, force_prior_session=force_prior_session or seed_chart_cache
            )
            win_desc = ", ".join(
                f"{a.strftime('%Y-%m-%d %H:%M')}→{b.strftime('%H:%M')} IST" for a, b in windows
            )
            logger.info(
                f"🔄 Bootstrapping Angel 1m history for {sorted(wanted)} "
                f"({minutes} min primary, windows=[{win_desc}])..."
            )

            try:
                fetch_gap = float(os.getenv('ANGEL_BOOTSTRAP_GAP_SEC', '7.0'))
            except (TypeError, ValueError):
                fetch_gap = 7.0
            fetch_gap = max(5.0, min(fetch_gap, 20.0))
            fetched_any = False

            # Equal CE/PE priority: build ordered list (PE then CE on odd retries, else CE then PE)
            # Avoid permanent CE-first cold-start tilt when Angel rate-limits the second leg.
            # Fetch ONE leg fully (with retries) before starting the other — never parallel.
            items = [
                (token, token_type)
                for token, token_type in self.token_type_map.items()
                if token and str(token_type).upper() in wanted
            ]
            retry_n = int(getattr(self, '_angel_bootstrap_attempt', 0) or 0)
            self._angel_bootstrap_attempt = retry_n + 1
            def _leg_rank(tt):
                u = str(tt).upper()
                if retry_n % 2 == 1:
                    return 0 if u == 'PE' else (1 if u == 'CE' else 2)
                return 0 if u == 'CE' else (1 if u == 'PE' else 2)
            items.sort(key=lambda pair: _leg_rank(pair[1]))
            logger.info(
                f"📋 Angel bootstrap order (attempt {retry_n + 1}): "
                f"{[str(t).upper() for _, t in items]} | gap={fetch_gap:.0f}s"
            )

            for idx, (token, token_type) in enumerate(items):
                try:
                    # Index SPOT on NSE/BSE; index options on NFO/BFO
                    token_exchange = exchange
                    if token_type == 'SPOT':
                        spot_exch = getattr(self.symbol_manager, 'spot_exchange', None) if self.symbol_manager else None
                        if spot_exch:
                            token_exchange = spot_exch
                        elif exchange == 'NFO':
                            token_exchange = 'NSE'
                        elif exchange == 'BFO':
                            token_exchange = 'BSE'
                    elif exchange in ['NSE', 'BSE'] and token_type in ['CE', 'PE']:
                        token_exchange = 'NFO' if exchange == 'NSE' else 'BFO'
                    elif exchange in ['NFO', 'BFO'] and token_type in ['CE', 'PE']:
                        token_exchange = exchange

                    # Merge ALL Angel windows (today + prior session). Breaking on the
                    # first non-empty window left chart cold-starts at ~40–120 bars when
                    # live QuestDB was thin and prior-day was never pulled.
                    merged_rows = []
                    used_window = None
                    # Index SPOT: try WS token (26000) then REST candle token (99926000)
                    if str(token_type).upper() == 'SPOT':
                        token_candidates = self._angel_index_token_aliases(token)
                    else:
                        token_candidates = [str(token)]
                    for w_i, (start_time, end_time) in enumerate(windows):
                        hist_data = None
                        used_token = str(token)
                        # Chart seed: fewer retries per token — aliases cover empty responses
                        attempts = 3 if (seed_chart_cache or force_prior_session) else (6 if w_i == 0 else 3)
                        for cand in token_candidates:
                            historical_params = {
                                "exchange": token_exchange,
                                "symboltoken": str(cand),
                                "interval": "ONE_MINUTE",
                                # Angel expects IST wall-clock strings (VPS is often UTC!)
                                "fromdate": start_time.strftime('%Y-%m-%d %H:%M'),
                                "todate": end_time.strftime('%Y-%m-%d %H:%M'),
                            }
                            logger.info(
                                f"🕯️ Angel getCandleData {token_type} window {w_i + 1}/{len(windows)}: "
                                f"{historical_params['fromdate']} → {historical_params['todate']} IST "
                                f"({token_exchange}|{cand})"
                            )
                            hist_data = self._fetch_angel_candles_with_retry(
                                historical_params, token_type, max_attempts=attempts
                            )
                            if hist_data and hist_data.get('data'):
                                used_token = str(cand)
                                break
                            if cand != token_candidates[-1]:
                                nxt = token_candidates[token_candidates.index(cand) + 1]
                                logger.info(
                                    f"⏳ Angel {token_type} empty for token {cand} — "
                                    f"trying alias {nxt}"
                                )
                                time.sleep(min(fetch_gap, 5.0))
                        if hist_data and hist_data.get('data'):
                            merged_rows.extend(hist_data['data'])
                            used_window = (start_time, end_time)
                            logger.info(
                                f"📥 Angel {token_type} window {w_i + 1}: "
                                f"+{len(hist_data['data'])} rows via token={used_token} "
                                f"(merged={len(merged_rows)})"
                            )
                        elif w_i < len(windows) - 1:
                            logger.info(
                                f"⏳ No rows for {token_type} in window {w_i + 1} — "
                                f"trying previous session window..."
                            )
                        if w_i < len(windows) - 1:
                            time.sleep(min(fetch_gap, 8.0))

                    if merged_rows:
                        # Dedupe by timestamp (prior+today overlap at edges)
                        by_ts = {}
                        for row in merged_rows:
                            if not row:
                                continue
                            by_ts[str(row[0])] = row
                        merged_rows = [by_ts[k] for k in sorted(by_ts.keys())]
                        hist_data = {'data': merged_rows}
                        df = pd.DataFrame(
                            hist_data['data'],
                            columns=['timestamp', 'open', 'high', 'low', 'close', 'volume']
                        )
                        df['timestamp'] = pd.to_datetime(df['timestamp'])

                        for _, row in df.iterrows():
                            self.tick_buffer.append({
                                'token': str(token),
                                'timestamp': row['timestamp'],
                                'ltp': row['close'],
                                'open': row['open'],
                                'high': row['high'],
                                'low': row['low'],
                                'close': row['close'],
                                'volume': row['volume'],
                                'type': token_type
                            })

                        if persist_to_questdb:
                            n_q = self._persist_1m_bars_to_questdb(df, token_type, token)
                            logger.info(
                                f"💾 Persisted {n_q} micro-ticks ({len(df)} bars) "
                                f"to QuestDB for {token_type}"
                            )

                        if seed_chart_cache:
                            try:
                                import mcx as mcx_mod
                                rows = []
                                for _, row in df.iterrows():
                                    rows.append({
                                        'timestamp': row['timestamp'],
                                        'open': float(row['open']),
                                        'high': float(row['high']),
                                        'low': float(row['low']),
                                        'close': float(row['close']),
                                        'volume': float(row.get('volume', 0) or 0),
                                    })
                                mcx_mod.seed_stream_ohlc_cache_from_1m_rows(
                                    token_type,
                                    rows,
                                    source='angel_cold_start',
                                    interval='1min',
                                )
                            except Exception as seed_err:
                                logger.error(f"Chart cache seed failed for {token_type}: {seed_err}")

                        if token_type == 'CE' and self.strategy_ce and hasattr(self.strategy_ce, 'bootstrap_candles'):
                            self.strategy_ce.bootstrap_candles(df)
                        elif token_type == 'PE' and self.strategy_pe and hasattr(self.strategy_pe, 'bootstrap_candles'):
                            self.strategy_pe.bootstrap_candles(df)
                        elif token_type in ('FUT', 'SPOT'):
                            process_gate_fn = CrudeATMWebSocket._process_fut_tick_for_gate
                            if process_gate_fn:
                                for _, row in df.iterrows():
                                    try:
                                        ts_ist = pd.to_datetime(row['timestamp'])
                                        if ts_ist.tzinfo is None:
                                            ts_ist = pytz.timezone('Asia/Kolkata').localize(ts_ist)
                                        process_gate_fn(
                                            float(row['close']),
                                            float(row.get('volume', 0) or 0),
                                            ts_ist.to_pydatetime()
                                        )
                                    except Exception:
                                        pass

                        fetched_any = True
                        win_note = ""
                        if used_window:
                            win_note = (
                                f" window={used_window[0].strftime('%Y-%m-%d %H:%M')}→"
                                f"{used_window[1].strftime('%H:%M')} IST"
                            )
                        logger.info(f"✅ Loaded {len(df)} historical records for {token_type}{win_note}")
                    else:
                        logger.warning(f"⚠️ No candle rows for {token_type} after retries/windows")

                except Exception as e:
                    logger.warning(f"⚠️ Failed to load historical data for {token_type}: {e}")

                # Space CE → PE (and any further) to stay under Angel access-rate cap
                if fetch_gap > 0 and idx < len(items) - 1:
                    logger.info(
                        f"⏳ Waiting {fetch_gap:.0f}s before next Angel leg "
                        f"(finished {token_type})"
                    )
                    time.sleep(fetch_gap)

            ce_n = self._strategy_candle_count(self.strategy_ce)
            pe_n = self._strategy_candle_count(self.strategy_pe)
            logger.info(
                f"📊 Historical bootstrap done | CE={ce_n} PE={pe_n} bars "
                f"(fetched_any={fetched_any})"
            )
            # Chart may have subscribed empty while Angel was rate-limited — push now
            if fetched_any:
                try:
                    self._fanout_chart_candles()
                except Exception as fan_err:
                    logger.warning(f"Post-Angel chart fan-out failed: {fan_err}")
            if ce_n < 26 or pe_n < 26:
                logger.warning(
                    f"⚠️ History still thin (CE={ce_n} PE={pe_n} < 26) — "
                    f"scoring will wait on live 1m candles until warm"
                )
                self._schedule_bootstrap_retry_if_needed()

        except Exception as e:
            logger.error(f"❌ Error bootstrapping historical data: {e}")
            logger.error(traceback.format_exc())
            self._schedule_bootstrap_retry_if_needed()
    def _save_tick_buffer(self):
        """Legacy method - now using Redis tick buffer for high-performance storage"""
        # Skip CSV saving since we're using Redis for tick storage
        if self.redis_tick_manager:
            logger.debug("📊 Using Redis tick buffer - CSV saving disabled for performance")
            return
        
        # Fallback to CSV only if Redis is not available
        with self.lock:
            if self.tick_buffer:
                df = pd.DataFrame(self.tick_buffer)
                # Convert timestamp to string for CSV storage
                if 'timestamp' in df.columns:
                    df['timestamp'] = df['timestamp'].astype(str)
                df.to_csv(self.tick_buffer_file, index=False)
                logger.info(f"Fallback: Tick buffer saved to {self.tick_buffer_file}")
            else:
                logger.debug("No tick buffer data to save")

    def _load_tick_buffer(self):
        """Initialize empty tick buffer (CSV loading removed)"""
        self.tick_buffer = []
        logger.debug("📊 Tick buffer initialized - using Redis for persistence")

    def _start_batch_workers(self):
        """Start background workers for batched QuestDB and SocketIO processing"""
        if self.batch_workers_running:
            return
        
        self.batch_workers_running = True
        
        # QuestDB batch writer thread
        def questdb_batch_worker():
            logger.info("🚀 QuestDB batch worker started (200ms intervals)")
            while self.batch_workers_running:
                try:
                    time.sleep(0.2)  # 200ms batches = 5 writes/sec max
                    if self.questdb_batch_queue and hasattr(self, 'data_manager'):
                        batch = []
                        # Drain queue
                        while self.questdb_batch_queue:
                            try:
                                batch.append(self.questdb_batch_queue.popleft())
                            except IndexError:
                                break
                        
                        if batch:
                            # Batch write to QuestDB — fail loud (no silent drop)
                            for tick in batch:
                                if hasattr(self.data_manager, 'process_tick'):
                                    self.data_manager.process_tick(tick)
                                else:
                                    raise RuntimeError(
                                        "data_manager missing process_tick — QuestDB write path broken"
                                    )
                except Exception as e:
                    logger.error(f"QuestDB batch worker error: {e}", exc_info=True)
        
        # SocketIO batch emitter thread
        def socketio_batch_worker():
            global sio
            logger.info("🚀 SocketIO batch worker started (100ms intervals)")
            while self.batch_workers_running:
                try:
                    time.sleep(0.1)  # 100ms batches = 10 emits/sec max
                    if self.socketio_batch_queue:
                        batch = []
                        # Drain queue
                        while self.socketio_batch_queue:
                            try:
                                batch.append(self.socketio_batch_queue.popleft())
                            except IndexError:
                                break
                        
                        if batch:
                            # Batch emit to clients (group by event type)
                            event_groups = {}
                            for item in batch:
                                event = item.get('event', 'unknown')
                                if event not in event_groups:
                                    event_groups[event] = []
                                event_groups[event].append(item.get('data'))
                            
                            # Emit batched events
                            for event, data_list in event_groups.items():
                                try:
                                    # Send as array of updates
                                    safe_emit_from_thread(sio, event, {'batch': data_list})
                                except Exception as e:
                                    logger.debug(f"SocketIO emit error: {e}")
                except Exception as e:
                    logger.warning(f"SocketIO batch worker error: {e}")
        
        # Start worker threads
        questdb_thread = threading.Thread(target=questdb_batch_worker, daemon=True, name="QuestDB-Batch")
        socketio_thread = threading.Thread(target=socketio_batch_worker, daemon=True, name="SocketIO-Batch")
        
        questdb_thread.start()
        socketio_thread.start()
        
        logger.info("✅ Batch workers started for high-performance tick processing")

    def _streaming_symbol_labels(self) -> list:
        """
        Human labels for System Health WebSocket Streaming.
        Phase-1 only published the SPOT token id (e.g. '26000') — after ATM
        CE/PE + OC we must show all legs, not a single token chip.
        """
        labels = []
        seen = set()
        tmap = dict(getattr(self, 'token_type_map', None) or {})
        for token, ttype in tmap.items():
            ttype_u = str(ttype).upper()
            if ttype_u == 'CE' and getattr(self, 'ce_info', None):
                label = self.ce_info.get('symbol') or f"CE:{token}"
            elif ttype_u == 'PE' and getattr(self, 'pe_info', None):
                label = self.pe_info.get('symbol') or f"PE:{token}"
            elif ttype_u in ('SPOT', 'FUT', 'INDEX'):
                instr = getattr(self, 'instrument_name', None) or 'UNDERLYING'
                label = f"{instr} {ttype_u}"
            else:
                label = f"{ttype_u}:{token}"
            if label not in seen:
                labels.append(label)
                seen.add(label)

        # Fallback: tokens list if type map empty
        if not labels:
            for tok in getattr(self, 'tokens', None) or []:
                labels.append(str(tok))

        oc = getattr(self, '_option_chain_tokens', None) or set()
        trading_tokens = {str(t) for t in (getattr(self, 'tokens', None) or [])}
        trading_tokens.update(str(t) for t in tmap.keys())
        oc_extra = sum(1 for t in oc if str(t) not in trading_tokens)
        if oc_extra > 0:
            labels.append(f"OC ±ATM ({oc_extra})")
        return labels

    def _publish_streaming_subscription_metrics(self):
        """Push full SPOT/FUT + CE + PE (+ OC) labels into /api/streaming/status."""
        try:
            from src.api.routes_analytics import update_streaming_metrics
            update_streaming_metrics(
                connected=bool(getattr(self, 'ws_connected', False)),
                symbols=self._streaming_symbol_labels(),
            )
        except Exception as e:
            logger.debug(f"streaming metrics publish skipped: {e}")

    # === NEW: Daily reset & signal handling helpers ===
    def _clear_strategy_trade_state(self, reason: str = ''):
        """Force CE/PE strategy + global_trader flat (stale OPEN / session stop)."""
        for strat in (self.strategy_ce, self.strategy_pe):
            if strat is None:
                continue
            if getattr(strat, 'trade_state', None) == 'OPEN' or getattr(strat, 'entry_price', None) is not None:
                logger.warning(
                    f"🧹 Clearing strategy trade_state "
                    f"(was {getattr(strat, 'trade_state', None)} @ {getattr(strat, 'entry_price', None)}) "
                    f"{('-- ' + reason) if reason else ''}"
                )
            if hasattr(strat, 'reset_state'):
                strat.reset_state()
            else:
                strat.trade_state = 'IDLE'
                strat.entry_price = None
                strat.entry_time = None
        try:
            le = getattr(self, 'live_engine', None)
            gt = getattr(le, 'global_trader', None) if le else None
            if gt and getattr(gt, 'current_trade', None):
                # Only wipe global lock when it points at a foreign/stale symbol vs this session
                trade_sym = str(getattr(gt, 'trade_symbol', '') or '').upper()
                instr = str(getattr(self, 'instrument_name', '') or '').upper()
                is_live = bool(getattr(le, 'is_live_trading', False))
                if (not is_live) or (instr and trade_sym and not trade_sym.startswith(instr)):
                    if hasattr(gt, 'reset_trade'):
                        gt.reset_trade()
                    else:
                        gt.current_trade = None
                        gt.trade_entry_price = None
                        gt.trade_symbol = None
        except Exception as e:
            logger.debug(f"global_trader clear skipped: {e}")

    def _reconcile_stale_open_trade_state(self):
        """
        Catch: strategy.trade_state=OPEN with no matching paper/live session position
        (e.g. SENSEX broker sync poisoned NIFTY paper → UI 'position already open' + empty Active Position).
        """
        try:
            le = getattr(self, 'live_engine', None)
            is_live = bool(getattr(le, 'is_live_trading', False)) if le else False
            paper_positions = CrudeATMWebSocket._paper_trade_positions or {}
            paper_lock = CrudeATMWebSocket._paper_trade_lock
            held_symbols = set()
            if paper_lock is not None:
                with paper_lock:
                    held_symbols = {str(s).upper() for s, p in paper_positions.items() if p and int(p.get('qty', 0) or 0) != 0}
            else:
                held_symbols = {str(s).upper() for s, p in paper_positions.items() if p and int(p.get('qty', 0) or 0) != 0}

            instr = str(getattr(self, 'instrument_name', '') or '').upper()
            gt = getattr(le, 'global_trader', None) if le else None
            gt_sym = str(getattr(gt, 'trade_symbol', '') or '').upper() if gt else ''

            for leg, strat, info in (
                ('CE', self.strategy_ce, self.ce_info),
                ('PE', self.strategy_pe, self.pe_info),
            ):
                if strat is None or getattr(strat, 'trade_state', None) != 'OPEN':
                    continue
                session_sym = str((info or {}).get('symbol') or '').upper()
                has_paper = bool(session_sym and session_sym in held_symbols)
                has_live_match = bool(
                    is_live
                    and gt
                    and getattr(gt, 'current_trade', None) == leg
                    and gt_sym
                    and (not instr or gt_sym.startswith(instr))
                )
                if has_paper or has_live_match:
                    continue
                logger.warning(
                    f"🧹 Stale OPEN on {leg} (entry={getattr(strat, 'entry_price', None)}) "
                    f"— no paper/live session position; resetting to IDLE"
                )
                if hasattr(strat, 'reset_state'):
                    strat.reset_state()
                else:
                    strat.trade_state = 'IDLE'
                    strat.entry_price = None
                    strat.entry_time = None
                if gt and getattr(gt, 'current_trade', None) == leg and (not is_live or (gt_sym and instr and not gt_sym.startswith(instr))):
                    if hasattr(gt, 'reset_trade'):
                        gt.reset_trade()
        except Exception as e:
            logger.debug(f"Stale OPEN reconcile skipped: {e}")

    def _ensure_daily_reset(self):
        """Reset per-day counters when a new trading day starts."""
        ist = pytz.timezone('Asia/Kolkata')
        today = datetime.now(ist).date()
        if getattr(self, 'current_day', None) != today:
            self.current_day = today
            for strat in [self.strategy_ce, self.strategy_pe]:
                strat.trades_today = 0
                strat.daily_pnl = 0
                strat.trade_state = 'IDLE'
            logger.info("🔄 Daily trade counters reset")

    def _record_tick_rate_metrics(self, tick_rate: float):
        """
        📊 Record tick rate to Prometheus for Grafana monitoring.
        
        Args:
            tick_rate: Ticks per second
        """
        if not PROMETHEUS_AVAILABLE:
            return
        
        try:
            metrics = get_metrics()
            if not metrics:
                return
            
            # Get current instrument name
            instrument = getattr(self, 'instrument_name', 'CRUDEOIL')
            
            # Record tick rate
            metrics.set_tick_rate(instrument, tick_rate)
            
            # Record WebSocket status
            # NOTE: The attribute is 'websocket', not 'ws' (ws_connected is a separate boolean flag)
            ws_connected = hasattr(self, 'websocket') and self.websocket is not None
            metrics.set_websocket_status('market_data', ws_connected)
            
        except Exception as e:
            logger.debug(f"Failed to record tick rate metrics: {e}")

    # Cooldown gating removed: trades are purely signal-driven

    def _handle_signal(self, option_type, signal, tick_price=None):
        """Execute basic state transitions for BUY / EXIT signals."""
        global sio  # Declare once at the beginning of the function
        strategy = self.strategy_ce if option_type == "CE" else self.strategy_pe
        
        # 🤖 CHECK TELEGRAM BOT PAUSE STATUS (allow EXIT even when paused)
        if signal == 'BUY' and hasattr(self, 'telegram_bot') and self.telegram_bot:
            if not self.telegram_bot.is_trading_allowed():
                logger.info(f"⏸️ Trading PAUSED via Telegram - blocking {signal} {option_type}")
                return False
            
            # Check for force exit command
            force_exit = self.telegram_bot.check_force_exit()
            if force_exit and force_exit == option_type:
                logger.info(f"🚨 Force EXIT triggered via Telegram for {option_type}")
                signal = 'EXIT'  # Override to exit
        
        # 🎯 EXTRACT REASON FROM STRATEGY SNAPSHOT
        snapshot = strategy.get_signal_snapshot()
        reason = snapshot.get('reason') if snapshot else None
        
        mode_label = 'LIVE' if getattr(self.live_engine, 'is_live_trading', False) else 'PAPER'

        def make_meta(additional: dict | None = None) -> dict:
            meta = {
                'option_type': option_type,
                'signal': signal,
                'mode': mode_label
            }
            if current_price is not None:
                try:
                    meta['price'] = float(current_price)
                except (TypeError, ValueError):
                    pass
            if additional:
                meta.update(additional)
            return meta

        def record_block(reason: str, details: dict | None = None):
            meta = make_meta(details)
            try:
                if hasattr(strategy, 'record_blocked_signal'):
                    strategy.record_blocked_signal(reason, meta)
            except Exception as exc:
                logger.debug(f"Unable to record blocked snapshot: {exc}")
            # Pass flat meta — record_snapshot merges into event.metadata (do not nest)
            self._publish_signal_snapshot(option_type, blocked_reason=reason, extra=meta)
            return
        
        # � ALWAYS GET CURRENT PRICE FOR BOTH LIVE AND PAPER TRADING
        current_price = tick_price  # Use passed tick price first
        if current_price is None:
            if option_type == "CE" and not self.ohlc_ce.empty:
                current_price = self.ohlc_ce['close'].iloc[-1]
            elif option_type == "PE" and not self.ohlc_pe.empty:
                current_price = self.ohlc_pe['close'].iloc[-1]
            
        if current_price is not None:
            # 🛡️ SAFETY CHECK: Only process valid trading signals
            if signal is None or signal == 'NONE':
                return False  # Skip processing non-signals
                
            # 🚀 DELEGATE TO SIGNAL EXECUTOR - Single source of truth
            # Update option info before processing (loaded after __init__)
            self.signal_executor.update_option_info(self.ce_info, self.pe_info)
            
            # Call signal executor for all signal processing, filtering, and execution
            result = self.signal_executor.handle_signal(option_type, signal, current_price, strategy)
            
            if result:
                # Live async dispatch ≠ broker fill — publish honest status
                is_live = bool(getattr(getattr(self, 'live_engine', None), 'is_live_trading', False))
                snap_status = 'dispatched' if is_live else 'executed'
                self._publish_signal_snapshot(
                    option_type,
                    final_signal=signal,
                    extra=make_meta({'status': snap_status}),
                )
                return True
            else:
                # Signal was blocked or failed - already logged by signal_executor
                logger.debug(f"Signal {signal} {option_type} was blocked or failed execution")
                return False
        else:
            logger.warning(f"⚠️ No current price available for {option_type}")
            record_block('price_unavailable', {'data_state': 'missing_ltp'})
            return False

    def _execute_reversal_flip_entry(self, exited_leg: str, flip_dir: str):
        """Enter the opposite leg after an EXIT_AND_FLIP, ONLY once the exit is confirmed flat.

        In Paper mode the exit has already completed synchronously when _handle_signal
        returns True. In Live mode the broker SELL runs on an async thread, so we join
        that exit thread on a non-blocking helper thread and verify global_trader is
        flat before sending the opposite BUY — preventing a failed exit from opening a
        second simultaneous live leg.
        """
        exited_strategy = self.strategy_ce if exited_leg == "CE" else self.strategy_pe
        opp_strategy = self.strategy_pe if flip_dir == "PE" else self.strategy_ce
        if exited_strategy is not None:
            exited_strategy.pending_flip_direction = None

        expected_opp = "PE" if exited_leg == "CE" else "CE"
        if flip_dir != expected_opp or opp_strategy is None:
            return False

        def _do_flip():
            live_eng = getattr(self, "live_engine", None)
            if live_eng and getattr(live_eng, "is_live_trading", False):
                for t in list(getattr(live_eng, "_active_order_threads", [])):
                    if t.name.startswith(f"Exit-{exited_leg}-"):
                        t.join(timeout=5.0)
                gt = getattr(live_eng, "global_trader", None)
                if gt is not None and gt.current_trade is not None:
                    logger.error(
                        f"🛑 FLIP ABORTED: {exited_leg} exit was not confirmed flat "
                        f"(current_trade={gt.current_trade}); refusing to open {flip_dir}!"
                    )
                    return False

            opp_df = getattr(opp_strategy, "data", None)
            opp_ltp = float(opp_df["ltp"].iloc[-1]) if opp_df is not None and not opp_df.empty else 0.0
            if opp_ltp <= 0:
                logger.warning(f"⚠️ FLIP SKIPPED: invalid {flip_dir} LTP ({opp_ltp})")
                return False

            # Re-check opposite gates after exit — refuse orphan flip BUY if EQ vetoed
            try:
                snap = opp_strategy.get_signal_snapshot() if hasattr(opp_strategy, "get_signal_snapshot") else None
                snap = snap or {}
                adaptive = snap.get("adaptive") or {}
                eq = adaptive.get("entry_quality") or {}
                reason = str(snap.get("reason") or "")
                if (
                    bool(eq.get("reject"))
                    or adaptive.get("threshold_mode") == "entry_quality_reject"
                    or reason == "entry_quality_reject"
                ):
                    logger.warning(
                        f"🛑 FLIP BUY ABORTED: {flip_dir} entry_quality_reject after {exited_leg} exit "
                        f"(reason={reason or 'eq.reject'}) — no orphan CE/PE fill"
                    )
                    # Audit: SIGNAL → REJECTED (visible on Paper Trade; never FILLED)
                    try:
                        pt = getattr(self.app, "paper_trader", None) if getattr(self, "app", None) else None
                        if pt is None and getattr(self, "signal_executor", None):
                            pt = getattr(self.signal_executor, "paper_trader", None)
                        info = self.ce_info if flip_dir == "CE" else self.pe_info
                        sym = (info or {}).get("symbol") or f"CRUDE_{flip_dir}"
                        if pt is not None and hasattr(pt, "record_rejection"):
                            pt.record_rejection(
                                symbol=sym,
                                side="BUY",
                                reason="entry_quality_reject",
                                price=opp_ltp,
                                qty=int((info or {}).get("lotsize") or 100),
                                detail=f"flip_abort_after_{exited_leg}_exit",
                                signal_snapshot=snap,
                            )
                    except Exception as audit_err:
                        logger.debug(f"Flip reject audit row failed: {audit_err}")
                    return False
            except Exception as pre_err:
                logger.debug(f"Flip EQ preflight skipped: {pre_err}")

            logger.info(f"🔄 FLIP: Triggering {flip_dir} entry after confirmed {exited_leg} exit @ ₹{opp_ltp:.2f}")
            entered = self._handle_signal(flip_dir, "BUY", opp_ltp)
            if entered and exited_strategy is not None:
                exited_strategy.flips_today = int(getattr(exited_strategy, "flips_today", 0)) + 1
            return entered

        live_eng = getattr(self, "live_engine", None)
        if live_eng and getattr(live_eng, "is_live_trading", False):
            flip_thread = threading.Thread(
                target=_do_flip,
                daemon=True,
                name=f"Flip-{exited_leg}-to-{flip_dir}-{int(time.time())}",
            )
            flip_thread.start()
            if hasattr(live_eng, "_active_order_threads"):
                live_eng._active_order_threads.append(flip_thread)
            return True

        return _do_flip()

    def _log_trade(self, trade_dict):
        """Log trade details to Redis (CSV logging removed for performance)"""
        try:
            # Store trade in Redis if available
            if self.redis_tick_manager:
                trade_data = {
                    **trade_dict,
                    'logged_at': datetime.now().isoformat()
                }
                # Store in Redis for high-performance logging
                # This could be expanded to use Redis streams for trade logging
                logger.info(f"📊 Trade logged to Redis: {trade_dict.get('side')} {trade_dict.get('trading_symbol')}")
            else:
                # Fallback: just log to console
                logger.info(f"📊 Trade executed: {trade_dict}")
        except Exception as exc:
            logger.error(f"Failed to log trade: {exc}")

    def _emit_performance_update(self):
        """Emit real-time performance update to frontend via WebSocket.

        Paper mode uses PaperTrader.stats (fills + charges) as the single P&L source.
        Live mode uses live_engine status.
        """
        try:
            if not (hasattr(self, 'live_engine') and self.live_engine and sio):
                return

            is_live = bool(getattr(self.live_engine, 'is_live_trading', False))
            streak_data = {}
            gt = getattr(self.live_engine, 'global_trader', None)
            if gt and hasattr(gt, 'get_streak_info'):
                streak_info = gt.get_streak_info()
                streak_data = {
                    'current_streak': streak_info.get('current_streak', 0),
                    'streak_type': streak_info.get('streak_type'),
                    'max_win_streak': streak_info.get('max_win_streak', 0),
                    'max_loss_streak': streak_info.get('max_loss_streak', 0),
                    'is_hot': streak_info.get('is_hot', False),
                    'is_cold': streak_info.get('is_cold', False),
                }

            paper = getattr(self.app, 'paper_trader', None) if getattr(self, 'app', None) else None
            if not is_live and paper is not None:
                stats = getattr(paper, 'stats', {}) or {}
                win_count = int(stats.get('win_count', 0) or 0)
                loss_count = int(stats.get('loss_count', 0) or 0)
                total_trades = win_count + loss_count
                win_rate_val = float(stats.get('win_rate', 0) or 0)
                payload = {
                    'total_pnl': float(stats.get('total_pnl', 0) or 0),
                    'daily_pnl': float(stats.get('total_pnl', 0) or 0),
                    'win_rate': f"{win_rate_val:.1f}%",
                    'total_trades': total_trades,
                    'winning_trades': win_count,
                    'losing_trades': loss_count,
                    'current_capital': float(getattr(paper, 'balance', 0) or 0),
                    'unrealized_pnl': float(stats.get('unrealized_pnl', 0) or 0),
                    'mode': 'paper',
                    'timestamp': datetime.now().isoformat(),
                    **streak_data,
                }
            else:
                status = self.live_engine.get_status()
                payload = {
                    'total_pnl': status.get('total_pnl', 0),
                    'daily_pnl': status.get('daily_pnl', 0),
                    'win_rate': status.get('win_rate', '0%'),
                    'total_trades': status.get('total_trades', 0),
                    'winning_trades': status.get('winning_trades', 0),
                    'losing_trades': status.get('losing_trades', 0),
                    'current_capital': status.get('current_capital', 0),
                    'mode': 'live',
                    'timestamp': datetime.now().isoformat(),
                    **streak_data,
                }

            sio.start_background_task(sio.emit, 'performance_update', payload)
            logger.debug(
                f"📊 Performance update emitted: mode={payload.get('mode')} "
                f"P&L={payload.get('daily_pnl', 0)} Win Rate={payload.get('win_rate')}"
            )
        except Exception as e:
            logger.warning(f"Failed to emit performance update: {e}")

    def _emit_live_position_update(self, option_type: str, current_price: float):
        """🔧 v10.4: Emit live position P&L update on every tick for real-time UI updates
        
        Checks multiple sources for position data:
        1. broker._live_positions (primary - from broker API/WebSocket)
        2. live_engine.global_trader (fallback - from local trade tracking)
        """
        try:
            if not sio or current_price <= 0:
                return
            
            position_found = False
            
            # SOURCE 1: Check broker._live_positions (most accurate)
            broker = getattr(self, 'broker', None)
            if broker and hasattr(broker, '_live_positions') and hasattr(broker, '_positions_lock'):
                with broker._positions_lock:
                    for symbol, pos in broker._live_positions.items():
                        # Match by option_type field OR by symbol containing CE/PE
                        pos_type = pos.get('option_type', '')
                        symbol_upper = symbol.upper()
                        is_match = (
                            pos_type.upper() == option_type.upper() or
                            (option_type == 'CE' and 'CE' in symbol_upper and 'PE' not in symbol_upper) or
                            (option_type == 'PE' and 'PE' in symbol_upper)
                        )
                        
                        if is_match:
                            qty = pos.get('quantity', 0)
                            if qty == 0:
                                continue
                            
                            avg_price = float(pos.get('avg_price', 0))
                            unrealized_pnl = (current_price - avg_price) * qty
                            
                            # Emit position update with current price and P&L
                            safe_emit_from_thread(sio, 'position_update', {
                                'symbol': symbol,
                                'option_type': option_type,
                                'quantity': qty,
                                'avg_price': avg_price,
                                'current_price': current_price,
                                'unrealized_pnl': round(unrealized_pnl, 2),
                                'status': 'OPEN',
                                'source': 'TICK_UPDATE',
                                'timestamp': datetime.now().isoformat()
                            })
                            position_found = True
                            break
            
            # SOURCE 2: Fallback to live_engine.global_trader if no broker position found
            if not position_found and hasattr(self, 'live_engine') and self.live_engine:
                gt = getattr(self.live_engine, 'global_trader', None)
                if gt and gt.current_trade == option_type:
                    entry_price = getattr(gt, 'trade_entry_price', 0) or 0
                    qty = getattr(gt, 'trade_quantity', 0) or 0
                    symbol = getattr(gt, 'trade_symbol', None) or f'{self.instrument_name}_{option_type}'

                    if entry_price > 0 and qty > 0:
                        unrealized_pnl = (current_price - entry_price) * qty

                        safe_emit_from_thread(sio, 'position_update', {
                            'symbol': symbol,
                            'option_type': option_type,
                            'quantity': qty,
                            'avg_price': entry_price,
                            'current_price': current_price,
                            'unrealized_pnl': round(unrealized_pnl, 2),
                            'status': 'OPEN',
                            'source': 'GLOBAL_TRADER',
                            'timestamp': datetime.now().isoformat()
                        })
        except Exception as e:
            # Don't spam logs - this runs on every tick
            pass

    def _get_global_trade_status(self):
        """Safely retrieve global trader status for monitoring overlays."""
        try:
            if hasattr(self, 'live_engine') and self.live_engine and hasattr(self.live_engine, 'global_trader'):
                status = self.live_engine.global_trader.get_status()
                if status:
                    return status
        except Exception as exc:
            logger.debug(f"Global trade status unavailable: {exc}")
        return None

    def _publish_signal_snapshot(self, option_type: str, final_signal: str | None = None,
                                 blocked_reason: str | None = None, extra: dict | None = None,
                                 live_ltp: float | None = None):
        """Cache and emit the latest strategy snapshot for monitoring dashboards."""
        try:
            strategy = self.strategy_ce if option_type == 'CE' else self.strategy_pe
        except AttributeError:
            return

        snapshot = strategy.get_signal_snapshot() if hasattr(strategy, 'get_signal_snapshot') else None
        if not snapshot:
            return

        # 🔥 REAL-TIME INDICATOR ENRICHMENT - Extract latest values from strategy DataFrame
        try:
            if not strategy.data.empty:
                last_row = strategy.data.iloc[-1]
                indicators = snapshot.setdefault('indicators', {})
                
                # Extract all technical indicators with null-safety
                if 'fast_ema' in last_row.index and not pd.isna(last_row['fast_ema']):
                    indicators['fast_ema'] = float(last_row['fast_ema'])
                if 'slow_ema' in last_row.index and not pd.isna(last_row['slow_ema']):
                    indicators['slow_ema'] = float(last_row['slow_ema'])
                if 'sma_18' in last_row.index and not pd.isna(last_row['sma_18']):
                    indicators['sma_18'] = float(last_row['sma_18'])
                if 'rsi' in last_row.index and not pd.isna(last_row['rsi']):
                    indicators['rsi'] = float(last_row['rsi'])
                if 'macd' in last_row.index and not pd.isna(last_row['macd']):
                    indicators['macd'] = float(last_row['macd'])
                if 'macd_signal' in last_row.index and not pd.isna(last_row['macd_signal']):
                    indicators['macd_signal'] = float(last_row['macd_signal'])
                if 'volume' in last_row.index and not pd.isna(last_row['volume']):
                    indicators['volume'] = float(last_row['volume'])
                if 'volume_ma' in last_row.index and not pd.isna(last_row['volume_ma']):
                    indicators['volume_ma'] = float(last_row['volume_ma'])
                if 'vwap' in last_row.index and not pd.isna(last_row['vwap']):
                    indicators['vwap'] = float(last_row['vwap'])
                if 'atr' in last_row.index and not pd.isna(last_row['atr']):
                    indicators['atr'] = float(last_row['atr'])
                # Prefer live tick LTP — candle-row `ltp` is bar open/close and freezes the Signals UI
                if live_ltp is not None and float(live_ltp) > 0:
                    indicators['ltp'] = float(live_ltp)
                elif 'ltp' in last_row.index and not pd.isna(last_row['ltp']):
                    indicators['ltp'] = float(last_row['ltp'])
                
                # Add market regime if available
                if hasattr(strategy, 'market_regime') and strategy.market_regime:
                    indicators['market_regime'] = strategy.market_regime
                    
        except Exception as e:
            logger.debug(f"Failed to enrich snapshot with live indicators for {option_type}: {e}")

        # 🎯 ADAPTIVE SYSTEM ENRICHMENT - Add threshold and persistence info
        try:
            adaptive_info = snapshot.setdefault('adaptive', {})
            
            # Get current threshold from scores — never invent 0.50
            scores = snapshot.get('scores', {})
            thr = scores.get('threshold')
            if thr is None:
                thr = adaptive_info.get('dynamic_threshold')
            adaptive_info['threshold'] = thr
            adaptive_info['dynamic_threshold'] = thr
            score_val = scores.get('signal_score')
            adaptive_info['score'] = score_val
            
            # Threshold range from strategy config when available (no fake current)
            try:
                sig_cfg = getattr(strategy, 'config', {}).get('signal_thresholds', {}) if strategy else {}
                thr_min = float(sig_cfg.get('min_threshold', 0.40))
                thr_max = float(sig_cfg.get('max_threshold', 0.70))
            except Exception:
                thr_min, thr_max = 0.40, 0.70
            adaptive_info['threshold_range'] = {
                'min': thr_min,
                'max': thr_max,
                'current': thr,
            }
            
            # Persistence: only report real strategy value
            if hasattr(strategy, '_current_persistence_seconds') and strategy._current_persistence_seconds:
                adaptive_info['persistence_seconds'] = strategy._current_persistence_seconds
            else:
                adaptive_info['persistence_seconds'] = None
            
            adaptive_info['persistence_range'] = {
                'min': getattr(strategy, '_min_persistence_seconds', None),
                'max': getattr(strategy, '_max_persistence_seconds', None),
                'current': adaptive_info['persistence_seconds'],
            }
            
            # Signal building progress — only while actively building a BUY (not stale after EQ/score fail)
            required = adaptive_info.get('persistence_seconds')
            snap_reason = (snapshot.get('reason') or '') if isinstance(snapshot, dict) else ''
            actively_building = (
                snap_reason in ('persistence_building', 'waiting_persistence')
                or (
                    getattr(strategy, '_last_signal_direction', None) == 'BUY'
                    and getattr(strategy, '_signal_persistence_start_time', None)
                    and snap_reason not in (
                        'entry_quality_reject',
                        'score_below_threshold',
                        'no_price_momentum',
                        'trend_misaligned',
                        'position_already_open',
                        'outside_trading_hours',
                        'startup_warmup',
                    )
                )
            )
            if (
                required
                and actively_building
                and getattr(strategy, '_signal_persistence_start_time', None)
            ):
                elapsed = time.time() - strategy._signal_persistence_start_time
                adaptive_info['persistence_progress'] = {
                    'elapsed_seconds': round(elapsed, 1),
                    'required_seconds': required,
                    'remaining_seconds': max(0, round(required - elapsed, 1)),
                    'percent': min(100, round((elapsed / required) * 100, 1)) if required > 0 else 0,
                    'status': 'building' if elapsed < required else 'ready'
                }
            else:
                adaptive_info['persistence_progress'] = {
                    'elapsed_seconds': None,
                    'required_seconds': required,
                    'remaining_seconds': None,
                    'percent': None,
                    'status': 'waiting'
                }
            
            # Market conditions affecting thresholds
            if hasattr(strategy, 'market_regime'):
                adaptive_info['market_regime'] = strategy.market_regime
            
            # Add IV if available
            if snapshot.get('iv'):
                adaptive_info['iv'] = snapshot.get('iv')
                
        except Exception as e:
            logger.debug(f"Failed to add adaptive info for {option_type}: {e}")

        # 🎯 UNIFIED GREEKS ENRICHMENT - Multi-exchange support
        # Priority: 1) Angel API (if MCX), 2) Local calculation (Black/Black-Scholes)
        try:
            strike = getattr(self, 'atm_strike', None)
            expiry = getattr(self, 'expiry', None)
            exchange = getattr(self, 'exchange', 'MCX')
            underlying = getattr(self, '_current_underlying_price', None)
            
            if strike and expiry:
                greeks_data = None
                
                # Try Angel API first (for MCX)
                if exchange == 'MCX':
                    try:
                        angel_api = get_angel_greeks_api()
                        greeks_data = angel_api.get_greeks_for_crudeoil(
                            strike=strike,
                            option_type=option_type,
                            expiry_date=expiry
                        )
                        if greeks_data:
                            greeks_data['source'] = 'ANGEL_API'
                            logger.debug(f"Angel Greeks for {option_type} {strike}: {greeks_data}")
                    except Exception as api_err:
                        logger.debug(f"Angel API fallback: {api_err}")
                
                # Fallback: Local calculation using unified GreeksEngine
                if not greeks_data and underlying:
                    try:
                        from src.utils.option_chain_greeks import get_greeks_engine
                        engine = get_greeks_engine()
                        
                        # Get current option LTP from strategy data
                        ltp = None
                        if option_type == 'CE' and not strategy.data.empty:
                            ltp = strategy.data['ltp'].iloc[-1] if 'ltp' in strategy.data.columns else strategy.data['close'].iloc[-1]
                        elif option_type == 'PE' and not strategy.data.empty:
                            ltp = strategy.data['ltp'].iloc[-1] if 'ltp' in strategy.data.columns else strategy.data['close'].iloc[-1]
                        
                        if ltp and ltp > 0:
                            # Calculate time to expiry
                            now = datetime.now()
                            if isinstance(expiry, str):
                                exp_dt = datetime.strptime(expiry, '%Y-%m-%d') if '-' in expiry else datetime.strptime(expiry, '%d%b%Y')
                            else:
                                exp_dt = datetime.combine(expiry, datetime.min.time()) if hasattr(expiry, 'year') else now
                            T = max((exp_dt - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
                            
                            result = engine.calculate(
                                instrument=getattr(self, 'instrument_name', 'UNKNOWN'),
                                exchange=exchange,
                                underlying_price=underlying,
                                strike=strike,
                                time_to_expiry=T,
                                option_price=ltp,
                                opt_type=option_type
                            )
                            if result:
                                greeks_data = {
                                    'delta': result['delta'],
                                    'gamma': result['gamma'],
                                    'theta': result['theta'],
                                    'vega': result['vega'],
                                    'iv': result['iv'],
                                    'source': f"LOCAL_{result['model']}"
                                }
                                logger.debug(f"Local Greeks for {option_type} {strike}: IV={result['iv']:.1f}% δ={result['delta']:.3f}")
                    except Exception as local_err:
                        logger.debug(f"Local Greeks fallback failed: {local_err}")
                
                if greeks_data:
                    snapshot['greeks'] = greeks_data
                else:
                    logger.debug(f"No Greeks data available for {option_type} {strike}")
                    
        except Exception as e:
            logger.debug(f"Failed to fetch Greeks for {option_type}: {e}")

        history_bucket = self.signal_event_history.get(option_type)
        if history_bucket is None:
            history_bucket = deque(maxlen=200)
            self.signal_event_history[option_type] = history_bucket

        global_status = self._get_global_trade_status()

        monitor_event = None
        try:
            signal_monitor.update_global_trade_status(global_status)
        except Exception:
            pass

        # Flatten accidental {'metadata': {...}} wrappers from older call sites
        meta_extra = extra or {}
        if (
            isinstance(meta_extra, dict)
            and set(meta_extra.keys()) == {'metadata'}
            and isinstance(meta_extra.get('metadata'), dict)
        ):
            meta_extra = meta_extra['metadata']

        try:
            monitor_event = signal_monitor.record_snapshot(
                option_type,
                snapshot,
                final_signal=final_signal,
                blocked_reason=blocked_reason,
                metadata=meta_extra or None,
            ) if signal_monitor else None
        except Exception as exc:
            logger.debug(f"Signal monitor record failed: {exc}")

        if monitor_event:
            event = monitor_event
        else:
            event = {
                'type': option_type,
                'snapshot': snapshot,
                'final_signal': final_signal,
                'blocked_reason': blocked_reason,
                'emitted_at': _now_ist().isoformat(),
                'metadata': dict(meta_extra) if meta_extra else {},
            }
            if global_status:
                event['global_trade'] = global_status
                event['metadata']['global_trade'] = global_status

        sequence = snapshot.get('sequence')
        if sequence is not None:
            try:
                for existing in list(history_bucket):
                    existing_sequence = existing.get('snapshot', {}).get('sequence')
                    if existing_sequence == sequence:
                        history_bucket.remove(existing)
                        break
            except Exception as exc:
                logger.debug(f"Failed to deduplicate signal history: {exc}")

        history_bucket.appendleft(event)

        if option_type == 'CE':
            self.latest_snapshot_ce = snapshot
        else:
            self.latest_snapshot_pe = snapshot

        self._last_emitted_snapshot_key[option_type] = (sequence, final_signal, blocked_reason)

        # 🔮 ML OBSERVER: Write snapshot to Redis for ML prediction
        try:
            redis_client = None
            if self.redis_tick_manager:
                # HybridTickManager -> redis_buffer -> redis_client
                if hasattr(self.redis_tick_manager, 'redis_buffer') and hasattr(self.redis_tick_manager.redis_buffer, 'redis_client'):
                    redis_client = self.redis_tick_manager.redis_buffer.redis_client
                elif hasattr(self.redis_tick_manager, 'redis_client'):
                    redis_client = self.redis_tick_manager.redis_client
            
            if redis_client:
                import json
                redis_key = f'signal_snapshot:{option_type}'
                redis_client.set(redis_key, json.dumps(event), ex=300)  # 5 min TTL
        except Exception as redis_err:
            logger.debug(f"Redis signal snapshot write failed: {redis_err}")

        if sio:
            try:
                sio.start_background_task(sio.emit, 'signal_snapshot', event)
            except Exception as exc:
                logger.debug(f"Socket emit for signal snapshot failed: {exc}")

    def get_signal_monitor_snapshot(self, limit: int = 60) -> dict:
        """Return aggregated signal history for CE/PE along with global status."""
        try:
            if signal_monitor:
                return signal_monitor.to_payload(limit)
        except Exception as exc:
            logger.debug(f"Signal monitor payload fallback: {exc}")

        limit = max(1, min(int(limit or 60), 200))

        def build_payload(option_type: str):
            bucket = self.signal_event_history.get(option_type, deque())
            items = list(islice(bucket, 0, limit))
            latest = items[0] if items else None
            return {
                'latest': latest,
                'history': items
            }

        return {
            'ce': build_payload('CE'),
            'pe': build_payload('PE'),
            'global': self._get_global_trade_status(),
            'timestamp': _now_ist().isoformat()
        }

    # === END helper methods ===

    def _start_tick_buffer_saver(self):
        """Legacy periodic CSV saver - disabled when using Redis tick buffer"""
        if self.redis_tick_manager:
            logger.info("📊 Redis tick buffer active - periodic CSV saving disabled for performance")
            return
        
        def periodic_save():
            while True:
                time.sleep(60)
                self._save_tick_buffer()
        t = threading.Thread(target=periodic_save, daemon=True)
        t.start()
        logger.info("📄 Fallback: Started periodic CSV tick buffer saver")

    def login(self, force: bool = False):
        """Login to SmartAPI (single-session policy).

        Angel allows ONE active session per API key + client code: every generateSession()
        invalidates the previous session, and the WebSocket opened on it. So we only log in
        when there is no session for today, or when a forced re-login is needed (e.g. the
        feed kept failing after reconnects). Reconnects reuse the existing session.
        """
        today = datetime.now().date()
        if (not force
                and getattr(self, 'smartapi', None) is not None
                and getattr(self, 'jwt_token', None)
                and getattr(self, '_session_day', None) == today):
            logger.info("♻️ Reusing existing SmartAPI session (no new login - avoids invalidating feed/REST)")
            return True

        try:
            # Reuse the SmartConnect object (the Broker holds a reference to it) so a forced
            # re-login updates REST and feed tokens together.
            if getattr(self, 'smartapi', None) is None:
                self.smartapi = SmartConnect(api_key=self.api_key)
                from src.brokers.angel_client import apply_real_client_address
                apply_real_client_address(self.smartapi)
            totp = pyotp.TOTP(self.totp_secret)
            session = self.smartapi.generateSession(self.client_code, self.password, totp.now())

            if not session or not session.get('data'):
                raise Exception("Failed to generate session")

            self.feed_token = session['data']['feedToken']
            self.jwt_token = session['data']['jwtToken']
            
            # SmartConnect.generateSession() already sets self.access_token to the raw JWT
            # and returns "Bearer <raw>" in session['data']['jwtToken']. Passing "Bearer ..."
            # to setAccessToken() causes SmartConnect to send "Authorization: Bearer Bearer ..."
            # which fails every REST call with AG8001 Invalid Token.
            raw_jwt = self.jwt_token[7:].strip() if isinstance(self.jwt_token, str) and self.jwt_token.lower().startswith('bearer ') else self.jwt_token
            self.smartapi.setAccessToken(raw_jwt)
            self.smartapi.setFeedToken(self.feed_token)
            
            # Set tokens on SmartAPI instance for WebSocket usage
            self.smartapi.feedToken = self.feed_token
            self.smartapi.jwtToken = self.jwt_token
            self.smartapi.client_code = self.client_code
            
            # Store in app context for broker access
            target_app = getattr(self, 'app', None) or app
            if target_app is not None:
                target_app.feed_token = self.feed_token
                target_app.jwt_token = self.jwt_token
            
            # 🎯 Setup Angel Greeks API with session token
            try:
                angel_api = get_angel_greeks_api()
                angel_api.set_session_tokens(self.jwt_token)
                logger.info("✅ Angel Greeks API configured with JWT token")
            except Exception as e:
                logger.warning(f"⚠️ Failed to setup Angel Greeks API: {e}")
            
            # Initialise broker wrapper for LIVE TRADING (no dry run)
            # Pass Socket.IO instance so broker can push fill updates to UI.
            target_sio = getattr(self, 'sio', None) or sio
            self.broker = Broker(self.smartapi, sio=target_sio)  # LIVE MODE
            # Keep ws + app tokens synchronized whenever Broker refreshes an expired session
            def _sync_refreshed_tokens(jwt_tok, feed_tok, _refresh_tok=None):
                if jwt_tok:
                    self.jwt_token = jwt_tok
                    if target_app is not None:
                        target_app.jwt_token = jwt_tok
                if feed_tok:
                    self.feed_token = feed_tok
                    if target_app is not None:
                        target_app.feed_token = feed_tok
            self.broker.register_token_refresh_callback(_sync_refreshed_tokens)
            # Expose to FastAPI routes
            if target_app is not None:
                target_app.broker = self.broker
            logger.info("Successfully logged in to SmartAPI")
            self._session_day = datetime.now().date()
            
            # Initialize positions and funds from broker (one-time API calls for hybrid tracking)
            # 🛡️ Add delay between calls to avoid Angel Broking rate limits
            try:
                self.broker.initialize_positions()
                time.sleep(0.5)  # 500ms delay to avoid rate limiting
                self.broker.initialize_funds()
                logger.info("✅ Broker positions and funds initialized")

                # 🔄 Event-driven startup/session position reconciliation:
                # Runs right after broker login succeeds (regardless of how long user waited on Welcome page)
                if getattr(self, 'live_engine', None) and getattr(self.live_engine, 'global_trader', None):
                    synced = self.live_engine.global_trader.sync_with_broker(self.broker)
                    if synced:
                        logger.info("✅ SESSION START: Broker position reconciled into GlobalTrader, LiveEngine & Strategy")
                    else:
                        logger.info("✅ SESSION START: Broker position reconciliation complete - no open positions")
            except Exception as e:
                logger.warning(f"⚠️ Failed to initialize/reconcile broker data: {e}")
            
            # Note: Historical data bootstrap will be called after token resolution
            
            return True

        except Exception as e:
            logger.error(f"Login error: {str(e)}")
            return False

    def on_data(self, ws, message):
        global sio  # Declare once at the beginning of the function
        
        # Dead session (instrument switch / stop) — ignore zombie connect-loop ticks
        if not getattr(self, '_session_alive', True):
            return
        
        # 🔍 DIAGNOSTIC: Log every incoming message to detect if ticks are arriving
        if not hasattr(self, '_tick_count'):
            self._tick_count = 0
            self._last_tick_log = time.time()
        
        self._tick_count += 1
        
        # Update streaming metrics for ML Insights page (throttled)
        try:
            from src.api.routes_analytics import update_streaming_metrics
            update_streaming_metrics(tick=True)
        except Exception:
            pass
        
        # Log tick count every 10 seconds with token breakdown
        if time.time() - self._last_tick_log >= 10:
            # Track token distribution
            if not hasattr(self, '_token_counts'):
                self._token_counts = {}
            token = str(message.get('token', 'unknown'))
            self._token_counts[token] = self._token_counts.get(token, 0) + 1
            
            # Log summary
            token_summary = ', '.join([f"{t}:{c}" for t, c in sorted(self._token_counts.items(), key=lambda x: -x[1])[:5]])
            tick_rate = self._tick_count / 10.0  # ticks per second
            logger.info(f"📊 Received {self._tick_count} ticks in last 10 seconds ({tick_rate:.1f}/s) | Tokens: {token_summary}")
            
            # 📊 Record tick rate to Prometheus
            self._record_tick_rate_metrics(tick_rate)
            
            self._tick_count = 0
            self._token_counts = {}
            self._last_tick_log = time.time()
        else:
            # Track token counts between logs
            if not hasattr(self, '_token_counts'):
                self._token_counts = {}
            token = str(message.get('token', 'unknown'))
            self._token_counts[token] = self._token_counts.get(token, 0) + 1
        
        try:
            # Skip logging raw tick data to reduce noise, only log important events
            # logger.info(f"📈 Tick: {message}")
            
            # Daily reset for counters
            self._ensure_daily_reset()
            
            if not isinstance(message, dict):
                logger.warning(f"Received non-dict message: {type(message)}")
                return
            
            # 🎯 TWO-PHASE: Check if this is Phase 1 tick for ATM calculation
            if getattr(self, '_phase', 2) == 1 and self.symbol_manager:
                token = str(message.get('token', ''))
                if token == getattr(self, '_phase1_token', ''):
                    try:
                        # Get LTP from tick
                        raw_ltp = float(message.get('last_traded_price', 0))
                        # Angel WebSocket ALWAYS sends prices × 100, so divide by 100
                        # This is different from price_divisor in config (which is for Redis/storage)
                        live_price = raw_ltp / 100.0
                        
                        if live_price > 0:
                            logger.info(f"🎯 PHASE 1 TICK RECEIVED: {self.instrument_name} = ₹{live_price:.2f} (raw: {raw_ltp})")
                            
                            # Finalize symbol manager with live price
                            self.symbol_manager.finalize_with_live_price(live_price)
                            
                            # Update local state
                            prev_ce = str((getattr(self, 'ce_info', None) or {}).get('token') or '')
                            prev_pe = str((getattr(self, 'pe_info', None) or {}).get('token') or '')
                            self.ce_info = dict(self.symbol_manager.get_ce_info())
                            self.pe_info = dict(self.symbol_manager.get_pe_info())
                            opts_exchange = getattr(self.symbol_manager, 'options_exchange', None) if getattr(self.symbol_manager, 'use_index_spot', False) else self.exchange
                            self.ce_info.setdefault('exchange', opts_exchange or self.exchange)
                            self.pe_info.setdefault('exchange', opts_exchange or self.exchange)
                            self.atm_strike = self.symbol_manager.atm_strike
                            self.expiry = self.symbol_manager.expiry
                            new_ce = str(self.ce_info.get('token') or '')
                            new_pe = str(self.pe_info.get('token') or '')
                            # ATM roll / first ATM: drop CE/PE chart buckets so old strike premiums
                            # (₹80) never paint onto new ATM (₹38) as a vertical spike.
                            if (prev_ce and new_ce and prev_ce != new_ce) or (
                                prev_pe and new_pe and prev_pe != new_pe
                            ):
                                try:
                                    import mcx as mcx_mod
                                    mcx_mod._clear_stream_ohlc_caches(
                                        reason=f"atm_roll:{prev_ce}->{new_ce}"
                                    )
                                except Exception as clr_err:
                                    logger.warning(f"ATM roll OHLC clear failed: {clr_err}")
                            
                            logger.info(f"✅ PHASE 2 READY:")
                            logger.info(f"   ATM: {self.atm_strike}")
                            logger.info(f"   CE: {self.ce_info.get('symbol')} ({self.ce_info.get('token')})")
                            logger.info(f"   PE: {self.pe_info.get('symbol')} ({self.pe_info.get('token')})")
                            
                            # Subscribe to Phase 2 tokens (options)
                            self._subscribe_phase2()
                            
                            # Mark Phase 2 complete
                            self._phase = 2
                            
                            # 🚀 Re-initialize FastTickProcessor with new tokens
                            self._init_fast_tick_processor()
                            
                    except Exception as e:
                        logger.error(f"❌ Phase 2 finalization failed: {e}")
                        logger.error(traceback.format_exc())
                    return  # Don't process this tick further until Phase 2 is ready
            
            token = str(message.get('token', ''))
            
            # Check if token is in active trading tokens OR option chain tokens
            is_trading_token = token in self.tokens
            is_option_chain_token = hasattr(self, '_option_chain_tokens') and token in self._option_chain_tokens
            
            if not token or (not is_trading_token and not is_option_chain_token):
                # 🔍 DIAGNOSTIC: Log first 3 mismatches to help debug token issues
                if not hasattr(self, '_mismatch_logged'):
                    self._mismatch_logged = 0
                if self._mismatch_logged < 3:
                    logger.warning(f"🔍 TOKEN MISMATCH: Received token={token}, Expected tokens={self.tokens}")
                    self._mismatch_logged += 1
                return
            
            # Option-chain-only tokens: update ONLY Redis `latest_ticks` with their REAL symbol
            # and return immediately BEFORE FastTickProcessor / RedisTickBuffer / strategy / OHLC.
            if is_option_chain_token and not is_trading_token:
                try:
                    oc_ltp = float(message.get('last_traded_price', 0)) / 100
                    oc_vol = int(message.get('volume_trade_for_the_day', 0))
                    oc_oi = int(message.get('open_interest', 0))
                    oc_meta = getattr(self, '_option_chain_meta', {}).get(token, {})
                    oc_symbol = oc_meta.get('symbol') or f"{getattr(self, 'instrument_name', 'UNKNOWN')}_{token}"
                    oc_type = oc_meta.get('option_type') or 'UNKNOWN'
                    oc_tick = {
                        'symbol': oc_symbol,
                        'instrument_name': getattr(self, 'instrument_name', 'CRUDEOIL'),
                        'token': token,
                        'type': oc_type,
                        'strike': oc_meta.get('strike'),
                        'last_traded_price': int(oc_ltp * 100),
                        'price': oc_ltp,
                        'volume': oc_vol,
                        'volume_trade_for_the_day': oc_vol,
                        'oi': oc_oi,
                        'open_interest': oc_oi,
                        'open_interest_change_percentage': message.get('open_interest_change_percentage', 0),
                        'open_price_of_the_day': int(float(message.get('open_price_of_the_day', 0))),
                        'high_price_of_the_day': int(float(message.get('high_price_of_the_day', 0))),
                        'low_price_of_the_day': int(float(message.get('low_price_of_the_day', 0))),
                        'exchange_timestamp': int(message.get('exchange_timestamp', int(time.time() * 1000))),
                        'received_at': time.time(),
                    }
                    r_cli = self._get_tick_redis_client()
                    if r_cli:
                        r_cli.hset('latest_ticks', str(token), json.dumps(oc_tick))
                except Exception as oc_err:
                    logger.debug(f"Option chain tick store error for {token}: {oc_err}")
                return
            
            # ═══════════════════════════════════════════════════════════════
            # 🚀 FAST TICK PROCESSOR - Ultra-low latency path (TRADING TOKENS ONLY)
            # ═══════════════════════════════════════════════════════════════
            if self.fast_tick_processor:
                if self.fast_tick_processor.process_tick(message):
                    # HOT PATH processed - update diagnostics
                    self.ticks_received += 1
                    self.last_tick_ts = time.time()
                    
                    tick_type = self.token_type_map.get(token, 'UNKNOWN')
                    self.last_tick_type = tick_type
                    
                    should_update = (tick_type == self._underlying_source) if self._underlying_source else (tick_type in ('FUT', 'SPOT'))
                    if should_update:
                        self._current_underlying_price = self.fast_tick_processor.get_fut_price()
            
            is_option_chain_only = False
                
            try:
                ltp = float(message.get('last_traded_price', 0)) / 100
                volume = int(message.get('volume_trade_for_the_day', 0))
                oi = int(message.get('open_interest', 0))
            except (ValueError, TypeError) as e:
                logger.warning(f"Error parsing tick data for token {token}: {e}")
                return
                
            # Convert to IST
            try:
                ist = pytz.timezone('Asia/Kolkata')
                tick_time = pd.to_datetime(
                    message.get('exchange_timestamp', int(time.time()*1000)),
                    unit='ms'
                ).tz_localize('UTC').tz_convert(ist)
            except Exception as e:
                logger.warning(f"Error parsing timestamp for token {token}: {e}")
                tick_time = pd.Timestamp.now(tz='Asia/Kolkata')
                
            tick_type = self.token_type_map.get(token, "UNKNOWN")
            # Runtime diagnostics
            try:
                self.ticks_received += 1
                self.last_tick_ts = time.time()
                self.last_tick_type = tick_type
            except Exception:
                pass
            
            # NEW: Process through optimized handler
            try:
                # 🚀 DYNAMIC INSTRUMENT: Use instrument_name for multi-instrument support
                instr_name = getattr(self, 'instrument_name', 'CRUDEOIL')
                
                optimized_tick = {
                    'token': token,
                    'ltp': ltp,
                    'volume': volume,
                    'oi': oi,
                    'type': tick_type,
                    'contract_type': tick_type,  # Ensure QuestDB rows are tagged for OHLC queries
                    'timestamp': tick_time,
                    'open': float(message.get('open_price_of_the_day', 0)) / 100,
                    'high': float(message.get('high_price_of_the_day', 0)) / 100,
                    'low': float(message.get('low_price_of_the_day', 0)) / 100,
                    'symbol': instr_name,  # Dynamic instrument name
                    'instrument_name': instr_name  # For optimized_websocket.py
                }
                
                # 🚀 PRIORITY: Process through Redis tick buffer FIRST for high-performance storage
                if self.redis_tick_manager:
                    try:
                        # 🔧 FIX: Use actual symbol from ce_info/pe_info, not placeholder
                        actual_symbol = None
                        if tick_type == 'CE' and self.ce_info:
                            actual_symbol = self.ce_info.get('symbol')
                        elif tick_type == 'PE' and self.pe_info:
                            actual_symbol = self.pe_info.get('symbol')
                        # Fallback to placeholder only if info not available
                        if not actual_symbol:
                            actual_symbol = f"{instr_name}_{tick_type}"
                        
                        # Format tick data for Redis processing (matching strategy expected format)
                        # 🔧 FIX: Add received_at for staleness check (server time when tick arrived)
                        # exchange_timestamp can be stale from Angel One, but received_at is always fresh
                        received_at = time.time()  # Server time when we received this tick
                        
                        redis_tick = {
                            'symbol': actual_symbol,
                            'instrument_name': instr_name,  # Include for downstream processing
                            'last_traded_price': int(ltp * 100),  # Strategy expects price * 100
                            'price': ltp,  # Keep both formats for compatibility
                            'volume': volume,
                            'volume_trade_for_the_day': volume,
                            'oi': oi,
                            'open_interest': oi,
                            'open_interest_change_percentage': message.get('open_interest_change_percentage', 0),
                            'timestamp': tick_time.timestamp(),
                            'exchange_timestamp': int(tick_time.timestamp() * 1000),  # ms
                            'received_at': received_at,  # 🔧 Server time for staleness check
                            'open_price_of_the_day': int(float(message.get('open_price_of_the_day', 0))),
                            'high_price_of_the_day': int(float(message.get('high_price_of_the_day', 0))),
                            'low_price_of_the_day': int(float(message.get('low_price_of_the_day', 0))),
                            'open': float(message.get('open_price_of_the_day', 0)) / 100,
                            'high': float(message.get('high_price_of_the_day', 0)) / 100,
                            'low': float(message.get('low_price_of_the_day', 0)) / 100,
                            'token': token,
                            'type': tick_type,
                            # Add missing fields for strategy compatibility
                            'total_buy_quantity': message.get('total_buy_quantity', 0),
                            'total_sell_quantity': message.get('total_sell_quantity', 0),
                            'best_5_buy_data': message.get('best_5_buy_data', [{'price': int(ltp * 100), 'quantity': 0}]),
                            'best_5_sell_data': message.get('best_5_sell_data', [{'price': int(ltp * 100), 'quantity': 0}])
                        }
                        
                        # Store in Redis with microsecond latency (strategy runs once below in on_data)
                        self.redis_tick_manager.process_tick(redis_tick)
                            
                    except Exception as redis_error:
                        logger.warning(f"Redis tick processing error: {redis_error}")
                
                # Process through optimized system (after Redis to prevent QuestDB errors from blocking Redis)
                try:
                    if hasattr(self, 'optimized_handler'):
                        self.optimized_handler.process_market_data(optimized_tick)
                except Exception as opt_error:
                    logger.warning(f"Optimized handler processing error: {opt_error}")
                
                # 🚀 PERFORMANCE: Queue for async batch processing instead of blocking write
                try:
                    if hasattr(self, 'data_manager') and hasattr(self, 'questdb_batch_queue'):
                        self.questdb_batch_queue.append(optimized_tick)
                except Exception as queue_error:
                    logger.debug(f"QuestDB queue error: {queue_error}")

                try:
                    self._maybe_persist_strategy_candles()
                except Exception:
                    pass
                    
            except Exception as e:
                logger.error(f"Critical error in tick processing for {tick_type}: {e}")
            
            # 🚀 PERFORMANCE: Queue SocketIO emits for batch processing
            # (raw market_data has no frontend listener; opt in with EMIT_RAW_TICK_EVENTS=1)
            try:
                if os.getenv('EMIT_RAW_TICK_EVENTS', '0') != '1':
                    pass
                elif hasattr(self, 'socketio_batch_queue'):
                    self.socketio_batch_queue.append({
                        'event': 'market_data',
                        'data': {
                            'type': tick_type,
                            'ltp': ltp,
                            'volume': volume,
                            'oi': oi,
                            'timestamp': tick_time.isoformat()
                        }
                    })
                else:
                    # Fallback to direct emit
                    safe_emit_from_thread(sio, 'market_data', {
                        'type': tick_type,
                        'ltp': ltp,
                        'volume': volume,
                        'oi': oi,
                        'timestamp': tick_time.isoformat()
                    })
                # Interval-accurate OHLC streaming: emit only closed buckets
                try:
                    update_ohlc_fn = CrudeATMWebSocket._update_stream_ohlc
                    if update_ohlc_fn:
                        closed = update_ohlc_fn(tick_type, ltp, volume, tick_time, oi)  # 📊 Pass OI
                        if closed:
                            logger.info(f"📊 Emitting ohlc_update: {closed.get('type')} interval={closed.get('interval')}")
                            safe_emit_from_thread(sio, 'ohlc_update', closed)
                except Exception as e:
                    logger.debug(f"ohlc_update emit skipped: {e}")
                # Update futures direction gate from live ticks
                try:
                    # CONFIG-DRIVEN: Check if this tick type should update underlying
                    should_update_underlying = False
                    if self._underlying_source:
                        should_update_underlying = (tick_type == self._underlying_source)
                    else:
                        should_update_underlying = tick_type in ('FUT', 'SPOT')
                    
                    if should_update_underlying:
                        # 🔧 DYNAMIC: Store underlying price for CE/PE strategy signal generation
                        self._current_underlying_price = ltp
                        
                        # 🚀 TICK HEARTBEAT: Emit on every FUT tick so frontend "Last tick" stays fresh
                        safe_emit_from_thread(sio, 'tick_heartbeat', {
                            'timestamp': tick_time.isoformat(),
                            'ltp': ltp,
                            'type': tick_type
                        })
                        
                        process_gate_fn = CrudeATMWebSocket._process_fut_tick_for_gate
                        if process_gate_fn:
                            process_gate_fn(ltp, volume, tick_time)
                        try:
                            if signal_monitor:
                                signal_monitor.update_underlying(ltp, tick_time.to_pydatetime())
                        except Exception:
                            pass
                        # Optionally broadcast gate state for debugging/monitoring
                        gate_meta = CrudeATMWebSocket._gate_meta
                        if gate_meta:
                            safe_emit_from_thread(sio, 'direction_gate', {
                                'direction': gate_meta.get('direction'),
                                'ema5_1m': gate_meta.get('ema5_1m'),
                                'ema21_1m': gate_meta.get('ema21_1m'),
                                'ema5_5m': gate_meta.get('ema5_5m'),
                                'ema21_5m': gate_meta.get('ema21_5m'),
                                'vwap_dist': gate_meta.get('vwap_dist'),
                                'atr_pct': gate_meta.get('atr_pct'),
                                'last_close': gate_meta.get('last_close'),
                                'timestamp': tick_time.isoformat()
                            })
                except Exception as e:
                    logger.debug(f"Direction gate update skipped: {e}")
            except Exception as e:
                logger.warning(f"Error emitting SocketIO data: {e}")
            
            # Legacy tick buffer (only as fallback when Redis is not available)
            if not self.redis_tick_manager:
                try:
                    with self.lock:
                        if len(self.tick_buffer) > 1000:
                            self.tick_buffer = self.tick_buffer[-1000:]
                        
                        self.tick_buffer.append({
                            'timestamp': tick_time,
                            'ltp': ltp,
                            'volume': volume,
                            'oi': oi,
                            'token': token,
                            'type': tick_type,
                            'open': float(message.get('open_price_of_the_day', 0)) / 100,
                            'high': float(message.get('high_price_of_the_day', 0)) / 100,
                            'low': float(message.get('low_price_of_the_day', 0)) / 100,
                        })
                except Exception as e:
                    logger.warning(f"Error updating fallback tick buffer: {e}")
            else:
                # Redis is available - minimal legacy buffer for compatibility
                with self.lock:
                    # Keep only last 10 ticks for minimal compatibility
                    if len(self.tick_buffer) > 10:
                        self.tick_buffer = self.tick_buffer[-10:]

            # Update strategy data with error handling
            # Skip strategy processing for option chain only tokens (they're just for Performance page)
            if is_option_chain_only:
                return  # Tick already stored in Redis above, no strategy processing needed
            
            try:
                if tick_type == "CE":
                    # Strict token match: never evaluate a non-ATM CE token inside strategy_ce
                    expected_ce_token = str(self.ce_info.get('token')) if self.ce_info else None
                    if expected_ce_token and token != expected_ce_token:
                        logger.warning(f"🛑 Ignoring mismatched CE token {token} (expected ATM {expected_ce_token})")
                        return
                    # Enhance message with proper timestamp for strategy compatibility
                    enhanced_message = message.copy()
                    enhanced_message['timestamp'] = tick_time
                    enhanced_message['exchange_timestamp'] = int(tick_time.timestamp() * 1000)
                    
                    # 🏗️ CONCRETE SYMBOL - NO FALLBACKS!
                    actual_symbol = self.ce_info['symbol']  # DIRECT ACCESS - NO .get()!
                    if actual_symbol.endswith('_CE') or actual_symbol.endswith('_PE'):
                        logger.error(f"💥 CONCRETE FAILURE: Synthetic symbol detected: {actual_symbol}")
                        raise ValueError("SOLID FOUNDATION BROKEN - SYNTHETIC SYMBOL FOUND!")
                    enhanced_message['symbol'] = actual_symbol
                    
                    self.strategy_ce.update_data(enhanced_message)
                    current_price = float(message.get('last_traded_price', 0)) / 100

                    try:
                        if signal_monitor:
                            signal_monitor.update_option_price('CE', current_price, tick_time.to_pydatetime())
                    except Exception:
                        pass
                    
                    # Generate raw signal then apply direction gate
                    # 🔧 DYNAMIC: Pass underlying price (futures for MCX, index for NSE)
                    # Fallback to spot_price if _current_underlying_price not yet set
                    underlying_for_signal = self._current_underlying_price or self.spot_price
                    self._reconcile_stale_open_trade_state()
                    self.latest_signal_ce = self.strategy_ce.generate_signals(
                        enhanced_message, 
                        current_underlying_price=underlying_for_signal
                    )
                    try:
                        if signal_monitor:
                            monitor_signal = self.latest_signal_ce if self.latest_signal_ce else None
                            self._publish_signal_snapshot(
                                'CE', final_signal=monitor_signal, live_ltp=current_price
                            )
                    except Exception as snap_err:
                        logger.debug(f"Signal monitor snapshot failed for CE: {snap_err}")
                    
                    # 🚀 EMIT ALL STRATEGY SIGNALS TO WEBSOCKET (CONTINUOUS MONITORING)
                    try:
                        if sio and self.latest_signal_ce:
                            # 🏗️ CONCRETE SYMBOL - NO FALLBACKS!
                            symbol = self.ce_info['symbol']  # DIRECT ACCESS!
                            
                            # 🔊 Signal being emitted
                            logger.info(f"📡 EMITTING CE SIGNAL: {self.latest_signal_ce} | {symbol} @ ₹{float(current_price):.2f}")
                            
                            safe_emit_from_thread(sio, 'strategy_signal', {
                                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%H:%M:%S'),
                                'signal': self.latest_signal_ce,
                                'option_type': 'CE',
                                'symbol': symbol,
                                'price': float(current_price),
                                'mode': 'ANALYSIS',
                                'status': 'GENERATED',
                                'message': f"📊 CE Analysis: {self.latest_signal_ce} @ ₹{float(current_price):.2f}"
                            })
                    except Exception as e:
                        logger.warning(f"Error emitting CE analysis signal: {e}")
                    
                    # 🚀 EMIT MARKET ANALYSIS UPDATE
                    try:
                        if sio and hasattr(self.strategy_ce, 'market_regime'):
                            # Calculate simple volatility from recent price movements
                            volatility = "NORMAL"
                            if not self.strategy_ce.data.empty and len(self.strategy_ce.data) > 5:
                                recent_prices = self.strategy_ce.data['close'].tail(5)
                                price_std = recent_prices.std()
                                avg_price = recent_prices.mean()
                                volatility_pct = (price_std / avg_price) * 100 if avg_price > 0 else 0
                                
                                if volatility_pct > 2:
                                    volatility = "HIGH"
                                elif volatility_pct > 1:
                                    volatility = "MEDIUM"
                                else:
                                    volatility = "LOW"
                            
                            safe_emit_from_thread(sio, 'market_update', {
                                'trend': self.strategy_ce.market_regime or 'ANALYZING',
                                'volatility': volatility,
                                'option_type': 'CE',
                                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%H:%M:%S')
                            })
                    except Exception as e:
                        logger.warning(f"Error emitting CE market analysis: {e}")
                    
                    # Only log when we get actual signals (not None)
                    if self.latest_signal_ce:
                        logger.info(f"📊 CE SIGNAL: {self.latest_signal_ce} at price ₹{current_price}")
                    
                    # Update price tracking for GlobalTradingManager
                    if hasattr(self, 'live_engine') and self.live_engine.global_trader.current_trade == 'CE':
                        self.live_engine.global_trader.update_current_price(current_price)
                    
                    # Handle trade state & limits - PASS CURRENT PRICE
                    self._handle_signal("CE", self.latest_signal_ce, current_price)
                    # Paper: PaperTrader owns SL/TP/trail; strategy only EOD + flip.
                    # Live: strategy owns full price exits.
                    _is_live = bool(getattr(self.live_engine, 'is_live_trading', False)) if getattr(self, 'live_engine', None) else False
                    exit_sig = self.strategy_ce.check_exit_conditions(
                        opposite_strategy=self.strategy_pe,
                        include_price_exits=_is_live,
                    )
                    if exit_sig:
                        exit_ok = self._handle_signal("CE", exit_sig, current_price)
                        if exit_ok and exit_sig == 'EXIT_AND_FLIP' and getattr(self.strategy_ce, 'pending_flip_direction', None):
                            self._execute_reversal_flip_entry("CE", self.strategy_ce.pending_flip_direction)
                    if not self.strategy_ce.data.empty:
                        last = self.strategy_ce.data.iloc[-1]
                        def _ind(col):
                            try:
                                v = last.get(col)
                                return float(v) if v is not None and not pd.isna(v) else None
                            except Exception:
                                return None
                        self.latest_indicators_ce = {
                            'fast_ema': _ind('fast_ema'),
                            'slow_ema': _ind('slow_ema'),
                            'sma_18': _ind('sma_18'),
                            'rsi': _ind('rsi'),
                            'vwap': _ind('vwap'),
                            'atr': _ind('atr'),
                            'macd': _ind('macd'),
                            'macd_signal': _ind('macd_signal'),
                            'market_regime': self.strategy_ce.market_regime if self.strategy_ce.market_regime else None,
                            # Live tick LTP — not candle-row ltp (that freezes Signals UI between bars)
                            'ltp': float(current_price) if current_price > 0 else (
                                float(last.get('ltp', 0)) if not pd.isna(last.get('ltp')) else self.latest_indicators_ce.get('ltp')
                            ),
                        }
                        # Emit strategy data
                        try:
                            safe_emit_from_thread(sio, 'strategy_update', {
                                'type': 'CE',
                                'instrument': getattr(self, 'instrument_name', None),
                                'indicators': self.latest_indicators_ce,
                                'signal': self.latest_signal_ce,
                                'ltp': self.latest_indicators_ce.get('ltp'),
                                'timestamp': tick_time.isoformat()  # 🔧 For lastTickTime update
                            })
                            
                            # 🔧 v10.3: Emit live position P&L update on every CE tick
                            self._emit_live_position_update('CE', self.latest_indicators_ce.get('ltp', 0))
                        except Exception as e:
                            logger.warning(f"Error emitting CE strategy data: {e}")
                            
                elif tick_type == "PE":
                    # Strict token match: never evaluate a non-ATM PE token inside strategy_pe
                    expected_pe_token = str(self.pe_info.get('token')) if self.pe_info else None
                    if expected_pe_token and token != expected_pe_token:
                        logger.warning(f"🛑 Ignoring mismatched PE token {token} (expected ATM {expected_pe_token})")
                        return
                    # Enhance message with proper timestamp for strategy compatibility
                    enhanced_message = message.copy()
                    enhanced_message['timestamp'] = tick_time
                    enhanced_message['exchange_timestamp'] = int(tick_time.timestamp() * 1000)
                    
                    # 🏗️ CONCRETE SYMBOL - NO FALLBACKS!
                    actual_symbol = self.pe_info['symbol']  # DIRECT ACCESS - NO .get()!
                    if actual_symbol.endswith('_CE') or actual_symbol.endswith('_PE'):
                        logger.error(f"💥 CONCRETE FAILURE: Synthetic symbol detected: {actual_symbol}")
                        raise ValueError("SOLID FOUNDATION BROKEN - SYNTHETIC SYMBOL FOUND!")
                    enhanced_message['symbol'] = actual_symbol
                    
                    self.strategy_pe.update_data(enhanced_message)
                    current_price = float(message.get('last_traded_price', 0)) / 100

                    try:
                        if signal_monitor:
                            signal_monitor.update_option_price('PE', current_price, tick_time.to_pydatetime())
                    except Exception:
                        pass
                    
                    # Generate raw signal then apply direction gate
                    # 🔧 DYNAMIC: Pass underlying price (futures for MCX, index for NSE)
                    # Fallback to spot_price if _current_underlying_price not yet set
                    underlying_for_signal = self._current_underlying_price or self.spot_price
                    self._reconcile_stale_open_trade_state()
                    self.latest_signal_pe = self.strategy_pe.generate_signals(
                        enhanced_message,
                        current_underlying_price=underlying_for_signal
                    )
                    try:
                        if signal_monitor:
                            monitor_signal = self.latest_signal_pe if self.latest_signal_pe else None
                            self._publish_signal_snapshot(
                                'PE', final_signal=monitor_signal, live_ltp=current_price
                            )
                    except Exception as snap_err:
                        logger.debug(f"Signal monitor snapshot failed for PE: {snap_err}")
                    
                    # 🚀 EMIT ALL STRATEGY SIGNALS TO WEBSOCKET (CONTINUOUS MONITORING)
                    try:
                        if sio and self.latest_signal_pe:
                            # 🏗️ CONCRETE SYMBOL - NO FALLBACKS!
                            symbol = self.pe_info['symbol']  # DIRECT ACCESS!
                            
                            # 🔊 Signal being emitted
                            logger.info(f"📡 EMITTING PE SIGNAL: {self.latest_signal_pe} | {symbol} @ ₹{float(current_price):.2f}")
                            
                            safe_emit_from_thread(sio, 'strategy_signal', {
                                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%H:%M:%S'),
                                'signal': self.latest_signal_pe,
                                'option_type': 'PE',
                                'symbol': symbol,
                                'price': float(current_price),
                                'mode': 'ANALYSIS',
                                'status': 'GENERATED',
                                'message': f"📊 PE Analysis: {self.latest_signal_pe} @ ₹{float(current_price):.2f}"
                            })
                    except Exception as e:
                        logger.warning(f"Error emitting PE analysis signal: {e}")
                    
                    # 🚀 EMIT MARKET ANALYSIS UPDATE FOR PE
                    try:
                        if sio and hasattr(self.strategy_pe, 'market_regime'):
                            # Calculate simple volatility from recent price movements
                            volatility = "NORMAL"
                            if not self.strategy_pe.data.empty and len(self.strategy_pe.data) > 5:
                                recent_prices = self.strategy_pe.data['close'].tail(5)
                                price_std = recent_prices.std()
                                avg_price = recent_prices.mean()
                                volatility_pct = (price_std / avg_price) * 100 if avg_price > 0 else 0
                                
                                if volatility_pct > 2:
                                    volatility = "HIGH"
                                elif volatility_pct > 1:
                                    volatility = "MEDIUM"
                                else:
                                    volatility = "LOW"
                            
                            safe_emit_from_thread(sio, 'market_update', {
                                'trend': self.strategy_pe.market_regime or 'ANALYZING',
                                'volatility': volatility,
                                'option_type': 'PE',
                                'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%H:%M:%S')
                            })
                    except Exception as e:
                        logger.warning(f"Error emitting PE market analysis: {e}")
                    
                    # Only log when we get actual signals (not None)
                    if self.latest_signal_pe:
                        logger.info(f"📊 PE SIGNAL: {self.latest_signal_pe} at price ₹{current_price}")
                    
                    # Update price tracking for GlobalTradingManager
                    if hasattr(self, 'live_engine') and self.live_engine.global_trader.current_trade == 'PE':
                        self.live_engine.global_trader.update_current_price(current_price)
                    
                    # Handle trade state & limits - PASS CURRENT PRICE
                    self._handle_signal("PE", self.latest_signal_pe, current_price)
                    # Paper: PaperTrader owns SL/TP/trail; strategy only EOD + flip.
                    _is_live = bool(getattr(self.live_engine, 'is_live_trading', False)) if getattr(self, 'live_engine', None) else False
                    exit_sig = self.strategy_pe.check_exit_conditions(
                        opposite_strategy=self.strategy_ce,
                        include_price_exits=_is_live,
                    )
                    if exit_sig:
                        exit_ok = self._handle_signal("PE", exit_sig, current_price)
                        if exit_ok and exit_sig == 'EXIT_AND_FLIP' and getattr(self.strategy_pe, 'pending_flip_direction', None):
                            self._execute_reversal_flip_entry("PE", self.strategy_pe.pending_flip_direction)
                    if not self.strategy_pe.data.empty:
                        last = self.strategy_pe.data.iloc[-1]
                        def _ind_pe(col):
                            try:
                                v = last.get(col)
                                return float(v) if v is not None and not pd.isna(v) else None
                            except Exception:
                                return None
                        self.latest_indicators_pe = {
                            'fast_ema': _ind_pe('fast_ema'),
                            'slow_ema': _ind_pe('slow_ema'),
                            'sma_18': _ind_pe('sma_18'),
                            'rsi': _ind_pe('rsi'),
                            'vwap': _ind_pe('vwap'),
                            'atr': _ind_pe('atr'),
                            'macd': _ind_pe('macd'),
                            'macd_signal': _ind_pe('macd_signal'),
                            'market_regime': self.strategy_pe.market_regime if self.strategy_pe.market_regime else None,
                            # Live tick LTP — not candle-row ltp (that freezes Signals UI between bars)
                            'ltp': float(current_price) if current_price > 0 else (
                                float(last.get('ltp', 0)) if not pd.isna(last.get('ltp')) else self.latest_indicators_pe.get('ltp')
                            ),
                        }
                        # Emit strategy data
                        try:
                            safe_emit_from_thread(sio, 'strategy_update', {
                                'type': 'PE',
                                'instrument': getattr(self, 'instrument_name', None),
                                'indicators': self.latest_indicators_pe,
                                'signal': self.latest_signal_pe,
                                'ltp': self.latest_indicators_pe.get('ltp'),
                                'timestamp': tick_time.isoformat()  # 🔧 For lastTickTime update
                            })
                            
                            # 🔧 v10.3: Emit live position P&L update on every PE tick
                            self._emit_live_position_update('PE', self.latest_indicators_pe.get('ltp', 0))
                        except Exception as e:
                            logger.warning(f"Error emitting PE strategy data: {e}")
                            
            except Exception as e:
                logger.warning(f"Error in strategy processing for {tick_type}: {e}")
            
            # 📊 Update paper trading positions with real market prices
            # ALWAYS pass exact symbols — never mark CRUDE with a NIFTY PE tick
            try:
                if not getattr(self, '_session_alive', True):
                    return
                update_positions_fn = CrudeATMWebSocket._update_paper_trade_positions
                if update_positions_fn:
                    ce_sym = (self.ce_info or {}).get('symbol') if tick_type == "CE" else None
                    pe_sym = (self.pe_info or {}).get('symbol') if tick_type == "PE" else None
                    update_positions_fn(
                        ce_price=ltp if tick_type == "CE" else None,
                        pe_price=ltp if tick_type == "PE" else None,
                        ce_symbol=ce_sym,
                        pe_symbol=pe_sym,
                    )
            except Exception as e:
                logger.warning(f"Error updating paper trade positions: {e}")

        except Exception as e:
            logger.error(f"Error processing tick: {str(e)}")
            logger.error(traceback.format_exc())

    def initialize_websocket(self):
        """Initialize and connect WebSocket with optimized handler"""
        global sio
        try:
            # Initialize optimized handler with SocketIO reference
            if hasattr(self, 'optimized_handler'):
                self.optimized_handler.socketio = sio
            
            self.websocket = SmartWebSocketV2(
                self.jwt_token,
                self.api_key,
                self.client_code,
                self.feed_token
            )

            def on_open(ws):
                logger.info("✅ WebSocket Connected")
                safe_emit_from_thread(sio, 'websocket_status', {'status': 'connected'})
                
                # 📊 Track connection start time (v9.2)
                self._ws_connection_start_time = time.time()
                
                # 🚀 Start batch workers for high-performance processing
                try:
                    self._start_batch_workers()
                except Exception as e:
                    logger.warning(f"⚠️ Failed to start batch workers: {e}")
                
                # Start Redis tick buffer cleanup worker
                if hasattr(self, 'redis_tick_manager') and self.redis_tick_manager:
                    try:
                        self.redis_tick_manager.start()
                        logger.info("🚀 Redis tick manager started (auto-flush enabled)")
                    except Exception as e:
                        logger.error(f"❌ Failed to start Redis tick manager: {e}")
                
                # mark diagnostics
                try:
                    self.ws_connected = True
                    self.ws_last_event = 'open'
                    # Update streaming metrics for ML Insights page
                    from src.api.routes_analytics import update_streaming_metrics
                    update_streaming_metrics(connected=True)
                except Exception:
                    pass
                subscription_success = self.subscribe()
                if not subscription_success:
                    logger.warning("⚠️ WebSocket connected but market data subscription failed - running in fallback mode")
                    safe_emit_from_thread(sio, 'websocket_status', {'status': 'fallback_mode', 'message': 'Market data unavailable'})
                else:
                    logger.info("✅ Market data subscription successful")
                    safe_emit_from_thread(sio, 'websocket_status', {'status': 'fully_operational'})
                    # Phase-1 may only have SPOT — refresh again after Phase-2 / OC
                    self._publish_streaming_subscription_metrics()

            def on_close(ws, *args, **kwargs):
                logger.info("🔌 WebSocket Closed")
                safe_emit_from_thread(sio, 'websocket_status', {'status': 'disconnected'})
                # mark diagnostics
                try:
                    self.ws_connected = False
                    self.ws_last_event = 'close'
                    # Update streaming metrics for ML Insights page
                    from src.api.routes_analytics import update_streaming_metrics
                    update_streaming_metrics(connected=False)
                except Exception:
                    pass

            def on_error(ws, error=None, *args, **kwargs):
                # websocket-client may pass extra close/error args after the message
                if error is None and args:
                    error = args[0]
                error_str = str(error).lower() if error is not None else ''
                # Library close-signature noise is not an Angel feed failure
                if 'takes 2 positional arguments but 4 were given' in error_str and '_on_close' in error_str:
                    logger.debug(f"Ignoring SmartAPI on_close signature noise: {error}")
                    return
                try:
                    from src.core.angel_ws_noise import is_angel_waf_handshake_reject
                    if is_angel_waf_handshake_reject(error):
                        logger.error(
                            "❌ Angel market WS WAF rejected handshake "
                            "(smartapisocket.angelone.in). Not a Socket.IO fault. "
                            "If ticks stop, use VPS static IP 5.223.57.161 or whitelist "
                            "this PC IP in Angel SmartAPI app."
                        )
                        safe_emit_from_thread(sio, 'websocket_status', {
                            'status': 'error',
                            'message': 'Angel WAF rejected market WS handshake',
                        })
                        try:
                            self.ws_connected = False
                            self.ws_last_event = 'error'
                        except Exception:
                            pass
                        return
                except Exception:
                    pass
                logger.error(f"WebSocket error: {error}")
                
                # 🚫 Detect rate limit (429) errors
                is_rate_limited = (
                    '429' in error_str
                    or 'rate' in error_str
                    or 'limit exceeded' in error_str
                    or 'connection limit' in error_str
                )
                
                if is_rate_limited:
                    logger.error("🚫 RATE LIMIT DETECTED - Angel One connection limit exceeded!")
                    safe_emit_from_thread(sio, 'websocket_status', {
                        'status': 'rate_limited',
                        'message': 'Angel One connection limit exceeded. Backing off...'
                    })
                    # Trigger reconnect with rate limit backoff
                    threading.Thread(
                        target=self._trigger_reconnect,
                        args=(True,),  # is_rate_limited=True
                        daemon=True,
                        name="WS-RateLimit-Reconnect"
                    ).start()
                else:
                    safe_emit_from_thread(sio, 'websocket_status', {'status': 'error', 'message': str(error)})
                
                # mark diagnostics
                try:
                    self.ws_connected = False
                    self.ws_last_event = 'error'
                except Exception:
                    pass

            self.websocket.on_open = on_open
            self.websocket.on_data = self.on_data  # Use the class method
            self.websocket.on_error = on_error
            self.websocket.on_close = on_close

            return True

        except Exception as e:
            logger.error(f"WebSocket initialization error: {str(e)}")
            return False

    def subscribe(self):
        """Subscribe to market data for futures and ATM strikes"""
        try:
            # 🚀 DYNAMIC INSTRUMENT SUPPORT - TWO-PHASE APPROACH
            # Check for dynamic symbol_manager first (set via set_symbol_manager)
            if self.symbol_manager:
                # Check if we're in Phase 1 (awaiting live price for ATM)
                if self.symbol_manager.is_awaiting_live_price():
                    logger.info(f"⏳ TWO-PHASE: Subscribing to Phase 1 for {self.instrument_name}")
                    
                    # Get Phase 1 tokens (spot/futures only)
                    phase1_tokens = self.symbol_manager.get_phase1_tokens()
                    logger.info(f"📋 Phase 1 tokens: {phase1_tokens}")
                    
                    # Store phase state (reset pipeline flags so relaunch can history→subscribe again)
                    self._phase = 1
                    self._phase1_token = str(phase1_tokens[0])
                    self._phase2_pipeline_started = False
                    self._phase2_subscribed = False
                    self._angel_bootstrap_deferred = False
                    self._bootstrap_retry_scheduled = False
                    self._oc_subscribe_scheduled = False
                    
                    # Build subscription for Phase 1 only
                    token_exchange_map = self.symbol_manager.get_token_exchange_map()
                    EXCHANGE_TYPES = {'MCX': 5, 'NFO': 2, 'NSE': 1, 'BSE': 3, 'BFO': 4}
                    
                    token_list = []
                    for token in phase1_tokens:
                        exch = token_exchange_map.get(str(token), self.exchange)
                        exchange_type = EXCHANGE_TYPES.get(exch, 1)
                        token_list.append({
                            "exchangeType": exchange_type,
                            "tokens": [str(token)]
                        })
                    
                    self.tokens = [str(t) for t in phase1_tokens]
                    self.token_type_map = self.symbol_manager.get_token_type_map()
                    
                    logger.info(f"🎯 Phase 1 subscription: {token_list}")
                    self.websocket.subscribe("token1", 3, token_list)
                    
                    logger.info(f"⏳ Waiting for first tick to calculate ATM and subscribe to options...")
                    return True
                
                # Full subscription (Phase 2 complete or MCX with cached price)
                logger.info(f"🎯 Using Dynamic Symbol Manager for {self.instrument_name} on {self.exchange}")
                self._phase = 2
                self.atm_strike = self.ce_info.get('strike')
                self.expiry = self.ce_info.get('expiry')
                if hasattr(self.symbol_manager, 'spot_price'):
                    self.spot_price = self.symbol_manager.spot_price
                    
                # Get tokens from symbol_manager
                fut_token = str(self.symbol_manager.get_futures_token())
                ce_token = str(self.ce_info.get('token'))
                pe_token = str(self.pe_info.get('token'))
                
                logger.info(f"🎯 DYNAMIC TOKENS: FUT={fut_token}, CE={ce_token}, PE={pe_token}")
                
            # 🏗️ USE SOLID MANAGER VALUES - Already calculated with Redis live prices
            elif self.solid_manager:
                logger.info("🎯 Using Solid Manager's ATM calculation (Redis-based)")
                self.atm_strike = self.ce_info.get('strike')
                self.expiry = self.ce_info.get('expiry')
                # Get spot price from Solid Manager - REQUIRED!
                if hasattr(self.solid_manager, 'spot_price') and self.solid_manager.spot_price:
                    self.spot_price = self.solid_manager.spot_price
                else:
                    # 🚨 FALLBACK for spot price only - LOG IT LOUD!
                    self._using_fallback = True
                    self._fallback_reasons.append("SolidManager has no spot_price, using legacy")
                    logger.warning("🚨 FALLBACK: SolidManager missing spot_price, using legacy method")
                    get_atm_fn = CrudeATMWebSocket._get_crude_atm_strike
                    if get_atm_fn:
                        _, self.spot_price, _ = get_atm_fn()
                        
                # Get futures token using dynamic instrument name
                instr_name = getattr(self, 'instrument_name', 'CRUDEOIL')
                resolve_token_fn = CrudeATMWebSocket._resolve_token
                fut_token = resolve_token_fn(instr_name, None, self.expiry) if resolve_token_fn else None
                if not fut_token:
                    logger.error(f"FATAL: Failed to resolve futures token for {instr_name}")
                    raise ValueError(f"FATAL: Cannot resolve {instr_name} futures token")
                
                ce_token = str(self.ce_info.get('token'))
                pe_token = str(self.pe_info.get('token'))
                
                logger.info(f"🎯 SOLID TOKENS: FUT={fut_token}, CE={ce_token}, PE={pe_token}")
            else:
                # 🚨 FALLBACK - Legacy ATM calculation - SHOULD NOT HAPPEN!
                instr_name = self.instrument_name
                if not instr_name:
                    logger.critical("🚨🚨🚨 FATAL: instrument_name is None! Session not properly initialized!")
                    raise ValueError("FATAL: instrument_name must be set before start()")
                
                self._using_fallback = True
                self._fallback_reasons.append(f"No symbol_manager for {instr_name}")
                logger.critical(f"🚨🚨🚨 FALLBACK: No Symbol Manager for {instr_name}!")
                logger.critical("🚨 Using legacy CRUDEOIL-only ATM calculation - WRONG FOR INDEX INSTRUMENTS!")
                
                get_atm_fn = CrudeATMWebSocket._get_crude_atm_strike
                if get_atm_fn:
                    self.atm_strike, self.spot_price, self.expiry = get_atm_fn()
                
                resolve_token_fn = CrudeATMWebSocket._resolve_token
                fut_token = resolve_token_fn(instr_name, None, self.expiry) if resolve_token_fn else None
                ce_token = resolve_token_fn(instr_name, self.atm_strike, self.expiry, "CE") if resolve_token_fn else None
                pe_token = resolve_token_fn(instr_name, self.atm_strike, self.expiry, "PE") if resolve_token_fn else None
            
            if not self.atm_strike or not self.expiry:
                logger.warning("Market data unavailable, entering fallback mode")
                self.notifier.notify_error("Subscription", "Market data unavailable - using fallback mode")
                # Set system to fallback mode instead of failing completely
                self.is_market_data_available = False
                return False

            if not ce_token or not pe_token or not fut_token:
                logger.error("FATAL: Failed to resolve tokens - cannot proceed")
                self.notifier.notify_error("Subscription", "FATAL: Failed to resolve tokens - system stopped")
                raise ValueError("FATAL: Cannot resolve option/futures tokens")

            self.tokens = [fut_token, ce_token, pe_token]
            
            # For index instruments (NIFTY, BANKNIFTY), use "SPOT" type for the index token
            # Use symbol_manager's token_type_map if available (handles SPOT vs FUT correctly)
            if self.symbol_manager and hasattr(self.symbol_manager, 'get_token_type_map'):
                self.token_type_map = self.symbol_manager.get_token_type_map()
                logger.info(f"🗺️ Token-Type map from symbol_manager: {self.token_type_map}")
            else:
                # Default: treat first token as FUT for commodity instruments
                self.token_type_map = {
                    str(fut_token): "FUT",
                    str(ce_token): "CE", 
                    str(pe_token): "PE"
                }
            
            logger.info(f"✅ Token array populated: {self.tokens}")
            
            # 🎯 CONFIG-DRIVEN: Load underlying_source from instruments.json
            # This determines which tick type (FUT or SPOT) updates the underlying price
            try:
                if self.symbol_manager and hasattr(self.symbol_manager, 'underlying_source'):
                    self._underlying_source = self.symbol_manager.underlying_source
                elif self.solid_manager and hasattr(self.solid_manager, 'underlying_source'):
                    self._underlying_source = self.solid_manager.underlying_source
                
                if self._underlying_source:
                    logger.info(f"🎯 Underlying source from config: {self._underlying_source}")
                else:
                    # Fallback: Infer from exchange
                    exchange = getattr(self, 'exchange', 'MCX')
                    if exchange in ('NFO', 'NSE', 'BFO', 'BSE'):
                        self._underlying_source = 'SPOT'
                    else:
                        self._underlying_source = 'FUT'
                    logger.info(f"🎯 Underlying source inferred from exchange {exchange}: {self._underlying_source}")
            except Exception as e:
                logger.warning(f"Could not load underlying_source from config: {e}")
                self._underlying_source = None  # Will use both FUT and SPOT
            
            # 🔧 CRITICAL: Initialize underlying price from spot_price
            # This ensures strategy signals work immediately (no "underlying_unavailable")
            # Will be updated by live FUT/SPOT ticks once WebSocket connects
            if self.spot_price:
                self._current_underlying_price = self.spot_price
                logger.info(f"💰 Initialized underlying price from spot: ₹{self.spot_price}")
            
            # Repair durable SSOT only when tokens are known — otherwise chart gate retries later.
            # Empty token_type_map here is normal (subscribe still racing); never ERROR.
            try:
                if self._resolve_token_type_map():
                    repaired = self._repair_questdb_from_redis_stream()
                    if repaired > 0:
                        logger.info(f"🔧 QuestDB repair from Redis wrote {repaired} ticks")
                else:
                    logger.info("⏭️ Early QuestDB repair deferred — token_type_map not ready yet")
            except Exception as e:
                logger.warning(f"QuestDB repair from Redis issue: {e}")

            # HARD GATE: ≥ CHART_MIN_CANDLES (default 200) before chart is considered ready.
            # QuestDB → Redis repair → Angel cold-start into QuestDB. Do not start "warm".
            def _chart_history_gate_worker():
                try:
                    ok = self.ensure_chart_history_ready(self._chart_min_candles())
                    logger.info(f"📚 Startup chart history gate done ok={ok} n={getattr(self, 'chart_history_count', 0)}")
                    if ok:
                        self._fanout_chart_candles()
                except Exception as gate_err:
                    logger.error(f"❌ Startup chart history gate failed: {gate_err}", exc_info=True)

            threading.Thread(
                target=_chart_history_gate_worker,
                daemon=True,
                name="ChartHistoryGate",
            ).start()

            # Hybrid warm-up: Redis/CSV/QuestDB now; Angel deferred (shared API key + WS).
            # Index two-phase path also calls this from _subscribe_phase2 once ATM CE/PE exist.
            try:
                logger.info("🔄 Tokens resolved — bootstrapping indicator candles...")
                self._bootstrap_indicator_candles(defer_angel=True)
            except Exception as e:
                logger.warning(f"⚠️ Indicator candle bootstrap failed, warming up live: {e}")

            # Notify startup with dynamic instrument name
            instrument_name = getattr(self, 'instrument_name', 'CRUDEOIL')
            try:
                # Ensure we have valid values for notification
                spot = self.spot_price if self.spot_price else 0.0
                atm = self.atm_strike if self.atm_strike else 0.0
                exp = self.expiry if self.expiry else 'N/A'
                
                self.notifier.notify_startup(
                    instrument=instrument_name,
                    expiry=exp,
                    spot_price=spot,
                    atm_strike=atm,
                    monitored=["FUTURES", "CE", "PE"],
                    strategy="High Win Rate"
                )
            except Exception as notify_err:
                logger.warning(f"Failed to send startup notification: {notify_err}")

            # Get instrument info from PostgreSQL database instead of CSV
            # Get instruments from DB - use multi-exchange function if available
            # This is needed for NSE/NFO instruments where tokens span multiple exchanges
            if CrudeATMWebSocket._get_instruments_by_exchange:
                # Get instruments from all relevant exchanges
                exchanges_needed = set()
                if self.symbol_manager and hasattr(self.symbol_manager, 'get_token_exchange_map'):
                    exchanges_needed = set(self.symbol_manager.get_token_exchange_map().values())
                else:
                    exchanges_needed = {getattr(self, 'exchange', 'MCX')}
                
                logger.info(f"📋 Loading instruments from exchanges: {exchanges_needed}")
                get_instruments_fn = CrudeATMWebSocket._get_instruments_by_exchange
                df = get_instruments_fn(list(exchanges_needed)) if get_instruments_fn else pd.DataFrame()
            else:
                # 🚨 FALLBACK - MCX-only (legacy) - SHOULD NOT HAPPEN!
                self._using_fallback = True
                self._fallback_reasons.append("No multi-exchange function, using MCX-only")
                logger.critical("🚨🚨🚨 FALLBACK: Using MCX-only instrument loading!")
                logger.critical("🚨 This means multi-exchange support is NOT working!")
                get_instruments_fn = CrudeATMWebSocket._get_mcx_instruments_from_db
                df = get_instruments_fn() if get_instruments_fn else pd.DataFrame()

            # Empty / wrong-schema DF (e.g. DB wipe mid-reload) must not KeyError on 'token'
            if df is None or getattr(df, 'empty', True) or 'token' not in getattr(df, 'columns', []):
                logger.error(
                    "Subscription aborted: instruments DF missing 'token' "
                    f"(empty={getattr(df, 'empty', True)}, cols={list(getattr(df, 'columns', []))})"
                )
                return False

            # Get futures info
            fut_row = df[df['token'].astype(str) == str(fut_token)].iloc[0] if not df[df['token'].astype(str) == str(fut_token)].empty else None
            if fut_row is not None:
                self.fut_info = {
                    'symbol': fut_row['symbol'],
                    'token': fut_token,
                    'expiry': fut_row['expiry'],
                    'lotsize': fut_row['lotsize'],
                }

            # Get CE and PE info
            ce_row = df[df['token'].astype(str) == str(ce_token)].iloc[0] if not df[df['token'].astype(str) == str(ce_token)].empty else None
            pe_row = df[df['token'].astype(str) == str(pe_token)].iloc[0] if not df[df['token'].astype(str) == str(pe_token)].empty else None
            if ce_row is not None:
                self.ce_info = {
                    'symbol': ce_row['symbol'],
                    'token': ce_token,
                    'strike': _normalize_strike_to_rupees(ce_row['strike']),
                    'expiry': ce_row['expiry'],
                    'lotsize': ce_row['lotsize'],
                    'optiontype': ce_row['symbol'][-2:],
                }
            if pe_row is not None:
                self.pe_info = {
                    'symbol': pe_row['symbol'],
                    'token': pe_token,
                    'strike': _normalize_strike_to_rupees(pe_row['strike']),
                    'expiry': pe_row['expiry'],
                    'lotsize': pe_row['lotsize'],
                    'optiontype': pe_row['symbol'][-2:],
                }

            # Exchange type mapping for Angel One WebSocket
            EXCHANGE_TYPES = {
                'MCX': 5,
                'NFO': 2,
                'NSE': 1,
                'BSE': 3,
                'BFO': 4,
            }
            
            # Get token-to-exchange mapping from symbol_manager if available
            token_exchange_map = {}
            if self.symbol_manager and hasattr(self.symbol_manager, 'get_token_exchange_map'):
                token_exchange_map = self.symbol_manager.get_token_exchange_map()
                logger.info(f"🗺️ Token-Exchange map from symbol_manager: {token_exchange_map}")
            
            # Group tokens by exchange
            exchange_tokens = {}
            for token in self.tokens:
                str_token = str(token)
                
                # First check symbol_manager's token_exchange_map (most accurate for index instruments)
                if str_token in token_exchange_map:
                    exch = token_exchange_map[str_token]
                    logger.info(f"Token {token} -> {exch} (from symbol_manager)")
                else:
                    # Fallback to DB lookup
                    token_info = df[df['token'].astype(str) == str_token]
                    if not token_info.empty:
                        exch = token_info.iloc[0]['exch_seg']
                        logger.info(f"Token {token} -> {exch} (from DB)")
                    else:
                        # Last resort: use the exchange attribute or default to MCX
                        exch = getattr(self, 'exchange', 'MCX')
                        logger.warning(f"Token {token} -> {exch} (fallback)")
                
                if exch not in exchange_tokens:
                    exchange_tokens[exch] = []
                exchange_tokens[exch].append(str_token)

            token_list = []
            for exch, tokens in exchange_tokens.items():
                exchange_type = EXCHANGE_TYPES.get(exch, 5)  # Default to MCX if unknown
                token_list.append({
                    "exchangeType": exchange_type,
                    "tokens": tokens
                })
                logger.info(f"Added {exch} subscription (type={exchange_type}) for tokens: {tokens}")

            if not token_list:
                raise Exception("No valid tokens found for subscription")

            logger.info(f"Subscribing with token list: {token_list}")
            # Mode 1 = LTP, Mode 2 = QUOTE (OHLC + LTP), Mode 3 = SNAP_QUOTE (snapshot on demand)
            # Using mode 3 as per user preference for SNAP_QUOTE
            self.websocket.subscribe(
                correlation_id="ws_crude_atm",
                mode=3,  # SNAP_QUOTE mode - snapshots on demand
                token_list=token_list
            )
            logger.info(f"✅ Subscribed to tokens with mode=3 (SNAP_QUOTE)")

            # MCX/cached-price path already has ATM — subscribe full chain for Option Chain page
            if getattr(self, '_phase', 2) == 2 and self.atm_strike:
                self._schedule_option_chain_subscribe()
            
            # Mark market data as available and return success
            self.is_market_data_available = True
            return True

        except Exception as e:
            self.notifier.notify_error("Subscription", str(e))
            logger.error(f"Subscription error: {str(e)}")
            logger.error(traceback.format_exc())
            # Mark market data as unavailable and return failure
            self.is_market_data_available = False
            return False

    def _schedule_option_chain_subscribe(self, strikes_around_atm: int = 15, max_attempts: int = 12) -> None:
        """Retry option-chain subscribe until WS + ATM are ready (avoids race on session start)."""
        # Allow re-schedule if a prior attempt exhausted without success
        if getattr(self, '_oc_subscribe_scheduled', False) and getattr(self, '_option_chain_tokens', None):
            return
        if getattr(self, '_oc_subscribe_inflight', False):
            return
        self._oc_subscribe_scheduled = True
        self._oc_subscribe_inflight = True

        def _retry():
            try:
                for attempt in range(1, max_attempts + 1):
                    try:
                        if self.subscribe_option_chain(strikes_around_atm=strikes_around_atm):
                            return
                        logger.warning(
                            f"⚠️ Option chain subscribe attempt {attempt}/{max_attempts} "
                            f"(ws={bool(self.websocket)} connected={self.ws_connected} "
                            f"atm={self.atm_strike} expiry={self.expiry})"
                        )
                    except Exception as e:
                        logger.warning(f"⚠️ Option chain subscribe attempt {attempt}/{max_attempts}: {e}")
                    time.sleep(2)
                logger.error("❌ Option chain subscription failed after retries — page will show ATM-only prices")
                self._oc_subscribe_scheduled = False  # allow a later manual retry
            finally:
                self._oc_subscribe_inflight = False

        threading.Thread(
            target=_retry,
            daemon=True,
            name=f"OC-Sub-{getattr(self, 'instrument_name', 'UNK')}"
        ).start()

    def subscribe_option_chain(self, strikes_around_atm: int = 15) -> bool:
        """
        Subscribe to full option chain for Performance / Option Chain page.
        
        This subscribes to all CE/PE options around ATM strike for the current
        instrument so LiveOptionChainBuilder can read LTPs from Redis latest_ticks.
        
        Args:
            strikes_around_atm: Number of strikes above and below ATM to subscribe
            
        Returns:
            True if subscription successful, False otherwise
        """
        try:
            if not self.symbol_manager:
                logger.warning("⚠️ No symbol_manager - cannot subscribe to option chain")
                return False
            
            if not self.websocket or not self.ws_connected:
                logger.warning("⚠️ WebSocket not ready - cannot subscribe to option chain yet")
                return False
            
            instrument = self.instrument_name
            exchange = self.exchange
            atm = self.atm_strike
            expiry = self.expiry
            
            if not atm or not expiry:
                logger.warning(f"⚠️ ATM ({atm}) or expiry ({expiry}) not set - cannot subscribe to option chain")
                return False

            # Already subscribed with tokens? Skip duplicate Angel subscribe storms
            existing = getattr(self, '_option_chain_tokens', None) or []
            if len(existing) > 4:
                logger.info(f"📊 Option chain already subscribed ({len(existing)} tokens)")
                return True
            
            logger.info(f"📊 Subscribing to option chain for {instrument} on {exchange}")
            logger.info(f"   ATM: {atm}, Expiry: {expiry}, Strikes: ±{strikes_around_atm}")
            
            # Get option tokens from database
            get_instruments_fn = CrudeATMWebSocket._get_instruments_by_exchange
            if not get_instruments_fn:
                logger.warning("⚠️ get_instruments_by_exchange callback not set")
                return False
            
            # Determine exchange segment for options
            segment_map = {'NSE': 'NFO', 'NFO': 'NFO', 'BSE': 'BFO', 'BFO': 'BFO', 'MCX': 'MCX'}
            segment = segment_map.get(exchange, exchange)
            
            # CRITICAL: get_instruments_by_exchange expects a LIST — a string "MCX"
            # is iterated as M,C,X and returns zero rows.
            df = get_instruments_fn([segment])
            if df is None or df.empty:
                logger.warning(f"⚠️ No instruments found for {[segment]}")
                return False
            
            # Filter for current instrument and expiry
            df = df[df['name'].str.upper() == instrument.upper()]
            
            # Filter for options only
            options_type = 'OPTIDX' if exchange in ['NSE', 'NFO', 'BSE', 'BFO'] else 'OPTFUT'
            df = df[df['instrumenttype'] == options_type]
            
            # Filter for current expiry (normalize both sides to date)
            df['expiry'] = pd.to_datetime(df['expiry'], errors='coerce')
            if isinstance(expiry, str):
                try:
                    if '-' in expiry:
                        expiry_dt = pd.to_datetime(expiry)
                    else:
                        expiry_dt = pd.to_datetime(expiry, format='%d%b%Y')
                except Exception:
                    today = pd.Timestamp.now().normalize()
                    future = df['expiry'].dropna()
                    future = future[future.dt.normalize() >= today]
                    expiry_dt = future.min() if len(future) else df['expiry'].min()
            else:
                expiry_dt = pd.to_datetime(expiry)

            # Compare on calendar date to avoid dtype/tz mismatches
            expiry_date = pd.Timestamp(expiry_dt).normalize()
            df = df[df['expiry'].dt.normalize() == expiry_date]
            
            if df.empty:
                # Fallback: nearest future expiry in DB (session expiry may differ from option expiry)
                today = pd.Timestamp.now().normalize()
                df_all = get_instruments_fn([segment])
                df_all = df_all[df_all['name'].str.upper() == instrument.upper()]
                df_all = df_all[df_all['instrumenttype'] == options_type]
                df_all['expiry'] = pd.to_datetime(df_all['expiry'], errors='coerce')
                fut = df_all['expiry'].dropna()
                fut = fut[fut.dt.normalize() >= today]
                if len(fut) == 0:
                    logger.warning(f"⚠️ No options found for {instrument} expiry {expiry}")
                    return False
                expiry_date = pd.Timestamp(fut.min()).normalize()
                df = df_all[df_all['expiry'].dt.normalize() == expiry_date]
                logger.warning(f"⚠️ Using nearest option expiry {expiry_date.date()} (session expiry was {expiry})")
            
            # Parse strikes and filter around ATM
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            if df['strike'].max() > 100000:  # Paise representation
                df['strike'] = df['strike'] / 100
            
            unique_strikes = sorted(df['strike'].dropna().unique())
            
            # Find ATM index
            try:
                atm_f = float(atm)
                atm_idx = min(range(len(unique_strikes)), key=lambda i: abs(float(unique_strikes[i]) - atm_f))
            except (ValueError, IndexError, TypeError):
                atm_idx = len(unique_strikes) // 2
            
            # Select strikes around ATM
            start_idx = max(0, atm_idx - strikes_around_atm)
            end_idx = min(len(unique_strikes), atm_idx + strikes_around_atm + 1)
            selected_strikes = unique_strikes[start_idx:end_idx]
            
            # Filter to selected strikes
            df = df[df['strike'].isin(selected_strikes)]
            
            # Get tokens
            option_tokens = df['token'].astype(str).unique().tolist()
            
            if not option_tokens:
                logger.warning(f"⚠️ No option tokens found for {instrument}")
                return False
            
            logger.info(f"📊 Found {len(option_tokens)} option tokens for {len(selected_strikes)} strikes")
            
            # Build option chain metadata map (DO NOT pollute self.token_type_map with non-trading strikes)
            if not isinstance(self._option_chain_meta, dict):
                self._option_chain_meta = {}
            for _, row in df.iterrows():
                token = str(row['token'])
                symbol = str(row.get('symbol', ''))
                opt_type = 'CE' if symbol.endswith('CE') else ('PE' if symbol.endswith('PE') else None)
                if opt_type:
                    self._option_chain_meta[token] = {
                        'symbol': symbol,
                        'option_type': opt_type,
                        'strike': float(row['strike']) if pd.notna(row.get('strike')) else None,
                        'expiry': str(row.get('expiry', '')),
                        'exchange': segment,
                    }
            
            # Exchange type mapping
            EXCHANGE_TYPES = {'MCX': 5, 'NFO': 2, 'NSE': 1, 'BSE': 3, 'BFO': 4}
            exchange_type = EXCHANGE_TYPES.get(segment, 2)
            
            # Subscribe to option chain tokens
            token_list = [{
                "exchangeType": exchange_type,
                "tokens": option_tokens
            }]
            
            logger.info(f"📊 Subscribing to {len(option_tokens)} option chain tokens (exchange_type={exchange_type})")
            self.websocket.subscribe("option_chain", 3, token_list)  # Mode 3 = SnapQuote
            
            # Store option chain tokens as set for O(1) lookup
            self._option_chain_tokens = set(option_tokens)
            self._publish_streaming_subscription_metrics()
            
            logger.info(f"✅ Option chain subscription successful for {instrument}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Option chain subscription error: {e}")
            logger.error(traceback.format_exc())
            return False

    def _spawn_connect_thread(self):
        """Run SmartWebSocketV2.connect() (blocking run_forever) in a daemon thread."""
        ws_obj = self.websocket
        if not ws_obj:
            return None

        def _connect_runner():
            try:
                ws_obj.connect()
            except Exception as e:
                error_str = str(e).lower()
                if '429' in error_str or 'limit' in error_str:
                    logger.error(f"🚫 Rate limit in WS connect loop: {e}")
                    self._trigger_reconnect(is_rate_limited=True)
                else:
                    logger.error(f"WebSocket connect loop exited with error: {e}")

        self._ws_connection_start_time = time.time()
        t = threading.Thread(target=_connect_runner, name="WS-Connect-Loop", daemon=True)
        t.start()
        self._ws_connect_thread = t
        return t

    def start(self) -> bool:
        """Start WebSocket connection with cleanup to prevent connection limit issues.
        
        Returns:
            bool: True if connection started successfully, False otherwise
        """
        # 🧹 Clean up any stale connections first (prevents 429 errors)
        self.cleanup_before_connect()
        self._session_alive = True  # this instance is the active session
        
        if self.login() and self.initialize_websocket():
            try:
                # 🫀 Start heartbeat monitor BEFORE connect() — connect() runs wsapp.run_forever()
                self._start_heartbeat_monitor()
                self._spawn_connect_thread()
                
                # ⏳ Wait briefly for on_open callback to confirm connection
                deadline = time.time() + 5.0
                while time.time() < deadline and not self.ws_connected:
                    time.sleep(0.2)
                
                if self.ws_connected:
                    return True
                else:
                    logger.warning("⚠️ WebSocket connect thread started but ws_connected=False after 5s")
                    return False
                    
            except Exception as e:
                error_str = str(e).lower()
                if '429' in error_str or 'limit' in error_str:
                    logger.error(f"🚫 Rate limit on connect: {e}")
                    self._trigger_reconnect(is_rate_limited=True)
                else:
                    logger.error(f"Connection error: {str(e)}")
                return False
        return False

    def close(self):
        """Close WebSocket connection"""
        # Fence first — zombie connect-loop must not mark paper positions
        self._session_alive = False
        # 🫀 Stop heartbeat monitor first
        self._stop_heartbeat_monitor()
        
        # 🚀 Stop FastTickProcessor and log performance
        if self.fast_tick_processor:
            try:
                self.fast_tick_processor.log_performance()
                self.fast_tick_processor.stop()
                logger.info("🚀 FastTickProcessor stopped")
            except Exception as e:
                logger.warning(f"Error stopping FastTickProcessor: {e}")
            self.fast_tick_processor = None
        
        if self.websocket:
            self.websocket.close_connection()
    
    def cleanup_before_connect(self):
        """
        🧹 Clean up any stale connections before starting a new WebSocket.
        
        CRITICAL: Angel One only allows 1-3 concurrent WebSocket connections per API key.
        This method ensures we don't exceed the limit by:
        1. Closing any existing websocket
        2. Waiting for rate limit backoff if recently hit
        3. Resetting connection state
        """
        logger.info("🧹 Cleaning up before new WebSocket connection...")
        self._session_alive = False
        
        # Close existing websocket if any
        if self.websocket:
            try:
                self.websocket.close_connection()
                logger.info("🔌 Closed existing WebSocket")
            except Exception as e:
                logger.warning(f"Error closing existing WebSocket: {e}")
            finally:
                self.websocket = None
        
        # Stop heartbeat monitor
        self._stop_heartbeat_monitor()
        # NOTE: do NOT set _session_alive=True here — start() does that after cleanup.
        # Re-enabling here would revive a fenced instance during instrument switch.
        
        # Check if we recently hit rate limit
        if self._last_429_time:
            time_since_429 = time.time() - self._last_429_time
            min_wait = 30  # Minimum 30s after a rate limit before retry
            if time_since_429 < min_wait:
                wait_time = min_wait - time_since_429
                logger.warning(f"🚫 Recent rate limit hit. Waiting {wait_time:.1f}s before connecting...")
                time.sleep(wait_time)
        
        # Reset connection state
        self.ws_connected = False
        self.is_market_data_available = False
        
        logger.info("✅ Cleanup complete - ready for new connection")
    
    def get_tick_processor_metrics(self) -> dict:
        """Get FastTickProcessor performance metrics"""
        if self.fast_tick_processor:
            metrics = self.fast_tick_processor.get_metrics()
            metrics['enabled'] = True
            metrics['processor_type'] = 'FastTickProcessor'
            return metrics
        else:
            return {
                'enabled': False,
                'processor_type': 'Legacy',
                'ticks_processed': self.ticks_received,
                'last_tick_time': self.last_tick_ts
            }
    
    # ═══════════════════════════════════════════════════════════════════════════
    # 🫀 HEARTBEAT MONITOR - P0 Production Safety
    # Detects stale WebSocket connections and triggers automatic reconnection
    # ═══════════════════════════════════════════════════════════════════════════
    
    def _start_heartbeat_monitor(self):
        """Start the heartbeat monitoring thread"""
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            logger.warning("🫀 Heartbeat monitor already running")
            return
        
        self._heartbeat_stop_event.clear()
        self._consecutive_heartbeat_failures = 0
        self._heartbeat_thread = threading.Thread(
            target=self._heartbeat_loop,
            name="WebSocket-Heartbeat-Monitor",
            daemon=True
        )
        self._heartbeat_thread.start()
        logger.info("🫀 WebSocket heartbeat monitor started")
    
    def _stop_heartbeat_monitor(self):
        """Stop the heartbeat monitoring thread"""
        if self._heartbeat_thread and self._heartbeat_thread.is_alive():
            self._heartbeat_stop_event.set()
            self._heartbeat_thread.join(timeout=5)
            logger.info("🫀 WebSocket heartbeat monitor stopped")
    
    def _heartbeat_loop(self):
        """Background loop that monitors for stale connections"""
        logger.info(f"🫀 Heartbeat loop started (timeout={self._heartbeat_timeout}s, interval={self._heartbeat_check_interval}s)")
        
        while not self._heartbeat_stop_event.is_set():
            try:
                # Wait for check interval
                if self._heartbeat_stop_event.wait(timeout=self._heartbeat_check_interval):
                    break  # Stop event was set
                
                # If no ticks ever arrived after connection started, treat as stale after 45s
                if self.last_tick_ts is None:
                    conn_start = getattr(self, '_ws_connection_start_time', None)
                    if conn_start is None or (time.time() - conn_start) < max(self._heartbeat_timeout, 45):
                        logger.debug("🫀 No ticks received yet, waiting for initial tick")
                        continue
                    stale_seconds = time.time() - conn_start
                else:
                    # Calculate time since last tick
                    stale_seconds = time.time() - self.last_tick_ts
                
                if stale_seconds > self._heartbeat_timeout:
                    self._consecutive_heartbeat_failures += 1
                    logger.warning(
                        f"🫀 HEARTBEAT ALERT: No tick for {stale_seconds:.1f}s "
                        f"(failure {self._consecutive_heartbeat_failures}/{self._max_heartbeat_failures})"
                    )
                    
                    if self._consecutive_heartbeat_failures >= self._max_heartbeat_failures:
                        # WARNING not ERROR — reconnect is recovery, not a hard fault.
                        # ERROR flooded Error Log + email during NIFTY↔CRUDE / brief feed gaps.
                        now_stale = time.time()
                        last_stale_log = float(getattr(self, '_last_stale_error_log_ts', 0) or 0)
                        if now_stale - last_stale_log >= 120:
                            self._last_stale_error_log_ts = now_stale
                            logger.warning(
                                f"WebSocket STALE - {self._consecutive_heartbeat_failures} consecutive failures. "
                                f"Last tick was {stale_seconds:.1f}s ago. Triggering reconnect..."
                            )
                        else:
                            logger.info(
                                f"WebSocket STALE (throttled) — reconnect "
                                f"(last tick {stale_seconds:.1f}s ago)"
                            )
                        self._trigger_reconnect()
                        # Reset counter after reconnect attempt
                        self._consecutive_heartbeat_failures = 0
                        # Give reconnect a chance before next stale check
                        self.last_tick_ts = None
                        self._ws_connection_start_time = time.time()
                else:
                    # Reset failure counter on successful heartbeat
                    if self._consecutive_heartbeat_failures > 0:
                        logger.info(f"🫀 Heartbeat OK - tick received {stale_seconds:.1f}s ago, resetting failure counter")
                    self._consecutive_heartbeat_failures = 0
                    
            except Exception as e:
                logger.error(f"🫀 Heartbeat monitor error: {e}")
    
    def _trigger_reconnect(self, is_rate_limited: bool = False):
        """Trigger WebSocket reconnection with exponential backoff for rate limits
        
        Args:
            is_rate_limited: True if reconnect triggered due to 429 error
        """
        global sio
        
        # 🔒 Prevent concurrent reconnection attempts
        if not self._reconnect_lock.acquire(blocking=False):
            logger.warning("🔒 Reconnect already in progress, skipping...")
            return
        
        try:
            logger.warning("🔄 Attempting WebSocket reconnection...")
            
            # 📊 Update reconnection metrics (v9.2)
            self._ws_total_disconnects += 1
            if self._ws_connection_start_time:
                self._ws_uptime_seconds += time.time() - self._ws_connection_start_time
            
            # Close existing connection FORCEFULLY
            if self.websocket:
                try:
                    self.websocket.close_connection()
                    logger.info("🔌 Closed existing WebSocket connection")
                except Exception as e:
                    logger.warning(f"Error closing stale connection: {e}")
                finally:
                    self.websocket = None  # Clear reference
            
            # Reset connection state
            self.ws_connected = False
            self.is_market_data_available = False
            
            # 🚫 Calculate backoff delay (exponential for rate limits)
            if is_rate_limited:
                self._rate_limit_hit_count += 1
                self._last_429_time = time.time()
                # Exponential backoff: 5s, 10s, 20s, 40s, 80s, 160s, 300s (max)
                backoff = min(
                    self._rate_limit_backoff * (2 ** (self._rate_limit_hit_count - 1)),
                    self._rate_limit_max_backoff
                )
                logger.warning(
                    f"🚫 RATE LIMITED (429) - Backing off for {backoff}s "
                    f"(attempt {self._rate_limit_hit_count}, max {self._rate_limit_max_backoff}s)"
                )
                # Emit rate limit event to frontend
                if sio:
                    safe_emit_from_thread(sio, 'websocket_status', {
                        'status': 'rate_limited',
                        'backoff_seconds': backoff,
                        'retry_at': time.time() + backoff
                    })
                time.sleep(backoff)
            else:
                # Normal reconnect - brief pause
                time.sleep(2)
            
            # Attempt to reconnect with a fresh SmartAPI session so kicked/expired tokens recover immediately.
            self._reconnect_attempts_in_row = getattr(self, '_reconnect_attempts_in_row', 0) + 1
            force_login = True
            logger.warning(f"🔑 Reconnect attempt #{self._reconnect_attempts_in_row} - forcing fresh SmartAPI login")
            if self.login(force=force_login) and self.initialize_websocket():
                try:
                    # Spawn connect() in a daemon thread so the heartbeat thread is NEVER blocked
                    self._spawn_connect_thread()
                    deadline = time.time() + 5.0
                    while time.time() < deadline and not self.ws_connected:
                        time.sleep(0.2)
                    if not self.ws_connected:
                        logger.warning("⚠️ Reconnect thread started but ws_connected=False after 5s")
                    else:
                        # 📊 Update metrics on successful reconnect
                        self._ws_reconnect_count += 1
                        self._reconnect_attempts_in_row = 0
                        self._ws_last_reconnect_time = time.time()
                        self._ws_connection_start_time = time.time()
                        
                        # Reset rate limit counter on successful connection
                        if self._rate_limit_hit_count > 0:
                            logger.info(f"✅ Rate limit recovered after {self._rate_limit_hit_count} attempts")
                            self._rate_limit_hit_count = 0
                        
                        logger.info(f"✅ WebSocket reconnection successful (total reconnects: {self._ws_reconnect_count})")
                        
                        # 📡 Emit reconnection event to frontend (v9.2)
                        if sio:
                            safe_emit_from_thread(sio, 'websocket_reconnected', {
                                'reconnect_count': self._ws_reconnect_count,
                                'total_disconnects': self._ws_total_disconnects,
                                'timestamp': time.time()
                            })
                except Exception as e:
                    error_str = str(e).lower()
                    if '429' in error_str or 'rate' in error_str or 'limit' in error_str:
                        logger.error(f"❌ WebSocket reconnection failed (rate limited): {e}")
                        # Schedule another attempt with backoff
                        self._reconnect_lock.release()
                        self._trigger_reconnect(is_rate_limited=True)
                        return
                    else:
                        logger.error(f"❌ WebSocket reconnection failed: {e}")
            else:
                logger.error("❌ WebSocket reconnection failed - login or init failed")
                
        except Exception as e:
            logger.error(f"❌ Reconnection error: {e}")
        finally:
            try:
                self._reconnect_lock.release()
            except RuntimeError:
                pass  # Lock already released

    def aggregate_ohlc(self, interval='5s'):
        """Aggregate tick_buffer into OHLC DataFrames for futures, CE and PE."""
        global sio
        
        # 🚀 NEW: Try Redis tick buffer first for high-performance data retrieval
        if self.redis_tick_manager:
            try:
                logger.info(f"📊 Using Redis tick buffer for OHLC aggregation with interval {interval}")
                
                # Get OHLC data from Redis for each instrument type using token_type_map (handles SPOT vs FUT)
                redis_ohlc_data = {}
                
                # Use token_type_map for dynamic token-to-type resolution (handles indices with SPOT)
                for token, tick_type in self.token_type_map.items():
                    token = str(token)
                    try:
                        # Get recent tick data from Redis using token (last 5000 ticks to ensure sufficient history)
                        # With 1min intervals, 5000 ticks should provide 30-60+ minutes of data depending on tick frequency
                        tick_data = self.redis_tick_manager.get_recent_ticks(token, count=5000)
                        if tick_data:
                            # Convert to DataFrame and aggregate
                            df = pd.DataFrame(tick_data)
                            if not df.empty:
                                # Handle both timestamp formats (ISO string or epoch seconds)
                                try:
                                    # First, check if timestamps are numeric (epoch seconds)
                                    first_timestamp = df['timestamp'].iloc[0]
                                    if isinstance(first_timestamp, (int, float)) or (isinstance(first_timestamp, str) and first_timestamp.replace('.', '').isdigit()):
                                        # Epoch seconds format - convert to float then datetime (UTC-aware)
                                        df['timestamp'] = pd.to_datetime(df['timestamp'].astype(float), unit='s', utc=True)
                                    else:
                                        # ISO timestamp string format (from Redis) -> force UTC-aware to avoid mixed tz
                                        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, errors='coerce')
                                except Exception as ts_error:
                                    logger.warning(f"Timestamp conversion fallback for {tick_type}: {ts_error}")
                                    # Ultimate fallback - force UTC-aware parsing
                                    df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True, errors='coerce')
                                # Drop any unparsable timestamps
                                df = df.dropna(subset=['timestamp'])
                                # Ensure tz-aware index sorted for resampling
                                df = df.set_index('timestamp').sort_index()
                                
                                # Resample to create OHLC
                                ohlc = df['price'].resample(interval).agg(['first', 'max', 'min', 'last'])
                                ohlc.columns = ['open', 'high', 'low', 'close']
                                ohlc['volume'] = df['volume'].resample(interval).last()
                                ohlc['oi'] = df['oi'].resample(interval).last()
                                
                                # Remove NaN rows and reset index
                                ohlc = ohlc.dropna().reset_index()
                                redis_ohlc_data[tick_type.lower()] = ohlc
                                logger.info(f"✅ Redis OHLC for {tick_type} (token: {token}): {len(ohlc)} bars")
                            else:
                                logger.warning(f"❌ No Redis OHLC data for {tick_type} (token: {token})")
                        else:
                            logger.warning(f"❌ No tick data found for {tick_type} (token: {token})")
                    except Exception as e:
                        logger.error(f"❌ Redis OHLC error for {tick_type} (token: {token}): {e}")
                
                # Return Redis data if available
                # Support both SPOT and FUT as the underlying - check for either key
                if any(not df.empty for df in redis_ohlc_data.values()):
                    # For indices, use 'spot' data; for commodities, use 'fut' data
                    underlying_data = redis_ohlc_data.get('spot', redis_ohlc_data.get('fut', pd.DataFrame()))
                    ce_data = redis_ohlc_data.get('ce', pd.DataFrame())
                    pe_data = redis_ohlc_data.get('pe', pd.DataFrame())
                    underlying_type = 'SPOT' if 'spot' in redis_ohlc_data else 'FUT'
                    logger.info(f"📊 Redis OHLC aggregation successful - {underlying_type}: {len(underlying_data)}, CE: {len(ce_data)}, PE: {len(pe_data)} bars")
                    return underlying_data, ce_data, pe_data
                    
            except Exception as e:
                logger.warning(f"Redis OHLC aggregation failed, falling back to legacy: {e}")
        
        # 🔄 FALLBACK: Legacy tick buffer processing
        with self.lock:
            logger.info(f"Aggregating OHLC data with interval {interval}. Tick buffer size: {len(self.tick_buffer)}")
            if not self.tick_buffer:
                logger.warning("Tick buffer is empty")
                return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
            
            # Convert tick buffer to DataFrame
            df = pd.DataFrame(self.tick_buffer)
            
            # **Clear the buffer after converting it to a DataFrame**
            self.tick_buffer.clear()
            logger.info("Legacy tick buffer cleared after aggregation.")

            if df.empty:
                logger.warning("Tick buffer DataFrame is empty")
                return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
            
            # Ensure timestamp is datetime and set as index
            if 'timestamp' in df.columns:
                # Check if timestamp column contains timezone-aware objects
                if df['timestamp'].dtype == 'object':
                    # If they're already pandas Timestamps, just set as index
                    try:
                        # Try to convert, handling timezone-aware objects
                        df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
                    except ValueError:
                        # If conversion fails, assume they're already proper datetime objects
                        pass
                df = df.set_index('timestamp')
                df = df.sort_index()  # Sort by timestamp
            else:
                logger.error("No timestamp column in tick buffer data")
                return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()
            
            # Split data by type
            fut_df = df[df['type'] == 'FUT'].copy()
            ce_df = df[df['type'] == 'CE'].copy()
            pe_df = df[df['type'] == 'PE'].copy()
            
            logger.info(f"Split data sizes - FUT: {len(fut_df)}, CE: {len(ce_df)}, PE: {len(pe_df)}")
            
            def calculate_ohlc(data_df, name):
                if data_df.empty:
                    logger.warning(f"No {name} data available")
                    return pd.DataFrame()
                try:
                    # Debug: Check what columns are available
                    logger.info(f"🔍 {name} DataFrame columns: {list(data_df.columns)}")
                    logger.info(f"🔍 {name} DataFrame shape: {data_df.shape}")
                    if not data_df.empty:
                        logger.info(f"🔍 {name} Sample data: {data_df.iloc[0].to_dict()}")
                    
                    # Ensure required columns exist
                    required_cols = ['ltp', 'volume']
                    missing_cols = [col for col in required_cols if col not in data_df.columns]
                    if missing_cols:
                        logger.error(f"❌ {name} Missing required columns: {missing_cols}")
                        return pd.DataFrame()
                    
                    # Basic OHLC - correct format for resampling aggregation
                    agg_dict = {
                        'ltp': ['first', 'max', 'min', 'last'],
                        'volume': 'last'
                    }
                    
                    # Only add oi if it exists in the data
                    if 'oi' in data_df.columns:
                        agg_dict['oi'] = 'last'
                    
                    logger.info(f"🔍 {name} Aggregation dict: {agg_dict}")
                    
                    try:
                        ohlc = data_df.resample(interval).agg(agg_dict).ffill()
                        logger.info(f"✅ {name} OHLC aggregation successful, shape: {ohlc.shape}")
                        logger.info(f"✅ {name} OHLC columns after aggregation: {list(ohlc.columns)}")
                        
                        # Handle MultiIndex columns from aggregation
                        if isinstance(ohlc.columns, pd.MultiIndex):
                            # Flatten MultiIndex columns and rename properly
                            new_columns = []
                            for col in ohlc.columns:
                                if col[0] == 'ltp':
                                    if col[1] == 'first':
                                        new_columns.append('open')
                                    elif col[1] == 'max':
                                        new_columns.append('high')
                                    elif col[1] == 'min':
                                        new_columns.append('low')
                                    elif col[1] == 'last':
                                        new_columns.append('close')
                                else:
                                    new_columns.append(col[0])  # volume, oi
                            ohlc.columns = new_columns
                            logger.info(f"🔧 {name} Flattened MultiIndex columns to: {list(ohlc.columns)}")
                        
                    except Exception as agg_err:
                        logger.error(f"❌ {name} Aggregation failed: {agg_err}")
                        logger.error(f"Available columns: {list(data_df.columns)}")
                        logger.error(f"Requested aggregation: {agg_dict}")
                        return pd.DataFrame()
                    
                    # Now columns should be simple: ['open', 'high', 'low', 'close', 'volume']
                    expected_columns = ['open', 'high', 'low', 'close', 'volume']
                    if 'oi' in data_df.columns:
                        expected_columns.append('oi')
                    
                    logger.info(f"✅ {name} Final columns: {list(ohlc.columns)}")
                    logger.info(f"✅ {name} Expected columns: {expected_columns}")
                    
                    # Verify all expected columns exist
                    missing_cols = [col for col in expected_columns if col not in ohlc.columns]
                    if missing_cols:
                        logger.error(f"❌ {name} Missing expected columns after aggregation: {missing_cols}")
                        return pd.DataFrame()
                    
                    # Technical Indicators for CE/PE
                    if name in ['CE', 'PE']:
                        logger.info(f"🔧 {name} Adding technical indicators...")
                        try:
                            strategy = self.strategy_ce if name == 'CE' else self.strategy_pe
                            
                            # Check if required columns exist
                            required_cols = ['open', 'high', 'low', 'close', 'volume']
                            missing_cols = [col for col in required_cols if col not in ohlc.columns]
                            if missing_cols:
                                logger.error(f"❌ {name} Missing columns for indicators: {missing_cols}")
                                logger.error(f"Available columns: {list(ohlc.columns)}")
                                return ohlc  # Return basic OHLC without indicators
                            
                            # EMA
                            ohlc['fast_ema'] = ohlc['close'].ewm(span=strategy.fast_ema_period, adjust=False).mean()
                            ohlc['slow_ema'] = ohlc['close'].ewm(span=strategy.slow_ema_period, adjust=False).mean()
                            # MACD
                            ohlc['macd'] = ohlc['fast_ema'] - ohlc['slow_ema']
                            ohlc['macd_signal'] = ohlc['macd'].ewm(span=9, adjust=False).mean()
                            
                            # VWAP
                            typical_price = (ohlc['high'] + ohlc['low'] + ohlc['close']) / 3
                            ohlc['vwap'] = (typical_price * ohlc['volume']).cumsum() / ohlc['volume'].cumsum()
                            
                            # RSI
                            delta = ohlc['close'].diff()
                            gain = (delta.where(delta > 0, 0)).rolling(window=strategy.rsi_period).mean()
                            loss = (-delta.where(delta < 0, 0)).rolling(window=strategy.rsi_period).mean()
                            rs = gain / loss
                            ohlc['rsi'] = 100 - (100 / (1 + rs))
                            
                            # ATR
                            high_low = ohlc['high'] - ohlc['low']
                            high_close = np.abs(ohlc['high'] - ohlc['close'].shift())
                            low_close = np.abs(ohlc['low'] - ohlc['close'].shift())
                            true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
                            ohlc['atr'] = true_range.rolling(window=strategy.atr_period).mean()
                            
                            # Emit strategy update
                            if not ohlc.empty:
                                last_row = ohlc.iloc[-1]
                                sio.start_background_task(sio.emit, 'strategy_update', {
                                    'type': name,
                                    'indicators': {
                                        'fast_ema': float(last_row['fast_ema']) if not pd.isna(last_row['fast_ema']) else None,
                                        'slow_ema': float(last_row['slow_ema']) if not pd.isna(last_row['slow_ema']) else None,
                                        'macd': float(last_row['macd']) if not pd.isna(last_row['macd']) else None,
                                        'macd_signal': float(last_row['macd_signal']) if not pd.isna(last_row['macd_signal']) else None,
                                        'rsi': float(last_row['rsi']) if not pd.isna(last_row['rsi']) else None,
                                        'vwap': float(last_row['vwap']) if not pd.isna(last_row['vwap']) else None,
                                        'atr': float(last_row['atr']) if not pd.isna(last_row['atr']) else None,
                                        'market_regime': strategy.market_regime if hasattr(strategy, 'market_regime') else None
                                    }
                                })
                                
                            logger.info(f"✅ {name} Technical indicators calculated successfully")
                            
                        except Exception as indicators_err:
                            logger.error(f"❌ {name} Technical indicators failed: {indicators_err}")
                            logger.error(f"OHLC columns available: {list(ohlc.columns)}")
                            # Return OHLC without indicators rather than failing completely
                            pass
                    
                    # Replace NaN with None for JSON serialization
                    ohlc = ohlc.replace([np.inf, -np.inf], np.nan)
                    ohlc = ohlc.where(pd.notnull(ohlc), None)
                    
                    logger.info(f"{name} OHLC created with {len(ohlc)} rows")
                    # --- Live data sanity checks ---
                    try:
                        live_data_debugger(last_row, name)
                    except Exception as dbg_err:
                        logger.error(f"live_data_debugger error: {dbg_err}")
                    return ohlc.reset_index()
                    
                except Exception as e:
                    logger.error(f"Error calculating {name} OHLC: {str(e)}")
                    logger.error(traceback.format_exc())
                    return pd.DataFrame()
            
            # Calculate OHLC for each type
            ohlc_fut = calculate_ohlc(fut_df, "FUT")
            ohlc_ce = calculate_ohlc(ce_df, "CE")
            ohlc_pe = calculate_ohlc(pe_df, "PE")
            
            return ohlc_fut, ohlc_ce, ohlc_pe

    def get_account_summary(self):
        try:
            if getattr(self, 'broker', None) and hasattr(self.broker, 'get_funds_cached'):
                rms = self.broker.get_funds_cached()
            elif self.smartapi:
                rms = self.smartapi.rmsLimit()
            else:
                return {'balance': '--', 'pnl': '--'}
            if rms and isinstance(rms, dict) and 'data' in rms and rms['data']:
                return {
                    'balance': rms['data'].get('net', '--'),
                    'pnl': rms['data'].get('realizedprofitloss', '--')
                }
        except Exception as e:
            logger.error(f'Error fetching account summary: {e}')
        return {'balance': '--', 'pnl': '--'}

    def get_strategy_status(self):
        """Get current strategy status for both CE and PE options"""
        def _json_safe(value):
            """Recursively convert numpy/pandas types into JSON-safe Python types."""
            if value is None:
                return None
            if isinstance(value, (np.integer, np.floating)):
                native = value.item()
                if isinstance(native, float) and (math.isnan(native) or math.isinf(native)):
                    return None
                return native
            if isinstance(value, float):
                return None if (math.isnan(value) or math.isinf(value)) else value
            if isinstance(value, (int, str, bool)):
                return value
            if isinstance(value, (list, tuple, set)):
                return [_json_safe(item) for item in value]
            if isinstance(value, dict):
                return {str(k): _json_safe(v) for k, v in value.items()}
            if isinstance(value, pd.Timestamp):
                return value.isoformat()
            if isinstance(value, np.ndarray):
                return [_json_safe(item) for item in value.tolist()]
            return str(value)

        def clean_indicators(indicators):
            """Clean and convert all indicator values to JSON-safe types."""
            return {str(k): _json_safe(v) for k, v in (indicators or {}).items()}
        
        # Get latest OHLC data using configurable interval for strategy calculation
        # Read interval from strategy_params.json, default to '1min' if not specified
        try:
            import json
            from pathlib import Path
            config_path = Path(__file__).parent / 'config' / 'strategy_params.json'
            if config_path.exists():
                with open(config_path, 'r') as f:
                    params = json.load(f)
                    strategy_interval = params.get('timeframe', {}).get('strategy_interval', '1min')
            else:
                strategy_interval = '1min'  # Default fallback
        except Exception as e:
            logger.warning(f"Could not load strategy interval from config: {e}, using default '1min'")
            strategy_interval = '1min'
        
        _, ce_ohlc, pe_ohlc = self.aggregate_ohlc(interval=strategy_interval)
        
        # Log OHLC data for debugging
        logger.info(f"📊 Strategy Status - Using interval: {strategy_interval}")
        if not ce_ohlc.empty:
            logger.info(f"📊 CE OHLC: {len(ce_ohlc)} candles, Last close: ₹{ce_ohlc.iloc[-1]['close']:.2f}")
            if len(ce_ohlc) < 15:
                logger.warning(f"⚠️ CE has only {len(ce_ohlc)} candles - need at least 15 for proper RSI calculation")
        if not pe_ohlc.empty:
            logger.info(f"📊 PE OHLC: {len(pe_ohlc)} candles, Last close: ₹{pe_ohlc.iloc[-1]['close']:.2f}")
            if len(pe_ohlc) < 15:
                logger.warning(f"⚠️ PE has only {len(pe_ohlc)} candles - need at least 15 for proper RSI calculation")
        
        # Ensure indicators are properly calculated on the aggregated data
        add_indicators_fn = CrudeATMWebSocket._add_indicators_to_ohlc
        if not ce_ohlc.empty and add_indicators_fn:
            # Apply indicators to the full CE OHLC data
            ce_ohlc = add_indicators_fn(ce_ohlc)
        
        if not pe_ohlc.empty and add_indicators_fn:
            # Apply indicators to the full PE OHLC data  
            pe_ohlc = add_indicators_fn(pe_ohlc)
        
        def _macd_ready_row(strategy, ohlc_last, min_bars: int = 26):
            """Prefer strategy.data (bootstrapped) over thin Redis OHLC that forces MACD=0."""
            data = getattr(strategy, 'data', None) if strategy is not None else None
            src = ohlc_last
            if data is not None and len(data) >= min_bars:
                src = data.iloc[-1]
            warmup = False
            try:
                if data is not None and 'macd_warmup' in data.columns and len(data) > 0:
                    warmup = bool(data['macd_warmup'].iloc[-1])
                elif data is None or len(data) < min_bars:
                    warmup = True
            except Exception:
                warmup = data is None or len(data) < min_bars

            def _f(key, default=None, null_if_warmup_zero=False):
                try:
                    v = src.get(key, default) if hasattr(src, 'get') else src[key]
                except Exception:
                    v = default
                if v is None or (isinstance(v, float) and pd.isna(v)):
                    return None
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    return None
                if null_if_warmup_zero and warmup and fv == 0.0:
                    return None
                return fv
            return {
                'fast_ema': _f('fast_ema'),
                'slow_ema': _f('slow_ema'),
                'sma_18': _f('sma_18'),
                'rsi': _f('rsi'),
                'vwap': _f('vwap'),
                'atr': _f('atr', null_if_warmup_zero=True),
                'macd': _f('macd', null_if_warmup_zero=True),
                'macd_signal': _f('macd_signal', null_if_warmup_zero=True),
                'market_regime': getattr(strategy, 'market_regime', None) if strategy else None,
                '_bars': int(len(data)) if data is not None else 0,
            }

        # Update indicators — strategy bootstrap beats 1-bar Redis aggregate
        if not ce_ohlc.empty or self._strategy_candle_count(self.strategy_ce) >= 26:
            last_ce = ce_ohlc.iloc[-1] if not ce_ohlc.empty else None
            ind = _macd_ready_row(self.strategy_ce, last_ce)
            bars = ind.pop('_bars', 0)
            self.latest_indicators_ce = ind
            rsi_val = ind['rsi'] if ind.get('rsi') is not None else 0
            macd_val = ind.get('macd')
            logger.info(
                f"📊 CE Indicators - bars={bars} FastEMA={ind.get('fast_ema')} "
                f"MACD={macd_val} RSI={rsi_val}"
            )

        if not pe_ohlc.empty or self._strategy_candle_count(self.strategy_pe) >= 26:
            last_pe = pe_ohlc.iloc[-1] if not pe_ohlc.empty else None
            ind = _macd_ready_row(self.strategy_pe, last_pe)
            ind.pop('_bars', None)
            self.latest_indicators_pe = ind
        
        # Get paper trade performance stats and positions
        performance_stats = {}
        positions_list = []
        try:
            # Get paper trade stats from class-level references
            paper_trade_stats = CrudeATMWebSocket._paper_trade_stats or {}
            paper_trade_positions = CrudeATMWebSocket._paper_trade_positions or {}
            paper_trade_lock = CrudeATMWebSocket._paper_trade_lock
            
            if paper_trade_stats:
                # Calculate performance metrics from paper trading system
                total_trades = paper_trade_stats.get('win_count', 0) + paper_trade_stats.get('loss_count', 0)
                win_rate = 0.0
                if total_trades > 0:
                    win_rate = (paper_trade_stats.get('win_count', 0) / total_trades) * 100
                
                # Hold time / Sharpe / drawdown: only emit when truly computed (null = UI shows —)
                avg_hold_time = paper_trade_stats.get('avg_hold_time')  # real value or None
                
                # Net P&L = realized + unrealized
                realized_pnl = paper_trade_stats.get('total_pnl', 0.0)
                unrealized_pnl = paper_trade_stats.get('unrealized_pnl', 0.0)
                net_pnl = realized_pnl + unrealized_pnl
                
                performance_stats = {
                    'net_pnl': _json_safe(net_pnl),
                    'realized_pnl': _json_safe(realized_pnl),
                    'unrealized_pnl': _json_safe(unrealized_pnl),
                    'win_rate': _json_safe(win_rate),
                    'total_signals': _json_safe(paper_trade_stats.get('entries_today', 0)),  # Entries, not just closed trades
                    'trades_completed': _json_safe(paper_trade_stats.get('trades_today', 0)),
                    'open_positions': _json_safe(paper_trade_stats.get('open_positions', 0)),
                    'avg_hold_time': avg_hold_time,  # None until tracked — do not invent "15m"
                    'max_drawdown': paper_trade_stats.get('max_drawdown'),  # None until calculated
                    'sharpe_ratio': paper_trade_stats.get('sharpe_ratio'),  # None until calculated
                }
                
                # Get current positions
                if paper_trade_lock and paper_trade_positions:
                    with paper_trade_lock:
                        for symbol, pos in paper_trade_positions.items():
                            positions_list.append({
                                'symbol': symbol,
                                'qty': _json_safe(pos.get('qty', 0)),
                                'avg_price': _json_safe(pos.get('avg_price', 0)),
                                'current_price': _json_safe(pos.get('current_price', pos.get('avg_price', 0)))
                            })
        except Exception as e:
            logger.warning(f"Could not fetch performance stats: {e}")
            performance_stats = {
                'net_pnl': 0.0,
                'win_rate': 0.0,
                'total_signals': 0,
                'avg_hold_time': None,
                'max_drawdown': None,
                'sharpe_ratio': None,
            }

        # If broker/live engine is active, expose REAL live positions too.
        # Strategy.jsx uses `strategyData.positions` to render "Current Position".
        try:
            if hasattr(self, 'broker') and self.broker and hasattr(self.broker, 'get_positions'):
                live_positions = self.broker.get_positions(force_refresh=False)
                for pos in live_positions or []:
                    qty = int(pos.get('quantity', 0) or 0)
                    if qty == 0:
                        continue
                    positions_list.append({
                        'symbol': _json_safe(pos.get('symbol') or pos.get('tradingsymbol') or ''),
                        'qty': _json_safe(qty),
                        'avg_price': _json_safe(pos.get('avg_price', 0) or 0),
                        'current_price': _json_safe(pos.get('ltp', 0) or 0),
                        'source': _json_safe(pos.get('_source', 'broker')),
                        'mode': 'LIVE'
                    })
        except Exception as live_pos_exc:
            logger.debug(f"Live positions not available for strategy_status: {live_pos_exc}")
        
        # Get signal history for display (last 20 signal evaluations with actual signals)
        ce_signal_history = []
        pe_signal_history = []
        ce_latest_snapshot = None
        pe_latest_snapshot = None
        try:
            # Get recent signals that were actually generated (not filtered)
            ce_history = self.strategy_ce.get_signal_history(limit=50) if self.strategy_ce else []
            pe_history = self.strategy_pe.get_signal_history(limit=50) if self.strategy_pe else []
            
            # Get latest snapshot for debugging (shows why signal was filtered)
            if self.strategy_ce:
                snap = self.strategy_ce.get_signal_snapshot()
                if snap:
                    ce_latest_snapshot = {
                        'status': snap.get('status'),
                        'reason': snap.get('reason'),
                        'raw_signal': snap.get('raw_signal'),  # Signal before filtering
                        'signal_score': snap.get('scores', {}).get('signal_score'),
                        'threshold': snap.get('scores', {}).get('threshold'),
                        'gates': snap.get('gates', {}),
                        'notes': snap.get('notes', [])[:5],  # Last 5 notes
                        # 🎯 Persistence data for frontend display
                        'persistence_required': snap.get('adaptive', {}).get('persistence_required'),
                        'persistence_elapsed': snap.get('adaptive', {}).get('persistence_elapsed'),
                        'persistence_remaining': snap.get('adaptive', {}).get('persistence_remaining'),
                        'persistence_pct': snap.get('adaptive', {}).get('persistence_pct'),
                    }
            
            if self.strategy_pe:
                snap = self.strategy_pe.get_signal_snapshot()
                if snap:
                    pe_latest_snapshot = {
                        'status': snap.get('status'),
                        'reason': snap.get('reason'),
                        'raw_signal': snap.get('raw_signal'),  # Signal before filtering
                        'signal_score': snap.get('scores', {}).get('signal_score'),
                        'threshold': snap.get('scores', {}).get('threshold'),
                        'gates': snap.get('gates', {}),
                        'notes': snap.get('notes', [])[:5],
                        # 🎯 Persistence data for frontend display
                        'persistence_required': snap.get('adaptive', {}).get('persistence_required'),
                        'persistence_elapsed': snap.get('adaptive', {}).get('persistence_elapsed'),
                        'persistence_remaining': snap.get('adaptive', {}).get('persistence_remaining'),
                        'persistence_pct': snap.get('adaptive', {}).get('persistence_pct'),
                    }
            
            # Filter to only include actual BUY/EXIT signals (not None)
            for sig in ce_history:
                if sig.get('signal') and sig.get('accepted'):
                    ce_signal_history.append({
                        'timestamp': sig.get('timestamp'),
                        'signal': sig.get('signal'),
                        'symbol': sig.get('symbol'),
                        'price': sig.get('indicators', {}).get('ltp'),
                        'score': sig.get('scores', {}).get('signal_score'),
                        'threshold': sig.get('scores', {}).get('threshold'),
                        'reason': sig.get('reason')
                    })
                    if len(ce_signal_history) >= 10:
                        break
            
            for sig in pe_history:
                if sig.get('signal') and sig.get('accepted'):
                    pe_signal_history.append({
                        'timestamp': sig.get('timestamp'),
                        'signal': sig.get('signal'),
                        'symbol': sig.get('symbol'),
                        'price': sig.get('indicators', {}).get('ltp'),
                        'score': sig.get('scores', {}).get('signal_score'),
                        'threshold': sig.get('scores', {}).get('threshold'),
                        'reason': sig.get('reason')
                    })
                    if len(pe_signal_history) >= 10:
                        break
        except Exception as e:
            logger.warning(f"Could not fetch signal history: {e}")
        
        return {
            'ce': {
                'signal': _json_safe(self.latest_signal_ce),
                'indicators': clean_indicators(self.latest_indicators_ce),
                'info': _json_safe(self.ce_info or {}),
                'signal_history': ce_signal_history,
                'latest_eval': ce_latest_snapshot,  # Debug info for signal evaluation
            },
            'pe': {
                'signal': _json_safe(self.latest_signal_pe),
                'indicators': clean_indicators(self.latest_indicators_pe),
                'info': _json_safe(self.pe_info or {}),
                'signal_history': pe_signal_history,
                'latest_eval': pe_latest_snapshot,  # Debug info for signal evaluation
            },
            'performance': performance_stats,
            'positions': positions_list,
            'live_trading': getattr(self.live_engine, 'is_live_trading', False) if hasattr(self, 'live_engine') else False
        }

    def get_redis_tick_buffer_status(self):
        """Get Redis tick buffer status and statistics"""
        if not self.redis_tick_manager:
            return {
                'available': False,
                'status': 'Redis tick buffer not initialized',
                'error': 'HybridTickManager not available'
            }
        
        try:
            # Get comprehensive status from Redis manager
            status = self.redis_tick_manager.get_status()
            
            # Get additional performance metrics
            metrics = {
                'available': True,
                'status': 'Redis tick buffer active',
                'redis_status': status,
                'performance': {
                    'tick_processing_enabled': True,
                    'strategy_callbacks_registered': hasattr(self.redis_tick_manager, 'register_strategy_callback'),
                    'questdb_integration': status.get('questdb_status', 'Unknown')
                }
            }
            
            # Add recent tick information if available using token_type_map
            try:
                for token, tick_type in self.token_type_map.items():
                    token = str(token)
                    recent_tick = self.redis_tick_manager.get_latest_tick(token)
                    if recent_tick:
                        metrics[f'{tick_type.lower()}_latest_tick'] = {
                            'price': recent_tick.get('price', 0),
                            'timestamp': recent_tick.get('timestamp', 'N/A'),
                            'volume': recent_tick.get('volume', 0),
                            'token': token
                        }
            except Exception as e:
                metrics['tick_info_error'] = str(e)
            
            return metrics
            
        except Exception as e:
            return {
                'available': False,
                'status': f'Redis tick buffer error: {str(e)}',
                'error': str(e)
            }

