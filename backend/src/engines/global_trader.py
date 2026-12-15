import logging
import os
import statistics
import time
import threading
from collections import deque
from datetime import datetime

from src.utils.notifier import get_notifier

logger = logging.getLogger(__name__)

# 📐 Position Sizing Integration (v2.0)
try:
    from src.trading.position_sizer import get_position_sizer, SizingMethod
    POSITION_SIZING_AVAILABLE = True
except ImportError:
    POSITION_SIZING_AVAILABLE = False
    logger.warning("⚠️ Position sizer not available in GlobalTrader")

# 📅 Holiday Calendar Integration (v2.0)
try:
    from src.config.holiday_calendar import is_trading_day
    HOLIDAY_CALENDAR_AVAILABLE = True
except ImportError:
    HOLIDAY_CALENDAR_AVAILABLE = False
    logger.warning("⚠️ Holiday calendar not available in GlobalTrader")


# 🔒 Safe env var parsing (v9.2)
def _safe_int(val: str, default: int) -> int:
    """Safely parse int from env var with fallback"""
    try:
        return int(val)
    except (ValueError, TypeError):
        logger.warning(f"⚠️ Invalid int env var '{val}', using default {default}")
        return default


# 📊 Configurable limits (v9.2) - with safe parsing
MAX_TRADE_HISTORY = _safe_int(os.getenv('MAX_TRADE_HISTORY', '100'), 100)
MAX_TRADE_RETURNS = _safe_int(os.getenv('MAX_TRADE_RETURNS', '500'), 500)


