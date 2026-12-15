"""
Signal Journey Tracker - Complete visibility into signal execution flow
Tracks every signal through all filters with timestamps, reasons, and context
"""
import logging
import threading
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Any
from collections import deque, defaultdict
from dataclasses import dataclass, asdict
from enum import Enum
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")


def _ist_now() -> datetime:
    """Aware IST clock — Docker hosts often run UTC; UI must show market time."""
    return datetime.now(IST)


class FilterResult(Enum):
    PASSED = "passed"
    BLOCKED = "blocked"
    SKIPPED = "skipped"


class SignalStatus(Enum):
    EXECUTED = "executed"
    DISPATCHED = "dispatched"  # Live order sent to broker — not yet confirmed
    BLOCKED = "blocked"
    IGNORED = "ignored"
    PENDING = "pending"


@dataclass
class FilterStep:
    """Individual filter check in signal journey"""
    filter_name: str
    result: str  # FilterResult
    timestamp: str
    reason: Optional[str] = None
    context: Optional[Dict[str, Any]] = None
    duration_ms: Optional[float] = None


@dataclass
class SignalJourney:
    """Complete journey of a signal through the execution pipeline"""
    journey_id: str
    signal_id: str
    symbol: str
    option_type: str  # CE/PE
    action: str  # BUY/SELL
    score: float
    timestamp: str
    status: str  # SignalStatus
    filters: List[FilterStep]
    final_reason: Optional[str] = None
    execution_time_ms: Optional[float] = None
    trade_id: Optional[str] = None
    
    def to_dict(self):
        return {
            **asdict(self),
            'filters': [asdict(f) for f in self.filters]
        }


