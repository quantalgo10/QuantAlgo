import pandas as pd
import numpy as np
import logging
import os
import json
import time
import threading
from datetime import datetime, timedelta
import math
from scipy.stats import norm
from scipy.optimize import brentq
import traceback
import pytz
import re
from dotenv import load_dotenv
from collections import deque
from itertools import islice
from copy import deepcopy

# Load environment variables
load_dotenv()

# 📊 Prometheus metrics integration
try:
    from src.core.metrics import get_metrics, PROMETHEUS_AVAILABLE
except ImportError:
    PROMETHEUS_AVAILABLE = False
    def get_metrics(): return None
from psycopg2.extras import RealDictCursor
from src.core.db_pool import db_connection

# 🎛️ Dynamic Parameter Optimizer
try:
    from src.engines.dynamic_param_optimizer import get_optimizer, MarketState, MarketRegime
    DYNAMIC_PARAMS_AVAILABLE = True
except ImportError:
    DYNAMIC_PARAMS_AVAILABLE = False
    def get_optimizer(instrument): return None

# Define IST timezone
IST = pytz.timezone('Asia/Kolkata')

# 🛡️ MODULE-LEVEL STARTUP TIME - Shared across all strategy instances
# This ensures warmup only happens once per backend restart, not per strategy instance
_MODULE_STARTUP_TIME = time.time()


