"""
🧠 ADAPTIVE WEIGHT LEARNER v1.0
===============================
Dynamic signal weight adjustment based on trade outcomes.

The system learns which signal components (momentum, greeks, volume, etc.)
correlate with winning trades and adjusts weights accordingly.

Key Concepts:
1. Component Tracking: Each signal stores per-component scores
2. Outcome Correlation: When trade closes, correlate component strength with P&L
3. EMA Adjustment: Update weights using exponential moving average of win rates
4. Normalization: Keep weights summing to 1.0

Author: QuantAlgo AI
Date: December 2025
"""

import json
import logging
import os
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytz

logger = logging.getLogger(__name__)
IST = pytz.timezone('Asia/Kolkata')


# =============================================================================
# DATA CLASSES
# =============================================================================

@dataclass
class ComponentScore:
    """Individual component score from signal evaluation."""
    name: str
    raw_score: float        # 0.0 - 1.0 normalized
    weighted_score: float   # raw_score * weight
    weight: float           # Current weight for this component


@dataclass 
class SignalBreakdown:
    """Full breakdown of signal components at trade entry."""
    timestamp: datetime
    symbol: str
    option_type: str
    total_score: float
    threshold: float
    components: Dict[str, ComponentScore] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'timestamp': self.timestamp.isoformat() if self.timestamp else None,
            'symbol': self.symbol,
            'option_type': self.option_type,
            'total_score': self.total_score,
            'threshold': self.threshold,
            'components': {
                name: {
                    'raw_score': c.raw_score,
                    'weighted_score': c.weighted_score,
                    'weight': c.weight
                }
                for name, c in self.components.items()
            }
        }


@dataclass
class TradeOutcome:
    """Trade outcome for weight learning."""
    trade_id: str
    symbol: str
    option_type: str
    entry_time: datetime
    exit_time: datetime
    pnl: float
    pnl_percent: float
    is_winner: bool
    signal_breakdown: Optional[SignalBreakdown] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'trade_id': self.trade_id,
            'symbol': self.symbol,
            'option_type': self.option_type,
            'entry_time': self.entry_time.isoformat() if self.entry_time else None,
            'exit_time': self.exit_time.isoformat() if self.exit_time else None,
            'pnl': self.pnl,
            'pnl_percent': self.pnl_percent,
            'is_winner': self.is_winner,
            'signal_breakdown': self.signal_breakdown.to_dict() if self.signal_breakdown else None
        }


# =============================================================================
# ADAPTIVE WEIGHT LEARNER
# =============================================================================