class GlobalTradingManager:
    """
    Global Trading State Manager - Ensures ONLY ONE TRADE AT A TIME
    Real Trading Logic: Either CE OR PE, NEVER BOTH
    
    🔒 THREAD-SAFE: All state access protected by RLock to prevent race conditions
    that could cause "ghost positions" (v9.0 - Production Safety)
    
    📐 Position Sizing (v2.0): Uses dynamic sizing based on Kelly criterion
    """
    def __init__(self, default_quantity: int = None):
        # 🔒 Thread safety lock - CRITICAL for preventing ghost positions
        self._lock = threading.RLock()
        
        self.current_trade = None  # 'CE', 'PE', or None
        self.trade_entry_time = None
        self.trade_entry_price = None
        
        # 📐 Dynamic position sizing (v2.0) - No longer hardcoded qty=100
        self._default_quantity = default_quantity  # None means use position sizer
        self.trade_quantity = default_quantity or 100  # Fallback if sizer unavailable
        
        self.trade_type = None  # 'BUY' only (no shorting)
        self.trade_symbol = None
        self.trade_order_id = None  # Track broker order ID for reconciliation
        self._entry_signal_snapshot = None  # For adaptive weight learning on exit
        
        # Per-Trade Tracking System - BOUNDED to prevent memory leaks (v9.2)
        self.trade_history = deque(maxlen=MAX_TRADE_HISTORY)  # Bounded trade records
        self.current_trade_id = 0
        self.daily_pnl = 0.0
        self.total_trades_today = 0
        self.winning_trades = 0
        
        # 🔥 Win/Loss Streak Tracking (v8.0)
        self.current_streak = 0         # Positive = wins, Negative = losses
        self.streak_type = None         # 'win' or 'loss' or None
        self.max_win_streak = 0         # Best winning streak today
        self.max_loss_streak = 0        # Worst losing streak today
        
        # 🔄 Broker sync state (v9.0)
        self._synced_with_broker = False
        self._last_broker_sync = None
        
        # 📊 Advanced Risk Metrics (v9.1)
        self._peak_equity = 0.0         # Highest equity point for drawdown calc
        self._max_drawdown = 0.0        # Maximum drawdown seen
        self._trade_returns = deque(maxlen=MAX_TRADE_RETURNS)  # Bounded for Sharpe calc
        
        # 🛡️ Circuit Breaker (v9.2) - Pause trading after rapid losses
        self._circuit_breaker_active = False
        self._circuit_breaker_until = None
        # Env defaults, then Postgres overlay (survives restart)
        self._circuit_breaker_threshold = _safe_int(os.getenv('CIRCUIT_BREAKER_LOSSES', '3'), 3)
        self._circuit_breaker_window = _safe_int(os.getenv('CIRCUIT_BREAKER_WINDOW_SECONDS', '300'), 300)
        self._circuit_breaker_cooldown = _safe_int(os.getenv('CIRCUIT_BREAKER_COOLDOWN_SECONDS', '600'), 600)
        try:
            from src.core.circuit_breaker_store import load_circuit_breaker_settings
            _cb = load_circuit_breaker_settings() or {}
            if _cb.get('threshold') is not None:
                self._circuit_breaker_threshold = int(_cb['threshold'])
            if _cb.get('window_seconds') is not None:
                self._circuit_breaker_window = int(_cb['window_seconds'])
            if _cb.get('cooldown_seconds') is not None:
                self._circuit_breaker_cooldown = int(_cb['cooldown_seconds'])
        except Exception as _cb_err:
            logger.debug(f"circuit_breaker DB overlay skipped: {_cb_err}")
        # maxlen must cover configured threshold (UI allows up to 10)
        self._recent_losses = deque(maxlen=max(10, int(self._circuit_breaker_threshold)))
        
        logger.info("🎯 GLOBAL TRADING MANAGER INITIALIZED - ONE TRADE AT A TIME!")
        logger.info("🔒 Thread-safe mode enabled (RLock protection)")
        logger.info("🔥 Streak tracking enabled for live trades")
        logger.info(f"🛡️ Circuit breaker: {self._circuit_breaker_threshold} losses in {self._circuit_breaker_window}s = {self._circuit_breaker_cooldown}s pause")

    def apply_circuit_breaker_settings(
        self,
        threshold: int = None,
        window_seconds: int = None,
        cooldown_seconds: int = None,
    ) -> None:
        """Update CB params at runtime; keep loss ring buffer sized for threshold."""
        if threshold is not None:
            self._circuit_breaker_threshold = int(threshold)
            need = max(10, self._circuit_breaker_threshold)
            if self._recent_losses.maxlen != need:
                self._recent_losses = deque(self._recent_losses, maxlen=need)
        if window_seconds is not None:
            self._circuit_breaker_window = int(window_seconds)
        if cooldown_seconds is not None:
            self._circuit_breaker_cooldown = int(cooldown_seconds)

    # --- Backward-compat accessors used elsewhere in the app ---
    @property
    def entry_price(self):
        """Compatibility alias for trade_entry_price used by UI emitters."""
        return self.trade_entry_price

    @entry_price.setter
    def entry_price(self, value):
        self.trade_entry_price = value
    
    def can_start_new_trade(self) -> bool:
        """Check if we can start a new trade (no existing position)
        🔒 Thread-safe read
        Also checks circuit breaker status
        """
        with self._lock:
            # Check circuit breaker first
            if self._circuit_breaker_active:
                if self._circuit_breaker_until and time.time() < self._circuit_breaker_until:
                    remaining = int(self._circuit_breaker_until - time.time())
                    logger.warning(f"🛡️ CIRCUIT BREAKER ACTIVE - Trading paused for {remaining}s more")
                    return False
                else:
                    # Cooldown expired, reset circuit breaker
                    self._circuit_breaker_active = False
                    self._circuit_breaker_until = None
                    self._recent_losses.clear()
                    logger.info("✅ Circuit breaker reset - Trading resumed")
            
            # Debug: Log current state
            can_trade = self.current_trade is None
            if not can_trade:
                logger.warning(f"🔍 can_start_new_trade: BLOCKED - current_trade={self.current_trade}")
            
            return can_trade
    
    def calculate_trade_quantity(
        self,
        instrument: str,
        exchange: str,
        entry_price: float,
        stop_loss_price: float,
        account_balance: float = None
    ) -> int:
        """
        📐 Calculate dynamic position size (v2.0)
        
        Uses Kelly Criterion / risk-adjusted sizing when available,
        falls back to default quantity if position sizer unavailable.
        
        Args:
            instrument: Base instrument (CRUDEOIL, NIFTY, etc.)
            exchange: Exchange code (MCX, NFO, BFO)
            entry_price: Planned entry price
            stop_loss_price: Stop loss price
            account_balance: Current account balance (optional)
        
        Returns:
            Calculated quantity (always >= lot size)
        """
        if not POSITION_SIZING_AVAILABLE or self._default_quantity:
            # Use fixed quantity if specified or sizer unavailable
            return self._default_quantity or 100
        
        try:
            sizer = get_position_sizer(account_balance=account_balance)
            
            # Calculate win rate from history
            win_rate = self._calculate_win_rate()
            avg_win = self._get_avg_win()
            avg_loss = self._get_avg_loss()
            
            result = sizer.calculate_quantity(
                instrument=instrument,
                exchange=exchange,
                entry_price=entry_price,
                stop_loss_price=stop_loss_price,
                win_rate=win_rate,
                avg_win=avg_win,
                avg_loss=avg_loss
            )
            
            self.trade_quantity = result.quantity
            logger.info(f"📐 GlobalTrader: Position sized to {result.lots} lots = {result.quantity} qty")
            return result.quantity
            
        except Exception as e:
            logger.warning(f"⚠️ Position sizing failed: {e}, using default")
            return self._default_quantity or 100
    
    def _calculate_win_rate(self) -> float:
        """Calculate win rate from trade history"""
        if not self.trade_history:
            return 0.50  # Default 50%
        
        wins = sum(1 for t in self.trade_history if t.get('pnl', 0) > 0)
        return wins / len(self.trade_history) if self.trade_history else 0.50
    
    def _get_avg_win(self) -> float:
        """Get average winning trade P&L"""
        wins = [t.get('pnl', 0) for t in self.trade_history if t.get('pnl', 0) > 0]
        return sum(wins) / len(wins) if wins else 200.0  # Default ₹200
    
    def _get_avg_loss(self) -> float:
        """Get average losing trade P&L (as positive number)"""
        losses = [abs(t.get('pnl', 0)) for t in self.trade_history if t.get('pnl', 0) < 0]
        return sum(losses) / len(losses) if losses else 100.0  # Default ₹100

    def _check_circuit_breaker(self, pnl: float):
        """
        🛡️ Circuit Breaker (v9.2) - Pause trading after rapid consecutive losses
        
        If X losses occur within Y seconds, pause trading for Z seconds.
        Prevents runaway losses in volatile/unfavorable conditions.
        """
        if pnl >= 0:
            # Win or breakeven - clear recent losses
            self._recent_losses.clear()
            return
        
        # Record this loss timestamp
        now = time.time()
        self._recent_losses.append(now)
        
        # Trip when the last N losses all fall inside the window (N = threshold)
        n = int(self._circuit_breaker_threshold)
        if n > 0 and len(self._recent_losses) >= n:
            window_start = self._recent_losses[-n]
            if now - window_start <= self._circuit_breaker_window:
                # TRIGGER CIRCUIT BREAKER
                self._circuit_breaker_active = True
                self._circuit_breaker_until = now + self._circuit_breaker_cooldown
                
                logger.critical(
                    f"🚨 CIRCUIT BREAKER TRIGGERED! "
                    f"{n} losses in {int(now - window_start)}s. "
                    f"Trading paused for {self._circuit_breaker_cooldown}s"
                )
                
                # 🚨 Send Telegram alert (v9.3)
                try:
                    notifier = get_notifier()
                    notifier.notify_circuit_breaker_triggered(
                        threshold=self._circuit_breaker_threshold,
                        window_seconds=self._circuit_breaker_window,
                        cooldown_seconds=self._circuit_breaker_cooldown,
                        recent_losses=len(self._recent_losses)
                    )
                except Exception as e:
                    logger.error(f"❌ Failed to send circuit breaker Telegram alert: {e}")
                
                # Clear losses after triggering
                self._recent_losses.clear()
    
    def start_trade(self, option_type: str, price: float, signal: str, symbol: str, order_id: str = None, signal_snapshot=None):
        """Start a new trade - ONLY if no existing position
        🔒 Thread-safe with atomic check-and-set to prevent race conditions
        """
        with self._lock:
            # Double-check inside lock to prevent race condition
            if self.current_trade is not None:
                logger.warning(f"🚫 Cannot start {option_type} trade - Already in {self.current_trade} position!")
                return False
            
            self.current_trade = option_type
            self.trade_entry_time = time.time()
            self.trade_entry_price = price
            self.trade_type = signal
            self.trade_symbol = symbol
            self.trade_order_id = order_id
            self._entry_signal_snapshot = signal_snapshot
            self.current_trade_id += 1
            
            logger.info(f"🚀 TRADE #{self.current_trade_id} STARTED: {signal} {self.trade_quantity} {option_type} @ ₹{price:.2f}")
            logger.info(f"🔍 DEBUG start_trade: current_trade is now '{self.current_trade}'")
            return True
    
    def exit_trade(
        self,
        exit_price: float,
        exit_reason: str = "EXIT",
        realized_pnl: float | None = None,
        quantity: int | None = None,
    ):
        """Exit current trade and calculate P&L
        🔒 Thread-safe state update

        realized_pnl / quantity: optional overrides so paper fills (slippage + charges)
        stay the single source of truth when syncing from PaperTrader.
        """
        with self._lock:
            if self.current_trade is None:
                return False  # No trade to exit
            
            exit_time = time.time()
            duration_seconds = exit_time - self.trade_entry_time
            qty = int(quantity) if quantity is not None else int(self.trade_quantity or 0)
            if realized_pnl is not None:
                pnl = float(realized_pnl)
            else:
                pnl = (exit_price - self.trade_entry_price) * qty
            
            # Create detailed trade record
            trade_record = {
                'trade_id': self.current_trade_id,
                'symbol': self.trade_symbol,
                'option_type': self.current_trade,
                'action': self.trade_type,
                'entry_time': datetime.fromtimestamp(self.trade_entry_time).strftime('%Y-%m-%d %H:%M:%S'),
                'exit_time': datetime.fromtimestamp(exit_time).strftime('%Y-%m-%d %H:%M:%S'),
                'entry_price': self.trade_entry_price,
                'exit_price': exit_price,
                'quantity': qty,
                'duration_seconds': duration_seconds,
                'duration_display': self._format_duration(duration_seconds),
                'pnl': pnl,
                'exit_reason': exit_reason,
                'status': 'CLOSED'
            }
            learner_payload = {
                'trade_id': self.current_trade_id,
                'symbol': self.trade_symbol,
                'option_type': self.current_trade,
                'entry_time': datetime.fromtimestamp(self.trade_entry_time) if self.trade_entry_time else datetime.now(),
                'exit_time': datetime.fromtimestamp(exit_time),
                'entry_price': self.trade_entry_price,
                'exit_price': exit_price,
                'pnl': pnl,
                'signal_snapshot': self._entry_signal_snapshot,
            }
            
            # Update statistics
            self.trade_history.append(trade_record)
            self.daily_pnl += pnl
            self.total_trades_today += 1
            if pnl > 0:
                self.winning_trades += 1
            
            # 🔥 Update Win/Loss Streak (v8.0)
            self._update_streak(pnl)
            
            logger.info(
                f"🏁 TRADE #{self.current_trade_id} EXITED: {self.current_trade} @ ₹{exit_price:.2f} "
                f"| P&L: ₹{pnl:.2f} | Duration: {self._format_duration(duration_seconds)} | Reason: {exit_reason}"
            )
            logger.info(f"🔥 Streak: {self.current_streak:+d} ({self.streak_type}) | Max Win: {self.max_win_streak} | Max Loss: {self.max_loss_streak}")
            
            # Reset for next trade (inside lock to prevent race condition)
            self.current_trade = None
            self.trade_entry_time = None
            self.trade_entry_price = None
            self.trade_type = None
            self.trade_symbol = None
            self.trade_order_id = None
            self._entry_signal_snapshot = None
        
        # Adaptive learning outside lock (live + paper both exit through here)
        self._notify_adaptive_learner(learner_payload)
        
        # Emit performance update via parent MCX instance if available
        # (outside lock to prevent deadlock)
        parent = getattr(self, 'parent_mcx', None)
        
        if parent:
            parent._emit_performance_update()
        
        return True

    def _notify_adaptive_learner(self, payload: dict):
        """Feed closed-trade outcome into AdaptiveWeightLearner (automation loop)."""
        try:
            from src.engines.adaptive_weight_learner import (
                get_adaptive_learner,
                create_signal_breakdown_from_snapshot,
            )
            learner = get_adaptive_learner(create_if_missing=True)
            if not learner or not getattr(learner, 'learning_enabled', True):
                return
            snapshot = payload.get('signal_snapshot') or {}
            weights = learner.get_weights()
            breakdown = create_signal_breakdown_from_snapshot(snapshot, weights) if snapshot else None
            entry_price = float(payload.get('entry_price') or 0)
            exit_price = float(payload.get('exit_price') or 0)
            pnl = float(payload.get('pnl') or 0)
            pnl_percent = ((exit_price - entry_price) / entry_price * 100) if entry_price > 0 else 0.0
            learner.record_trade_outcome(
                trade_id=f"GT-{payload.get('trade_id')}",
                symbol=payload.get('symbol') or '',
                option_type=payload.get('option_type') or '',
                entry_time=payload.get('entry_time') or datetime.now(),
                exit_time=payload.get('exit_time') or datetime.now(),
                pnl=pnl,
                pnl_percent=pnl_percent,
                signal_breakdown=breakdown,
            )
            logger.info(f"🧠 Adaptive learner updated from trade GT-{payload.get('trade_id')} PnL=₹{pnl:.2f}")
        except Exception as e:
            logger.debug(f"Adaptive learner notify skipped: {e}")
    
    def sync_with_broker(self, broker) -> bool:
        """
        🔄 Reconcile state with broker on startup (v9.0 - Production Safety)
        
        CRITICAL: Call this on app startup to prevent orphaned positions!
        If broker has open positions, import them into our state.
        """
        with self._lock:
            if self._synced_with_broker:
                logger.info("🔄 Already synced with broker, skipping")
                return True
            
            try:
                logger.info("🔄 SYNCING WITH BROKER - Checking for open positions...")
                
                # Get positions from broker
                positions = broker.get_positions() if hasattr(broker, 'get_positions') else None
                
                if not positions:
                    logger.info("✅ No open positions found - System is flat")
                    self._synced_with_broker = True
                    self._last_broker_sync = time.time()
                    return True
                
                # Inspect open option positions for THIS session only
                parent_ws = getattr(self, 'parent_mcx', None)
                session_instr = str(getattr(parent_ws, 'instrument_name', '') or '').upper().strip()
                live_eng = getattr(parent_ws, 'live_engine', None) if parent_ws else None
                is_live = bool(getattr(live_eng, 'is_live_trading', False)) if live_eng else False

                for pos in positions:
                    symbol = pos.get('tradingsymbol', '') or pos.get('symbol', '')
                    qty = int(pos.get('netqty', 0) or pos.get('quantity', 0))
                    sym_upper = symbol.upper()
                    
                    if qty != 0 and (sym_upper.endswith('CE') or sym_upper.endswith('PE')):
                        # Never import a different underlying (e.g. SENSEX while on NIFTY paper)
                        if session_instr and not sym_upper.startswith(session_instr):
                            logger.info(
                                f"⏭️ Broker has {symbol} — skipping import "
                                f"(session instrument={session_instr})"
                            )
                            continue
                        # Paper sessions must not inherit LIVE broker legs into strategy OPEN
                        if not is_live:
                            logger.warning(
                                f"⏭️ Broker has {symbol} qty={qty} but trading mode is PAPER — "
                                f"not importing into strategy/global_trader"
                            )
                            continue

                        option_type = 'CE' if sym_upper.endswith('CE') else 'PE'
                        
                        # Import position
                        avg_price = float(pos.get('averageprice', 0) or pos.get('avgprice', 0) or pos.get('avg_price', 0) or 0)
                        abs_qty = abs(qty)
                        
                        self.current_trade = option_type
                        self.trade_entry_price = avg_price
                        self.trade_symbol = symbol
                        self.trade_quantity = abs_qty
                        self.trade_entry_time = time.time()  # Unknown, use now
                        self.trade_type = 'BUY' if qty > 0 else 'SELL'
                        self.current_trade_id += 1
                        
                        # Also hydrate LiveTradingEngine.active_positions + Strategy state so SL/TP/EXIT work!
                        if live_eng is not None and hasattr(live_eng, '_sync_imported_position_state'):
                            try:
                                live_eng._sync_imported_position_state(option_type, pos)
                            except Exception as sync_err:
                                logger.warning(f"⚠️ Could not hydrate live_engine state on broker sync: {sync_err}")
                        
                        logger.warning(
                            f"⚠️ IMPORTED ORPHANED POSITION: {option_type} {abs_qty} @ ₹{avg_price:.2f} "
                            f"(Symbol: {symbol})"
                        )
                        logger.warning("⚠️ This position was open before restart - Now being tracked across global_trader, live_engine & strategy!")
                        break  # Only one position at a time
                
                self._synced_with_broker = True
                self._last_broker_sync = time.time()
                logger.info("✅ Broker sync complete")
                return True
                
            except Exception as e:
                logger.error(f"❌ Failed to sync with broker: {e}")
                # Don't mark as synced - will retry
                return False
    
    def get_current_trade_pnl(self, current_price: float) -> float:
        """Calculate unrealized P&L for current open position
        🔒 Thread-safe read
        """
        with self._lock:
            if self.current_trade is None or self.trade_entry_price is None:
                return 0.0
            return (current_price - self.trade_entry_price) * self.trade_quantity

    def reset_trade(self):
        """
        🔄 Reset trade state for mode switching (no broker exit needed for paper)
        Called when switching between Paper and Live modes.
        🔒 Thread-safe reset
        """
        with self._lock:
            if self.current_trade:
                logger.info(f"🔄 Resetting {self.current_trade} trade state for mode switch")
            
            self.current_trade = None
            self.trade_entry_time = None
            self.trade_entry_price = None
            self.trade_type = None
            self.trade_symbol = None
            self.trade_order_id = None
            
            logger.info("✅ Trade state reset - Ready for fresh signals")

    # Compatibility method used by some emitters
    def calculate_pnl(self, current_price: float | None = None) -> float:
        """Alias wrapper to support existing calls; uses last seen price if not provided."""
        if current_price is None:
            current_price = getattr(self, '_current_price', None)
        if current_price is None:
            return 0.0
        return self.get_current_trade_pnl(float(current_price))
    
    def get_trade_duration(self) -> str:
        """Get current trade duration in readable format
        🔒 Thread-safe read
        """
        with self._lock:
            if self.trade_entry_time is None:
                return "0s"
            duration = time.time() - self.trade_entry_time
            return self._format_duration(duration)
    
    def _format_duration(self, seconds: float) -> str:
        """Format duration in readable format"""
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours}h {minutes}m"
        elif minutes > 0:
            return f"{minutes}m {secs}s"
        else:
            return f"{secs}s"
    
    def _update_streak(self, pnl: float):
        """🔥 Update win/loss streak after trade closes"""
        if pnl > 0:
            # Win
            if self.streak_type == 'win':
                self.current_streak += 1
            else:
                self.current_streak = 1
                self.streak_type = 'win'
            
            # Update max win streak
            if self.current_streak > self.max_win_streak:
                self.max_win_streak = self.current_streak
                logger.info(f"🏆 NEW MAX WIN STREAK: {self.max_win_streak}!")
        else:
            # Loss (including breakeven as loss)
            if self.streak_type == 'loss':
                self.current_streak -= 1  # More negative
            else:
                self.current_streak = -1
                self.streak_type = 'loss'
            
            # Update max loss streak (track absolute value)
            if abs(self.current_streak) > self.max_loss_streak:
                self.max_loss_streak = abs(self.current_streak)
                logger.warning(f"⚠️ MAX LOSS STREAK: {self.max_loss_streak}")
        
        # 📊 Update advanced risk metrics (v9.1)
        self._update_risk_metrics(pnl)
        
        # 🛡️ Check circuit breaker (v9.2)
        self._check_circuit_breaker(pnl)

    def _update_risk_metrics(self, pnl: float):
        """📊 Update drawdown and track returns for Sharpe calculation"""
        # Track trade return for Sharpe ratio
        if self.trade_entry_price and self.trade_entry_price > 0:
            return_pct = (pnl / (self.trade_entry_price * self.trade_quantity)) * 100
            self._trade_returns.append(return_pct)
        
        # Update peak equity and drawdown
        if self.daily_pnl > self._peak_equity:
            self._peak_equity = self.daily_pnl
        
        if self._peak_equity > 0:
            current_drawdown = ((self._peak_equity - self.daily_pnl) / self._peak_equity) * 100
            if current_drawdown > self._max_drawdown:
                self._max_drawdown = current_drawdown
                logger.warning(f"📉 NEW MAX DRAWDOWN: {self._max_drawdown:.1f}%")

    def get_max_drawdown(self) -> float:
        """Get maximum drawdown percentage"""
        with self._lock:
            return self._max_drawdown

    def get_sharpe_ratio(self, risk_free_rate: float = 0.0) -> float:
        """
        Calculate Sharpe ratio from trade returns.
        
        Sharpe = (Mean Return - Risk Free Rate) / Std Dev of Returns
        
        Args:
            risk_free_rate: Annual risk-free rate (default 0 for intraday)
        
        Returns:
            Sharpe ratio (0 if insufficient data)
        """
        with self._lock:
            if len(self._trade_returns) < 2:
                return 0.0
            
            import statistics
            try:
                mean_return = statistics.mean(self._trade_returns)
                std_return = statistics.stdev(self._trade_returns)
                
                if std_return == 0:
                    return 0.0
                
                # For intraday, we don't annualize
                sharpe = (mean_return - risk_free_rate) / std_return
                return round(sharpe, 2)
            except Exception:
                return 0.0

    def get_risk_metrics(self) -> dict:
        """Get all risk metrics for UI display"""
        with self._lock:
            return {
                'max_drawdown': round(self._max_drawdown, 2),
                'peak_equity': round(self._peak_equity, 2),
                'sharpe_ratio': self.get_sharpe_ratio(),
                'total_trades': len(self._trade_returns),
                'avg_return': round(statistics.mean(self._trade_returns), 2) if self._trade_returns else 0.0,
            }
    
    def get_streak_info(self) -> dict:
        """Get current streak information for UI
        🔒 Thread-safe read
        """
        with self._lock:
            return {
                'current_streak': self.current_streak,
                'streak_type': self.streak_type,
                'max_win_streak': self.max_win_streak,
                'max_loss_streak': self.max_loss_streak,
                'is_hot': self.current_streak >= 3,      # 🔥 Hot streak
                'is_cold': self.current_streak <= -3,    # ❄️ Cold streak
            }
    
    def get_win_rate(self) -> float:
        """Calculate win rate percentage
        🔒 Thread-safe read
        """
        with self._lock:
            if self.total_trades_today == 0:
                return 0.0
            return (self.winning_trades / self.total_trades_today) * 100
    
    def get_status(self) -> dict:
        """Get current trading status with detailed metrics
        🔒 Thread-safe read (snapshot of current state)
        """
        with self._lock:
            current_pnl = 0.0
            if self.current_trade and hasattr(self, '_current_price'):
                current_pnl = (self._current_price - self.trade_entry_price) * self.trade_quantity if self.trade_entry_price else 0.0
            
            return {
                'active_trade': self.current_trade,
                'entry_price': self.trade_entry_price,
                'entry_time': self.trade_entry_time,
                'can_trade': self.current_trade is None,
                'trade_symbol': self.trade_symbol,
                'current_pnl': current_pnl,
                'duration': self._format_duration(time.time() - self.trade_entry_time) if self.trade_entry_time else "0s",
                'daily_pnl': self.daily_pnl,
                'total_trades': self.total_trades_today,
                'win_rate': (self.winning_trades / self.total_trades_today * 100) if self.total_trades_today > 0 else 0.0,
                'trade_history': list(self.trade_history[-10:]),  # Copy to prevent mutation
                # 🔥 Streak tracking (v8.0)
                'streak': {
                    'current_streak': self.current_streak,
                    'streak_type': self.streak_type,
                    'max_win_streak': self.max_win_streak,
                    'max_loss_streak': self.max_loss_streak,
                    'is_hot': self.current_streak >= 3,
                    'is_cold': self.current_streak <= -3,
                },
                # 🔄 Sync status (v9.0)
                'synced_with_broker': self._synced_with_broker,
                'last_broker_sync': self._last_broker_sync,
                # 📊 Risk metrics (v9.1)
                'risk_metrics': {
                    'max_drawdown': round(self._max_drawdown, 2),
                    'peak_equity': round(self._peak_equity, 2),
                    'sharpe_ratio': self.get_sharpe_ratio(),
                    'total_returns_tracked': len(self._trade_returns),
                },
                # 🛡️ Circuit breaker (v9.2)
                'circuit_breaker': self.get_circuit_breaker_status(),
            }
    
    def update_current_price(self, price: float):
        """Update current price for P&L calculation"""
        self._current_price = price
    
    def reset_daily_stats(self):
        """Reset daily statistics including streaks (call at start of trading day)
        🔒 Thread-safe write
        """
        with self._lock:
            self.daily_pnl = 0.0
            self.total_trades_today = 0
            self.winning_trades = 0
            self.current_streak = 0
            self.streak_type = None
            self.max_win_streak = 0
            self.max_loss_streak = 0
            self.trade_history.clear()
            # Reset risk metrics (v9.1)
            self._peak_equity = 0.0
            self._max_drawdown = 0.0
            self._trade_returns.clear()
            # Reset circuit breaker (v9.2)
            self._circuit_breaker_active = False
            self._circuit_breaker_until = None
            self._recent_losses.clear()
            logger.info("📊 Daily stats reset including streak, risk metrics, and circuit breaker")
    
    def get_circuit_breaker_status(self) -> dict:
        """Get circuit breaker status for UI display"""
        with self._lock:
            now = time.time()
            remaining = 0
            if self._circuit_breaker_active and self._circuit_breaker_until:
                if now >= self._circuit_breaker_until:
                    self._circuit_breaker_active = False
                    self._circuit_breaker_until = None
                    self._recent_losses.clear()
                    logger.info("🔓 Circuit breaker cooldown elapsed - auto-cleared")
                else:
                    remaining = max(0, int(self._circuit_breaker_until - now))
            
            return {
                'active': self._circuit_breaker_active,
                'remaining_seconds': remaining,
                'recent_losses': len(self._recent_losses),
                'threshold': self._circuit_breaker_threshold,
                'window_seconds': self._circuit_breaker_window,
                'cooldown_seconds': self._circuit_breaker_cooldown,
            }