class HighWinRateStrategy:
    """Advanced options trading strategy with Greek-based scoring and institutional flow detection."""

    # Shared across CE/PE instances so auto-calibrate sees full EQ distribution.
    _eq_calibrator = None

    @classmethod
    def _get_eq_calibrator(cls):
        if cls._eq_calibrator is None:
            from src.core.entry_quality import EQBandCalibrator
            cls._eq_calibrator = EQBandCalibrator()
        return cls._eq_calibrator
    
    def __init__(self, contract_hub, account_balance=100000):
        self.contract_hub = contract_hub
        self.account_balance = account_balance
        self.data = pd.DataFrame()
        # Maintain recent underlying prices for direction gating (5/21 EMA)
        
        # 🔗 Using centralized db_pool for PostgreSQL (v9.0 - no persistent connection needed)
        # Connection acquired/released per query via db_connection() context manager
        
        # Load ALL parameters from config file - NO HARDCODING
        self._load_strategy_parameters()
        
        # Trade management
        self.trade_state = 'IDLE'
        self.current_trade = None
        self.entry_price: float | None = None
        self.entry_time: float | None = None  # 🎯 Track when position was opened
        self.last_trade_time = None
        self.flips_today = 0  # 🎯 Track flips for daily limit
        self.pending_flip_direction = None  # 🎯 Store flip direction (CE/PE)
        
        # Track incremental volume/OI & bar interval state
        self._last_cum_volume = None
        self._last_cum_oi = None
        self._last_exit_reason = None
        self._last_entry_quality = None
        self._last_premium_sma = None
        self._last_score_details = []  # rich Paper Trade reason tags (always kept)
        self._signal_persistence_seconds = 0.0
        self._ema_check = None
        self._interval_seconds = self._parse_interval_seconds(
            self.config.get('timeframe', {}).get('strategy_interval', '1min')
        )

        # Set trading times from config (will be refined by set_instrument() for MCX vs NFO/BFO)
        self.exchange = 'MCX'
        self.instrument = 'CRUDEOIL'
        self._apply_trading_session_for_instrument(self.exchange, self.instrument)
        
        # Initialize all other parameters from config
        # Kept for config compatibility — entry day-gates are live_engine / Settings → Risk SSOT
        self.max_trades_per_day = self.config['risk_management'].get('max_trades_per_day', 50)
        self.daily_loss_cap = self.config['risk_management'].get('daily_loss_cap', 25000)
        self.daily_pnl = 0
        self.trades_today = 0
        
        # Risk management from config
        self.trailing_sl_activated = False
        
        # Market context
        self.market_regime = "UNKNOWN"
        self.support_levels = []
        self.resistance_levels = []
        
        # Dynamic adjustments
        self.volatility_factor = 1.0

    # Signal diagnostics
        self.latest_snapshot: dict | None = None
        self.signal_history: deque = deque(maxlen=200)
        self._signal_history_lock = threading.Lock()  # 🔒 Thread-safe access to signal_history
        self._last_tick_received_at: float | None = None  # 🔧 Track server time of last tick for staleness
        self._signal_sequence = 0
        self._eval_count = 0  # For periodic status print
        
        # 🎯 v9.3: Cooldown and flip protection
        self._last_signal_confirmed_time: float | None = None  # When last signal was confirmed
        self._last_flip_time: float | None = None  # When last flip occurred
        self._signal_cooldown_seconds = 30  # Min gap between confirmed signals
        self._flip_cooldown_seconds = 600  # Min gap between flips (10 min)
        
        # 🎯 SIGNAL STRENGTH SYSTEM - Require persistence before trading
        self._signal_persistence_counter = 0  # How many consecutive ticks signal has been valid
        self._signal_persistence_start_time = None  # When signal first became valid
        self._last_signal_direction = None  # Track signal direction for persistence
        self._underlying_trend = None  # Track underlying futures trend for alignment
        
        # 🔧 FIX: Track underlying prices for proper trend alignment (not option prices!)
        self._underlying_prices = deque(maxlen=50)  # Rolling window of underlying prices
        self._underlying_ema = None  # EMA of underlying prices
        
        # 🛡️ ADVANCED GRACE SYSTEM - EMA + Bands + Multi-Factor Grace
        self._persistence_grace_count = 0  # Count of "bad" ticks since last good tick
        self._persistence_grace_base = 3   # Base grace ticks
        self._persistence_grace_min = 3    # Minimum grace (never less than 3)
        self._persistence_grace_max = 11   # Maximum grace (with all bonuses)
        self._current_dynamic_grace = 3    # Current calculated grace (updated each tick)
        self._last_atr_pct = 0.0           # Cache for logging
        self._last_score_margin = 0.0      # Cache for logging
        self._persistence_saved_time = None  # Saved persistence time during grace period
        
        # 🎯 SCORE EMA - Smooths noise in score fluctuations
        self._score_ema = None             # Exponential moving average of scores
        self._score_ema_alpha = 0.3        # EMA smoothing factor (0.3 = responsive but stable)
        
        # 📊 LAST SCORE/THRESHOLD - For frontend display even during early exits
        self._last_signal_score = 0.0      # Last calculated signal score
        self._last_threshold = None        # Last calculated threshold (None until scored)
        
        # 🎯 PERCENTILE-BASED DYNAMIC THRESHOLD - Self-calibrating based on recent scores
        self._score_history = deque(maxlen=100)  # Rolling window of last 100 scores
        self._percentile_threshold = 75          # Use 75th percentile as threshold
        self._min_scores_for_percentile = 12     # Faster live warm-up; config can raise
        self._percentile_min = 0.35              # Floor: never go below 0.35
        self._percentile_max = 0.60              # Ceiling: never go above 0.60
        self._locked_threshold = None            # Freeze threshold while persistence is building
        
        # 🚦 BAND SYSTEM - GREEN/YELLOW/RED zones
        self._current_band = None          # Current band: 'GREEN', 'YELLOW', 'RED'
        self._red_streak = 0               # Consecutive RED band ticks
        self._last_delta = 0.5             # Cache last delta for band calculation
        
        # 🎯 ADAPTIVE PERSISTENCE - Dynamic based on market conditions
        self._base_persistence_seconds = 15  # Base: 15 seconds
        self._min_persistence_seconds = 5    # Minimum: 5 seconds
        self._max_persistence_seconds = 60   # Maximum: 60 seconds
        self._current_persistence_seconds = self._base_persistence_seconds
        
        # 🛡️ STARTUP WARMUP - Uses module-level time so warmup only happens once per backend restart
        # NOT per strategy instance (CE/PE strategies share the same warmup)
        self._startup_warmup_seconds = 30       # Block trades for first 30s after startup
        
        # 🎛️ DYNAMIC PARAMETER OPTIMIZER - Real-time param adjustment
        self._param_optimizer = None
        self._instrument_key = "MCX_CRUDEOIL"  # Default, updated by set_instrument()
        self._init_dynamic_optimizer()

    def _init_dynamic_optimizer(self):
        """Initialize dynamic parameter optimizer for real-time param adjustment."""
        if DYNAMIC_PARAMS_AVAILABLE:
            try:
                self._param_optimizer = get_optimizer(self._instrument_key)
                logging.info(f"🎛️ DynamicParamOptimizer initialized for {self._instrument_key}")
            except Exception as e:
                logging.warning(f"Failed to initialize DynamicParamOptimizer: {e}")
                self._param_optimizer = None
    
    @staticmethod
    def _parse_interval_seconds(interval_str: str) -> int:
        """Convert timeframe string (e.g., '1min', '5s', '5min') to seconds."""
        mapping = {'1s': 1, '5s': 5, '10s': 10, '30s': 30, '1min': 60, '1m': 60, '5min': 300, '5m': 300, '15min': 900}
        return mapping.get(str(interval_str).strip().lower(), 60)

    def _apply_trading_session_for_instrument(self, exchange: str, instrument: str):
        """Resolve accurate market hours and EOD square-off time for the active exchange/instrument."""
        exch = (exchange or 'MCX').upper()
        inst = (instrument or 'CRUDEOIL').upper()
        if exch in ('NSE', 'BSE'):
            exch_key = 'NFO' if exch == 'NSE' else 'BFO'
        else:
            exch_key = exch

        # Defaults by exchange (MCX: 09:00-23:30, EOD 23:25; NFO/BFO: 09:15-15:30, EOD 15:25)
        if exch_key == 'MCX':
            start_str, end_str, eod_str = '09:00', '23:30', os.getenv('MCX_SQUARE_OFF_TIME', '23:25')
        else:
            start_str, end_str, eod_str = '09:15', '15:30', os.getenv('NSE_SQUARE_OFF_TIME', '15:25')

        # Override from instruments.json if configured
        try:
            inst_cfg_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'config', 'instruments.json'))
            if os.path.exists(inst_cfg_path):
                with open(inst_cfg_path, 'r', encoding='utf-8') as f:
                    inst_cfg = json.load(f)
                hours = inst_cfg.get('exchanges', {}).get(exch_key, {}).get('instruments', {}).get(inst, {}).get('trading_hours', {})
                if hours.get('start') and hours.get('end'):
                    start_str = hours['start']
                    end_str = hours['end']
                    end_dt = datetime.strptime(end_str, '%H:%M')
                    eod_str = (end_dt - timedelta(minutes=5)).strftime('%H:%M')
        except Exception as e:
            logging.debug(f"Could not load instruments.json trading_hours for {exch_key}_{inst}: {e}")

        # Respect explicit instrument override trading_session if present
        override = self.config.get('instrument_overrides', {}).get(f"{exch_key}_{inst}", {})
        sess_override = override.get('trading_session', {})
        start_str = sess_override.get('start_time', start_str)
        end_str = sess_override.get('end_time', end_str)
        eod_str = sess_override.get('eod_square_off_time', eod_str)

        self.trading_start_time = datetime.strptime(start_str, '%H:%M').replace(tzinfo=IST).time()
        self.trading_end_time = datetime.strptime(end_str, '%H:%M').replace(tzinfo=IST).time()
        self.eod_square_off_time = datetime.strptime(eod_str, '%H:%M').time()
        self.config['trading_session'] = {
            'start_time': start_str,
            'end_time': end_str,
            'eod_square_off_time': eod_str,
            'timezone': 'Asia/Kolkata',
        }
        logging.info(f"🕐 Trading session for {exch_key}_{inst}: {start_str}-{end_str} (EOD square-off {eod_str} IST)")

    def set_instrument(self, exchange: str, instrument: str):
        """Set the instrument for this strategy instance."""
        self.exchange = (exchange or 'MCX').upper()
        self.instrument = (instrument or 'CRUDEOIL').upper()
        self._instrument_key = f"{self.exchange}_{self.instrument}"
        self._apply_trading_session_for_instrument(self.exchange, self.instrument)
        self._init_dynamic_optimizer()
        ov = (self.config or {}).get('instrument_overrides', {}).get(self._instrument_key, {}) or {}
        logging.info(
            f"🎯 Strategy instrument set to: {self._instrument_key} "
            f"(override SL={ov.get('stop_loss_pct')}, TP={ov.get('target_pct')}, "
            f"weights={'yes' if ov.get('signal_weights') else 'no'})"
        )

    def effective_risk_management(self) -> dict:
        """Global risk_management with venue SL/TP overrides applied (SSOT merge)."""
        rm = dict((self.config or {}).get('risk_management') or {})
        try:
            from src.core.strategy_config_manager import config_manager
            return config_manager.merge_instrument_risk(rm, getattr(self, '_instrument_key', None))
        except Exception:
            ov = (self.config or {}).get('instrument_overrides', {}).get(
                getattr(self, '_instrument_key', ''), {}
            ) or {}
            if ov.get('stop_loss_pct') is not None:
                try:
                    rm['stop_loss_percentage'] = float(ov['stop_loss_pct'])
                except (TypeError, ValueError):
                    pass
            if ov.get('target_pct') is not None:
                try:
                    rm['target_percentage'] = float(ov['target_pct'])
                except (TypeError, ValueError):
                    pass
            return rm
    
    def _update_optimizer_state(self, iv=None, regime=None, greeks=None, volume_ratio=None):
        """Update dynamic optimizer with current market state."""
        if not self._param_optimizer:
            return
        
        try:
            update_data = {}
            
            # IV
            if iv is not None:
                update_data['iv'] = iv
            
            # Regime from market_regime attribute
            if hasattr(self, 'market_regime') and self.market_regime:
                regime_map = {
                    'UPTREND': 'trending_up',
                    'DOWNTREND': 'trending_down',
                    'VOLATILE': 'volatile',
                    'RANGING': 'ranging',
                }
                update_data['regime'] = regime_map.get(self.market_regime, 'unknown')
            
            # Performance tracking
            if hasattr(self, 'trades_today'):
                update_data['trades_today'] = self.trades_today
            if hasattr(self, 'daily_pnl'):
                update_data['daily_pnl'] = self.daily_pnl
            
            # Calculate win/loss streaks from trade history
            winning_streak = 0
            losing_streak = 0
            
            # Use exact streak if injected from GlobalTradingManager
            if hasattr(self, 'current_streak') and hasattr(self, 'streak_type'):
                if self.streak_type == 'win':
                    winning_streak = self.current_streak
                elif self.streak_type == 'loss':
                    losing_streak = abs(self.current_streak)
            # Fallback to estimation based on trades today
            elif hasattr(self, 'daily_pnl') and hasattr(self, 'trades_today'):
                if self.trades_today > 0 and self.daily_pnl < 0:
                    losing_streak = self.trades_today  # Assume all recent were losses rather than capping at 3
                elif self.trades_today > 0 and self.daily_pnl > 0:
                    winning_streak = self.trades_today
            
            update_data['winning_streak'] = winning_streak
            update_data['losing_streak'] = losing_streak
            
            # Volume ratio
            if volume_ratio is not None:
                update_data['volume_vs_avg'] = volume_ratio
            
            # Time context
            now = datetime.now(IST)
            update_data['is_opening_hour'] = now.hour == 9
            update_data['is_closing_hour'] = (now.hour == 23 and now.minute < 30) or now.hour >= 15
            
            # Greeks
            if greeks:
                update_data['avg_delta'] = abs(greeks.get('delta', 0.5))
            
            self._param_optimizer.update_from_dict(update_data)
            
        except Exception as e:
            logging.debug(f"Failed to update optimizer state: {e}")
    
    def _get_optimized_params(self):
        """Get current optimized parameters from dynamic optimizer."""
        if not self._param_optimizer:
            return None
        
        try:
            return self._param_optimizer.get_optimized_params()
        except Exception as e:
            logging.debug(f"Failed to get optimized params: {e}")
            return None

    def _load_strategy_parameters(self):
        """Load all strategy parameters from PostgreSQL - SINGLE SOURCE OF TRUTH"""
        try:
            # 🎯 v10.0: Load from PostgreSQL via config_manager
            from src.core.strategy_config_manager import config_manager
            
            self.config = config_manager.get_full_config()
            
            if not self.config:
                # Fallback to JSON ONLY for fresh install (config_manager seeds DB from JSON automatically)
                logging.warning("⚠️ PostgreSQL config empty - config_manager will seed from JSON on next call")
                config_path = os.path.join(os.path.dirname(__file__), '..', 'config', 'strategy_params.json')
                config_path = os.path.abspath(config_path)
                with open(config_path, 'r') as f:
                    self.config = json.load(f)
            
            # 🛡️ VALIDATE CONFIG - Apply defaults for missing/invalid values (v9.1)
            self._validate_config()
            
            # Technical indicators
            tech_config = self.config['technical_indicators']
            self.fast_ema_period_base = tech_config['fast_ema_period']
            self.slow_ema_period_base = tech_config['slow_ema_period']
            self.rsi_period = tech_config['rsi_period']
            self.volume_ma_period = tech_config['volume_ma_period']
            self.oi_ma_period = tech_config['oi_ma_period']
            self.atr_period = tech_config['atr_period']
            self.vwap_period = tech_config['vwap_period']
            
            # Initialize actual EMA periods
            self.fast_ema_period = self.fast_ema_period_base
            self.slow_ema_period = self.slow_ema_period_base
            
            # Indicator toggles
            self.use_ema = tech_config['use_fast_ema'] and tech_config['use_slow_ema']
            self.use_rsi = tech_config['use_rsi']
            self.use_volume = tech_config['use_volume']
            self.use_oi = tech_config['use_oi']
            self.use_vwap = tech_config['use_vwap']
            self.use_atr = tech_config['use_atr']
            
            # Signal thresholds
            signal_config = self.config['signal_thresholds']
            self.volume_surge_factor = signal_config['volume_surge_factor']
            self.min_volume_increase = signal_config['min_volume_increase']
            self.min_oi_increase = signal_config['min_oi_increase']
            self.volatility_threshold = signal_config['volatility_threshold']
            
            # Greeks thresholds
            greeks_config = self.config['greeks_filters']
            self.max_delta = greeks_config['max_delta']
            self.min_delta = greeks_config['min_delta']
            self.max_theta = greeks_config['max_theta']
            self.max_iv = greeks_config['max_iv']
            
            # Risk management
            risk_config = self.config['risk_management']
            self.trailing_sl_percentage = risk_config['trailing_sl_percentage']
            self.trailing_sl_distance = risk_config['trailing_sl_distance']
            self.partial_exit_percentage = risk_config['partial_exit_percentage']
            self.partial_exit_target = risk_config['partial_exit_target']
            
            # Position sizing
            pos_config = self.config['position_sizing']
            self.base_position_size = pos_config['base_position_size']
            self.min_position_size = pos_config['min_position_size']
            
            # ADAPTIVE PERSISTENCE - Load from config (no more hardcoding!)
            persist_config = self.config.get('adaptive_persistence', {})
            self._base_persistence_seconds = persist_config.get('base_seconds', 15)
            self._min_persistence_seconds = persist_config.get('min_seconds', 5)
            self._max_persistence_seconds = persist_config.get('max_seconds', 60)
            self._current_persistence_seconds = self._base_persistence_seconds
            
            # ADAPTIVE THRESHOLD - Load percentile bounds from config
            threshold_config = self.config.get('adaptive_threshold', {})
            self._percentile_min = threshold_config.get('percentile_min', 0.35)
            self._percentile_max = threshold_config.get('percentile_max', 0.60)
            self._percentile_threshold = threshold_config.get('percentile_target', 75)
            self._min_scores_for_percentile = threshold_config.get('min_scores_for_percentile', 20)
            
            logging.info("✅ Strategy parameters loaded from PostgreSQL (bounds + seed)")
            logging.info(f"📊 EMA: {self.fast_ema_period_base}/{self.slow_ema_period_base}, RSI: {self.rsi_period}, ATR: {self.atr_period}")
            logging.info(
                f"⏱️ Persistence clamps: {self._min_persistence_seconds}-{self._max_persistence_seconds}s "
                f"(seed={self._base_persistence_seconds}s; live = optimizer/market)"
            )
            logging.info(
                f"🎯 Threshold clamps: {self._percentile_min:.2f}-{self._percentile_max:.2f} "
                f"(live = {self._percentile_threshold}th pctl after {self._min_scores_for_percentile} scores)"
            )
            
        except Exception as e:
            logging.error(f" Failed to load strategy parameters: {e}")
            raise Exception(f"Cannot load strategy configuration: {e}")

    def _validate_config(self):
        """
        CONFIG VALIDATION (v9.1) - Ensure all required fields exist with sensible defaults
        
        Prevents crashes from missing/invalid config values.
        Logs warnings for any defaults applied.
        """
        defaults = {
            'technical_indicators': {
                'fast_ema_period': 5,
                'slow_ema_period': 21,
                'rsi_period': 9,
                'atr_period': 14,
                'vwap_period': 20,
                'volume_ma_period': 5,
                'oi_ma_period': 5,
                'use_fast_ema': True,
                'use_slow_ema': True,
                'use_rsi': True,
                'use_atr': True,
                'use_vwap': True,
                'use_volume': True,
                'use_oi': True,
            },
            'signal_thresholds': {
                'rsi_oversold': 25,
                'rsi_overbought': 75,
                'base_threshold': 0.50,
                'min_threshold': 0.40,
                'max_threshold': 0.70,
                'volume_surge_factor': 2.5,
                'min_volume_increase': 0.4,
                'min_oi_increase': 0.6,
                'volatility_threshold': 0.02,
            },
            'greeks_filters': {
                'max_delta': 0.7,
                'min_delta': 0.15,
                'max_theta': -0.7,
                'max_iv': 0.7,
                'min_iv': 0.05,
            },
            'risk_management': {
                'stop_loss_percentage': 0.20,
                'target_percentage': 0.40,
                'trailing_sl_percentage': 0.20,
                'trailing_sl_distance': 0.10,
                'partial_exit_percentage': 0.50,
                'partial_exit_target': 0.20,
                'daily_loss_cap': 2000,
                'max_trades_per_day': 6,
            },
            'position_sizing': {
                'base_position_size': 0.02,
                'min_position_size': 1,
            },
            'trading_session': {
                'start_time': '09:00',
                'end_time': '23:30',
                'eod_square_off_time': '23:25',
            },
            'data_requirements': {
                'min_data_for_signals': 20,
                'max_data_retention': 500,
            },
            'entry_quality': {
                'enabled': True,
                'bands': {
                    'excellent': 80,
                    'good': 70,
                    'caution': 60,
                    'reject_below': 60,
                },
                'caution': {
                    'threshold_boost': 0.05,
                    'persistence_mult': 1.25,
                },
                'auto_calibrate': False,
                'auto_calibrate_min_samples': 80,
                'allow_single_leg_warm': False,
            },
        }
        
        applied_defaults = []
        
        # Apply defaults for missing/empty sections (fail-closed: never leave {})
        for section, section_defaults in defaults.items():
            cur = self.config.get(section)
            if not isinstance(cur, dict) or not cur:
                self.config[section] = deepcopy(section_defaults)
                applied_defaults.append(f"Section '{section}' (entire section)")
                continue
            for key, default_value in section_defaults.items():
                if key not in self.config[section]:
                    self.config[section][key] = deepcopy(default_value) if isinstance(default_value, dict) else default_value
                    applied_defaults.append(f"{section}.{key}={default_value}")
                else:
                    value = self.config[section][key]
                    if isinstance(default_value, (int, float)) and not isinstance(value, (int, float)):
                        try:
                            self.config[section][key] = type(default_value)(value)
                        except (ValueError, TypeError):
                            self.config[section][key] = default_value
                            applied_defaults.append(f"{section}.{key}={default_value} (invalid type)")
        
        # Log applied defaults
        if applied_defaults:
            logging.warning(f"⚠️ Config validation applied {len(applied_defaults)} defaults:")
            for d in applied_defaults[:10]:  # Limit log output
                logging.warning(f"   - {d}")
            if len(applied_defaults) > 10:
                logging.warning(f"   ... and {len(applied_defaults) - 10} more")
        else:
            logging.info("✅ Config validation passed - all required fields present")

    def _get_instrument_from_postgresql(self, symbol):
        """
        STRICT PostgreSQL-only instrument resolution using db_pool (v9.0)
        Query the instruments table for symbol details
        Uses centralized connection pool for efficient connection management.
        
        Supports ALL exchanges: MCX, NFO, BSE, etc.
        """
        try:
            with db_connection() as conn:
                with conn.cursor(cursor_factory=RealDictCursor) as cursor:
                    # 🔥 AUTO-DETECT EXCHANGE from symbol prefix
                    # NIFTY/BANKNIFTY/FINNIFTY → NFO
                    # CRUDEOIL/NATURALGAS/GOLD/SILVER → MCX
                    # SENSEX → BFO
                    if symbol.startswith(('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY')):
                        exchange = 'NFO'
                    elif symbol.startswith(('SENSEX',)):
                        exchange = 'BFO'
                    else:
                        exchange = 'MCX'  # Default for CRUDEOIL, NATURALGAS, etc.
                    
                    logging.info(f"🔍 Looking up {symbol} on {exchange}")
                    
                    # Query instruments table for the symbol
                    cursor.execute("""
                        SELECT symbol, strike, expiry, instrumenttype, exch_seg, lotsize
                        FROM instruments 
                        WHERE symbol = %s AND exch_seg = %s
                        ORDER BY expiry DESC, strike ASC
                        LIMIT 1
                    """, (symbol, exchange))
                    
                    result = cursor.fetchone()
                    if not result:
                        raise ValueError(f"Symbol {symbol} not found in PostgreSQL instruments table for {exchange}")
                    
                    logging.info(f"✅ Found instrument in PostgreSQL: {dict(result)}")
                    return dict(result)
                
        except Exception as e:
            logging.error(f"❌ PostgreSQL query error for symbol {symbol}: {e}")
            raise

    def _resolve_symbol_from_postgresql(self, symbol):
        """
        STRICT: Resolve symbol details from PostgreSQL only
        NO fallbacks to synthetic symbols
        """
        instrument = self._get_instrument_from_postgresql(symbol)
        
        # 🏗️ FIX STRIKE PRICE: Only MCX stores strike * 100 (paise), NSE/BSE use actual values
        raw_strike = float(instrument['strike'])
        exchange = instrument.get('exch_seg', '').upper()
        
        # Only divide by 100 for MCX instruments (stored in paise)
        # NFO/BFO (NSE/BSE options) store strikes as actual values
        if exchange == 'MCX' and raw_strike > 10000:
            strike_price = raw_strike / 100
            logging.info(f"🔧 MCX strike adjusted from {raw_strike} to {strike_price}")
        else:
            strike_price = raw_strike
            
        expiry_date = instrument['expiry']
        
        # 🏗️ HANDLE BOTH datetime.date AND datetime.datetime FROM POSTGRESQL
        if isinstance(expiry_date, datetime):
            # Already a datetime object, just ensure it's timezone-aware (IST)
            if expiry_date.tzinfo is None:
                expiry_date = pytz.timezone('Asia/Kolkata').localize(expiry_date)
        else:
            # It's a date object, convert to datetime and add timezone
            expiry_date = datetime.combine(expiry_date, datetime.min.time())
            expiry_date = pytz.timezone('Asia/Kolkata').localize(expiry_date)
        
        logging.info(f"✅ PostgreSQL resolved: Strike={strike_price}, Expiry={expiry_date}")
        return strike_price, expiry_date

    def update_parameters(self, params):
        """Update parameters dynamically, also save to config file for persistence"""
        try:
            logging.info(f"Received parameters for update: {params}")

            # Update technical indicators in memory
            if 'fast_ema_period' in params:
                self.fast_ema_period_base = int(params['fast_ema_period'])
                self.config['technical_indicators']['fast_ema_period'] = self.fast_ema_period_base
                
            if 'slow_ema_period' in params:
                self.slow_ema_period_base = int(params['slow_ema_period'])
                self.config['technical_indicators']['slow_ema_period'] = self.slow_ema_period_base
                
            if 'rsi_period' in params:
                self.rsi_period = int(params['rsi_period'])
                self.config['technical_indicators']['rsi_period'] = self.rsi_period
                
            if 'vwap_period' in params:
                self.vwap_period = int(params['vwap_period'])
                self.config['technical_indicators']['vwap_period'] = self.vwap_period
                
            if 'atr_period' in params:
                self.atr_period = int(params['atr_period'])
                self.config['technical_indicators']['atr_period'] = self.atr_period

            # Update indicator toggles
            use_fast_ema = str(params.get('use_fast_ema', 'true')).lower() == 'true'
            use_slow_ema = str(params.get('use_slow_ema', 'true')).lower() == 'true'
            self.use_ema = use_fast_ema and use_slow_ema
            self.config['technical_indicators']['use_fast_ema'] = use_fast_ema
            self.config['technical_indicators']['use_slow_ema'] = use_slow_ema

            self.use_rsi = str(params.get('use_rsi', 'true')).lower() == 'true'
            self.use_vwap = str(params.get('use_vwap', 'true')).lower() == 'true'
            self.use_atr = str(params.get('use_atr', 'true')).lower() == 'true'
            
            self.config['technical_indicators']['use_rsi'] = self.use_rsi
            self.config['technical_indicators']['use_vwap'] = self.use_vwap
            self.config['technical_indicators']['use_atr'] = self.use_atr

            # Always enabled (required for strategy)
            self.use_volume = True
            self.use_oi = True

            logging.info(f"Strategy parameters updated successfully")
            
        except Exception as e:
            logging.error(f"Error updating parameters: {e}")
            logging.error(traceback.format_exc())

    def calculate_vwap(self, data):
        typical_price = (data['high'] + data['low'] + data['close']) / 3
        volume_price = typical_price * data['volume']
        cumulative_volume = data['volume'].rolling(window=self.vwap_period).sum().replace(0, np.nan)
        cumulative_volume_price = volume_price.rolling(window=self.vwap_period).sum()
        vwap = cumulative_volume_price / cumulative_volume
        return vwap.fillna(data['ltp'])

    def bootstrap_candles(self, df: pd.DataFrame):
        """
        Seed strategy candle history with real historical OHLCV bars (e.g., 1-minute candles
        fetched from SmartAPI at startup) so EMAs, RSI, MACD, VWAP, and ATR are accurate immediately.
        """
        try:
            if df is None or df.empty:
                return False

            work = df.copy()
            if 'timestamp' not in work.columns:
                return False

            work['timestamp'] = pd.to_datetime(work['timestamp'])
            if work['timestamp'].dt.tz is None:
                work['timestamp'] = work['timestamp'].dt.tz_localize(IST)
            else:
                work['timestamp'] = work['timestamp'].dt.tz_convert(IST)

            for col in ('open', 'high', 'low', 'close'):
                work[col] = pd.to_numeric(work[col], errors='coerce')
            work['ltp'] = work['close']
            work['volume'] = pd.to_numeric(work['volume'], errors='coerce').fillna(0.0) if 'volume' in work.columns else 0.0
            work['oi'] = pd.to_numeric(work['oi'], errors='coerce').fillna(0.0) if 'oi' in work.columns else 0.0
            work['oi_change'] = 0.0
            work['best_bid'] = None
            work['best_ask'] = None
            work['total_buy_qty'] = 0
            work['total_sell_qty'] = 0
            work['received_at'] = time.time()

            work = work.dropna(subset=['open', 'high', 'low', 'close']).sort_values('timestamp')
            if work.empty:
                return False

            max_retention = self.config['data_requirements']['max_data_retention']
            if len(work) > max_retention:
                work = work.tail(max_retention)

            self.data = work.reset_index(drop=True)
            # Reset incremental day-volume baseline so the next live tick tracks delta cleanly
            self._last_cum_volume = None
            self._last_cum_oi = None
            self._recompute_indicators()
            logging.info(f"✅ Bootstrapped {len(self.data)} historical candles into strategy ({self.instrument})")
            return True
        except Exception as e:
            logging.error(f"Error in bootstrap_candles: {e}")
            return False

    def update_data(self, tick_data):
        try:
            # STRICT: Require exchange_timestamp in milliseconds (SmartAPI format)
            if 'exchange_timestamp' not in tick_data:
                if 'timestamp' in tick_data:
                    try:
                        ts = tick_data['timestamp']
                        if isinstance(ts, (int, float)):
                            tick_data['exchange_timestamp'] = int(ts * 1000) if ts < 1e12 else int(ts)
                        else:
                            tick_data['exchange_timestamp'] = int(time.time() * 1000)
                    except Exception:
                        tick_data['exchange_timestamp'] = int(time.time() * 1000)
                else:
                    logging.warning("⚠️ Missing exchange_timestamp - using server time as fallback")
                    tick_data['exchange_timestamp'] = int(time.time() * 1000)

            utc_timestamp = datetime.fromtimestamp(int(tick_data['exchange_timestamp']) / 1000, tz=pytz.UTC)
            ist_timestamp = utc_timestamp.astimezone(IST)

            # Server receive timestamp for staleness check
            received_at = tick_data.get('received_at', time.time())
            self._last_tick_received_at = received_at

            ltp = float(tick_data['last_traded_price']) / 100.0
            if ltp <= 0:
                return

            # Convert cumulative daily volume into per-tick / per-candle incremental volume
            cum_volume = float(tick_data.get('volume_trade_for_the_day', 0) or 0)
            if self._last_cum_volume is None:
                delta_vol = 0.0
            elif cum_volume >= self._last_cum_volume:
                delta_vol = cum_volume - self._last_cum_volume
            else:
                delta_vol = cum_volume
            self._last_cum_volume = cum_volume

            current_oi = float(tick_data.get('open_interest', 0) or 0)
            self._last_cum_oi = current_oi

            best_bid = float(tick_data['best_5_buy_data'][0]['price']) / 100.0 if tick_data.get('best_5_buy_data') else None
            best_ask = float(tick_data['best_5_sell_data'][0]['price']) / 100.0 if tick_data.get('best_5_sell_data') else None
            buy_qty = float(tick_data.get('total_buy_quantity', 0) or 0)
            sell_qty = float(tick_data.get('total_sell_quantity', 0) or 0)
            oi_change = float(tick_data.get('open_interest_change_percentage', 0) or 0)

            # Aggregate ticks into real timeframe candles (default 1min = 60s)
            interval_s = getattr(self, '_interval_seconds', 60) or 60
            bucket_epoch = (int(ist_timestamp.timestamp()) // interval_s) * interval_s
            candle_ts = datetime.fromtimestamp(bucket_epoch, tz=pytz.UTC).astimezone(IST)

            same_candle = False
            if not self.data.empty:
                try:
                    last_ts = self.data['timestamp'].iloc[-1]
                    last_epoch = int(pd.Timestamp(last_ts).timestamp())
                    last_bucket = (last_epoch // interval_s) * interval_s
                    same_candle = (last_bucket == bucket_epoch)
                except Exception:
                    same_candle = False

            if same_candle:
                idx = self.data.index[-1]
                self.data.at[idx, 'received_at'] = received_at
                self.data.at[idx, 'ltp'] = ltp
                self.data.at[idx, 'close'] = ltp
                self.data.at[idx, 'high'] = max(float(self.data.at[idx, 'high']), ltp)
                self.data.at[idx, 'low'] = min(float(self.data.at[idx, 'low']), ltp)
                self.data.at[idx, 'volume'] = float(self.data.at[idx, 'volume'] or 0) + delta_vol
                self.data.at[idx, 'oi'] = current_oi
                self.data.at[idx, 'oi_change'] = oi_change
                self.data.at[idx, 'best_bid'] = best_bid
                self.data.at[idx, 'best_ask'] = best_ask
                self.data.at[idx, 'total_buy_qty'] = buy_qty
                self.data.at[idx, 'total_sell_qty'] = sell_qty
            else:
                tick_df = pd.DataFrame([{
                    'timestamp': candle_ts,
                    'received_at': received_at,
                    'ltp': ltp,
                    'high': ltp,
                    'low': ltp,
                    'open': ltp,
                    'close': ltp,
                    'volume': delta_vol,
                    'oi': current_oi,
                    'oi_change': oi_change,
                    'best_bid': best_bid,
                    'best_ask': best_ask,
                    'total_buy_qty': buy_qty,
                    'total_sell_qty': sell_qty,
                }])
                self.data = pd.concat([self.data, tick_df], ignore_index=True)

            max_retention = self.config['data_requirements']['max_data_retention']
            if len(self.data) > max_retention:
                self.data = self.data.tail(max_retention).reset_index(drop=True)

            self._recompute_indicators()

        except Exception as e:
            logging.error(f"Error in update_data: {str(e)}")
            logging.error(traceback.format_exc())

    def _recompute_indicators(self):
        """Recompute EMAs, MACD, RSI, VWAP, volume/OI MAs, ATR, and market regime on candle bars."""
        try:
            if len(self.data) >= 3:
                # Calculate basic EMAs first (always available)
                self.data['fast_ema'] = self.data['ltp'].ewm(span=self.fast_ema_period_base, adjust=False).mean()
                self.data['slow_ema'] = self.data['ltp'].ewm(span=self.slow_ema_period_base, adjust=False).mean()

                # Premium SMAs (evidence / chart) — EQ uses completed-bar features separately
                for _p in (18, 50, 200):
                    col = f'sma_{_p}'
                    if len(self.data) >= _p:
                        self.data[col] = self.data['ltp'].rolling(window=_p, min_periods=_p).mean()
                    else:
                        self.data[col] = float('nan')
                
                # Calculate MACD (12, 26, 9)
                if len(self.data) >= 26:
                    ema_12 = self.data['ltp'].ewm(span=12, adjust=False).mean()
                    ema_26 = self.data['ltp'].ewm(span=26, adjust=False).mean()
                    self.data['macd'] = ema_12 - ema_26
                    self.data['macd_signal'] = self.data['macd'].ewm(span=9, adjust=False).mean()
                    self.data['macd_histogram'] = self.data['macd'] - self.data['macd_signal']
                    self.data['macd_warmup'] = False
                else:
                    self.data['macd'] = 0.0
                    self.data['macd_signal'] = 0.0
                    self.data['macd_histogram'] = 0.0
                    self.data['macd_warmup'] = True
                    if len(self.data) == 3:
                        logging.info(f"⏳ MACD warmup: {len(self.data)}/26 candles")
                
                # Calculate RSI when enough data is available
                if len(self.data) >= self.rsi_period:
                    self.data['rsi'] = self.calculate_rsi(self.data, self.rsi_period)
                else:
                    self.data['rsi'] = 50.0
                
                # Calculate volume and OI moving averages
                if len(self.data) >= self.volume_ma_period:
                    self.data['volume_ma'] = self.calculate_volume_ma(self.data, self.volume_ma_period)
                    self.data['oi_ma'] = self.calculate_oi_ma(self.data, self.oi_ma_period)
                else:
                    self.data['volume_ma'] = self.data['volume']
                    self.data['oi_ma'] = self.data['oi']
                
                # Calculate VWAP
                if len(self.data) >= self.vwap_period:
                    self.data['vwap'] = self.calculate_vwap(self.data)
                else:
                    self.data['vwap'] = self.data['ltp']
                
                # Calculate ATR when enough data is available
                if len(self.data) >= self.atr_period:
                    atr = self.calculate_atr(self.data, self.atr_period)
                    self.data['atr'] = atr
                    cur_ltp = float(self.data['ltp'].iloc[-1]) or 1.0
                    self.volatility_factor = float(atr.iloc[-1]) / cur_ltp / self.volatility_threshold
                    self.volatility_factor = max(0.5, min(2.0, self.volatility_factor))
                    
                    if cur_ltp > 0:
                        self._last_atr_pct = (float(atr.iloc[-1]) / cur_ltp) * 100.0
                    
                    self.fast_ema_period = int(self.fast_ema_period_base * self.volatility_factor)
                    self.slow_ema_period = int(self.slow_ema_period_base * self.volatility_factor)
                else:
                    if len(self.data) >= 3:
                        price_range = self.data['high'].iloc[-3:].max() - self.data['low'].iloc[-3:].min()
                        simple_atr = price_range / 3
                        self.data['atr'] = simple_atr
                        self.volatility_factor = 1.0
                    else:
                        self.data['atr'] = 0.01
                        self.volatility_factor = 1.0
                
                # Market context analysis - only when enough data
                min_context_data = max(self.slow_ema_period_base, self.config['market_context']['trend_detection']['min_data_for_context'])
                if len(self.data) >= min_context_data:
                    try:
                        self.market_regime = self.analyze_market_context()
                        if self._param_optimizer and self.market_regime:
                            regime_map = {
                                'UPTREND': 'trending_up',
                                'DOWNTREND': 'trending_down',
                                'VOLATILE': 'volatile',
                                'RANGING': 'ranging',
                            }
                            self._param_optimizer.update_from_dict({
                                'regime': regime_map.get(self.market_regime, 'unknown')
                            })
                    except Exception as ctx_err:
                        logging.debug(f"Market context analysis failed (startup): {ctx_err}")
                        self.market_regime = "RANGING"
                else:
                    self.market_regime = "RANGING"
                
                # Support/resistance - graceful handling
                try:
                    self.find_support_resistance(self.data)
                except Exception as sr_err:
                    logging.debug(f"Support/resistance calc failed: {sr_err}")
                    self.support_levels = [self.data['low'].iloc[-1]] if not self.data.empty else [0]
                    self.resistance_levels = [self.data['high'].iloc[-1]] if not self.data.empty else [0]
        except Exception as e:
            logging.error(f"Error in _recompute_indicators: {e}")

    def calculate_rsi(self, data, period):
        delta = data['close'].diff()
        gain = (delta.where(delta > 0, 0)).rolling(window=period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
        rs = gain / loss.replace(0, np.nan)
        rsi = 100 - (100 / (1 + rs))
        # When loss == 0 and gain > 0, RSI is 100; when flat (both 0), 50
        rsi = rsi.where(loss != 0, np.where(gain > 0, 100.0, 50.0))
        return rsi.fillna(50.0)

    def calculate_volume_ma(self, data, period):
        return data['volume'].rolling(window=period).mean()

    def calculate_oi_ma(self, data, period):
        return data['oi'].rolling(window=period).mean()

    def calculate_atr(self, data, period):
        high_low = data['high'] - data['low']
        high_close = np.abs(data['high'] - data['close'].shift())
        low_close = np.abs(data['low'] - data['close'].shift())
        true_range = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        return true_range.rolling(window=period).mean()

    def analyze_market_context(self):
        # 🏗️ GRACEFUL: Use available data, with fallbacks during startup
        min_required = max(self.slow_ema_period_base, self.config['market_context']['trend_detection']['min_data_for_context'])
        
        if len(self.data) < min_required:
            logging.debug(f"Market context: Using default (need {min_required}, have {len(self.data)})")
            return "RANGING"  # Safe default during startup
        
        try:
            volatility = self.calculate_atr(self.data, min(self.atr_period, len(self.data))).iloc[-1] / self.data['ltp'].iloc[-1]
            sma_period = min(self.slow_ema_period_base, len(self.data))
            sma = self.data['ltp'].rolling(window=sma_period).mean()
            current_price = self.data['ltp'].iloc[-1]
            current_sma = sma.iloc[-1]
            
            # Get trend thresholds from config
            trend_config = self.config['market_context']['trend_detection']
            
            if volatility > self.volatility_threshold:
                return "VOLATILE"
            elif current_price > current_sma * trend_config['uptrend_threshold']:
                return "UPTREND"
            elif current_price < current_sma * trend_config['downtrend_threshold']:
                return "DOWNTREND"
            else:
                return "RANGING"
        except Exception as e:
            logging.debug(f"Market context calculation error: {e}")
            return "RANGING"  # Safe fallback

    def _calculate_dynamic_grace(self, score: float, threshold: float, elapsed_seconds: float = 0, delta: float = 0.5) -> int:
        """
        🎯 MULTI-FACTOR DYNAMIC GRACE - Comprehensive protection against noise
        
        Factors:
        1. Base grace: 3 ticks minimum
        2. Time bonus: +1 per 5 seconds persisted (max +5)
        3. ATR bonus: +1 if ATR > 30%, +2 if ATR > 50%
        4. Delta bonus: +1 if delta is optimal (0.35-0.65)
        
        Returns: Number of grace ticks (3-11)
        """
        base_grace = self._persistence_grace_base  # 3
        
        # === FACTOR 1: TIME BONUS - Reward persistence ===
        time_bonus = min(5, int(elapsed_seconds / 5))  # +1 per 5s, max +5
        
        # === FACTOR 2: ATR BONUS - High volatility needs more grace ===
        atr_pct = self._last_atr_pct
        if atr_pct > 50:
            atr_bonus = 2     # Very volatile - need more tolerance
        elif atr_pct > 30:
            atr_bonus = 1     # High volatility
        else:
            atr_bonus = 0     # Normal/calm
        
        # === FACTOR 3: DELTA BONUS - Optimal delta gets bonus ===
        if 0.35 <= delta <= 0.65:
            delta_bonus = 1   # Optimal delta range
        else:
            delta_bonus = 0   # Suboptimal delta
        
        # === CALCULATE FINAL GRACE ===
        total_grace = base_grace + time_bonus + atr_bonus + delta_bonus
        total_grace = max(self._persistence_grace_min, min(total_grace, self._persistence_grace_max))
        
        # Cache for use in grace checks
        self._current_dynamic_grace = total_grace
        self._last_score_margin = score - threshold
        
        logging.debug(f"🎯 Grace calc: base={base_grace} +time={time_bonus} +atr={atr_bonus} +delta={delta_bonus} = {total_grace}")
        
        return total_grace
    
    def _calculate_score_ema(self, current_score: float) -> float:
        """
        📊 SCORE EMA - Smooths score fluctuations to filter noise
        
        Uses exponential moving average with alpha=0.3
        - Responsive enough to catch real changes
        - Smooth enough to ignore single-tick noise
        """
        if self._score_ema is None:
            self._score_ema = current_score
        else:
            self._score_ema = self._score_ema_alpha * current_score + (1 - self._score_ema_alpha) * self._score_ema
        return self._score_ema
    
    def _calculate_band(self, score_ema: float, locked_threshold: float, atr_pct: float, delta: float) -> tuple:
        """
        🚦 BAND SYSTEM - Determines GREEN/YELLOW/RED zone
        
        Dynamic bands based on:
        - ATR: High volatility = wider yellow band
        - Delta: Optimal delta = wider yellow band
        
        Returns: (band, yellow_floor)
        """
        # Base yellow floor
        base_floor = locked_threshold - 0.06  # e.g., 0.600 - 0.06 = 0.54
        
        # ATR adjustment (high ATR = wider band = more tolerance)
        atr_adjustment = min(0.06, atr_pct / 100 * 0.12)
        # ATR 48% → 0.0576 extra tolerance
        
        # Delta adjustment (optimal delta = wider band)
        delta_adjustment = 0.02 if 0.35 <= delta <= 0.65 else 0
        
        # Final yellow floor
        yellow_floor = base_floor - atr_adjustment - delta_adjustment
        
        # Determine band
        if score_ema >= locked_threshold:
            band = "GREEN"
        elif score_ema >= yellow_floor:
            band = "YELLOW"
        else:
            band = "RED"
        
        self._current_band = band
        return band, yellow_floor
    
    def _reset_persistence_state(self):
        """
        🔄 RESET ALL PERSISTENCE STATE - Clean slate for new signals
        Call this when signal is confirmed, broken, or manually reset
        """
        self._signal_persistence_start_time = None
        self._last_signal_direction = None
        self._persistence_grace_count = 0
        self._red_streak = 0
        self._score_ema = None
        self._current_band = None
        self._locked_threshold = None
        logging.debug("🔄 Persistence state reset")

    def _record_prometheus_signal(self, option_type: str, score: float, status: str = "generated"):
        """
        📊 Record signal metrics to Prometheus for Grafana dashboards.
        
        Args:
            option_type: 'CE' or 'PE'
            score: Signal score (0-1)
            status: 'generated', 'rejected', 'executed'
        """
        if not PROMETHEUS_AVAILABLE:
            return
        
        try:
            metrics = get_metrics()
            if not metrics:
                return
            
            # Record signal
            metrics.record_signal(option_type, score, status)
            
            # Update indicator values for dashboard
            metrics.set_indicator('signal_score', option_type, score)
            metrics.set_indicator('threshold', option_type, self._last_threshold)
            
            logging.debug(f"📊 Prometheus signal recorded: {option_type} score={score:.3f} status={status}")
            
        except Exception as e:
            logging.debug(f"Failed to record Prometheus signal metrics: {e}")

    def find_support_resistance(self, data):
        # 🏗️ GRACEFUL: Handle various data sizes
        if data.empty:
            logging.debug("Empty data for support/resistance calculation")
            self.support_levels = []
            self.resistance_levels = []
            return
        
        try:
            # Use available data, minimum 5 periods for meaningful calculation
            lookback = min(
                self.config['market_context']['trend_detection']['support_resistance_lookback'], 
                len(data) - 1, 
                5
            )
            if lookback < 5:
                # For very limited data, use current high/low
                self.support_levels = [data['low'].iloc[-1]]
                self.resistance_levels = [data['high'].iloc[-1]]
            else:
                self.support_levels = [data['low'].rolling(window=lookback).min().iloc[-1]]
                self.resistance_levels = [data['high'].rolling(window=lookback).max().iloc[-1]]
        except Exception as e:
            logging.debug(f"Support/resistance calculation error: {e}")
            # Safe fallback
            if not data.empty:
                self.support_levels = [data['low'].iloc[-1]]
                self.resistance_levels = [data['high'].iloc[-1]]
            else:
                self.support_levels = []
                self.resistance_levels = []

    def is_valid_trading_time(self):
        current_time = datetime.now(IST).time()
        return self.trading_start_time <= current_time <= self.trading_end_time

    def is_entry_allowed_by_time(self):
        """Allow new entries only inside active session hours and before EOD square-off cutoff."""
        current_time = datetime.now(IST).time()
        return (self.trading_start_time <= current_time <= self.trading_end_time) and (current_time < self.eod_square_off_time)

    def _update_underlying_trend(self, current_underlying_price):
        """Continuously update live underlying EMA and trend direction for SignalExecutor & alignment."""
        if current_underlying_price is None:
            return
        try:
            price = float(current_underlying_price)
            if price <= 0:
                return
            self._underlying_prices.append(price)
            if len(self._underlying_prices) >= 10:
                alpha = 2 / (21 + 1)
                if self._underlying_ema is None:
                    self._underlying_ema = sum(self._underlying_prices) / len(self._underlying_prices)
                else:
                    self._underlying_ema = alpha * price + (1 - alpha) * self._underlying_ema
                if price > self._underlying_ema * 1.0003:
                    self._underlying_trend = 'bullish'
                elif price < self._underlying_ema * 0.9997:
                    self._underlying_trend = 'bearish'
                else:
                    self._underlying_trend = 'neutral'
                self._ema_check = f"Price={price:.2f} vs EMA21={self._underlying_ema:.2f}"
            else:
                self._underlying_trend = 'neutral'
                self._ema_check = f"Warming up ({len(self._underlying_prices)}/10)"
        except Exception as e:
            logging.debug(f"Underlying trend update failed: {e}")

    def _current_atr_and_multiplier(self, current_iv=None):
        """Return (atr_or_none, atr_multiplier) from current data and regime."""
        risk_config = self.config.get('risk_management', {})
        if self.market_regime in ("UPTREND", "DOWNTREND"):
            mult = float(risk_config.get('atr_multiplier_trending', 2.0)) * float(self.volatility_factor)
        else:
            mult = float(risk_config.get('atr_multiplier_ranging', 1.2)) * float(self.volatility_factor)
        mult *= float(self._get_iv_risk_multiplier(current_iv, 'stop_loss'))
        atr_val = None
        if not self.data.empty and 'atr' in self.data.columns and len(self.data) >= self.atr_period:
            raw_atr = self.data['atr'].iloc[-1]
            if raw_atr is not None and not pd.isna(raw_atr) and float(raw_atr) > 0:
                atr_val = float(raw_atr)
        return atr_val, mult

    def check_exit_conditions(self, opposite_strategy=None, include_price_exits: bool = True):
        """Return 'EXIT' if SL/trailing/target/EOD hit, 'EXIT_AND_FLIP' for reversal.

        Uses the shared src.core.exit_rules engine (hybrid ATR stop clamped to
        [min_stop_distance_percentage, stop_loss_percentage] + trailing stop +
        profit ladder) so Live and Paper modes evaluate the exact same levels.

        include_price_exits=False (paper mode): skip SL/TP/trail so PaperTrader is the
        single price-exit owner; still evaluate EOD square-off and reversal flip.
        """
        from src.core.exit_rules import (
            profit_ladder_trail_distance,
            resolve_stop_and_targets,
            should_arm_trail,
            trailing_stop,
        )

        if self.trade_state != 'OPEN' or self.entry_price is None or self.data.empty:
            self._tracked_entry_for_exit = None
            return None

        current_price = float(self.data['ltp'].iloc[-1])
        risk_cfg = self.effective_risk_management()
        current_iv = None
        try:
            if 'iv' in self.data.columns and not pd.isna(self.data['iv'].iloc[-1]):
                current_iv = float(self.data['iv'].iloc[-1])
        except Exception:
            current_iv = None
        atr_val, atr_mult = self._current_atr_and_multiplier(current_iv)

        # Initialize per-trade tracking state when a new entry is opened
        if getattr(self, '_tracked_entry_for_exit', None) != self.entry_price:
            levels = resolve_stop_and_targets(
                self.entry_price,
                risk_cfg,
                atr=atr_val,
                atr_multiplier=atr_mult,
                regime=getattr(self, 'market_regime', None),
                iv=current_iv,
                signal_score=getattr(self, '_last_signal_score', None),
                threshold=getattr(self, '_last_threshold', None),
            )
            self._tracked_entry_for_exit = self.entry_price
            self._active_sl_price = levels.stop_price
            self._active_tp_price = levels.target_price
            self._partial_trigger_price = levels.partial_price
            self._base_trail_dist = levels.trail_distance
            self._stop_distance = levels.stop_distance
            self._peak_price = max(float(self.entry_price), current_price)
            self._trail_active = False
            self._partial_reached = False
            self.stop_loss = self._active_sl_price
            self.target = self._active_tp_price

        if current_price > getattr(self, '_peak_price', self.entry_price):
            self._peak_price = current_price

        # Dynamic trail arm: R * stop_distance (regime/IV/score scaled) — not a fixed %
        if current_price >= self._partial_trigger_price:
            self._partial_reached = True
        if should_arm_trail(
            self.entry_price,
            current_price,
            getattr(self, '_stop_distance', None),
            risk_cfg,
            regime=getattr(self, 'market_regime', None),
            iv=current_iv,
            signal_score=getattr(self, '_last_signal_score', None),
            threshold=getattr(self, '_last_threshold', None),
            partial_price=self._partial_trigger_price,
        ):
            self._trail_active = True

        if self._trail_active:
            eff_trail_dist = profit_ladder_trail_distance(
                self.entry_price, self._peak_price, risk_cfg, default_distance=self._base_trail_dist
            )
            self._active_sl_price = trailing_stop(
                entry_price=self.entry_price,
                peak_price=self._peak_price,
                current_stop=self._active_sl_price,
                trail_distance=eff_trail_dist,
                trail_active=True,
                partial_done=self._partial_reached,
            )

        sl_price = self._active_sl_price
        target_price = self._active_tp_price
        self.stop_loss = sl_price
        self.target = target_price

        # End-of-day square-off from config (exchange-aware via set_instrument)
        if datetime.now(IST).time() >= self.eod_square_off_time:
            self._last_exit_reason = 'eod_square_off'
            logging.info(f"🕐 EOD Square-off triggered at {datetime.now(IST).time()} (cutoff {self.eod_square_off_time})")
            return 'EXIT'

        if include_price_exits:
            if current_price <= sl_price:
                self._last_exit_reason = 'trailing_sl' if self._trail_active and sl_price > self.entry_price * (1.0 - float(risk_cfg['stop_loss_percentage'])) else 'stop_loss'
                pnl_pct = ((current_price - self.entry_price) / self.entry_price) * 100
                logging.info(f"🛑 {self._last_exit_reason.upper()} HIT: Entry=₹{self.entry_price:.2f}, Current=₹{current_price:.2f}, SL=₹{sl_price:.2f}, P&L={pnl_pct:.2f}%")
                return 'EXIT'

            if current_price >= target_price:
                self._last_exit_reason = 'target_hit'
                pnl_pct = ((current_price - self.entry_price) / self.entry_price) * 100
                logging.info(f"🎯 TARGET HIT: Entry=₹{self.entry_price:.2f}, Current=₹{current_price:.2f}, Target=₹{target_price:.2f}, Profit={pnl_pct:.2f}%")
                return 'EXIT'
        
        # 🎯 REVERSAL FLIP CHECK
        flip_decision = self._check_reversal_flip(opposite_strategy, current_price)
        if flip_decision == 'EXIT_AND_FLIP':
            self._last_exit_reason = 'reversal_flip'
            return 'EXIT_AND_FLIP'
        
        # Log periodic status (every 10th check)
        if not hasattr(self, '_exit_check_count'):
            self._exit_check_count = 0
        self._exit_check_count += 1
        if self._exit_check_count % 10 == 0:
            pnl_pct = ((current_price - self.entry_price) / self.entry_price) * 100
            logging.debug(f"📊 Position: Entry=₹{self.entry_price:.2f}, Current=₹{current_price:.2f}, P&L={pnl_pct:.2f}%, SL=₹{sl_price:.2f}, Target=₹{target_price:.2f}")
            
        return None

    def _check_reversal_flip(self, opposite_strategy, current_price):
        """Exit and flip when opposite leg is live entry-ready (dynamic signal).

        Gates come from opposite dynamic_THR + adaptive persistence and an
        R×stop adverse move — not fixed 0.70 / −10% / 30s. Risk caps only:
        enabled, max_flips_per_day, min_hold chop guard.
        """
        from src.core.exit_rules import should_reversal_flip

        flip_config = self.config.get('risk_management', {}).get('reversal_flip', {})
        if not flip_config.get('enabled', False):
            return None
        if opposite_strategy is None or self.entry_time is None or self.entry_price is None:
            return None

        opposite_snapshot = opposite_strategy.get_signal_snapshot()
        if not opposite_snapshot:
            return None

        scores = opposite_snapshot.get('scores') or {}
        adaptive = opposite_snapshot.get('adaptive') or {}
        eq = adaptive.get('entry_quality') or {}
        opposite_eq_reject = bool(eq.get('reject')) or (
            str(adaptive.get('threshold_mode') or '') == 'entry_quality_reject'
        )
        opposite_score = scores.get('signal_score')
        opposite_threshold = (
            adaptive.get('dynamic_threshold')
            if adaptive.get('dynamic_threshold') is not None
            else scores.get('threshold')
        )
        hold_time = time.time() - self.entry_time

        decision = should_reversal_flip(
            flip_cfg=flip_config,
            flips_today=int(getattr(self, 'flips_today', 0) or 0),
            hold_seconds=hold_time,
            entry_price=self.entry_price,
            current_price=current_price,
            stop_distance=getattr(self, '_stop_distance', None),
            opposite_signal=opposite_snapshot.get('signal'),
            opposite_reason=opposite_snapshot.get('reason'),
            opposite_score=opposite_score,
            opposite_threshold=opposite_threshold,
            persistence_elapsed=adaptive.get('persistence_elapsed'),
            persistence_required=adaptive.get('persistence_required'),
            opposite_eq_reject=opposite_eq_reject,
        )

        if not decision.should_flip:
            detail = decision.detail or ''
            if detail.startswith('persistence_building:'):
                logging.info(f"🔄 FLIP BUILDING: {detail}")
            return None

        pnl = float(current_price) - float(self.entry_price)
        pnl_pct = (pnl / float(self.entry_price)) * 100
        opposite_type = opposite_snapshot.get('option_type', 'UNKNOWN')
        thr_txt = (
            f"{decision.opposite_score:.3f}>={decision.opposite_threshold:.3f}"
            if decision.opposite_score is not None and decision.opposite_threshold is not None
            else decision.detail
        )
        loss_txt = (
            f"{decision.loss_R:.2f}R (min {decision.min_loss_R:.2f}R)"
            if decision.loss_R is not None and decision.min_loss_R is not None
            else f"{pnl_pct:.2f}%"
        )
        logging.info(f"\n{'🔄'*20}")
        logging.info("🔄🔄🔄 REVERSAL FLIP TRIGGERED (dynamic signal)! 🔄🔄🔄")
        logging.info(f"   Current P&L: ₹{pnl:.2f} ({pnl_pct:.2f}%) | adverse {loss_txt}")
        logging.info(f"   Hold time: {hold_time:.0f}s")
        logging.info(f"   Opposite: {opposite_type} | score/THR {thr_txt}")
        logging.info(f"   Detail: {decision.detail}")
        logging.info(f"{'🔄'*20}\n")

        self.pending_flip_direction = opposite_type
        print(f"\n{'🔄'*30}")
        print(f"🔄 REVERSAL FLIP: Exit current → enter {opposite_type}")
        print(f"   Loss: ₹{pnl:.2f} | Opposite score/THR: {thr_txt}")
        print(f"{'🔄'*30}\n")
        return 'EXIT_AND_FLIP'

    def _record_signal_snapshot(self, snapshot: dict):
        """Persist a signal evaluation snapshot and return the stored copy."""
        try:
            self._signal_sequence += 1
        except AttributeError:
            self._signal_sequence = 1
        snapshot['sequence'] = self._signal_sequence
        try:
            snapshot_copy = deepcopy(snapshot)
        except Exception:
            snapshot_copy = dict(snapshot)
        self.latest_snapshot = snapshot_copy
        self.signal_history.appendleft(snapshot_copy)
        return snapshot_copy

    def get_signal_snapshot(self) -> dict | None:
        return deepcopy(self.latest_snapshot) if self.latest_snapshot else None

    def get_entry_reason_for_order(self, fallback: str | None = None) -> str:
        """Rich BUY reason for Paper/Live orders.

        Flip entries force BUY while the last snapshot.reason may still be a
        gate code (e.g. entry_quality_reject). Never stamp those on fills —
        prefer cached score_details (EMA | VWAP | VOL | OI | RSI | MACD | EQ…).
        """
        details = list(getattr(self, '_last_score_details', None) or [])
        if details:
            return " | ".join(str(d) for d in details if d)

        snap = self.latest_snapshot or {}
        snap_reason = str(snap.get('reason') or '').strip()
        gate_codes = {
            'entry_quality_reject', 'score_below_threshold', 'persistence_building',
            'waiting_persistence', 'startup_warmup', 'insufficient_data',
            'direction_blocked', 'trend_misaligned', 'trend_misaligned_grace',
            'none', 'awaiting',
        }
        if snap_reason and snap_reason.lower() not in gate_codes and '|' in snap_reason:
            return snap_reason

        fb = str(fallback or '').strip()
        if fb and fb.lower() not in gate_codes:
            return fb

        score = getattr(self, '_last_signal_score', None)
        thr = getattr(self, '_last_threshold', None)
        eq = getattr(self, '_last_entry_quality', None) or {}
        parts = []
        if score is not None:
            parts.append(f"score={float(score):.3f}")
        if thr is not None:
            parts.append(f"thr={float(thr):.3f}")
        if eq.get('label'):
            parts.append(str(eq['label']))
        if parts:
            return " | ".join(parts)
        # Never stamp gate codes (entry_quality_reject, etc.) onto FILLED orders —
        # that made Paper Trade look like a rejected entry was executed.
        if fb and fb.lower() not in gate_codes:
            return fb
        return 'BUY'

    def get_signal_history(self, limit: int = 20) -> list[dict]:
        limited = list(islice(self.signal_history, 0, max(limit, 0)))
        try:
            return [deepcopy(item) for item in limited]
        except Exception:
            return limited

    def reset_state(self):
        """
        🔄 Reset strategy state for mode switching.
        Called when switching between Paper and Live modes.
        Clears persistence and signal state for fresh signals.
        """
        logging.info("🔄 Resetting strategy state for mode switch")
        
        # Reset trade state (IDLE matches the rest of the execution path)
        self.trade_state = 'IDLE'
        self.entry_price = None
        self.entry_time = None
        self.highest_price_since_entry = None
        self.lowest_price_since_entry = None
        
        # Reset persistence state
        self._reset_persistence_state()
        self._locked_threshold = None
        
        # Reset signal tracking
        self._last_signal_score = 0.0
        self._last_threshold = None
        self._score_ema = None
        
        # Clear signal history for fresh start
        self.signal_history.clear()
        self.latest_snapshot = None
        
        logging.info("✅ Strategy state reset - Ready for fresh signals")

    def record_blocked_signal(self, reason: str, metadata: dict | None = None):
        """Duplicate the latest snapshot as a blocked event for downstream monitoring."""
        if not self.latest_snapshot:
            return None
        snapshot = deepcopy(self.latest_snapshot)
        snapshot['status'] = 'blocked'
        snapshot['accepted'] = False
        snapshot['reason'] = reason
        notes = list(snapshot.get('notes', []))
        notes.append(reason)
        snapshot['notes'] = notes
        if metadata:
            meta = snapshot.get('metadata', {})
            meta.update(metadata)
            snapshot['metadata'] = meta
        return self._record_signal_snapshot(snapshot)

    def generate_signals(self, tick_data=None, depth_signal=0, current_underlying_price=None):
        symbol = tick_data.get('symbol') if isinstance(tick_data, dict) else None
        option_type = None
        if isinstance(symbol, str):
            if symbol.endswith('CE'):
                option_type = 'CE'
            elif symbol.endswith('PE'):
                option_type = 'PE'

        # 🕐 STALENESS CHECK (v9.4) - Use received_at (server time) instead of exchange_timestamp
        # Angel One WebSocket can send ticks with old exchange_timestamp, but received_at is always fresh
        if hasattr(self, '_last_tick_received_at') and self._last_tick_received_at:
            try:
                staleness_seconds = time.time() - self._last_tick_received_at
                
                if staleness_seconds > 60:  # No tick received in 60 seconds = stale connection
                    logging.warning(f"⚠️ STALE CONNECTION ({staleness_seconds:.0f}s since last tick) - Skipping signal generation for {option_type}")
                    return None
            except Exception as e:
                logging.debug(f"Staleness check failed: {e}")

        # 🔊 Periodic status print (every 50 evaluations)
        self._eval_count += 1
        if self._eval_count % 50 == 0:
            print(f"\n📈 STRATEGY STATUS [{option_type}] - Evaluation #{self._eval_count}")
            print(f"   Data points: {len(self.data)}")
            print(f"   Market regime: {self.market_regime}")
            print(f"   Trade state: {self.trade_state}")
            print(f"   Trades today: {self.trades_today}")

        snapshot = {
            'timestamp': datetime.now(IST).isoformat(),
            'symbol': symbol,
            'option_type': option_type,
            'status': 'evaluating',
            'signal': None,
            'accepted': False,
            'reason': None,
            'notes': [],
            'indicators': {},
            'gates': {},
            'scores': {},
            'iv': None,
            'greeks': {},
            'depth_signal': depth_signal,
            'trade_state': self.trade_state,
            'trades_today': self.trades_today,
            'daily_pnl': self.daily_pnl
        }

        def add_note(message):
            if message:
                snapshot['notes'].append(str(message))

        def set_gate(name, value):
            snapshot['gates'][name] = value

        def finalize(signal=None, accepted=False, reason=None):
            if reason:
                snapshot['reason'] = reason
            snapshot['signal'] = signal
            snapshot['accepted'] = bool(accepted)
            if signal == 'EXIT':
                snapshot['status'] = 'exit'
                # Do not reuse stale entry BUY score as the EXIT score
                if not snapshot['scores'].get('signal_score'):
                    snapshot['scores']['signal_score'] = None
                    snapshot['scores']['threshold'] = None
            elif accepted:
                snapshot['status'] = 'generated'
            elif snapshot.get('status') != 'blocked':
                snapshot['status'] = 'filtered'
            
            # Only carry last score/threshold for reasons that mean "we scored this path".
            # Never invent 0.500 from virgin defaults on unrelated filters.
            _carry_score_reasons = {
                'persistence_building', 'score_below_threshold', 'score_above_threshold',
                'waiting_persistence', 'direction_blocked', 'trend_misaligned',
                'trend_misaligned_grace',
            }
            if signal != 'EXIT' and not snapshot['scores'].get('signal_score'):
                if (
                    reason in _carry_score_reasons
                    and self._last_signal_score
                    and self._last_threshold is not None
                ):
                    snapshot['scores']['signal_score'] = self._last_signal_score
                    snapshot['scores']['threshold'] = self._last_threshold
                else:
                    snapshot['scores']['signal_score'] = None
                    snapshot['scores']['threshold'] = None
            
            self._record_signal_snapshot(snapshot)
            return signal

        # Keep live underlying trend updated on EVERY tick (even while warming up / filtering)
        if current_underlying_price is not None:
            self._update_underlying_trend(current_underlying_price)

        # Exit ownership: do NOT evaluate SL/TP here (that raced with PaperTrader / the
        # websocket pass). Only EOD can exit from generate_signals; flip needs opposite
        # strategy and is handled exclusively in the websocket tick path.
        exit_signal = self.check_exit_conditions(include_price_exits=False)
        if exit_signal == 'EXIT':
            exit_reason = getattr(self, '_last_exit_reason', None) or 'exit_conditions'
            logging.info(f"🎯 EXIT signal generated ({exit_reason})")
            set_gate('exit_conditions', exit_reason)
            add_note(f'Risk management exit: {exit_reason}')
            return finalize('EXIT', True, exit_reason)

        # Enforce exchange-specific market hours & pre-EOD cutoff for NEW entries
        if not self.is_entry_allowed_by_time():
            set_gate('trading_hours', 'outside_hours')
            add_note(f"Outside active entry window ({self.trading_start_time.strftime('%H:%M')}-{self.eod_square_off_time.strftime('%H:%M')} IST)")
            return finalize(None, False, 'outside_trading_hours')
        
        # 🛡️ STARTUP WARMUP: Block trades for first 30s after backend restart
        # Uses module-level _MODULE_STARTUP_TIME so warmup is shared across all strategy instances
        warmup_elapsed = time.time() - _MODULE_STARTUP_TIME
        if warmup_elapsed < self._startup_warmup_seconds:
            remaining = self._startup_warmup_seconds - warmup_elapsed
            set_gate('warmup', f'{warmup_elapsed:.0f}s/{self._startup_warmup_seconds}s')
            add_note(f'Startup warmup: {remaining:.0f}s remaining')
            snapshot['raw_signal'] = None
            snapshot['adaptive'] = {
                'dynamic_threshold': None,
                'threshold_mode': 'pending',
            }
            logging.info(f"🛡️ STARTUP WARMUP: Blocking trades for {remaining:.0f}s more")
            return finalize(None, False, 'startup_warmup')
        
        # 🎯 POSITION AWARENESS: Block new entries when already holding
        if self.trade_state == 'OPEN':
            set_gate('position_check', 'already_open')
            add_note(f'Already in OPEN position at ₹{self.entry_price:.2f}')
            # Add raw signal info so frontend knows what signal would have been
            snapshot['raw_signal'] = None  # No signal evaluated yet
            snapshot['adaptive'] = {
                'dynamic_threshold': None,
                'threshold_mode': 'position_open',
            }
            # Only allow EXIT signals when in position
            return finalize(None, False, 'position_already_open')

        if not tick_data or not symbol:
            logging.debug("Missing required symbol in tick_data")
            add_note('tick_missing')
            return finalize(None, False, 'missing_tick_data')

        min_required = max(
            self.config['data_requirements']['graceful_startup_periods']['rsi'],
            self.config['data_requirements']['graceful_startup_periods']['volume_ma'],
            self.config['data_requirements']['graceful_startup_periods']['oi_ma'],
            self.config['data_requirements']['graceful_startup_periods']['vwap']
        )
        if len(self.data) < min_required:
            logging.debug(f"Insufficient data for signal generation. Need {min_required}, have {len(self.data)}")
            print(f"⏳ [{symbol}] Waiting for data: {len(self.data)}/{min_required} candles")
            set_gate('data_ready', False)
            add_note('Waiting for indicator warm-up')
            return finalize(None, False, 'insufficient_data')
        set_gate('data_ready', True)

        min_symbol_length = self.config['option_validation']['min_symbol_length']
        if not symbol or len(symbol) < min_symbol_length:
            logging.debug(f"Symbol too short or empty: {symbol}")
            add_note('invalid_symbol_length')
            return finalize(None, False, 'invalid_symbol')

        if not option_type:
            logging.debug(f"Invalid option symbol format: {symbol}. Must end with CE or PE")
            add_note('invalid_symbol_suffix')
            return finalize(None, False, 'invalid_symbol_format')

        if symbol in ['CRUDEOIL_CE', 'CRUDEOIL_PE'] or '_CE' in symbol or '_PE' in symbol:
            logging.debug(f"Rejecting placeholder symbol: {symbol}")
            add_note('placeholder_symbol')
            return finalize(None, False, 'placeholder_symbol')

        # Monthly contracts embed JAN..DEC; weekly index options use YY+M+DD
        # e.g. SENSEX26D0383900CE (D=Dec), NIFTY2510924500CE (1=Jan).
        required_months = self.config.get('option_validation', {}).get('required_months') or []
        weekly_month_codes = self.config.get('option_validation', {}).get('weekly_month_codes') or list('123456789OND')
        has_monthly = any(month in symbol for month in required_months)
        has_weekly = bool(re.search(
            r'(?:NIFTY|BANKNIFTY|FINNIFTY|MIDCPNIFTY|SENSEX|BANKEX)\d{2}[' +
            re.escape(''.join(weekly_month_codes)) +
            r']\d{2}\d{4,6}(?:CE|PE)$',
            symbol.upper(),
        ))
        if required_months and not has_monthly and not has_weekly:
            logging.debug(f"Symbol missing month identifier: {symbol}")
            add_note('missing_month_code')
            return finalize(None, False, 'invalid_symbol_month')

        logging.info(f"🔍 Processing symbol: {symbol}, type: {option_type}")

        try:
            current_fast = self.data['fast_ema'].iloc[-1]
            current_slow = self.data['slow_ema'].iloc[-1]
            prev_fast = self.data['fast_ema'].iloc[-2] if len(self.data) >= 2 else current_fast
            prev_slow = self.data['slow_ema'].iloc[-2] if len(self.data) >= 2 else current_slow
            current_rsi = self.data['rsi'].iloc[-1]
            current_macd = self.data['macd'].iloc[-1]
            current_macd_signal = self.data['macd_signal'].iloc[-1]
            current_volume = self.data['volume'].iloc[-1]
            current_volume_ma = self.data['volume_ma'].iloc[-1]
            current_oi = self.data['oi'].iloc[-1]
            current_oi_ma = self.data['oi_ma'].iloc[-1]
            current_price = self.data['ltp'].iloc[-1]
            current_vwap = self.data['vwap'].iloc[-1]
        except (IndexError, KeyError) as e:
            logging.debug(f"Error getting current values: {e}")
            add_note('indicator_missing')
            return finalize(None, False, 'indicator_unavailable')

        snapshot['indicators'] = {
            'fast_ema': float(current_fast),
            'slow_ema': float(current_slow),
            'rsi': float(current_rsi),
            'macd': float(current_macd),
            'macd_signal': float(current_macd_signal),
            'volume': float(current_volume),
            'volume_ma': float(current_volume_ma),
            'oi': float(current_oi),
            'oi_ma': float(current_oi_ma),
            'ltp': float(current_price),
            'vwap': float(current_vwap)
        }

        # 🚀 PERFORMANCE FIX: Use passed underlying price
        # DO NOT instantiate SolidSymbolManager here - it creates a new DB connection every tick!
        current_underlying = current_underlying_price
        
        if current_underlying is None:
            # 🚫 CONCRETE SOLID APP: NO FALLBACKS ALLOWED
            # If we don't have the real underlying price, we DO NOT GUESS. We fail fast.
            logging.warning(f"🚫 CONCRETE FAILURE: Real underlying price not provided for {symbol}")
            print(f"⚠️  [{symbol}] NO FUTURES PRICE - Waiting for FUT tick...")
            add_note('underlying_price_missing')
            return finalize(None, False, 'underlying_unavailable')

        snapshot['market'] = {
            'underlying': float(current_underlying),
            'regime': getattr(self, 'market_regime', None),
        }
        snapshot['market_regime'] = getattr(self, 'market_regime', None)

        try:
            strike_price, expiry_date = self._parse_symbol(symbol)
            if not strike_price or not expiry_date:
                logging.warning(f"Failed to parse symbol {symbol}")
                add_note('symbol_parse_failed')
                return finalize(None, False, 'symbol_parse_failed')
        except Exception as e:
            logging.warning(f"Symbol parsing error for {symbol}: {e}")
            add_note('symbol_parse_error')
            return finalize(None, False, 'symbol_parse_error')

        snapshot['market'].update({
            'strike': float(strike_price)
        })

        try:
            expiry_dt = expiry_date
            if getattr(expiry_dt, 'hour', 0) == 0 and getattr(expiry_dt, 'minute', 0) == 0 and getattr(expiry_dt, 'second', 0) == 0:
                expiry_dt = expiry_dt.replace(hour=23, minute=59, second=59)
        except Exception:
            expiry_dt = expiry_date

        time_to_expiry_seconds = (expiry_dt - datetime.now(IST)).total_seconds()
        time_to_expiry = max(time_to_expiry_seconds / (365 * 24 * 3600), 1e-6)
        snapshot['market']['time_to_expiry_days'] = time_to_expiry * 365

        intrinsic_value = max(0, current_underlying - strike_price) if option_type == 'CE' else max(0, strike_price - current_underlying)
        time_value = current_price - intrinsic_value
        snapshot['market']['intrinsic'] = float(intrinsic_value)
        snapshot['market']['time_value'] = float(time_value)

        min_time_value = self.config['option_validation']['min_time_value']
        if time_value <= min_time_value:
            logging.warning(f"🚫 No time value for {symbol}: Price={current_price}, Intrinsic={intrinsic_value:.2f}, Strike={strike_price}, Underlying={current_underlying:.2f}")
            set_gate('option_value', 'time_value_too_low')
            return finalize(None, False, 'time_value_too_low')

        if intrinsic_value < 0:
            logging.warning(f"🚫 Negative intrinsic value for {symbol}: Strike={strike_price}, Underlying={current_underlying:.2f}")
            set_gate('option_value', 'negative_intrinsic')
            return finalize(None, False, 'negative_intrinsic')

        max_reasonable_multiplier = self.config['option_validation']['max_reasonable_price_multiplier']
        max_reasonable = max(strike_price, current_underlying) * max_reasonable_multiplier
        if current_price > max_reasonable:
            logging.warning(f"🚫 Option price too high for {symbol}: Price={current_price} > {max_reasonable:.2f}")
            set_gate('option_value', 'price_too_high')
            return finalize(None, False, 'price_out_of_bounds')
        set_gate('option_value', 'pass')

        value_score, _, _ = self.calculate_option_value_score(
            current_price=current_price,
            strike_price=strike_price,
            underlying_price=current_underlying,
            time_to_expiry=time_to_expiry,
            is_ce=(option_type == 'CE')
        )
        snapshot['scores']['value_score'] = value_score

        min_value_score = self.config['option_validation']['min_option_value_score']
        if value_score < min_value_score:
            logging.info(f"🚫 Low-value option rejected (Score: {value_score:.2f})")
            return finalize(None, False, 'value_score_reject')

        try:
            moneyness = abs(strike_price - current_underlying) / current_underlying
            snapshot['market']['moneyness'] = float(moneyness)
            if moneyness > self.config['option_validation']['max_moneyness']:
                logging.info(f"🚫 Option too far from money (Moneyness: {moneyness:.1%}) - Lower profit potential")
                return finalize(None, False, 'moneyness_reject')
        except Exception as e:
            logging.debug(f"Moneyness check failed: {e}")

        logging.info(f"🧮 Calculating IV for {symbol}: Price={current_price}, Underlying={current_underlying:.2f}, Strike={strike_price}, TTL={time_to_expiry:.4f}")
        iv = self.calculate_implied_volatility(current_price, current_underlying, strike_price, time_to_expiry, 0.05, 'call' if option_type == 'CE' else 'put')
        if not iv:
            logging.warning(f"🚫 Failed to calculate IV for {symbol} - Price: {current_price}, Underlying: {current_underlying}, Strike: {strike_price}, TTL: {time_to_expiry:.4f}")
            add_note('iv_failed')
            return finalize(None, False, 'iv_calculation_failed')

        snapshot['iv'] = float(iv)

        greeks = self.calculate_option_greeks(current_underlying, strike_price, time_to_expiry, 0.05, iv, 'call' if option_type == 'CE' else 'put')
        if not greeks:
            logging.warning(f"🚫 Failed to calculate Greeks for {symbol} - IV: {iv}")
            add_note('greeks_failed')
            return finalize(None, False, 'greeks_failed')

        snapshot['greeks'] = {k: float(v) for k, v in greeks.items()}

        # 🧠 Now returns component_scores for adaptive learning
        current_macd_hist = float(self.data['macd_histogram'].iloc[-1]) if 'macd_histogram' in self.data.columns else 0.0
        prev_macd_hist = (
            float(self.data['macd_histogram'].iloc[-2])
            if 'macd_histogram' in self.data.columns and len(self.data) >= 2
            else current_macd_hist
        )
        normalized_score, score_details, component_scores = self._calculate_advanced_signal_score(
            current_fast, current_slow, prev_fast, prev_slow,
            current_rsi, current_volume, current_volume_ma,
            current_oi, current_oi_ma, current_price, current_vwap,
            greeks, iv, depth_signal, option_type == 'CE', symbol,
            current_macd=float(current_macd),
            current_macd_signal=float(current_macd_signal),
            current_macd_hist=current_macd_hist,
            prev_macd_hist=prev_macd_hist,
        )
        
        # 📊 Store volume ratio for optimizer
        if current_volume_ma and current_volume_ma > 0:
            self._last_volume_ratio = current_volume / current_volume_ma
        
        # 🎯 DYNAMIC THRESHOLD - percentile self-calibrating; freeze while persistence builds
        threshold = self._get_dynamic_threshold(iv, greeks, current_rsi, option_type)
        if self._locked_threshold is not None and self._signal_persistence_start_time is not None:
            threshold = float(self._locked_threshold)

        # Record EVERY scored evaluation. Upper-censoring near-pass-only scores
        # ratcheted the 75th-percentile threshold toward the ceiling and bypassed
        # DynamicParamOptimizer / market overlays once history filled.
        self._score_history.append(float(normalized_score))
        
        # 📊 Record score for threshold calibration (self-learning base threshold)
        if self._param_optimizer:
            self._param_optimizer.record_signal_score(normalized_score, option_type)
        
        # 📊 Save scores for frontend display (even during early exits)
        self._last_signal_score = float(normalized_score)
        self._last_threshold = float(threshold)
        
        # ── Pillar A: Directional Intelligence → Signal (soft fusion) ──
        score_details = list(score_details or [])
        try:
            from src.core.directional_intelligence import (
                underlying_trend_beyond_fut,
                momentum_acceleration,
                breakout_probability,
                fuse_directional,
            )
            closes = [float(x) for x in (getattr(self, '_underlying_prices', None) or []) if float(x) > 0]
            if len(closes) < 5 and getattr(self, 'data', None) is not None and 'close' in self.data.columns:
                closes = [float(x) for x in self.data['close'].tail(30).tolist() if float(x) > 0]
            macd_hist_seq = []
            if getattr(self, 'data', None) is not None and 'macd_histogram' in self.data.columns:
                macd_hist_seq = [float(x) for x in self.data['macd_histogram'].tail(8).tolist()]
            ema_fast = float(current_fast) if current_fast is not None else None
            ema_slow = float(current_slow) if current_slow is not None else None
            trend_a = underlying_trend_beyond_fut(
                spot_or_fut_closes=closes,
                fut_gate_dir=getattr(self, '_underlying_trend', None),
                ema_fast=ema_fast,
                ema_slow=ema_slow,
            )
            mom_a = momentum_acceleration(macd_hist=macd_hist_seq, closes=closes)
            vol_ma = float(current_volume_ma) if current_volume_ma else None
            brk_a = breakout_probability(
                closes=closes,
                volume=float(current_volume) if current_volume else None,
                volume_ma=vol_ma,
            )
            fused_dir = fuse_directional(trend=trend_a, mom=mom_a, brk=brk_a)
            self._last_directional = fused_dir
            for tag in (fused_dir.get('tags') or []):
                if tag and tag not in score_details:
                    score_details.append(tag)
            # Soft refine underlying trend when directional clear (never hard veto)
            if trend_a.get('direction') in ('bullish', 'bearish') and float(trend_a.get('score') or 0.5) >= 0.62:
                self._underlying_trend = trend_a['direction']
            elif trend_a.get('direction') in ('bullish', 'bearish') and float(trend_a.get('score') or 0.5) <= 0.38:
                self._underlying_trend = trend_a['direction']
            # Soft: directional disagree with option leg → small threshold raise
            dir_boost = 0.0
            leg = (option_type or '').upper()
            ddir = (trend_a.get('direction') or 'neutral').lower()
            if leg == 'CE' and ddir == 'bearish' and float(fused_dir.get('score') or 0.5) <= 0.40:
                dir_boost = 0.025
            elif leg == 'PE' and ddir == 'bullish' and float(fused_dir.get('score') or 0.5) >= 0.60:
                dir_boost = 0.025
            if dir_boost:
                threshold = min(
                    float(self.config.get('signal_thresholds', {}).get('max_threshold', 0.7)),
                    float(threshold) + dir_boost,
                )
        except Exception as _dir_err:
            logging.debug(f"Directional intelligence skipped: {_dir_err}")
            self._last_directional = None

        # ── Pillar B: IV surface soft (Quality feed) ──
        soft_q_adj = 0.0
        try:
            from src.core.iv_surface_soft import iv_surface_soft, soft_threshold_from_surface
            # Never substitute per-contract Γ for dealer GEX (would spam false GEX+ tags)
            surface = iv_surface_soft(
                iv=float(iv) if iv is not None else None,
                gamma_exposure=None,
                caution_mode=False,
            )
            self._last_iv_surface = surface
            soft_q_adj += float(surface.get('quality_adj') or 0)
            for tag in (surface.get('tags') or []):
                if tag and tag not in score_details:
                    score_details.append(tag)
            iv_boost = soft_threshold_from_surface(surface)
            if iv_boost:
                threshold = min(
                    float(self.config.get('signal_thresholds', {}).get('max_threshold', 0.7)),
                    float(threshold) + iv_boost,
                )
        except Exception as _ivs_err:
            logging.debug(f"IV surface soft skipped: {_ivs_err}")
            self._last_iv_surface = None

        # ── Pillar C: Expected R/R + P(premium expansion) soft ──
        try:
            from src.core.probability_intelligence import soft_quality_modifiers
            rr_boost, rr_q, rr_meta = soft_quality_modifiers(
                instrument=str(getattr(self, 'instrument', '') or ''),
                score_details=score_details,
                component_scores=component_scores,
                iv=float(iv) if iv is not None else None,
            )
            self._last_prob_intel = rr_meta
            soft_q_adj += float(rr_q or 0)
            if rr_meta.get('premium_expansion', {}).get('label'):
                pel = rr_meta['premium_expansion']['label']
                if pel not in score_details:
                    score_details.append(pel)
            if rr_boost:
                threshold = min(
                    float(self.config.get('signal_thresholds', {}).get('max_threshold', 0.7)),
                    float(threshold) + float(rr_boost),
                )
        except Exception as _pi_err:
            logging.debug(f"Probability intelligence skipped: {_pi_err}")
            self._last_prob_intel = None

        # 🌟 Entry quality: underlying engine + option premium engine (config-driven)
        from src.core.entry_quality import evaluate_entry_quality, compute_premium_sma_features
        eq_cfg = dict(self.config.get('entry_quality') or {})
        # Fail-closed: empty/missing → defaults (never skip EQ soft gate)
        if not eq_cfg:
            eq_cfg = dict(self.config.get('entry_quality') or {})
            if not eq_cfg:
                from src.core.entry_quality import DEFAULT_BANDS, DEFAULT_CAUTION
                eq_cfg = {
                    'enabled': True,
                    'bands': dict(DEFAULT_BANDS),
                    'caution': dict(DEFAULT_CAUTION),
                }
        # Auto-calibrate bands from recent EQ distribution (Principle Zero: no-op if thin)
        try:
            cal = self._get_eq_calibrator()
            resolved_bands = cal.resolve_bands(eq_cfg, option_type=option_type)
            eq_cfg = {**eq_cfg, 'bands': resolved_bands}
        except Exception as _eq_cal_err:
            logging.debug(f"EQ auto-calibrate skipped: {_eq_cal_err}")

        # Premium SMA evidence (CE/PE independently) → EQ soft factor only; never a hard gate
        try:
            closes = []
            if self.data is not None and len(self.data) > 0 and 'ltp' in self.data.columns:
                closes = list(self.data['ltp'].astype(float).tolist())
            sma_feat = compute_premium_sma_features(closes, use_completed_only=True)
            self._last_premium_sma = sma_feat
            component_scores = dict(component_scores or {})
            component_scores['premium_sma_momentum'] = float(
                sma_feat.get('premium_sma_momentum', 0.5)
            )
            # Expose component features for journey / analytics (not gates)
            for _k in (
                'premium_sma18_align',
                'premium_sma50_trend',
                'premium_sma200_trend',
                'premium_sma_alignment',
                'premium_sma_choppiness',
            ):
                if _k in sma_feat:
                    component_scores[_k] = float(sma_feat[_k])
            score_details = list(score_details or [])
            for tag in (sma_feat.get('tags') or []):
                if tag and tag not in score_details:
                    score_details.append(tag)
        except Exception as _sma_err:
            logging.debug(f"Premium SMA evidence skipped: {_sma_err}")
            self._last_premium_sma = None

        eq = evaluate_entry_quality(
            option_type=option_type,
            component_scores=component_scores,
            score_details=score_details,
            underlying_trend=getattr(self, '_underlying_trend', None),
            config=eq_cfg,
            market_regime=getattr(self, 'market_regime', None),
            soft_quality_adj=soft_q_adj,
        )
        self._last_entry_quality = eq
        try:
            if eq.get('enabled') and eq.get('quality') is not None:
                self._get_eq_calibrator().record(eq['quality'], option_type=option_type)
        except Exception:
            pass
        if eq.get('label'):
            score_details = list(score_details or []) + [eq['label']]
        # Cache for order/Telegram reasons — flip BUYs must not stamp gate codes
        self._last_score_details = list(score_details or [])

        # Soft caution: raise live threshold (never a hard MACD-only veto)
        if eq.get('enabled') and eq.get('threshold_boost'):
            threshold = min(
                float(self.config.get('signal_thresholds', {}).get('max_threshold', 0.7)),
                float(threshold) + float(eq['threshold_boost']),
            )

        # Pillar C — live P(target before SL) soft modifier (Principle Zero inside)
        try:
            from src.core.p_target_modifier import soft_threshold_boost
            inst = str(getattr(self, 'instrument', '') or '')
            p_boost, p_meta = soft_threshold_boost(instrument=inst)
            if p_boost > 0:
                threshold = min(
                    float(self.config.get('signal_thresholds', {}).get('max_threshold', 0.7)),
                    float(threshold) + float(p_boost),
                )
                snapshot.setdefault('adaptive', {})
                # adaptive filled later; stash for scores block
                self._last_p_target_meta = p_meta
        except Exception:
            self._last_p_target_meta = None

        snapshot['scores'].update({
            'signal_score': float(normalized_score),
            'threshold': float(threshold),
            'component_scores': component_scores,  # 🧠 Store for adaptive learning
            'entry_quality': eq.get('quality'),
            'entry_quality_band': eq.get('band'),
            'entry_quality_confidence': eq.get('confidence'),
            'entry_quality_engines': eq.get('engines'),
            'regime': getattr(self, 'market_regime', None),
            'p_target_boost': float((getattr(self, '_last_p_target_meta', None) or {}).get('boost') or 0),
            'directional': getattr(self, '_last_directional', None),
            'iv_surface': getattr(self, '_last_iv_surface', None),
            'prob_intel': getattr(self, '_last_prob_intel', None),
            'soft_quality_adj': float(eq.get('soft_quality_adj') or soft_q_adj or 0),
        })
        snapshot['market_regime'] = getattr(self, 'market_regime', None)
        if isinstance(snapshot.get('market'), dict):
            snapshot['market']['regime'] = getattr(self, 'market_regime', None)

        logging.info(
            f"📈 Signal score: {normalized_score:.3f}, threshold: {threshold:.3f}, "
            f"EQ={eq.get('quality')} ({eq.get('band')}) conf={eq.get('confidence')} "
            f"und={eq.get('engines', {}).get('underlying')} "
            f"prem={eq.get('engines', {}).get('option_premium')}"
        )
        
        # 🔊 TERMINAL DEBUG - Always print signal evaluation to console
        print(f"\n{'='*60}")
        print(f"📊 SIGNAL EVALUATION - {symbol} ({option_type})")
        print(f"   Score: {normalized_score:.3f} | Threshold: {threshold:.3f}")
        print(f"   Entry quality: {eq.get('quality')} / {eq.get('band')} (conf={eq.get('confidence')})")
        print(f"   Result: {'✅ SIGNAL GENERATED' if normalized_score > threshold else '❌ Below threshold'}")
        print(f"{'='*60}\n")

        if eq.get('enabled') and eq.get('reject'):
            conf = eq.get('confidence')
            conf_bit = f", conf={conf}" if conf is not None else ""
            set_gate('entry_quality', f"reject:{eq.get('quality')}{conf_bit}")
            add_note(
                f"Entry quality {eq.get('quality')} band={eq.get('band')}{conf_bit} "
                f"(underlying={eq.get('engines', {}).get('underlying')}, "
                f"premium={eq.get('engines', {}).get('option_premium')})"
            )
            snapshot['raw_signal'] = None
            snapshot['adaptive'] = {
                'dynamic_threshold': threshold,
                'entry_quality': eq,
                'threshold_mode': 'entry_quality_reject',
            }
            # EQ veto must clear build timer — else UI shows 500s+/60s forever
            self._reset_persistence_state()
            self._locked_threshold = None
            return finalize(None, False, 'entry_quality_reject')

        has_momentum = component_scores.get('price_momentum', 0) >= 0.30
        if not has_momentum:
            set_gate('momentum', 'weak_or_negative')
            add_note('Option lacks bullish EMA/VWAP momentum')
            self._signal_persistence_seconds = 0.0

        if normalized_score > threshold and has_momentum:
            # Calculate volume ratio for adaptive persistence
            volume_ratio = current_volume / current_volume_ma if current_volume_ma > 0 else 1.0
            
            # 🎯 GET ADAPTIVE PERSISTENCE TIME (+ caution band stretch from entry quality)
            required_seconds = self._get_adaptive_persistence(iv, greeks, current_rsi, normalized_score, volume_ratio)
            try:
                eq_mult = float((getattr(self, '_last_entry_quality', None) or {}).get('persistence_mult') or 1.0)
                if eq_mult > 1.0:
                    required_seconds = float(required_seconds) * eq_mult
            except (TypeError, ValueError):
                pass
            
            # Store required persistence in instance for snapshot access
            self._required_persistence_seconds = required_seconds
            
            # 🎯 TIME-BASED PERSISTENCE CHECK
            current_time = time.time()
            
            if self._last_signal_direction == 'BUY':
                # Signal continuing - check elapsed time
                if self._signal_persistence_start_time is None:
                    self._signal_persistence_start_time = current_time
                    self._locked_threshold = float(threshold)
                elif self._locked_threshold is None:
                    self._locked_threshold = float(threshold)
                
                elapsed_seconds = current_time - self._signal_persistence_start_time
                self._signal_persistence_seconds = elapsed_seconds
                
                # 📊 Update Score EMA (keep it fresh even when passing)
                self._calculate_score_ema(normalized_score)
                
                # 🟢 Score above threshold - reset red streak, signal healthy
                self._red_streak = 0
                self._current_band = "GREEN"
                
                if elapsed_seconds < required_seconds:
                    # Still building - not ready yet
                    remaining = required_seconds - elapsed_seconds
                    persistence_pct = (elapsed_seconds / required_seconds) * 100 if required_seconds > 0 else 0
                    
                    # 🎯 Add adaptive persistence data to snapshot
                    snapshot['adaptive'] = {
                        'persistence_required': required_seconds,
                        'persistence_elapsed': elapsed_seconds,
                        'persistence_remaining': remaining,
                        'persistence_pct': persistence_pct,
                        'dynamic_threshold': threshold,
                        'entry_quality': eq,
                    }
                    snapshot['raw_signal'] = 'BUY_CE' if option_type == 'CE' else 'BUY_PE'
                    
                    set_gate('persistence', f'{elapsed_seconds:.0f}s/{required_seconds:.0f}s')
                    add_note(f'Building: {elapsed_seconds:.0f}s of {required_seconds:.0f}s required')
                    print(f"⏳ Signal building: {elapsed_seconds:.0f}s / {required_seconds:.0f}s ({remaining:.0f}s remaining)")
                    return finalize(None, False, 'persistence_building')
            else:
                # New signal direction - start timer and lock threshold for the build window
                self._signal_persistence_start_time = current_time
                self._last_signal_direction = 'BUY'
                self._locked_threshold = float(threshold)
                
                # 🎯 Initialize EMA and band tracking for new signal
                self._score_ema = normalized_score  # Start EMA at current score
                self._red_streak = 0                # Reset red streak
                self._current_band = "GREEN"        # Start in green
                self._last_delta = greeks.get('delta', 0.5)  # Cache delta
                
                # 🎯 Add adaptive persistence data to snapshot for NEW signal
                snapshot['adaptive'] = {
                    'persistence_required': required_seconds,
                    'persistence_elapsed': 0,
                    'persistence_remaining': required_seconds,
                    'persistence_pct': 0,
                    'dynamic_threshold': threshold,
                    'entry_quality': eq,
                }
                snapshot['raw_signal'] = 'BUY_CE' if option_type == 'CE' else 'BUY_PE'
                
                set_gate('persistence', f'0s/{required_seconds:.0f}s')
                add_note(f'Signal started - need {required_seconds:.0f}s persistence')
                print(f"⏳ NEW SIGNAL - Need {required_seconds:.0f}s persistence (threshold: {threshold:.3f})")
                return finalize(None, False, 'persistence_building')
            
            # 🎯 TREND ALIGNMENT CHECK - Option type should align with underlying direction
            trend_aligned = True
            elapsed_for_grace = time.time() - self._signal_persistence_start_time if self._signal_persistence_start_time else 0
            delta = self._last_delta if hasattr(self, '_last_delta') else 0.5
            
            if current_underlying_price is not None:
                # _update_underlying_trend() already refreshed self._underlying_prices & self._underlying_ema
                if len(self._underlying_prices) >= 10 and self._underlying_ema is not None:
                    underlying_ma = self._underlying_ema
                    
                    if option_type == 'CE':
                        # CE profitable when underlying goes UP
                        trend_aligned = current_underlying_price >= underlying_ma * 0.998  # Allow 0.2% buffer
                    else:
                        # PE profitable when underlying goes DOWN
                        trend_aligned = current_underlying_price <= underlying_ma * 1.002  # Allow 0.2% buffer
                else:
                    # Not enough data yet - allow both CE and PE
                    trend_aligned = True
                    
                if not trend_aligned:
                    # 🛡️ DYNAMIC GRACE: Don't reset persistence on single misalignment
                    self._persistence_grace_count += 1
                    
                    # Calculate multi-factor dynamic grace
                    dynamic_grace = self._calculate_dynamic_grace(normalized_score, threshold, elapsed_for_grace, delta)
                    
                    if self._persistence_grace_count >= dynamic_grace:
                        # Grace period exhausted - actually reset
                        set_gate('trend_alignment', 'misaligned')
                        add_note(f'Trend misaligned: {option_type} vs underlying (grace {self._persistence_grace_count}/{dynamic_grace})')
                        logging.info(f"⚠️ Signal blocked - {option_type} not aligned (grace exhausted: {self._persistence_grace_count}/{dynamic_grace}, ATR={self._last_atr_pct:.2f}%)")
                        snapshot['raw_signal'] = 'BUY_CE' if option_type == 'CE' else 'BUY_PE'
                        snapshot['adaptive'] = {'dynamic_threshold': threshold, 'dynamic_grace': dynamic_grace}
                        # Reset ALL persistence state
                        self._signal_persistence_start_time = None
                        self._last_signal_direction = None
                        self._persistence_grace_count = 0
                        self._red_streak = 0
                        self._score_ema = None
                        self._current_band = None
                        return finalize(None, False, 'trend_misaligned')
                    else:
                        # Within grace: keep persistence clock, but NEVER fall through to BUY.
                        # Grace means "don't reset yet" — not "confirm while misaligned".
                        logging.debug(
                            f"⏳ Trend misaligned but within grace "
                            f"({self._persistence_grace_count}/{dynamic_grace}) — holding BUY"
                        )
                        set_gate(
                            'trend_alignment',
                            f'grace {self._persistence_grace_count}/{dynamic_grace}',
                        )
                        add_note(
                            f'Trend misaligned within grace '
                            f'({self._persistence_grace_count}/{dynamic_grace})'
                        )
                        snapshot['raw_signal'] = 'BUY_CE' if option_type == 'CE' else 'BUY_PE'
                        snapshot['adaptive'] = {
                            'dynamic_threshold': threshold,
                            'dynamic_grace': dynamic_grace,
                            'persistence_elapsed': elapsed_for_grace,
                            'entry_quality': eq,
                        }
                        return finalize(None, False, 'trend_misaligned_grace')
                else:
                    # Good alignment - reset grace counter
                    self._persistence_grace_count = 0
            
            # 🎯 SIGNAL CONFIRMED! Persistence time met
            elapsed_seconds = current_time - self._signal_persistence_start_time
            self._signal_persistence_seconds = elapsed_seconds
            
            # 🎯 v9.3 FIX: Check cooldown from last confirmed signal
            if self._last_signal_confirmed_time is not None:
                cooldown_elapsed = current_time - self._last_signal_confirmed_time
                if cooldown_elapsed < self._signal_cooldown_seconds:
                    remaining = self._signal_cooldown_seconds - cooldown_elapsed
                    logging.info(f"⏳ Signal cooldown active - {remaining:.0f}s remaining")
                    set_gate('cooldown', f'{cooldown_elapsed:.0f}s/{self._signal_cooldown_seconds}s')
                    add_note(f'Cooldown: {remaining:.0f}s remaining')
                    return finalize(None, False, 'signal_cooldown')
            
            logging.info(
                f"🚀 BUY Signal! Score: {normalized_score:.2f} > {threshold:.2f} "
                f"(Persisted: {elapsed_seconds:.0f}s, EQ={eq.get('quality')}:{eq.get('band')})"
            )
            # 🔊 LOUD TERMINAL SIGNAL
            print(f"\n{'🚀'*20}")
            print(f"🚀🚀🚀 CONFIRMED BUY SIGNAL! 🚀🚀🚀")
            print(f"   Symbol: {symbol}")
            print(f"   Type: {option_type}")
            print(f"   Score: {normalized_score:.3f} > {threshold:.3f}")
            print(f"   Entry quality: {eq.get('quality')} ({eq.get('band')}) conf={eq.get('confidence')}")
            print(f"   Price: ₹{current_price:.2f}")
            print(f"   Persisted: {elapsed_seconds:.0f} seconds")
            print(f"{'🚀'*20}\n")
            set_gate('score', 'pass')
            set_gate('persistence', f'CONFIRMED ({elapsed_seconds:.0f}s)')
            set_gate('trend_alignment', 'aligned')
            set_gate('entry_quality', f"{eq.get('quality')}:{eq.get('band')}:C{eq.get('confidence')}")
            
            # 🎯 v9.3: Record signal confirmation time for cooldown
            self._last_signal_confirmed_time = current_time
            
            # 📊 Record Prometheus signal metrics
            self._record_prometheus_signal(option_type, normalized_score, 'executed')
            
            # Reset ALL persistence state after confirmed signal
            self._signal_persistence_start_time = None
            self._last_signal_direction = None
            self._persistence_grace_count = 0
            self._red_streak = 0
            self._score_ema = None
            self._current_band = None
            
            snapshot['raw_signal'] = 'BUY_CE' if option_type == 'CE' else 'BUY_PE'
            snapshot['adaptive'] = {
                'dynamic_threshold': threshold,
                'entry_quality': eq,
                'threshold_mode': 'entry_quality_pass',
                'persistence_pct': 100,
                'persistence_remaining': 0,
            }
            reason_str = " | ".join(score_details) if score_details else 'score_above_threshold'
            return finalize('BUY', True, reason_str)

        logging.info(f"📊 No signal: Score {normalized_score:.2f} <= {threshold:.2f}")
        set_gate('score', 'below_threshold')
        
        # Add raw signal info - what would have been generated if score was high enough
        snapshot['raw_signal'] = None  # Score too low - no signal attempted
        snapshot['adaptive'] = {'dynamic_threshold': threshold, 'entry_quality': eq}
        
        # 🛡️ ADVANCED GRACE SYSTEM: EMA + Bands + Multi-Factor Grace
        if self._last_signal_direction == 'BUY' and self._signal_persistence_start_time:
            elapsed = time.time() - self._signal_persistence_start_time
            
            # 📊 STEP 1: Calculate Score EMA (smooth noise)
            score_ema = self._calculate_score_ema(normalized_score)
            
            # 🎯 STEP 2: Use current dynamic threshold (fully adaptive)
            current_threshold = threshold
            
            # 🎯 STEP 3: Get delta for band calculation
            delta = self._last_delta  # Cached from signal start
            
            # 🚦 STEP 4: Calculate band (GREEN/YELLOW/RED)
            band, yellow_floor = self._calculate_band(score_ema, current_threshold, self._last_atr_pct, delta)
            
            # 🎯 STEP 5: Calculate multi-factor grace (only used if RED)
            dynamic_grace = self._calculate_dynamic_grace(normalized_score, current_threshold, elapsed, delta)
            
            # 📊 Log detailed band info
            logging.info(f"🎯 PERSISTENCE CHECK: Score={normalized_score:.3f} EMA={score_ema:.3f}")
            logging.info(f"   Threshold: {current_threshold:.3f} | Yellow Floor: {yellow_floor:.3f}")
            logging.info(f"   Band: {'🟢' if band == 'GREEN' else '🟡' if band == 'YELLOW' else '🔴'} {band} | Red Streak: {self._red_streak}/{dynamic_grace}")
            logging.info(f"   Factors: ATR={self._last_atr_pct:.1f}% | Delta={delta:.2f} | Time={elapsed:.0f}s")
            
            # 🚦 STEP 6: Band-based decision
            if band == "GREEN":
                # Score EMA above threshold - signal strong, reset red streak
                self._red_streak = 0
                logging.info(f"   Result: ✅ GREEN - Signal strong, preserving {elapsed:.0f}s persistence")
                print(f"🟢 Score EMA {score_ema:.3f} >= {current_threshold:.3f} - GREEN (preserving {elapsed:.0f}s)")
                
            elif band == "YELLOW":
                # Score EMA in yellow zone - caution but preserve
                self._red_streak = 0  # Yellow doesn't count as red
                logging.info(f"   Result: 🟡 YELLOW - Score dipped but within tolerance, preserving {elapsed:.0f}s persistence")
                print(f"🟡 Score EMA {score_ema:.3f} in YELLOW zone [{yellow_floor:.3f} - {current_threshold:.3f}] (preserving {elapsed:.0f}s)")
                
            else:  # RED
                # Score EMA below yellow floor - genuine weakness
                self._red_streak += 1
                
                if self._red_streak >= dynamic_grace:
                    # Grace period exhausted - BREAK signal
                    logging.info(f"🔄 Signal broken after {elapsed:.0f}s - {self._red_streak} consecutive RED ticks (grace={dynamic_grace})")
                    print(f"❌ Signal broken after {elapsed:.0f}s - RED streak {self._red_streak}/{dynamic_grace} exhausted")
                    
                    # Reset all persistence state
                    self._signal_persistence_start_time = None
                    self._last_signal_direction = None
                    self._persistence_grace_count = 0
                    self._red_streak = 0
                    self._score_ema = None
                    self._current_band = None
                else:
                    # Within grace - preserve but warn
                    logging.info(f"   Result: 🔴 RED ({self._red_streak}/{dynamic_grace}) - Weak but within grace, preserving {elapsed:.0f}s")
                    print(f"🔴 Score EMA {score_ema:.3f} < {yellow_floor:.3f} - RED streak {self._red_streak}/{dynamic_grace} (preserving {elapsed:.0f}s)")
        
        return finalize(None, False, 'no_price_momentum' if not has_momentum else 'score_below_threshold')

    def _parse_symbol(self, symbol):
        """
        UNIFIED PostgreSQL-first symbol parsing for ALL instruments
        Supports: CRUDEOIL (MCX), NIFTY/BANKNIFTY (NFO), SENSEX (BFO)
        
        1. Try PostgreSQL instrument resolution first (most reliable)
        2. Fall back to regex parsing only if PostgreSQL fails
        3. NO synthetic symbol fallbacks
        """
        if not symbol:
            raise ValueError("Symbol cannot be empty")
        
        # Auto-detect instrument type for logging
        if symbol.startswith(('NIFTY', 'BANKNIFTY', 'FINNIFTY')):
            logging.info(f"🔍 Parsing NFO symbol: {symbol}")
        elif symbol.startswith('SENSEX'):
            logging.info(f"🔍 Parsing BFO symbol: {symbol}")
        else:
            logging.info(f"🔍 Parsing MCX symbol: {symbol}")
        
        # FIRST: Try PostgreSQL resolution (most reliable)
        try:
            return self._resolve_symbol_from_postgresql(symbol)
        except Exception as pg_error:
            logging.warning(f"⚠️ PostgreSQL resolution failed for {symbol}: {pg_error}")
        
        # SECOND: Try regex parsing as backup
        logging.info(f"🔄 Attempting regex parsing for {symbol}")
        
        # 🔥 MULTI-INSTRUMENT REGEX PATTERNS
        # MCX: CRUDEOIL + DD + MMM + YY + SSSSS + CE/PE
        # NFO: NIFTY + DD + MMM + YY + SSSSS + CE/PE
        # NFO: BANKNIFTY + DD + MMM + YY + SSSSS + CE/PE
        
        # Monthly: NAME + DD + MMM + YY + STRIKE + CE/PE  (e.g. NIFTY30DEC2524500CE)
        monthly_patterns = [
            (r'CRUDEOIL(\d{1,2})([A-Z]{3})(\d{2})(\d{4,5})(CE|PE)', 'CRUDEOIL'),
            (r'NIFTY(\d{1,2})([A-Z]{3})(\d{2})(\d{5})(CE|PE)', 'NIFTY'),
            (r'BANKNIFTY(\d{1,2})([A-Z]{3})(\d{2})(\d{5})(CE|PE)', 'BANKNIFTY'),
            (r'FINNIFTY(\d{1,2})([A-Z]{3})(\d{2})(\d{5})(CE|PE)', 'FINNIFTY'),
            (r'SENSEX(\d{1,2})([A-Z]{3})(\d{2})(\d{5})(CE|PE)', 'SENSEX'),
            (r'BANKEX(\d{1,2})([A-Z]{3})(\d{2})(\d{5})(CE|PE)', 'BANKEX'),
        ]
        # Weekly index: NAME + YY + M + DD + STRIKE + CE/PE (e.g. SENSEX26D0383900CE)
        weekly_patterns = [
            (r'NIFTY(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'NIFTY'),
            (r'BANKNIFTY(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'BANKNIFTY'),
            (r'FINNIFTY(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'FINNIFTY'),
            (r'MIDCPNIFTY(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'MIDCPNIFTY'),
            (r'SENSEX(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'SENSEX'),
            (r'BANKEX(\d{2})([1-9OND])(\d{2})(\d{5})(CE|PE)', 'BANKEX'),
        ]

        month_map = {
            'JAN': 1, 'FEB': 2, 'MAR': 3, 'APR': 4, 'MAY': 5, 'JUN': 6,
            'JUL': 7, 'AUG': 8, 'SEP': 9, 'OCT': 10, 'NOV': 11, 'DEC': 12,
            # Weekly single-char month codes (NSE/BSE index weeklies)
            '1': 1, '2': 2, '3': 3, '4': 4, '5': 5, '6': 6,
            '7': 7, '8': 8, '9': 9, 'O': 10, 'N': 11, 'D': 12,
        }

        match = None
        is_weekly = False
        for pattern, instrument in monthly_patterns:
            match = re.match(pattern, symbol)
            if match:
                break
        if not match:
            for pattern, instrument in weekly_patterns:
                match = re.match(pattern, symbol)
                if match:
                    is_weekly = True
                    break

        if not match:
            raise ValueError(f"Symbol {symbol} not found in PostgreSQL and does not match any known format")

        if is_weekly:
            year_short = int(match.group(1))
            month_str = match.group(2)
            day = int(match.group(3))
            strike_price = int(match.group(4))
            option_type = match.group(5)
        else:
            day = int(match.group(1))
            month_str = match.group(2)
            year_short = int(match.group(3))
            strike_price = int(match.group(4))
            option_type = match.group(5)

        year = 2000 + year_short
        month = month_map.get(month_str.upper() if len(month_str) > 1 else month_str)
        if not month:
            raise ValueError(f"Invalid month '{month_str}' in symbol {symbol}")

        try:
            expiry_date = IST.localize(datetime(year, month, day))
        except ValueError as e:
            raise ValueError(f"Invalid date components in symbol {symbol}: {e}")

        logging.info(
            f"✅ Regex parsed ({'weekly' if is_weekly else 'monthly'}): "
            f"Day={day}, Month={month_str}({month}), Year={year}, Strike={strike_price}, Type={option_type}"
        )
        logging.info(f"✅ Expiry Date: {expiry_date}")

        return strike_price, expiry_date

    def _calculate_advanced_signal_score(self, current_fast, current_slow, prev_fast, prev_slow, current_rsi, 
                                        current_volume, current_volume_ma, current_oi, current_oi_ma, 
                                        current_price, current_vwap, greeks, iv, depth_signal, is_ce, symbol,
                                        current_macd=0.0, current_macd_signal=0.0,
                                        current_macd_hist=0.0, prev_macd_hist=0.0):
        """
        Balanced scoring — each active weight contributes to the entry score.
        Typical good signal: 0.50-0.70. Threshold: percentile SSOT (see `_get_dynamic_threshold`).
        
        Returns:
            tuple: (total_score, details_list, component_scores_dict)
        """
        # Base weights from Postgres/config, then venue overlay (MCX_CRUDEOIL vs NFO_NIFTY).
        # Learned weights are propose-only unless APPLY_LEARNED_WEIGHTS=true.
        weights = dict(self.config.get('signal_weights') or {})
        try:
            from src.core.strategy_config_manager import config_manager
            weights = config_manager.merge_instrument_signal_weights(
                weights, getattr(self, '_instrument_key', None)
            )
        except Exception:
            ov = (self.config or {}).get('instrument_overrides', {}).get(
                getattr(self, '_instrument_key', ''), {}
            ) or {}
            sw = ov.get('signal_weights')
            if isinstance(sw, dict):
                for k, v in sw.items():
                    if not str(k).startswith('_') and isinstance(v, (int, float)):
                        weights[k] = float(v)
        try:
            from src.engines.adaptive_weight_learner import get_adaptive_learner
            learner = get_adaptive_learner(create_if_missing=True)
            if (
                learner
                and getattr(learner, 'learning_enabled', True)
                and (
                    getattr(learner, 'should_apply_to_live', lambda: False)()
                    if callable(getattr(learner, 'should_apply_to_live', None))
                    else getattr(learner, 'apply_to_live', False)
                )
            ):
                learned = learner.get_weights() or {}
                for k, v in learned.items():
                    if k in weights and isinstance(v, (int, float)):
                        weights[k] = float(v)
        except Exception:
            pass
        
        score = 0
        details = []
        
        # 🧠 Track raw component scores for adaptive learning
        component_scores = {}
        
        # === 1. PRICE MOMENTUM ===
        momentum_score = 0
        if self.use_ema:
            # EMA Crossover (strongest signal)
            if current_fast > current_slow and prev_fast <= prev_slow:
                momentum_score = 1.0
                details.append("EMA_CROSS")
            # Already in trend (moderate signal)
            elif current_fast > current_slow:
                momentum_score = 0.6
                details.append("EMA_TREND")
            # Against trend but recovering
            elif current_fast < current_slow and current_fast > prev_fast:
                momentum_score = 0.3
                details.append("EMA_RECOVER")
            
            # VWAP alignment bonus (both CE and PE strategies BUY the option, so option LTP > option VWAP = bullish option buying flow)
            vwap_aligned = current_price > current_vwap
            
            if vwap_aligned:
                momentum_score += 0.2
                details.append("VWAP+")
        
        component_scores['price_momentum'] = min(1.0, momentum_score)  # 🧠 Track raw score
        score += weights.get('price_momentum', 0.23) * component_scores['price_momentum']
    
        # === 2. GREEKS QUALITY ===
        greeks_score = 0
        if greeks:
            delta = abs(greeks.get('delta', 0))
            theta = greeks.get('theta', 0)
            gamma = greeks.get('gamma', 0)
            
            # Delta quality (0.3-0.7 is optimal for options trading)
            if 0.30 <= delta <= 0.70:
                # Best around 0.50
                delta_quality = 1.0 - abs(delta - 0.50) * 2.5
                greeks_score += 0.5 * max(0, delta_quality)
                details.append(f"d={delta:.2f}")
            elif 0.15 <= delta <= 0.85:
                # Acceptable range
                greeks_score += 0.25
                details.append(f"d~{delta:.2f}")
            
            # Theta - less decay is better (theta is negative)
            if theta > -5.0:  # Acceptable theta
                theta_quality = min(1.0, (5.0 + theta) / 5.0)
                greeks_score += 0.3 * theta_quality
                details.append(f"t={theta:.1f}")
            
            # Gamma - higher is more responsive
            if gamma > 0.001:
                gamma_quality = min(1.0, gamma / 0.005)
                greeks_score += 0.2 * gamma_quality
                details.append(f"g={gamma:.3f}")
        
        component_scores['greeks_edge'] = min(1.0, greeks_score)  # 🧠 Track raw score
        score += weights.get('greeks_edge', 0.25) * component_scores['greeks_edge']
    
        # === 3. VOLATILITY EDGE ===
        # Always tag IV when present so Paper Trade reasons stay complete.
        iv_score = 0
        if iv:
            # IV between 15-50% is tradeable
            if 0.10 <= iv <= 0.60:
                # Sweet spot: 20-40%
                if 0.20 <= iv <= 0.40:
                    iv_score = 1.0
                    details.append(f"IV={iv:.0%}")
                else:
                    # Acceptable IV
                    iv_score = 0.6
                    details.append(f"IV~{iv:.0%}")
            elif iv < 0.10:
                # Very low IV - cheap options but less movement
                iv_score = 0.4
                details.append(f"IV_LOW={iv:.0%}")
            else:
                # High IV (>60%) gets no score - still show for audit
                details.append(f"IV_HI={iv:.0%}")
        
        component_scores['volatility_edge'] = iv_score  # 🧠 Track raw score
        score += weights.get('volatility_edge', 0.11) * component_scores['volatility_edge']
    
        # === 4. VOLUME CONFIRMATION ===
        # Always show VOL ratio when data exists (not only surge cases).
        volume_score = 0
        if current_volume_ma > 0 and current_volume > 0:
            volume_ratio = current_volume / current_volume_ma
            
            if volume_ratio >= 2.0:
                volume_score = 1.0
                details.append(f"VOL_{volume_ratio:.1f}x")
            elif volume_ratio >= 1.5:
                volume_score = 0.7
                details.append(f"VOL+{volume_ratio:.1f}x")
            elif volume_ratio >= 1.2:
                volume_score = 0.4
                details.append(f"VOL~{volume_ratio:.1f}x")
            else:
                # Flat/below-average volume (ratio < 1.2) gets 0 credit — still tag
                details.append(f"VOL={volume_ratio:.1f}x")
        
        component_scores['volume_surge'] = volume_score  # 🧠 Track raw score
        score += weights.get('volume_surge', 0.11) * component_scores['volume_surge']
    
        # === 5. OI MOMENTUM ===
        # Always show OI ratio when MA is warm so reasons don't drop the tag.
        oi_score = 0
        if current_oi_ma > 0:
            oi_ratio = current_oi / current_oi_ma
            
            if oi_ratio >= 1.2:
                # Strong OI build-up
                oi_score = 1.0
                details.append(f"OI+{oi_ratio:.1f}x")
            elif oi_ratio >= 1.05:
                # Moderate OI increase
                oi_score = 0.5
                details.append(f"OI+{oi_ratio:.1f}x")
            elif oi_ratio >= 0.95:
                # Stable OI - neutral
                oi_score = 0.3
                details.append(f"OI~{oi_ratio:.1f}x")
            else:
                details.append(f"OI={oi_ratio:.1f}x")
        
        component_scores['oi_momentum'] = oi_score  # 🧠 Track raw score
        score += weights.get('oi_momentum', 0.09) * component_scores['oi_momentum']
        
        # === 6. MARKET DEPTH (parked — feed not wired) ===
        component_scores['market_depth_bonus'] = 0.0
        _ = depth_signal  # unused until a real depth signal is passed from the websocket
        
        # === 7. RSI CONFIRMATION ===
        # Option-contract RSI: healthy rising momentum (50-72) scores highest
        # Always tag RSI when present (incl. exhaustion / low bands).
        rsi_score = 0
        if current_rsi:
            if 50 <= current_rsi <= 72:
                rsi_score = 1.0 if current_fast > current_slow else 0.65
                details.append(f"RSI={current_rsi:.0f}")
            elif 40 <= current_rsi < 50:
                rsi_score = 0.55 if current_fast > prev_fast else 0.35
                details.append(f"RSI~{current_rsi:.0f}")
            elif 72 < current_rsi <= 80:
                rsi_score = 0.4  # Extended/approaching overbought
                details.append(f"RSI_HI={current_rsi:.0f}")
            elif current_rsi > 80:
                rsi_score = 0.2  # Exhaustion risk
                details.append(f"RSI_HI={current_rsi:.0f}")
            elif 30 <= current_rsi < 40:
                rsi_score = 0.45 if current_fast > prev_fast else 0.2
                details.append(f"RSI_LO={current_rsi:.0f}")
            else:
                rsi_score = 0.2  # Falling knife unless crossover confirmed elsewhere
                details.append(f"RSI_LO={current_rsi:.0f}")
        
        component_scores['rsi_confirmation'] = rsi_score  # 🧠 Track raw score
        score += weights.get('rsi_confirmation', 0.13) * component_scores['rsi_confirmation']

        # === 8. MACD CONFIRMATION (long-option: macd > signal + rising hist) ===
        macd_score = 0.0
        macd_warm = False
        try:
            if hasattr(self, 'data') and 'macd_warmup' in self.data.columns:
                macd_warm = bool(self.data['macd_warmup'].iloc[-1])
        except Exception:
            macd_warm = False
        if not macd_warm:
            if current_macd > current_macd_signal and current_macd_hist >= prev_macd_hist:
                macd_score = 1.0
                details.append("MACD+")
            elif current_macd > current_macd_signal:
                macd_score = 0.6
                details.append("MACD~")
            elif current_macd_hist > prev_macd_hist and current_macd_hist > 0:
                macd_score = 0.35
                details.append("MACD_RISE")
            else:
                details.append("MACD-")
        else:
            details.append("MACD_WARM")
        component_scores['macd_confirmation'] = macd_score
        score += weights.get('macd_confirmation', 0.08) * macd_score
        
        # Final score logging
        logging.info(f"📊 {symbol} Score: {score:.3f} | Components: {' '.join(details)}")
        
        # 🧠 Return component scores for adaptive learning
        return score, details, component_scores

    def _get_adaptive_persistence(self, iv, greeks, current_rsi, score, volume_ratio=1.0):
        """
        Dynamic confirmation time from live market state.

        Prefer DynamicParamOptimizer (IV/regime/volume/streak). Else adjust
        config base_seconds by IV, regime, score strength, volume, time, delta.
        """
        _ = current_rsi  # reserved for future RSI-based confirmation tweaks

        # 🎛️ Optimizer first (market-state aware, per instrument)
        if self._param_optimizer:
            try:
                self._update_optimizer_state(iv=iv, greeks=greeks, volume_ratio=volume_ratio)
                opt_params = self._get_optimized_params()
                if opt_params:
                    persistence = float(opt_params.persistence_seconds)
                    final_persistence = max(
                        self._min_persistence_seconds,
                        min(self._max_persistence_seconds, int(round(persistence))),
                    )
                    self._current_persistence_seconds = final_persistence
                    return final_persistence
            except Exception as e:
                logging.debug(f"DynamicParamOptimizer persistence failed: {e}")

        # === Market-data fallback (config bounds + live adjustments) ===
        persist_cfg = self.config.get('adaptive_persistence', {}) or {}
        iv_adj = persist_cfg.get('iv_adjustments', {}) or {}
        regime_adj = persist_cfg.get('regime_adjustments', {}) or {}
        score_adj = persist_cfg.get('score_adjustments', {}) or {}
        vol_adj = persist_cfg.get('volume_adjustments', {}) or {}
        time_adj = persist_cfg.get('time_adjustments', {}) or {}

        base = int(self._base_persistence_seconds)
        adjustments = []

        if iv:
            if iv > 0.50:
                add = int(iv_adj.get('high_iv_add', 20))
                base += add
                adjustments.append(f"IV_HIGH:+{add}s")
            elif iv > 0.35:
                add = int(iv_adj.get('medium_iv_add', 10))
                base += add
                adjustments.append(f"IV_MED:+{add}s")
            elif iv < 0.20:
                sub = int(iv_adj.get('low_iv_subtract', 8))
                base -= sub
                adjustments.append(f"IV_LOW:-{sub}s")

        if getattr(self, 'market_regime', None):
            if self.market_regime in ("UPTREND", "DOWNTREND"):
                sub = int(regime_adj.get('trending_subtract', 8))
                base -= sub
                adjustments.append(f"TREND:-{sub}s")
            elif self.market_regime == "VOLATILE":
                add = int(regime_adj.get('volatile_add', 15))
                base += add
                adjustments.append(f"VOLATILE:+{add}s")
            elif self.market_regime == "RANGING":
                add = int(regime_adj.get('ranging_add', 10))
                base += add
                adjustments.append(f"RANGING:+{add}s")

        if score:
            if score > 0.85:
                sub = int(score_adj.get('strong_score_subtract', 8))
                base -= sub
                adjustments.append(f"STRONG_SCORE:-{sub}s")
            elif score > 0.70:
                sub = int(score_adj.get('good_score_subtract', 4))
                base -= sub
                adjustments.append(f"GOOD_SCORE:-{sub}s")
            elif score < 0.55:
                add = int(score_adj.get('weak_score_add', 10))
                base += add
                adjustments.append(f"WEAK_SCORE:+{add}s")

        if volume_ratio:
            if volume_ratio >= 2.5:
                sub = int(vol_adj.get('surge_subtract', 10))
                base -= sub
                adjustments.append(f"VOL_SURGE:-{sub}s")
            elif volume_ratio >= 1.5:
                sub = int(vol_adj.get('good_subtract', 5))
                base -= sub
                adjustments.append(f"VOL_GOOD:-{sub}s")
            elif volume_ratio < 0.8:
                add = int(vol_adj.get('low_add', 8))
                base += add
                adjustments.append(f"VOL_LOW:+{add}s")

        try:
            now = datetime.now(IST)
            ist_hour, ist_minute = now.hour, now.minute
            if ist_hour == 9 and ist_minute < 30:
                add = int(time_adj.get('opening_add', 15))
                base += add
                adjustments.append(f"OPEN:+{add}s")
            elif ist_hour == 23:
                add = int(time_adj.get('closing_add', 10))
                base += add
                adjustments.append(f"CLOSE:+{add}s")
            elif 11 <= ist_hour <= 16:
                sub = int(time_adj.get('calm_subtract', 3))
                base -= sub
                adjustments.append(f"CALM:-{sub}s")
        except Exception as time_err:
            logging.debug(f"Time-based persistence adjustment failed: {time_err}")

        if greeks:
            delta = abs(greeks.get('delta', 0) or 0)
            if 0.45 <= delta <= 0.55:
                base -= 5
                adjustments.append("DELTA_OPT:-5s")

        final_persistence = max(
            self._min_persistence_seconds,
            min(self._max_persistence_seconds, base),
        )
        self._current_persistence_seconds = final_persistence
        if adjustments:
            logging.info(f"⏱️ ADAPTIVE PERSISTENCE: {final_persistence}s | {' '.join(adjustments)}")
        return final_persistence

    def _get_dynamic_threshold(self, iv, greeks, current_rsi, option_type='CE'):
        """
        Live entry threshold from market/score state.

        1) Percentile of recent scores (self-calibrating) when enough history
        2) Else DynamicParamOptimizer (IV/regime/streak/volume)
        3) Else config base + IV/regime/greeks/RSI/time/performance overlays
        """
        signal_config = self.config.get('signal_thresholds', {}) or {}
        cfg_min = float(signal_config.get('min_threshold', 0.45))
        cfg_max = float(signal_config.get('max_threshold', 0.70))
        effective_min = max(float(self._percentile_min), cfg_min)
        effective_max = (
            min(float(self._percentile_max), cfg_max)
            if cfg_max >= effective_min
            else float(self._percentile_max)
        )

        # 1) Percentile SSOT once calibrated to live score distribution
        if len(self._score_history) >= self._min_scores_for_percentile:
            import numpy as np
            scores = list(self._score_history)
            percentile_threshold = float(np.percentile(scores, self._percentile_threshold))
            final_threshold = max(effective_min, min(effective_max, percentile_threshold))
            avg_score = float(np.mean(scores))
            logging.info(
                f"🎯 PERCENTILE THRESHOLD: {final_threshold:.3f} | "
                f"{self._percentile_threshold}th pctl of {len(scores)} scores | avg={avg_score:.3f}"
            )
            return final_threshold

        # 2) Optimizer warm-up path
        if self._param_optimizer:
            try:
                volume_ratio = getattr(self, '_last_volume_ratio', 1.0)
                self._update_optimizer_state(iv=iv, greeks=greeks, volume_ratio=volume_ratio)
                opt_params = self._get_optimized_params()
                if opt_params:
                    threshold = (
                        opt_params.entry_threshold_ce
                        if option_type == 'CE'
                        else opt_params.entry_threshold_pe
                    )
                    threshold = max(effective_min, min(effective_max, float(threshold)))
                    if getattr(opt_params, 'adjustments_applied', None):
                        logging.info(
                            f"🎛️ DYNAMIC THRESHOLD ({self._instrument_key}): {threshold:.3f} | "
                            f"Adjustments: {', '.join(opt_params.adjustments_applied[:3])}"
                        )
                    return threshold
            except Exception as e:
                logging.debug(f"DynamicParamOptimizer failed, using legacy: {e}")

        # 3) Market-context overlay on config base
        base_threshold = float(signal_config.get('base_threshold', 0.50))
        min_threshold = cfg_min
        max_threshold = cfg_max
        volatility_regimes = (
            (self.config.get('market_context') or {}).get('volatility_regimes') or {}
        )
        high_iv = float(volatility_regimes.get('high', 0.50))
        med_iv = float(volatility_regimes.get('medium', 0.30))
        low_iv = float(volatility_regimes.get('low', 0.15))

        adapt = self.config.get('adaptive_threshold', {}) or {}
        iv_a = adapt.get('iv_adjustments', {}) or {}
        regime_a = adapt.get('regime_adjustments', {}) or {}
        greeks_a = adapt.get('greeks_adjustments', {}) or {}
        rsi_a = adapt.get('rsi_adjustments', {}) or {}
        time_a = adapt.get('time_adjustments', {}) or {}
        perf_a = adapt.get('performance_adjustments', {}) or {}

        adjustments = []

        if iv:
            if iv > high_iv:
                adj = float(iv_a.get('high_iv_penalty', 0.10))
                base_threshold += adj
                adjustments.append(f"IV_HIGH({iv:.1%}):+{adj:.2f}")
            elif iv > med_iv:
                adj = float(iv_a.get('medium_iv_penalty', 0.05))
                base_threshold += adj
                adjustments.append(f"IV_MED({iv:.1%}):+{adj:.2f}")
            elif iv < low_iv:
                adj = float(iv_a.get('low_iv_bonus', -0.05))
                base_threshold += adj
                adjustments.append(f"IV_LOW({iv:.1%}):{adj:+.2f}")

        if getattr(self, 'market_regime', None):
            if self.market_regime in ("UPTREND", "DOWNTREND"):
                adj = float(regime_a.get('trending_bonus', -0.03))
                base_threshold += adj
                adjustments.append(f"TREND({self.market_regime}):{adj:+.2f}")
            elif self.market_regime == "VOLATILE":
                adj = float(regime_a.get('volatile_penalty', 0.08))
                base_threshold += adj
                adjustments.append(f"VOLATILE:+{adj:.2f}")
            elif self.market_regime == "RANGING":
                adj = float(regime_a.get('ranging_penalty', 0.05))
                base_threshold += adj
                adjustments.append(f"RANGING:+{adj:.2f}")

        if greeks:
            delta = abs(greeks.get('delta', 0) or 0)
            gamma = greeks.get('gamma', 0) or 0
            if 0.4 <= delta <= 0.6:
                adj = float(greeks_a.get('optimal_delta_bonus', -0.03))
                base_threshold += adj
                adjustments.append(f"DELTA_OPTIMAL({delta:.2f}):{adj:+.2f}")
            elif delta < 0.2 or delta > 0.8:
                adj = float(greeks_a.get('extreme_delta_penalty', 0.05))
                base_threshold += adj
                adjustments.append(f"DELTA_EXTREME({delta:.2f}):+{adj:.2f}")
            if gamma > 0.005:
                adj = float(greeks_a.get('high_gamma_penalty', 0.02))
                base_threshold += adj
                adjustments.append(f"GAMMA_HIGH:+{adj:.2f}")

        if current_rsi:
            if current_rsi < 25 or current_rsi > 75:
                adj = float(rsi_a.get('extreme_rsi_bonus', -0.05))
                base_threshold += adj
                adjustments.append(f"RSI_EXTREME({current_rsi:.0f}):{adj:+.2f}")
            elif 40 <= current_rsi <= 60:
                adj = float(rsi_a.get('neutral_rsi_penalty', 0.02))
                base_threshold += adj
                adjustments.append(f"RSI_NEUTRAL({current_rsi:.0f}):+{adj:.2f}")

        try:
            now = datetime.now(IST)
            if now.hour == 9 or (now.hour == 23 and now.minute < 30):
                adj = float(time_a.get('noisy_hour_penalty', 0.05))
                base_threshold += adj
                adjustments.append(f"NOISY_HOUR:+{adj:.2f}")
            elif 11 <= now.hour <= 16:
                adj = float(time_a.get('calm_hour_bonus', -0.02))
                base_threshold += adj
                adjustments.append(f"CALM_HOUR:{adj:+.2f}")
        except Exception as time_err:
            logging.debug(f"Time-based threshold adjustment failed: {time_err}")

        if hasattr(self, 'trades_today') and hasattr(self, 'daily_pnl'):
            if self.trades_today >= 3 and self.daily_pnl < 0:
                adj = float(perf_a.get('losing_streak_penalty', 0.08))
                base_threshold += adj
                adjustments.append(f"LOSING_STREAK:+{adj:.2f}")
            elif self.trades_today >= 2 and self.daily_pnl > 500:
                adj = float(perf_a.get('winning_streak_bonus', -0.02))
                base_threshold += adj
                adjustments.append(f"WINNING:{adj:+.2f}")

        final_threshold = max(min_threshold, min(max_threshold, base_threshold))
        if adjustments:
            logging.info(
                f"🎚️ DYNAMIC THRESHOLD: {final_threshold:.3f} | Adjustments: {' '.join(adjustments)}"
            )
        return final_threshold
    
    def analyze_volume_oi_edge(self, current_volume, volume_ma, current_oi, oi_ma, symbol):
        analysis = {
            'volume_score': 0.0,
            'oi_score': 0.0,
            'institutional_signal': False,
            'smart_money': False
        }
        
        volume_ratio = current_volume / volume_ma if volume_ma > 0 else 1
        if volume_ratio >= 3.0:
            analysis['volume_score'] = 1.0
            analysis['institutional_signal'] = True
        elif volume_ratio >= 2.0:
            analysis['volume_score'] = 0.8
        elif volume_ratio >= 1.5:
            analysis['volume_score'] = 0.6
        elif volume_ratio >= 1.2:
            analysis['volume_score'] = 0.4
    
        oi_ratio = current_oi / oi_ma if oi_ma > 0 else 1
        if oi_ratio >= 1.2:
            analysis['oi_score'] = 1.0
            analysis['smart_money'] = True
        elif oi_ratio >= 1.1:
            analysis['oi_score'] = 0.7
        elif oi_ratio >= 1.05:
            analysis['oi_score'] = 0.5
        
        if analysis['institutional_signal'] and analysis['smart_money']:
            logging.info(f"🚨 Institutional + Smart Money: {symbol}")
            
        return analysis

    def calculate_option_value_score(self, current_price, strike_price, underlying_price, time_to_expiry, is_ce):
        if is_ce:
            intrinsic_value = max(0, underlying_price - strike_price)
        else:
            intrinsic_value = max(0, strike_price - underlying_price)
        
        time_value = current_price - intrinsic_value
        time_value_ratio = time_value / current_price if current_price > 0 else 1
        
        if time_value_ratio <= 0.3:
            value_score = 1.0
        elif time_value_ratio <= 0.5:
            value_score = 0.8
        elif time_value_ratio <= 0.7:
            value_score = 0.6
        else:
            value_score = 0.3
        
        return value_score, intrinsic_value, time_value

    def calculate_position_size(self, volatility=None):
        # Get position sizing from config
        pos_config = self.config['position_sizing']
        base_size = self.account_balance * pos_config['base_position_size']
        
        # STRICT: Require sufficient data for volatility calculation - NO FALLBACKS
        if volatility is None:
            if len(self.data) < self.atr_period:
                raise ValueError(f"Insufficient data for volatility calculation. Need {self.atr_period}, have {len(self.data)}")
            volatility = self.volatility_factor
        
        if volatility > self.volatility_threshold:
            base_size *= pos_config['volatility_adjustment_factor'] / volatility
        
        # Institutional boost - STRICT: Require sufficient data
        if len(self.data) < self.volume_ma_period:
            raise ValueError(f"Insufficient data for institutional analysis. Need {self.volume_ma_period}, have {len(self.data)}")
        
        current_volume = self.data['volume'].iloc[-1]
        current_volume_ma = self.data['volume_ma'].iloc[-1]
        current_oi = self.data['oi'].iloc[-1]
        current_oi_ma = self.data['oi_ma'].iloc[-1]
        
        vol_oi_analysis = self.analyze_volume_oi_edge(
            current_volume, current_volume_ma,
            current_oi, current_oi_ma,
            "Current"
        )
        
        if vol_oi_analysis['institutional_signal']:
            base_size *= pos_config['institutional_boost_factor']
            logging.info(f"📈 Position boosted {pos_config['institutional_boost_factor']*100:.0f}% for institutional signal")
        
        return max(pos_config['min_position_size'], int(base_size))

    def calculate_stop_loss(self, entry_price, direction, current_iv=None):
        # STRICT: Require sufficient data for ATR calculation - NO FALLBACKS
        if len(self.data) < self.atr_period:
            raise ValueError(f"Insufficient data for stop loss calculation. Need {self.atr_period}, have {len(self.data)}")
        
        atr = self.data['atr'].iloc[-1]
        
        # Get ATR multipliers from config (venue SL cap via effective_risk_management)
        risk_config = self.effective_risk_management()
        if self.market_regime in ["UPTREND", "DOWNTREND"]:
            atr_multiplier = risk_config['atr_multiplier_trending'] * self.volatility_factor
        else:
            atr_multiplier = risk_config['atr_multiplier_ranging'] * self.volatility_factor
        
        from src.core.exit_rules import stop_distance

        min_distance_pct = risk_config['min_stop_distance_percentage']
        max_distance_pct = risk_config['stop_loss_percentage']

        # 📈 IV AUTO-ADJUST: Widen SL in high IV, tighten in low IV
        iv_multiplier = self._get_iv_risk_multiplier(current_iv, 'stop_loss')
        atr_multiplier *= iv_multiplier

        dist = stop_distance(entry_price, atr, atr_multiplier, min_distance_pct, max_distance_pct)
        if direction == 'BUY':
            return max(0.01, entry_price - dist)
        return entry_price + dist

    def _get_iv_risk_multiplier(self, current_iv, param_type='stop_loss'):
        """
        📈 IV AUTO-ADJUST: Get risk parameter multiplier based on IV environment
        
        High IV → Wider SL, Higher targets, Smaller positions
        Low IV → Tighter SL, Normal targets, Larger positions
        """
        risk_config = self.config.get('risk_management', {})
        iv_config = risk_config.get('iv_auto_adjust', {})
        
        if not iv_config.get('enabled', False) or current_iv is None:
            return 1.0
        
        high_iv = iv_config.get('high_iv_threshold', 0.45)
        low_iv = iv_config.get('low_iv_threshold', 0.20)
        adjustments = iv_config.get('adjustments', {})
        
        # Determine IV regime
        if current_iv >= high_iv:
            regime_adj = adjustments.get('high_iv', {})
        elif current_iv <= low_iv:
            regime_adj = adjustments.get('low_iv', {})
        else:
            regime_adj = adjustments.get('medium_iv', {})
        
        # Map param type to config key
        multiplier_key = {
            'stop_loss': 'stop_loss_multiplier',
            'target': 'target_multiplier',
            'position_size': 'position_size_multiplier',
            'trailing_distance': 'trailing_distance_multiplier'
        }.get(param_type, 'stop_loss_multiplier')
        
        multiplier = regime_adj.get(multiplier_key, 1.0)
        
        if multiplier != 1.0:
            logging.debug(f"📈 IV Auto-Adjust: {param_type} multiplier={multiplier:.2f} (IV={current_iv:.0%})")
        
        return multiplier

    def get_iv_adjusted_risk_params(self, current_iv=None):
        """
        📈 Get full set of IV-adjusted risk parameters
        
        Returns dict with adjusted SL%, Target%, Position size multiplier
        """
        risk_config = self.effective_risk_management()
        
        base_params = {
            'stop_loss_pct': risk_config.get('stop_loss_percentage', 0.20),
            'target_pct': risk_config.get('target_percentage', 0.40),
            'trailing_distance': risk_config.get('trailing_sl_distance', 0.10),
            'position_size_mult': 1.0,
            'iv_regime': 'medium'
        }
        
        iv_config = risk_config.get('iv_auto_adjust', {})
        if not iv_config.get('enabled', False) or current_iv is None:
            return base_params
        
        # Determine regime
        high_iv = iv_config.get('high_iv_threshold', 0.45)
        low_iv = iv_config.get('low_iv_threshold', 0.20)
        
        if current_iv >= high_iv:
            regime = 'high_iv'
            base_params['iv_regime'] = 'high'
        elif current_iv <= low_iv:
            regime = 'low_iv'
            base_params['iv_regime'] = 'low'
        else:
            regime = 'medium_iv'
            base_params['iv_regime'] = 'medium'
        
        adjustments = iv_config.get('adjustments', {}).get(regime, {})
        
        # Apply adjustments
        base_params['stop_loss_pct'] *= adjustments.get('stop_loss_multiplier', 1.0)
        base_params['target_pct'] *= adjustments.get('target_multiplier', 1.0)
        base_params['trailing_distance'] *= adjustments.get('trailing_distance_multiplier', 1.0)
        base_params['position_size_mult'] = adjustments.get('position_size_multiplier', 1.0)
        
        logging.info(f"📈 IV Auto-Adjust ({base_params['iv_regime'].upper()} IV={current_iv:.0%}): "
                    f"SL={base_params['stop_loss_pct']:.0%}, TP={base_params['target_pct']:.0%}, "
                    f"Size={base_params['position_size_mult']:.1f}x")
        
        return base_params

    def calculate_option_greeks(self, F, K, T, r, sigma, option_type='call'):
        """
        🔥 CORRECT: Calculate Greeks using Black Model for futures options
        """
        try:
            F, K, T, r, sigma = map(float, [F, K, T, r, sigma])
            
            if T <= 0 or sigma <= 0:
                return None
                
            d1 = (math.log(F / K) + 0.5 * sigma**2 * T) / (sigma * math.sqrt(T))
            d2 = d1 - sigma * math.sqrt(T)
            
            discount_factor = math.exp(-r * T)
            
            if option_type.lower() == 'call':
                # Call Greeks for Black Model
                delta = discount_factor * norm.cdf(d1)
                gamma = discount_factor * norm.pdf(d1) / (F * sigma * math.sqrt(T))
                theta = (-r * discount_factor * (F * norm.cdf(d1) - K * norm.cdf(d2)) 
                        - discount_factor * F * norm.pdf(d1) * sigma / (2 * math.sqrt(T))) / 365
                vega = discount_factor * F * math.sqrt(T) * norm.pdf(d1) / 100
                rho = -T * discount_factor * (F * norm.cdf(d1) - K * norm.cdf(d2)) / 100
            else:
                # Put Greeks for Black Model
                delta = -discount_factor * norm.cdf(-d1)
                gamma = discount_factor * norm.pdf(d1) / (F * sigma * math.sqrt(T))
                theta = (-r * discount_factor * (K * norm.cdf(-d2) - F * norm.cdf(-d1))
                        - discount_factor * F * norm.pdf(d1) * sigma / (2 * math.sqrt(T))) / 365
                vega = discount_factor * F * math.sqrt(T) * norm.pdf(d1) / 100
                rho = -T * discount_factor * (K * norm.cdf(-d2) - F * norm.cdf(-d1)) / 100
            
            return {
                'delta': delta, 
                'gamma': gamma, 
                'theta': theta, 
                'vega': vega, 
                'rho': rho
            }
        except Exception as e:
            logging.debug(f"Greeks calculation error: {e}")
            return None

    def black_model_option_price(self, F, K, T, r, sigma, option_type='call'):
        """
        🔥 CORRECT: Black model for pricing European options on futures
        This is the RIGHT model for MCX CRUDEOIL options (commodity futures)
        """
        try:
            if T <= 0 or sigma <= 0:
                return max(0.0, F - K) if option_type == 'call' else max(0.0, K - F)

            d1 = (math.log(F / K) + 0.5 * sigma**2 * T) / (sigma * math.sqrt(T))
            d2 = d1 - sigma * math.sqrt(T)

            if option_type == 'call':
                price = math.exp(-r * T) * (F * norm.cdf(d1) - K * norm.cdf(d2))
            else:
                price = math.exp(-r * T) * (K * norm.cdf(-d2) - F * norm.cdf(-d1))
            
            return price
        except Exception as e:
            logging.debug(f"Black model calculation error: {e}")
            return None

    def calculate_implied_volatility(self, option_price, F, K, T, r, option_type='call'):
        """
        🔥 CORRECT: Calculate IV using Black Model and Brent's method for futures options
        Much more robust than Newton-Raphson approach
        """
        try:
            # Input validation
            if option_price <= 0:
                logging.debug(f"IV calc failed: Invalid option price {option_price}")
                return None
            if F <= 0:
                logging.debug(f"IV calc failed: Invalid futures price {F}")
                return None
            if K <= 0:
                logging.debug(f"IV calc failed: Invalid strike price {K}")
                return None
            if T <= 0:
                logging.debug(f"IV calc failed: Invalid time to expiry {T}")
                return None
            
            # Check if option has time value
            if option_type.lower() == 'call':
                intrinsic = max(0, F - K)
            else:
                intrinsic = max(0, K - F)
            
            time_value = option_price - intrinsic
            if time_value <= 0:
                logging.debug(f"IV calc failed: No time value. Price: {option_price}, Intrinsic: {intrinsic}")
                return None

            def objective(sigma):
                return self.black_model_option_price(F, K, T, r, sigma, option_type) - option_price

            # Brent's method with robust bounds: 0.05% to 800% volatility (wider near expiry)
            lower = 5e-4
            upper = 8.0
            try:
                iv = brentq(objective, lower, upper, maxiter=800)
            except ValueError:
                # If initial bracket fails, try narrower fallbacks
                for (lo, hi) in [(1e-3, 5.0), (1e-2, 3.0), (5e-3, 6.0)]:
                    try:
                        iv = brentq(objective, lo, hi, maxiter=600)
                        break
                    except Exception:
                        iv = None
                if iv is None:
                    return None
            
            # Sanity check
            if 0.001 <= iv <= 5.0:  # 0.1% to 500%
                return iv
            else:
                logging.debug(f"IV calc failed: IV {iv} out of reasonable bounds")
                return None
                
        except Exception as e:
            logging.debug(f"IV calculation error: {e}")
            return None

    def get_params(self):
        """Get current parameters from config_manager - SINGLE SOURCE OF TRUTH (PostgreSQL)"""
        try:
            # Use config_manager for single source of truth (PostgreSQL with JSON fallback)
            from src.core.strategy_config_manager import config_manager
            
            # Get fresh config from DB (bypasses cache to ensure freshness)
            fresh_config = config_manager.get_full_config(use_cache=False)
            
            # Return fresh values from config manager
            tech_config = fresh_config.get('technical_indicators', {})
            signal_config = fresh_config.get('signal_thresholds', {})
            return {
                "fast_ema_period": tech_config.get('fast_ema_period', self.fast_ema_period_base),
                "slow_ema_period": tech_config.get('slow_ema_period', self.slow_ema_period_base), 
                "rsi_period": tech_config.get('rsi_period', self.rsi_period),
                "atr_period": tech_config.get('atr_period', self.atr_period),
                "vwap_period": tech_config.get('vwap_period', self.vwap_period),
                "volume_surge_factor": signal_config.get('volume_surge_factor', self.volume_surge_factor),
                "use_fast_ema": tech_config.get('use_fast_ema', True),
                "use_slow_ema": tech_config.get('use_slow_ema', True),
                "use_rsi": tech_config.get('use_rsi', True),
                "use_vwap": tech_config.get('use_vwap', True),
                "use_atr": tech_config.get('use_atr', True),
                "use_volume": tech_config.get('use_volume', True),
                "use_oi": tech_config.get('use_oi', True)
            }
        except Exception as e:
            logging.error(f"Error loading from config_manager: {e}")
            # Fallback to current instance values only if config_manager fails
            return {
                "fast_ema_period": self.fast_ema_period_base,
                "slow_ema_period": self.slow_ema_period_base,
                "rsi_period": self.rsi_period,
                "atr_period": self.atr_period,
                "vwap_period": self.vwap_period,
                "volume_surge_factor": self.volume_surge_factor,
                "use_fast_ema": self.use_ema,
                "use_slow_ema": self.use_ema,
                "use_rsi": self.use_rsi,
                "use_vwap": self.use_vwap,
                "use_atr": self.use_atr,
                "use_volume": self.use_volume,
                "use_oi": self.use_oi
            }

    def reload_config(self):
        """Force reload all parameters from config file"""
        try:
            self._load_strategy_parameters()
            logging.info("✅ Strategy parameters reloaded from config file")
            return True
        except Exception as e:
            logging.error(f"❌ Failed to reload config: {e}")
            return False

    def set_params(self, params):
        """Set parameters and reload config to ensure consistency"""
        try:
            # Update the config object and class variables
            self.update_parameters(params)
            # Force reload to ensure consistency
            self.reload_config()
            logging.info("✅ Parameters updated and config reloaded")
        except Exception as e:
            logging.error(f"❌ Error setting parameters: {e}")
            for k, v in params.items():
                setattr(self, k, v)

    def get_health_metrics(self) -> dict:
        """
        📊 Get strategy health metrics for monitoring (v9.3)
        
        Returns metrics about strategy evaluation health:
        - Last evaluation time
        - Evaluation count
        - Data staleness
        - Signal generation status
        """
        now = datetime.now(IST)
        
        # Calculate data staleness
        data_staleness_seconds = None
        last_data_time = None
        if len(self.data) > 0 and 'timestamp' in self.data.columns:
            try:
                last_tick = self.data['timestamp'].iloc[-1]
                if hasattr(last_tick, 'tzinfo') and last_tick.tzinfo:
                    data_staleness_seconds = (now - last_tick).total_seconds()
                    last_data_time = last_tick.isoformat()
            except Exception:
                pass
        
        return {
            'eval_count': self._eval_count,
            'data_points': len(self.data),
            'data_staleness_seconds': round(data_staleness_seconds, 1) if data_staleness_seconds else None,
            'last_data_time': last_data_time,
            'trade_state': self.trade_state,
            'trades_today': self.trades_today,
            'daily_pnl': self.daily_pnl,
            'market_regime': self.market_regime,
            'signal_persistence_counter': self._signal_persistence_counter,
            'last_signal_direction': self._last_signal_direction,
            'last_signal_score': (
                round(self._last_signal_score, 3)
                if self._last_signal_score is not None else None
            ),
            'last_threshold': (
                round(self._last_threshold, 3)
                if self._last_threshold is not None else None
            ),
            'healthy': data_staleness_seconds is None or data_staleness_seconds < 30,
            'timestamp': now.isoformat(),
        }