class AdaptiveWeightLearner:
    """
    🧠 Learns optimal signal weights from trade outcomes.
    
    How it works:
    1. Records component scores when trades are entered
    2. When trades close, correlates component strength with P&L
    3. Components that are strong in winning trades get boosted
    4. Components that are strong in losing trades get reduced
    5. Uses EMA for smooth, gradual adjustments
    
    Safety Features:
    - Weight caps prevent any single component from dominating
    - Min/max bounds ensure no component goes to zero
    - Persistence saves learned weights for restart
    """
    
    # Default component weights (must sum to 1.0) — keep in sync with strategy_params.json
    DEFAULT_WEIGHTS = {
        'price_momentum': 0.23,
        'greeks_edge': 0.25,
        'volatility_edge': 0.11,
        'volume_surge': 0.11,
        'oi_momentum': 0.09,
        'market_depth_bonus': 0.0,  # depth feed not wired on live path
        'rsi_confirmation': 0.13,
        'macd_confirmation': 0.08,
    }
    
    # Weight bounds (prevent extreme values)
    MIN_WEIGHT = 0.02   # No component goes below 2%
    MAX_WEIGHT = 0.40   # No component exceeds 40%
    
    # Learning parameters
    LEARNING_RATE = 0.10      # How fast to adjust (0.1 = 10% per trade)
    EMA_ALPHA = 0.2           # EMA smoothing factor for win rate
    MIN_TRADES_FOR_LEARNING = 10  # Need this many trades before adjusting
    
    def __init__(
        self, 
        persist_path: Optional[str] = None,
        initial_weights: Optional[Dict[str, float]] = None,
        learning_rate: float = 0.10
    ):
        """
        Initialize the adaptive weight learner.
        
        Args:
            persist_path: Path to save/load learned weights
            initial_weights: Override default weights
            learning_rate: How aggressively to adjust weights (0.0 - 0.5)
        """
        self.lock = threading.RLock()
        
        # Current weights (start with defaults or provided)
        if initial_weights:
            self.weights = self._normalize_weights(initial_weights.copy())
        else:
            self.weights = self.DEFAULT_WEIGHTS.copy()
        
        # Per-component statistics
        self.component_stats: Dict[str, Dict[str, float]] = defaultdict(lambda: {
            'total_trades': 0,
            'winning_trades': 0,
            'win_rate_ema': 0.50,       # Start at 50%
            'avg_pnl_when_strong': 0.0,  # Avg P&L when component > 0.7
            'avg_pnl_when_weak': 0.0,    # Avg P&L when component < 0.3
        })
        
        # Trade history for analysis
        self.outcomes: List[TradeOutcome] = []
        self.max_outcomes = 500  # Keep last N trades
        
        # Learning settings
        self.learning_rate = max(0.01, min(0.50, learning_rate))
        self.learning_enabled = True
        # North star: learn/propose only — never silently overlay live scoring unless approved
        self.apply_to_live = os.getenv('APPLY_LEARNED_WEIGHTS', 'false').lower() in (
            '1', 'true', 'yes', 'on'
        )
        
        # Persistence
        self.persist_path = persist_path
        if persist_path:
            self._load_state()
        
        # Metrics
        self._total_adjustments = 0
        self._last_adjustment_time: Optional[datetime] = None
        
        logger.info(
            f"🧠 AdaptiveWeightLearner initialized with weights: {self.weights} "
            f"(apply_to_live={self.apply_to_live})"
        )
    
    # =========================================================================
    # PUBLIC API
    # =========================================================================
    
    def get_weights(self) -> Dict[str, float]:
        """Get current adjusted / proposed weights (thread-safe)."""
        with self.lock:
            return self.weights.copy()

    def get_proposed_weights(self) -> Dict[str, float]:
        """Alias for propose-only consumers (admin / Telegram); same as get_weights."""
        return self.get_weights()

    def should_apply_to_live(self) -> bool:
        """True only when explicit promotion flag/env allows live overlay."""
        return bool(getattr(self, 'apply_to_live', False))
    
    def get_weight(self, component: str) -> float:
        """Get weight for a specific component."""
        with self.lock:
            return self.weights.get(component, 0.0)
    
    def record_trade_entry(
        self,
        trade_id: str,
        symbol: str,
        option_type: str,
        component_scores: Dict[str, float],
        total_score: float,
        threshold: float
    ) -> SignalBreakdown:
        """
        Record component scores when a trade is entered.
        
        Args:
            trade_id: Unique identifier for the trade
            symbol: Trading symbol
            option_type: CE or PE
            component_scores: Raw scores for each component (0-1)
            total_score: Total weighted score
            threshold: Threshold that was used
            
        Returns:
            SignalBreakdown for storage in trade record
        """
        with self.lock:
            breakdown = SignalBreakdown(
                timestamp=datetime.now(IST),
                symbol=symbol,
                option_type=option_type,
                total_score=total_score,
                threshold=threshold
            )
            
            for name, raw_score in component_scores.items():
                weight = self.weights.get(name, 0.0)
                breakdown.components[name] = ComponentScore(
                    name=name,
                    raw_score=raw_score,
                    weighted_score=raw_score * weight,
                    weight=weight
                )
            
            logger.debug(f"📊 Recorded entry breakdown for {trade_id}: {len(breakdown.components)} components")
            return breakdown
    
    def record_trade_outcome(
        self,
        trade_id: str,
        symbol: str,
        option_type: str,
        entry_time: datetime,
        exit_time: datetime,
        pnl: float,
        pnl_percent: float,
        signal_breakdown: Optional[SignalBreakdown] = None
    ):
        """
        Record trade outcome and update component statistics.
        
        Args:
            trade_id: Unique identifier
            symbol: Trading symbol  
            option_type: CE or PE
            entry_time: When trade was entered
            exit_time: When trade was closed
            pnl: Profit/loss in currency
            pnl_percent: Profit/loss percentage
            signal_breakdown: Component breakdown from entry (if available)
        """
        is_winner = pnl > 0
        
        outcome = TradeOutcome(
            trade_id=trade_id,
            symbol=symbol,
            option_type=option_type,
            entry_time=entry_time,
            exit_time=exit_time,
            pnl=pnl,
            pnl_percent=pnl_percent,
            is_winner=is_winner,
            signal_breakdown=signal_breakdown
        )
        
        with self.lock:
            # Store outcome
            self.outcomes.append(outcome)
            if len(self.outcomes) > self.max_outcomes:
                self.outcomes.pop(0)
            
            # Update component statistics
            if signal_breakdown:
                self._update_component_stats(outcome)
            
            # Maybe adjust weights
            if self.learning_enabled and len(self.outcomes) >= self.MIN_TRADES_FOR_LEARNING:
                self._adjust_weights()
        
        logger.info(
            f"🧠 Trade outcome recorded: {trade_id} "
            f"{'🎯 WIN' if is_winner else '🛑 LOSS'} "
            f"P&L: ₹{pnl:+,.2f} ({pnl_percent:+.2f}%)"
        )
    
    def get_stats(self) -> Dict[str, Any]:
        """Get learning statistics for monitoring."""
        with self.lock:
            total_trades = len(self.outcomes)
            wins = sum(1 for o in self.outcomes if o.is_winner)
            
            return {
                'weights': self.weights.copy(),
                'total_trades_analyzed': total_trades,
                'win_rate': wins / total_trades if total_trades > 0 else 0,
                'total_adjustments': self._total_adjustments,
                'last_adjustment': self._last_adjustment_time.isoformat() if self._last_adjustment_time else None,
                'learning_enabled': self.learning_enabled,
                'component_stats': {
                    name: dict(stats) for name, stats in self.component_stats.items()
                }
            }
    
    def reset_learning(self):
        """Reset to default weights and clear history."""
        with self.lock:
            self.weights = self.DEFAULT_WEIGHTS.copy()
            self.outcomes.clear()
            self.component_stats.clear()
            self._total_adjustments = 0
            logger.info("🔄 AdaptiveWeightLearner reset to defaults")
    
    def set_learning_enabled(self, enabled: bool):
        """Enable or disable weight learning."""
        self.learning_enabled = enabled
        logger.info(f"🧠 Learning {'enabled' if enabled else 'disabled'}")
    
    # =========================================================================
    # INTERNAL METHODS
    # =========================================================================
    
    def _update_component_stats(self, outcome: TradeOutcome):
        """Update per-component statistics from a trade outcome."""
        if not outcome.signal_breakdown:
            return
        
        for name, component in outcome.signal_breakdown.components.items():
            stats = self.component_stats[name]
            stats['total_trades'] += 1
            
            if outcome.is_winner:
                stats['winning_trades'] += 1
            
            # Update EMA of win rate
            current_win = 1.0 if outcome.is_winner else 0.0
            stats['win_rate_ema'] = (
                self.EMA_ALPHA * current_win + 
                (1 - self.EMA_ALPHA) * stats['win_rate_ema']
            )
            
            # Track P&L by component strength
            if component.raw_score > 0.7:
                # Strong signal from this component
                n = stats.get('_strong_count', 0) + 1
                old_avg = stats['avg_pnl_when_strong']
                stats['avg_pnl_when_strong'] = old_avg + (outcome.pnl - old_avg) / n
                stats['_strong_count'] = n
            elif component.raw_score < 0.3:
                # Weak signal from this component
                n = stats.get('_weak_count', 0) + 1
                old_avg = stats['avg_pnl_when_weak']
                stats['avg_pnl_when_weak'] = old_avg + (outcome.pnl - old_avg) / n
                stats['_weak_count'] = n
    
    def _adjust_weights(self):
        """Adjust weights based on component performance."""
        # Calculate adjustment factors for each component
        adjustments = {}
        
        for name in self.DEFAULT_WEIGHTS.keys():
            stats = self.component_stats[name]
            
            if stats['total_trades'] < 5:
                # Not enough data for this component
                adjustments[name] = 0.0
                continue
            
            # Calculate adjustment based on:
            # 1. Win rate deviation from 50%
            # 2. P&L differential (strong vs weak)
            
            win_rate_factor = (stats['win_rate_ema'] - 0.50) * 2  # -1 to +1
            
            pnl_differential = stats['avg_pnl_when_strong'] - stats['avg_pnl_when_weak']
            pnl_factor = max(-1, min(1, pnl_differential / 100))  # Normalize
            
            # Combined adjustment (weighted average)
            adjustment = 0.7 * win_rate_factor + 0.3 * pnl_factor
            adjustments[name] = adjustment
        
        # Apply adjustments with learning rate
        new_weights = {}
        for name, current_weight in self.weights.items():
            # Depth feed is not wired — keep permanently parked at 0
            if name == 'market_depth_bonus':
                new_weights[name] = 0.0
                continue
            adj = adjustments.get(name, 0.0)
            new_weight = current_weight * (1 + adj * self.learning_rate)
            new_weight = max(self.MIN_WEIGHT, min(self.MAX_WEIGHT, new_weight))
            new_weights[name] = new_weight
        
        # Normalize to sum to 1.0
        self.weights = self._normalize_weights(new_weights)
        
        self._total_adjustments += 1
        self._last_adjustment_time = datetime.now(IST)
        
        # Persist if configured
        if self.persist_path:
            self._save_state()
        
        # Log significant changes
        changes = []
        for name in self.weights:
            old = self.DEFAULT_WEIGHTS.get(name, 0)
            new = self.weights[name]
            diff = (new - old) / old * 100 if old > 0 else 0
            if abs(diff) > 5:  # More than 5% change
                changes.append(f"{name}: {old:.2%}→{new:.2%}")
        
        if changes:
            logger.info(f"🧠 Weight adjustments: {', '.join(changes)}")
    
    def _normalize_weights(self, weights: Dict[str, float]) -> Dict[str, float]:
        """Normalize weights to sum to 1.0 (depth bonus stays at 0)."""
        weights = dict(weights)
        weights['market_depth_bonus'] = 0.0
        total = sum(weights.values())
        if total <= 0:
            return self.DEFAULT_WEIGHTS.copy()
        return {k: (0.0 if k == 'market_depth_bonus' else v / total) for k, v in weights.items()}
    
    def _save_state(self):
        """Persist learned weights and stats to file."""
        if not self.persist_path:
            return
        
        try:
            state = {
                'weights': self.weights,
                'component_stats': {
                    name: dict(stats) for name, stats in self.component_stats.items()
                },
                'total_adjustments': self._total_adjustments,
                'saved_at': datetime.now(IST).isoformat()
            }
            
            path = Path(self.persist_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            
            with open(path, 'w') as f:
                json.dump(state, f, indent=2)
            
            logger.debug(f"💾 Saved adaptive weights to {self.persist_path}")
            
        except Exception as e:
            logger.warning(f"Failed to save adaptive weights: {e}")
    
    def _load_state(self):
        """Load learned weights from file."""
        if not self.persist_path:
            return
        
        try:
            path = Path(self.persist_path)
            if not path.exists():
                logger.info(f"No saved weights found at {self.persist_path}, using defaults")
                return
            
            with open(path, 'r') as f:
                state = json.load(f)
            
            # Validate and load weights
            saved_weights = state.get('weights', {})
            if saved_weights and set(saved_weights.keys()) == set(self.DEFAULT_WEIGHTS.keys()):
                self.weights = self._normalize_weights(saved_weights)
                logger.info(f"📂 Loaded adaptive weights from {self.persist_path}")
            
            # Load stats
            saved_stats = state.get('component_stats', {})
            for name, stats in saved_stats.items():
                if name in self.DEFAULT_WEIGHTS:
                    self.component_stats[name].update(stats)
            
            self._total_adjustments = state.get('total_adjustments', 0)
            
        except Exception as e:
            logger.warning(f"Failed to load adaptive weights: {e}")


# =============================================================================
# SINGLETON ACCESS
# =============================================================================

_learner_instance: Optional[AdaptiveWeightLearner] = None
_learner_lock = threading.Lock()


def get_adaptive_learner(
    persist_path: Optional[str] = None,
    create_if_missing: bool = True
) -> Optional[AdaptiveWeightLearner]:
    """
    Get the global AdaptiveWeightLearner instance.
    
    Args:
        persist_path: Path for weight persistence (only used on creation)
        create_if_missing: Create instance if it doesn't exist
        
    Returns:
        The AdaptiveWeightLearner instance or None
    """
    global _learner_instance
    
    with _learner_lock:
        if _learner_instance is None and create_if_missing:
            # Default persistence path
            if persist_path is None:
                base_dir = Path(__file__).resolve().parent.parent.parent
                persist_path = str(base_dir / "data" / "adaptive_weights.json")

            # Seed from live config signal_weights when available (automation: JSON = seed only)
            initial_weights = None
            try:
                from src.core.strategy_config_manager import config_manager
                cfg_weights = (config_manager.get_full_config(use_cache=True) or {}).get('signal_weights')
                if isinstance(cfg_weights, dict) and cfg_weights:
                    initial_weights = {
                        k: float(v) for k, v in cfg_weights.items()
                        if isinstance(v, (int, float))
                    }
            except Exception:
                initial_weights = None
            
            _learner_instance = AdaptiveWeightLearner(
                persist_path=persist_path,
                initial_weights=initial_weights,
            )
            logger.info(f"🧠 Created global AdaptiveWeightLearner (seeded={bool(initial_weights)})")
        
        return _learner_instance


def set_adaptive_learner(learner: Optional[AdaptiveWeightLearner]):
    """Set the global AdaptiveWeightLearner instance."""
    global _learner_instance
    with _learner_lock:
        _learner_instance = learner
        logger.info(f"🧠 Set global AdaptiveWeightLearner: {learner is not None}")


# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def extract_component_scores_from_snapshot(snapshot: Dict[str, Any]) -> Dict[str, float]:
    """
    Extract component scores from a signal snapshot.
    
    This is a compatibility layer - if snapshot has component_scores, use them.
    Otherwise, try to reconstruct from indicators.
    
    Args:
        snapshot: Signal snapshot dict from strategy
        
    Returns:
        Dict of component name -> raw score (0-1)
    """
    # Check if already has component breakdown
    if 'component_scores' in snapshot:
        return snapshot['component_scores']
    
    # Try to extract from scores section
    scores = snapshot.get('scores', {})
    if 'component_scores' in scores:
        return scores['component_scores']
    
    # Fallback: Cannot extract components from old snapshots
    return {}


def create_signal_breakdown_from_snapshot(
    snapshot: Dict[str, Any],
    weights: Dict[str, float]
) -> Optional[SignalBreakdown]:
    """
    Create a SignalBreakdown from a signal snapshot.
    
    Args:
        snapshot: Signal snapshot dict
        weights: Current weights
        
    Returns:
        SignalBreakdown or None if cannot extract components
    """
    component_scores = extract_component_scores_from_snapshot(snapshot)
    
    if not component_scores:
        return None
    
    breakdown = SignalBreakdown(
        timestamp=datetime.now(IST),
        symbol=snapshot.get('symbol', ''),
        option_type=snapshot.get('option_type', ''),
        total_score=snapshot.get('scores', {}).get('signal_score', 0),
        threshold=snapshot.get('scores', {}).get('threshold', 0.50)
    )
    
    for name, raw_score in component_scores.items():
        weight = weights.get(name, 0.0)
        breakdown.components[name] = ComponentScore(
            name=name,
            raw_score=raw_score,
            weighted_score=raw_score * weight,
            weight=weight
        )
    
    return breakdown