class SignalJourneyTracker:
    """Track and analyze signal execution journeys"""
    
    def __init__(self, max_history: int = 500):
        self.max_history = max_history
        self.journeys: deque = deque(maxlen=max_history)
        self.active_journeys: Dict[str, SignalJourney] = {}
        self.blocking_stats = defaultdict(int)
        self._lock = threading.RLock()
        self.today_stats = {
            'signals_generated': 0,
            'trades_executed': 0,
            'signals_blocked': 0,
            'signals_ignored': 0,
            'last_reset': _ist_now().date().isoformat()
        }
        logger.info(f"✅ SignalJourneyTracker initialized (max_history={max_history})")
    
    def start_journey(self, signal_id: str, symbol: str, option_type: str, 
                     action: str, score: float) -> str:
        """Start tracking a new signal journey"""
        now = _ist_now()
        journey_id = f"{signal_id}_{now.timestamp()}"
        
        journey = SignalJourney(
            journey_id=journey_id,
            signal_id=signal_id,
            symbol=symbol,
            option_type=option_type,
            action=action,
            score=score,
            timestamp=now.isoformat(),
            status=SignalStatus.PENDING.value,
            filters=[],
            execution_time_ms=0
        )
        
        with self._lock:
            self.active_journeys[journey_id] = journey
            self._reset_daily_stats_if_needed()
            self.today_stats['signals_generated'] += 1
        
        logger.info(f"🚀 Journey started: {journey_id} - {symbol} {option_type} {action} (score={score:.3f})")
        return journey_id
    
    def add_filter_step(self, journey_id: str, filter_name: str, 
                       result: FilterResult, reason: Optional[str] = None,
                       context: Optional[Dict] = None, duration_ms: Optional[float] = None):
        """Add a filter check result to the journey"""
        step = FilterStep(
            filter_name=filter_name,
            result=result.value,
            timestamp=_ist_now().isoformat(),
            reason=reason,
            context=context,
            duration_ms=duration_ms
        )
        with self._lock:
            if journey_id not in self.active_journeys:
                logger.warning(f"Journey {journey_id} not found in active journeys")
                return
            journey = self.active_journeys[journey_id]
            journey.filters.append(step)
            if result == FilterResult.BLOCKED:
                self.blocking_stats[filter_name] += 1
        
        emoji = "✅" if result == FilterResult.PASSED else "❌" if result == FilterResult.BLOCKED else "⏸️"
        log_msg = f"{emoji} {filter_name}: {result.value}"
        if reason:
            log_msg += f" - {reason}"
        if context:
            log_msg += f" {context}"
        logger.info(f"  {log_msg}")
    
    def complete_journey(self, journey_id: str, status: SignalStatus, 
                        final_reason: Optional[str] = None,
                        trade_id: Optional[str] = None):
        """Mark journey as complete"""
        with self._lock:
            if journey_id not in self.active_journeys:
                logger.warning(f"Journey {journey_id} not found")
                return
            
            journey = self.active_journeys.pop(journey_id)
            journey.status = status.value
            journey.final_reason = final_reason
            journey.trade_id = trade_id
            
            # Calculate total execution time (IST-aware; tolerate older naive rows)
            start_time = datetime.fromisoformat(journey.timestamp)
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=IST)
            journey.execution_time_ms = (_ist_now() - start_time).total_seconds() * 1000
            
            # Update stats — DISPATCHED does not count as executed until broker confirms
            if status == SignalStatus.EXECUTED:
                self.today_stats['trades_executed'] += 1
            elif status == SignalStatus.BLOCKED:
                self.today_stats['signals_blocked'] += 1
            elif status == SignalStatus.IGNORED:
                self.today_stats['signals_ignored'] += 1
            
            # Store in history
            self.journeys.append(journey)
        
        # Log completion
        emoji = (
            "✅" if status == SignalStatus.EXECUTED
            else "📤" if status == SignalStatus.DISPATCHED
            else "❌" if status == SignalStatus.BLOCKED
            else "⏸️"
        )
        logger.info(f"{emoji} Journey complete: {journey.symbol} {journey.option_type} - {status.value}")
        if final_reason:
            logger.info(f"  Reason: {final_reason}")
        logger.info(f"  Execution time: {journey.execution_time_ms:.1f}ms")

    def update_journey_status(
        self,
        journey_id: str,
        status: SignalStatus,
        final_reason: Optional[str] = None,
        trade_id: Optional[str] = None,
    ):
        """Upgrade a completed DISPATCHED journey (or still-active one) after broker ack/reject."""
        with self._lock:
            if journey_id in self.active_journeys:
                # Still pending — complete under same RLock
                journey = self.active_journeys.pop(journey_id)
                journey.status = status.value
                journey.final_reason = final_reason
                journey.trade_id = trade_id
                start_time = datetime.fromisoformat(journey.timestamp)
                if start_time.tzinfo is None:
                    start_time = start_time.replace(tzinfo=IST)
                journey.execution_time_ms = (_ist_now() - start_time).total_seconds() * 1000
                if status == SignalStatus.EXECUTED:
                    self.today_stats['trades_executed'] += 1
                elif status == SignalStatus.BLOCKED:
                    self.today_stats['signals_blocked'] += 1
                self.journeys.append(journey)
                logger.info(
                    f"🔄 Journey completed via update: {journey.symbol} {journey.option_type} → {status.value}"
                )
                return True

            for journey in reversed(self.journeys):
                if journey.journey_id != journey_id:
                    continue
                prev = journey.status
                journey.status = status.value
                if final_reason:
                    journey.final_reason = final_reason
                if trade_id:
                    journey.trade_id = trade_id
                if status == SignalStatus.EXECUTED and prev != SignalStatus.EXECUTED.value:
                    self.today_stats['trades_executed'] += 1
                elif (
                    status == SignalStatus.BLOCKED
                    and prev not in (SignalStatus.BLOCKED.value, SignalStatus.DISPATCHED.value)
                ):
                    self.today_stats['signals_blocked'] += 1
                logger.info(
                    f"🔄 Journey updated: {journey.symbol} {journey.option_type} "
                    f"{prev} → {status.value}"
                )
                return True

            logger.warning(f"Journey {journey_id} not found for status update")
            return False
    
    def get_recent_journeys(self, limit: int = 50) -> List[Dict]:
        """Get recent signal journeys"""
        with self._lock:
            recent = list(self.journeys)[-limit:]
        return [j.to_dict() for j in reversed(recent)]
    
    def get_blocking_stats(self) -> Dict[str, Any]:
        """Get statistics on what's blocking signals"""
        total_blocks = sum(self.blocking_stats.values())
        
        breakdown = {}
        for filter_name, count in self.blocking_stats.items():
            percentage = (count / total_blocks * 100) if total_blocks > 0 else 0
            breakdown[filter_name] = {
                'count': count,
                'percentage': round(percentage, 1)
            }
        
        # Sort by count descending
        breakdown = dict(sorted(breakdown.items(), key=lambda x: x[1]['count'], reverse=True))
        
        return {
            'total_blocks': total_blocks,
            'breakdown': breakdown,
            'today_stats': self.today_stats
        }
    
    def get_today_summary(self) -> Dict[str, Any]:
        """Get today's signal execution summary"""
        self._reset_daily_stats_if_needed()
        
        total = self.today_stats['signals_generated']
        success_rate = (self.today_stats['trades_executed'] / total * 100) if total > 0 else 0
        block_rate = (self.today_stats['signals_blocked'] / total * 100) if total > 0 else 0
        
        return {
            **self.today_stats,
            'success_rate': round(success_rate, 1),
            'block_rate': round(block_rate, 1)
        }
    
    def get_recent_blocks(self, limit: int = 20) -> List[Dict]:
        """Get recent blocked signals with details"""
        blocked = [j for j in self.journeys if j.status == SignalStatus.BLOCKED.value]
        recent_blocked = list(blocked)[-limit:]
        
        result = []
        for journey in reversed(recent_blocked):
            # Find the blocking filter
            blocking_filter = next(
                (f for f in journey.filters if f.result == FilterResult.BLOCKED.value),
                None
            )
            
            result.append({
                'timestamp': journey.timestamp,
                'symbol': journey.symbol,
                'option_type': journey.option_type,
                'action': journey.action,
                'score': journey.score,
                'blocking_filter': blocking_filter.filter_name if blocking_filter else 'Unknown',
                'reason': blocking_filter.reason if blocking_filter else journey.final_reason,
                'context': blocking_filter.context if blocking_filter else None
            })
        
        return result
    
    def get_filter_health(self) -> Dict[str, Any]:
        """Get current health status of all filters"""
        # This will be populated by the main app with current settings
        return {
            'timestamp': _ist_now().isoformat(),
            'filters': []
        }
    
    def _reset_daily_stats_if_needed(self):
        """Reset stats if it's a new day"""
        today = _ist_now().date().isoformat()
        if self.today_stats['last_reset'] != today:
            logger.info(f"📊 Resetting daily stats (new day: {today})")
            self.today_stats = {
                'signals_generated': 0,
                'trades_executed': 0,
                'signals_blocked': 0,
                'signals_ignored': 0,
                'last_reset': today
            }
            self.blocking_stats.clear()
    
    def clear_history(self):
        """Clear all journey history"""
        self.journeys.clear()
        self.active_journeys.clear()
        logger.info("🧹 Journey history cleared")


# Global singleton instance
_tracker_instance: Optional[SignalJourneyTracker] = None


def get_tracker() -> SignalJourneyTracker:
    """Get or create the global tracker instance"""
    global _tracker_instance
    if _tracker_instance is None:
        _tracker_instance = SignalJourneyTracker()
    return _tracker_instance


def init_tracker(max_history: int = 500):
    """Initialize the tracker with custom settings"""
    global _tracker_instance
    _tracker_instance = SignalJourneyTracker(max_history=max_history)
    return _tracker_instance
