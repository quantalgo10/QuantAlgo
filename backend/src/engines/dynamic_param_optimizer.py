"""
Dynamic Parameter Optimizer
===========================
Real-time parameter adjustment based on current market conditions.
Runs every tick/minute to calculate optimal trading parameters.

Combines with AdaptiveWeightLearner:
- DynamicParamOptimizer: Adjusts params based on CURRENT market state
- AdaptiveWeightLearner: Fine-tunes adjustment RULES based on historical P&L
"""
import json
import logging
import time
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional, Any, List
from enum import Enum

logger = logging.getLogger(__name__)


class MarketRegime(Enum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    VOLATILE = "volatile"
    RANGING = "ranging"
    UNKNOWN = "unknown"


class IVEnvironment(Enum):
    LOW = "low"       # IV < 25%
    MEDIUM = "medium" # 25% <= IV < 45%
    HIGH = "high"     # 45% <= IV < 65%
    EXTREME = "extreme"  # IV >= 65%


@dataclass
class MarketState:
    """Current market conditions snapshot"""
    # Instrument
    instrument: str = ""
    exchange: str = ""
    
    # Volatility
    iv: float = 0.30
    historical_vol: float = 0.25
    atr: float = 0.0
    atr_percentile: float = 50.0  # Where is ATR vs last 100 readings
    
    # Regime
    regime: MarketRegime = MarketRegime.UNKNOWN
    trend_strength: float = 0.0  # -1 to +1
    
    # Time context
    hour: int = 12
    minute: int = 0
    is_opening_hour: bool = False
    is_closing_hour: bool = False
    minutes_to_expiry: int = 10000
    is_expiry_day: bool = False
    
    # Performance (rolling window)
    win_rate_last_10: float = 0.50
    winning_streak: int = 0
    losing_streak: int = 0
    daily_pnl: float = 0.0
    trades_today: int = 0
    
    # Volume/Flow
    volume_vs_avg: float = 1.0  # 1.5 = 50% above average
    oi_change_pct: float = 0.0
    
    # Greeks (for options)
    avg_delta: float = 0.5
    avg_gamma: float = 0.01
    avg_theta: float = -0.5
    
    # Timestamp
    updated_at: datetime = field(default_factory=datetime.now)
    
    def get_iv_environment(self) -> IVEnvironment:
        """
        Determine IV environment based on IV and regime.
        If regime is VOLATILE but IV is low, trust the regime.
        """
        # If regime is VOLATILE, use at least MEDIUM IV environment
        if self.regime == MarketRegime.VOLATILE:
            if self.iv < 0.25:
                return IVEnvironment.MEDIUM  # Override LOW when regime is VOLATILE
            elif self.iv < 0.45:
                return IVEnvironment.HIGH    # Bump MEDIUM to HIGH
            elif self.iv < 0.65:
                return IVEnvironment.HIGH
            else:
                return IVEnvironment.EXTREME
        
        # Standard IV-based detection
        if self.iv < 0.25:
            return IVEnvironment.LOW
        elif self.iv < 0.45:
            return IVEnvironment.MEDIUM
        elif self.iv < 0.65:
            return IVEnvironment.HIGH
        else:
            return IVEnvironment.EXTREME


@dataclass
class OptimizedParams:
    """Optimized parameters output"""
    # Entry thresholds (identical defaults — no CE/PE favoritism)
    entry_threshold_ce: float = 0.55
    entry_threshold_pe: float = 0.55
    
    # Signal weights (can override defaults)
    signal_weights: Dict[str, float] = field(default_factory=dict)
    
    # Persistence (confirmation time)
    persistence_seconds: float = 15.0
    
    # Risk management
    stop_loss_pct: float = 0.20
    target_pct: float = 0.40
    trailing_sl_pct: float = 0.20
    
    # Position sizing
    position_size_mult: float = 1.0  # Multiplier on base size
    
    # Flip settings
    flip_enabled: bool = True
    flip_threshold: float = 0.70
    
    # Metadata
    adjustments_applied: List[str] = field(default_factory=list)
    confidence: float = 1.0  # 0-1, how confident are we in these params
    last_updated: datetime = field(default_factory=datetime.now)
    
    def to_dict(self) -> dict:
        d = asdict(self)
        d['last_updated'] = self.last_updated.isoformat()
        return d


class DynamicParamOptimizer:
    """
    Real-time parameter optimizer that adjusts trading params
    based on current market conditions.
    
    BASE THRESHOLD PHILOSOPHY:
    - NOT hardcoded per instrument
    - Calculated from actual signal score distribution
    - Target: Aim for ~30% signal trigger rate (top 30% of scores)
    - Self-calibrating: Adjusts based on recent signal history
    
    Usage:
        optimizer = DynamicParamOptimizer(instrument="MCX_CRUDEOIL")
        optimizer.update_market_state(market_state)
        params = optimizer.get_optimized_params()
    """
    
    # Minimal base parameters - threshold is CALCULATED not hardcoded
    DEFAULT_BASE_PARAMS = {
        'entry_threshold_ce': 0.55,  # Starting point, will be calibrated
        'entry_threshold_pe': 0.55,  # Starting point, will be calibrated
        'persistence_seconds': 12.0,
        'stop_loss_pct': 0.18,
        'target_pct': 0.35,
        'trailing_sl_pct': 0.18,
        'position_size_mult': 1.0,
        'flip_threshold': 0.70,
    }
    
    # NO MORE HARDCODED INSTRUMENT DEFAULTS
    # Thresholds will be calculated based on signal distribution
    INSTRUMENT_DEFAULTS = {}  # Empty - no hardcoding
    
    # Adjustment rules
    IV_ADJUSTMENTS = {
        IVEnvironment.LOW: {
            'threshold_add': -0.08,
            'persistence_mult': 0.6,
            'sl_mult': 0.8,
            'tp_mult': 0.85,
            'size_mult': 1.2,
        },
        IVEnvironment.MEDIUM: {
            'threshold_add': 0.0,
            'persistence_mult': 1.0,
            'sl_mult': 1.0,
            'tp_mult': 1.0,
            'size_mult': 1.0,
        },
        IVEnvironment.HIGH: {
            'threshold_add': 0.10,
            'persistence_mult': 1.5,
            'sl_mult': 1.4,
            'tp_mult': 1.3,
            'size_mult': 0.75,
        },
        IVEnvironment.EXTREME: {
            'threshold_add': 0.15,
            'persistence_mult': 2.0,
            'sl_mult': 1.6,
            'tp_mult': 1.5,
            'size_mult': 0.5,
        },
    }
    
    REGIME_ADJUSTMENTS = {
        MarketRegime.TRENDING_UP: {
            'threshold_add': -0.05,
            'persistence_mult': 0.7,
            'momentum_weight_add': 0.05,
        },
        MarketRegime.TRENDING_DOWN: {
            'threshold_add': -0.05,
            'persistence_mult': 0.7,
            'momentum_weight_add': 0.05,
        },
        MarketRegime.VOLATILE: {
            'threshold_add': 0.12,       # Higher threshold in volatile markets
            'persistence_mult': 2.0,     # 2x persistence (10s → 20s) - wait longer for confirmation
            'greeks_weight_add': 0.05,
            'size_mult': 0.6,            # Smaller position in volatile
        },
        MarketRegime.RANGING: {
            'threshold_add': 0.10,       # Higher threshold in ranging (false breakouts)
            'persistence_mult': 1.8,     # 1.8x persistence - many fake signals
            'size_mult': 0.7,
        },
        MarketRegime.UNKNOWN: {
            'threshold_add': 0.08,       # Conservative when unknown
            'persistence_mult': 1.5,
        },
    }
    
    def __init__(
        self,
        instrument: str = "MCX_CRUDEOIL",
        config_path: Optional[Path] = None,
        adaptive_learner=None
    ):
        self.instrument = instrument
        self.adaptive_learner = adaptive_learner
        
        # Load base params
        self.base_params = self._load_base_params(instrument, config_path)
        
        # Current market state
        self.market_state = MarketState(instrument=instrument)
        
        # Cache for optimized params (avoid recalculating every call)
        self._cached_params: Optional[OptimizedParams] = None
        self._cache_time: float = 0
        self._cache_ttl: float = 1.0  # Recalculate every 1 second max
        
        # Tracking
        self._adjustment_history: List[Dict] = []
        self._last_log_time: float = 0
        
        # 📊 SIGNAL SCORE CALIBRATION
        # Track recent signal scores to calculate appropriate base threshold
        self._signal_scores_ce: List[float] = []  # Recent CE signal scores
        self._signal_scores_pe: List[float] = []  # Recent PE signal scores
        self._max_score_history = 500  # Keep last 500 scores
        self._calibrated_threshold_ce: Optional[float] = None
        self._calibrated_threshold_pe: Optional[float] = None
        self._target_trigger_percentile = 0.80  # Top 20% of scores should trigger (stricter)
        self._min_threshold_floor = 0.50  # Never go below this regardless of calibration
        
        logger.info(f"🎛️ DynamicParamOptimizer initialized for {instrument} (self-calibrating, p80)")
    
    def _load_base_params(self, instrument: str, config_path: Optional[Path]) -> dict:
        """Load base parameters from config or use defaults"""
        params = self.DEFAULT_BASE_PARAMS.copy()
        
        # Apply instrument-specific defaults
        if instrument in self.INSTRUMENT_DEFAULTS:
            params.update(self.INSTRUMENT_DEFAULTS[instrument])
        
        # Try loading from config file
        if config_path and config_path.exists():
            try:
                with open(config_path) as f:
                    config = json.load(f)
                    
                # Look for instrument overrides
                overrides = config.get('instrument_overrides', {}).get(instrument, {})
                if overrides:
                    params.update(overrides)
                    logger.info(f"📄 Loaded config overrides for {instrument}")
            except Exception as e:
                logger.warning(f"Failed to load config: {e}")
        
        return params
    
    def record_signal_score(self, score: float, option_type: str = 'CE'):
        """
        Record a signal score for calibration.
        Call this every time a signal score is calculated.
        """
        if option_type == 'CE':
            self._signal_scores_ce.append(score)
            if len(self._signal_scores_ce) > self._max_score_history:
                self._signal_scores_ce.pop(0)
        else:
            self._signal_scores_pe.append(score)
            if len(self._signal_scores_pe) > self._max_score_history:
                self._signal_scores_pe.pop(0)
        
        # Recalibrate periodically (every 50 new scores)
        total_scores = len(self._signal_scores_ce) + len(self._signal_scores_pe)
        if total_scores > 0 and total_scores % 50 == 0:
            self._recalibrate_thresholds()
    
    def _recalibrate_thresholds(self):
        """
        Recalibrate base thresholds based on signal score distribution.
        Goal: Set threshold at 80th percentile (trigger on top 20% of scores)
        With a minimum floor to prevent taking weak signals.
        """
        import statistics
        
        min_samples = 30  # Need at least this many samples
        
        if len(self._signal_scores_ce) >= min_samples:
            sorted_scores = sorted(self._signal_scores_ce)
            idx = int(len(sorted_scores) * self._target_trigger_percentile)
            calibrated = sorted_scores[idx]
            # Apply minimum floor - never below 0.50
            self._calibrated_threshold_ce = max(calibrated, self._min_threshold_floor)
            logger.info(f"📊 Calibrated CE threshold: {self._calibrated_threshold_ce:.3f} "
                       f"(raw: {calibrated:.3f}, floor: {self._min_threshold_floor}, "
                       f"from {len(sorted_scores)} samples, p{int(self._target_trigger_percentile*100)})")
        
        if len(self._signal_scores_pe) >= min_samples:
            sorted_scores = sorted(self._signal_scores_pe)
            idx = int(len(sorted_scores) * self._target_trigger_percentile)
            calibrated = sorted_scores[idx]
            # Apply minimum floor - never below 0.50
            self._calibrated_threshold_pe = max(calibrated, self._min_threshold_floor)
            logger.info(f"📊 Calibrated PE threshold: {self._calibrated_threshold_pe:.3f} "
                       f"(raw: {calibrated:.3f}, floor: {self._min_threshold_floor}, "
                       f"from {len(sorted_scores)} samples, p{int(self._target_trigger_percentile*100)})")
    
    def get_calibrated_base(self, option_type: str = 'CE') -> float:
        """
        Get the calibrated base threshold.
        Falls back to config/default if not enough data.
        """
        if option_type == 'CE' and self._calibrated_threshold_ce is not None:
            return self._calibrated_threshold_ce
        elif option_type == 'PE' and self._calibrated_threshold_pe is not None:
            return self._calibrated_threshold_pe
        
        # Fall back to config
        if option_type == 'CE':
            return self.base_params.get('entry_threshold_ce', 0.55)
        else:
            return self.base_params.get('entry_threshold_pe', 0.55)
    
    def update_market_state(self, state: MarketState):
        """Update current market state"""
        self.market_state = state
        self._cached_params = None  # Invalidate cache
    
    def update_from_dict(self, data: dict):
        """Update market state from a dictionary (e.g., from WebSocket handler)"""
        state = self.market_state
        
        # Update volatility
        if 'iv' in data:
            state.iv = data['iv']
        if 'atr' in data:
            state.atr = data['atr']
        if 'atr_percentile' in data:
            state.atr_percentile = data['atr_percentile']
        
        # Update regime
        if 'regime' in data:
            try:
                state.regime = MarketRegime(data['regime'].lower())
            except ValueError:
                state.regime = MarketRegime.UNKNOWN
        
        # Update time
        now = datetime.now()
        state.hour = now.hour
        state.minute = now.minute
        state.is_opening_hour = data.get('is_opening_hour', False)
        state.is_closing_hour = data.get('is_closing_hour', False)
        state.minutes_to_expiry = data.get('minutes_to_expiry', 10000)
        state.is_expiry_day = data.get('is_expiry_day', False)
        
        # Update performance
        if 'win_rate' in data:
            state.win_rate_last_10 = data['win_rate']
        if 'winning_streak' in data:
            state.winning_streak = data['winning_streak']
        if 'losing_streak' in data:
            state.losing_streak = data['losing_streak']
        if 'daily_pnl' in data:
            state.daily_pnl = data['daily_pnl']
        if 'trades_today' in data:
            state.trades_today = data['trades_today']
        
        # Update volume
        if 'volume_vs_avg' in data:
            state.volume_vs_avg = data['volume_vs_avg']
        if 'oi_change_pct' in data:
            state.oi_change_pct = data['oi_change_pct']
        
        # Update Greeks
        if 'avg_delta' in data:
            state.avg_delta = data['avg_delta']
        
        state.updated_at = now
        self._cached_params = None  # Invalidate cache
    
    def get_optimized_params(self) -> OptimizedParams:
        """
        Calculate optimized parameters based on current market state.
        Uses caching to avoid recalculating every tick.
        
        BASE THRESHOLD: Uses calibrated threshold from signal distribution
        if available, otherwise falls back to config.
        """
        # Check cache
        now = time.time()
        if self._cached_params and (now - self._cache_time) < self._cache_ttl:
            return self._cached_params
        
        # 📊 Use CALIBRATED base threshold (self-learned from signal distribution)
        base_ce = self.get_calibrated_base('CE')
        base_pe = self.get_calibrated_base('PE')
        
        # Start with calibrated/config base params
        params = OptimizedParams(
            entry_threshold_ce=base_ce,
            entry_threshold_pe=base_pe,
            persistence_seconds=self.base_params.get('persistence_seconds', 12.0),
            stop_loss_pct=self.base_params.get('stop_loss_pct', 0.18),
            target_pct=self.base_params.get('target_pct', 0.35),
            trailing_sl_pct=self.base_params.get('trailing_sl_pct', 0.18),
            position_size_mult=self.base_params.get('position_size_mult', 1.0),
            flip_threshold=self.base_params.get('flip_threshold', 0.70),
        )
        
        adjustments = []
        state = self.market_state
        
        # 1. IV-Based Adjustments
        iv_env = state.get_iv_environment()
        iv_adj = self.IV_ADJUSTMENTS.get(iv_env, {})
        
        if iv_adj.get('threshold_add'):
            params.entry_threshold_ce += iv_adj['threshold_add']
            params.entry_threshold_pe += iv_adj['threshold_add']
            adjustments.append(f"IV_{iv_env.value}:threshold+{iv_adj['threshold_add']:.2f}")
        
        if iv_adj.get('persistence_mult'):
            params.persistence_seconds *= iv_adj['persistence_mult']
            adjustments.append(f"IV_{iv_env.value}:persist×{iv_adj['persistence_mult']:.1f}")
        
        if iv_adj.get('sl_mult'):
            params.stop_loss_pct *= iv_adj['sl_mult']
            params.trailing_sl_pct *= iv_adj['sl_mult']
        
        if iv_adj.get('tp_mult'):
            params.target_pct *= iv_adj['tp_mult']
        
        if iv_adj.get('size_mult'):
            params.position_size_mult *= iv_adj['size_mult']
        
        # 2. Regime-Based Adjustments
        regime_adj = self.REGIME_ADJUSTMENTS.get(state.regime, {})
        
        if regime_adj.get('threshold_add'):
            params.entry_threshold_ce += regime_adj['threshold_add']
            params.entry_threshold_pe += regime_adj['threshold_add']
            adjustments.append(f"regime_{state.regime.value}:threshold+{regime_adj['threshold_add']:.2f}")
        
        if regime_adj.get('persistence_mult'):
            params.persistence_seconds *= regime_adj['persistence_mult']
        
        if regime_adj.get('size_mult'):
            params.position_size_mult *= regime_adj['size_mult']
        
        # 3. Time-Based Adjustments
        if state.is_opening_hour:
            params.entry_threshold_ce += 0.10
            params.entry_threshold_pe += 0.10
            params.persistence_seconds *= 1.5
            adjustments.append("opening_hour:+0.10,persist×1.5")
        
        if state.is_closing_hour:
            params.entry_threshold_ce += 0.05
            params.entry_threshold_pe += 0.05
            params.position_size_mult *= 0.5
            adjustments.append("closing_hour:+0.05,size×0.5")
        
        if state.is_expiry_day and state.minutes_to_expiry < 120:
            params.entry_threshold_ce += 0.08
            params.entry_threshold_pe += 0.08
            params.position_size_mult *= 0.6
            adjustments.append("expiry_near:+0.08,size×0.6")
        
        # 4. Performance-Based Adjustments
        if state.losing_streak >= 3:
            penalty = min(0.03 * state.losing_streak, 0.15)
            params.entry_threshold_ce += penalty
            params.entry_threshold_pe += penalty
            params.position_size_mult *= max(0.4, 1 - 0.15 * state.losing_streak)
            adjustments.append(f"losing_streak_{state.losing_streak}:+{penalty:.2f}")
        
        if state.winning_streak >= 3:
            bonus = min(0.02 * (state.winning_streak - 2), 0.06)
            params.entry_threshold_ce -= bonus
            params.entry_threshold_pe -= bonus
            adjustments.append(f"winning_streak_{state.winning_streak}:-{bonus:.2f}")
        
        # 5. Daily P&L Adjustments
        if state.daily_pnl < -1500:
            params.entry_threshold_ce += 0.12
            params.entry_threshold_pe += 0.12
            params.position_size_mult *= 0.5
            adjustments.append("daily_loss_high:+0.12,size×0.5")
        elif state.daily_pnl < -500:
            params.entry_threshold_ce += 0.05
            params.entry_threshold_pe += 0.05
            adjustments.append("daily_loss:+0.05")
        
        # 6. Volume-Based Adjustments
        if state.volume_vs_avg > 2.0:
            params.persistence_seconds *= 0.7  # Faster confirmation on high volume
            adjustments.append("high_volume:persist×0.7")
        elif state.volume_vs_avg < 0.5:
            params.persistence_seconds *= 1.3  # Slower on low volume
            params.entry_threshold_ce += 0.05
            params.entry_threshold_pe += 0.05
            adjustments.append("low_volume:persist×1.3,+0.05")
        
        # 7. AdaptiveWeightLearner — propose-only unless apply_to_live / APPLY_LEARNED_WEIGHTS
        if self.adaptive_learner:
            try:
                apply_live = False
                if hasattr(self.adaptive_learner, 'should_apply_to_live'):
                    apply_live = bool(self.adaptive_learner.should_apply_to_live())
                else:
                    apply_live = bool(getattr(self.adaptive_learner, 'apply_to_live', False))
                if apply_live:
                    learned_weights = self.adaptive_learner.get_weights(self.instrument)
                    if learned_weights:
                        params.signal_weights = learned_weights
                        adjustments.append("adaptive_weights:applied")
                else:
                    adjustments.append("adaptive_weights:propose_only")
            except Exception:
                pass
        
        # Apply bounds — same clamps for CE and PE (fair legs)
        params.entry_threshold_ce = max(0.40, min(0.85, params.entry_threshold_ce))
        params.entry_threshold_pe = max(0.40, min(0.85, params.entry_threshold_pe))
        params.persistence_seconds = max(3.0, min(90.0, params.persistence_seconds))
        params.stop_loss_pct = max(0.10, min(0.50, params.stop_loss_pct))
        params.target_pct = max(0.15, min(0.80, params.target_pct))
        params.position_size_mult = max(0.25, min(2.0, params.position_size_mult))
        
        # Calculate confidence based on data freshness
        data_age = (datetime.now() - state.updated_at).total_seconds()
        params.confidence = max(0.3, 1.0 - (data_age / 300))  # Drops over 5 minutes
        
        params.adjustments_applied = adjustments
        params.last_updated = datetime.now()
        
        # Cache
        self._cached_params = params
        self._cache_time = now
        
        # Log periodically
        if now - self._last_log_time > 60:  # Log every minute
            self._log_adjustments(params)
            self._last_log_time = now
        
        return params
    
    def _log_adjustments(self, params: OptimizedParams):
        """Log current parameter adjustments"""
        state = self.market_state
        logger.info(
            f"🎛️ [{self.instrument}] Dynamic Params: "
            f"CE={params.entry_threshold_ce:.2f} PE={params.entry_threshold_pe:.2f} "
            f"Persist={params.persistence_seconds:.0f}s Size={params.position_size_mult:.1f}x "
            f"| IV={state.iv:.1%} Regime={state.regime.value} "
            f"| Adjustments: {', '.join(params.adjustments_applied[:3])}"
        )
    
    def get_stats(self) -> dict:
        """Get optimizer statistics including calibration status"""
        params = self.get_optimized_params()
        state = self.market_state
        
        # Calibration info
        calibration_info = {
            'ce_samples': len(self._signal_scores_ce),
            'pe_samples': len(self._signal_scores_pe),
            'ce_calibrated': self._calibrated_threshold_ce,
            'pe_calibrated': self._calibrated_threshold_pe,
            'target_percentile': self._target_trigger_percentile,
            'status': (
                'calibrated'
                if len(self._signal_scores_ce) >= 30 and len(self._signal_scores_pe) >= 30
                else 'learning'
            ),
        }
        
        return {
            'instrument': self.instrument,
            'current_params': params.to_dict(),
            'market_state': {
                'iv': state.iv,
                'iv_environment': state.get_iv_environment().value,
                'regime': state.regime.value,
                'hour': state.hour,
                'is_opening_hour': state.is_opening_hour,
                'is_closing_hour': state.is_closing_hour,
                'winning_streak': state.winning_streak,
                'losing_streak': state.losing_streak,
                'daily_pnl': state.daily_pnl,
                'volume_vs_avg': state.volume_vs_avg,
                'updated_at': state.updated_at.isoformat(),
            },
            'adjustments': params.adjustments_applied,
            'confidence': params.confidence,
            'base_params': self.base_params,
            'calibration': calibration_info,
        }
    
    def reset_calibration(self):
        """Reset calibration data and start fresh learning."""
        self._signal_scores_ce.clear()
        self._signal_scores_pe.clear()
        self._calibrated_threshold_ce = None
        self._calibrated_threshold_pe = None
        self._cached_params = None
        logger.info(f"🔄 Calibration reset for {self.instrument} - will re-learn from signals")


# Singleton per instrument
_optimizers: Dict[str, DynamicParamOptimizer] = {}


def get_optimizer(instrument: str = "MCX_CRUDEOIL") -> DynamicParamOptimizer:
    """Get or create optimizer for an instrument"""
    global _optimizers
    
    if instrument not in _optimizers:
        # Try to load config
        config_path = Path(__file__).parent.parent / 'config' / 'strategy_params.json'
        _optimizers[instrument] = DynamicParamOptimizer(
            instrument=instrument,
            config_path=config_path if config_path.exists() else None
        )
    
    return _optimizers[instrument]


def reset_optimizer(instrument: str = "MCX_CRUDEOIL"):
    """Reset optimizer for an instrument (clears calibration)"""
    global _optimizers
    if instrument in _optimizers:
        _optimizers[instrument].reset_calibration()
    

def set_adaptive_learner(learner, instrument: str = "MCX_CRUDEOIL"):
    """Link adaptive learner to optimizer"""
    optimizer = get_optimizer(instrument)
    optimizer.adaptive_learner = learner
