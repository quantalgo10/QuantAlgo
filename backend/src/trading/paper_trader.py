"""
Paper Trading Module - Virtual money simulation
Handles paper trade execution, position tracking, and P&L calculations
"""
import logging
import os
import random
import sys
import time
import threading
from datetime import datetime
from pathlib import Path

import pytz

logger = logging.getLogger(__name__)


def _is_test_runtime() -> bool:
    """Return True when executing inside pytest or QUANTALGO_ENV=test."""
    return (
        "pytest" in sys.modules
        or bool(os.getenv("PYTEST_CURRENT_TEST"))
        or os.getenv("QUANTALGO_ENV", "").strip().lower() in ("test", "testing")
    )

# IST timezone for MCX trading
IST = pytz.timezone('Asia/Kolkata')

# Gate codes that mean "no entry" — must NEVER appear on a FILLED BUY row.
ENTRY_GATE_REJECT_REASONS = frozenset({
    'entry_quality_reject',
    'score_below_threshold',
    'persistence_building',
    'waiting_persistence',
    'startup_warmup',
    'insufficient_data',
    'direction_blocked',
    'trend_misaligned',
    'trend_misaligned_grace',
    'no_price_momentum',
    'none',
    'awaiting',
})


def is_entry_gate_reject_reason(reason) -> bool:
    """True when reason is a strategy gate code, not an execution fill tag."""
    return str(reason or '').strip().lower() in ENTRY_GATE_REJECT_REASONS

# 📊 Prometheus metrics integration
try:
    from src.core.metrics import get_metrics, PROMETHEUS_AVAILABLE
except ImportError:
    PROMETHEUS_AVAILABLE = False
    def get_metrics(): return None

# � Position Sizing Integration (v2.0)
try:
    from src.trading.position_sizer import get_position_sizer, SizingMethod
    POSITION_SIZING_AVAILABLE = True
except ImportError:
    POSITION_SIZING_AVAILABLE = False
    logger.warning("⚠️ Position sizer not available, using fixed lot sizing")

# 📅 Holiday Calendar Integration (v2.0)
try:
    from src.config.holiday_calendar import is_trading_day as check_trading_day
    HOLIDAY_CALENDAR_AVAILABLE = True
except ImportError:
    HOLIDAY_CALENDAR_AVAILABLE = False
    logger.warning("⚠️ Holiday calendar not available")

# �🔮 Database manager for ML training data collection
_data_manager = None

# 🎯 Redis client for ML prediction tracking
_redis_client = None

def set_data_manager(manager):
    """Set the data manager for trade logging to PostgreSQL."""
    global _data_manager
    _data_manager = manager
    logger.info("✅ PaperTrader: Database manager set for ML data collection")


def _get_redis_client():
    """Get or create Redis client for ML prediction tracking."""
    global _redis_client
    if _redis_client is None and _is_test_runtime():
        return None
    if _redis_client is None:
        try:
            import redis
            redis_url = os.getenv('REDIS_URL')
            if redis_url:
                _redis_client = redis.from_url(redis_url, decode_responses=True)
            else:
                _redis_client = redis.Redis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', 6379)),
                    db=int(os.getenv('REDIS_DB', 0)),
                    decode_responses=True
                )
            _redis_client.ping()
            logger.info("✅ PaperTrader: Redis connected for ML prediction tracking")
        except Exception as e:
            logger.warning(f"⚠️ Redis not available for ML tracking: {e}")
            _redis_client = None
    return _redis_client


def _safe_float(val: str, default: float) -> float:
    """Safely parse float from env var (v9.3)."""
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


# 🎯 Slippage Simulation (v9.3 - Configurable via environment)
# MCX Crude Oil typical slippage: 0.5-2.0 rupees per lot
SLIPPAGE_CONFIG = {
    'enabled': os.getenv('PAPER_SLIPPAGE_ENABLED', 'true').lower() == 'true',
    'min_slippage': _safe_float(os.getenv('PAPER_SLIPPAGE_MIN', '0.5'), 0.5),
    'max_slippage': _safe_float(os.getenv('PAPER_SLIPPAGE_MAX', '2.0'), 2.0),
    'high_volatility_multiplier': _safe_float(os.getenv('PAPER_SLIPPAGE_VOLATILITY_MULT', '1.5'), 1.5),
    'market_hours_factor': 1.0,  # Normal during market hours
    'off_hours_factor': _safe_float(os.getenv('PAPER_SLIPPAGE_OFFHOURS_MULT', '1.3'), 1.3),
}

# 💸 Angel One Brokerage & Statutory Charges Simulation
CHARGES_CONFIG = {
    'enabled': os.getenv('PAPER_CHARGES_ENABLED', 'true').lower() == 'true',
    'brokerage_per_order': _safe_float(os.getenv('PAPER_BROKERAGE_PER_ORDER', '20.0'), 20.0),
}


class PaperTrader:
    """Manages paper trading (virtual money) simulation."""
    
    def __init__(
        self,
        initial_balance=500000.0,
        sio=None,
        global_trader=None,
        on_auto_exit=None,
        log_dir=None,
        persist_orders=None,
        include_charges=None,
    ):
        """
        Initialize paper trader.
        
        Args:
            initial_balance: Starting virtual balance
            sio: SocketIO instance for order updates (optional)
            global_trader: GlobalTradingManager instance for shared state (v9.2)
            on_auto_exit: Optional callback(symbol, exit_price, reason) when auto-exit closes position
            log_dir: Optional directory for paper-orders-YYYYMMDD.jsonl (defaults to ./logs)
            persist_orders: Whether to write JSONL order logs to disk. Defaults to True in
                production and False under pytest unless `log_dir` is explicitly provided.
            include_charges: Whether to deduct Angel One brokerage & statutory charges on fills.
                Defaults to CHARGES_CONFIG['enabled'] in production, or False under pytest unless
                explicitly passed (`include_charges=True`) to preserve frictionless unit math tests.
        """
        self.balance = initial_balance
        self.positions = {}  # {symbol: position_dict}
        self.orders = []
        self.lock = threading.Lock()
        self.enabled = True
        self.sio = sio
        self.on_auto_exit = on_auto_exit
        self.log_dir = Path(log_dir) if log_dir is not None else Path('logs')
        if persist_orders is None:
            self._persist_orders = bool(log_dir is not None) if _is_test_runtime() else True
        else:
            self._persist_orders = bool(persist_orders)
        if include_charges is None:
            self._include_charges = False if _is_test_runtime() else bool(CHARGES_CONFIG.get('enabled', True))
        else:
            self._include_charges = bool(include_charges)
        
        # 🔄 Shared state with Live Engine (v9.2)
        self.global_trader = global_trader
        
        # Last closed/partial fill (for global_trader sync)
        self._last_closed_fill = None

        # Statistics tracking
        self.stats = {
            'total_pnl': 0.0,       # Net realized P&L (after charges when include_charges=True)
            'gross_pnl': 0.0,       # Gross realized P&L before brokerage & statutory charges
            'net_pnl': 0.0,         # Net realized P&L after brokerage & statutory charges
            'total_charges': 0.0,   # Cumulative Angel One brokerage + statutory charges paid
            'unrealized_pnl': 0.0,  # Unrealized P&L (open positions)
            'trades_today': 0,      # Completed (closed) trades
            'entries_today': 0,     # Number of entries (BUY signals)
            'win_count': 0,
            'loss_count': 0,
            'win_rate': 0.0,
            'open_positions': 0,    # Current open position count
            # 🔥 Streak tracking
            'current_streak': 0,     # Positive = wins, Negative = losses
            'max_win_streak': 0,
            'max_loss_streak': 0,
            'streak_type': 'none'    # 'win', 'loss', or 'none'
        }

    @property
    def daily_pnl(self) -> float:
        """Compat alias — health/UI historically read paper_trader.daily_pnl."""
        return float(self.stats.get('total_pnl', 0.0) or 0.0)
    
    def execute_signal(self, signal, symbol, price, qty=None, risk_config=None, reason=None, signal_snapshot=None, exchange='MCX', lot_size=None):
        """
        Execute paper trade based on strategy signal.
        
        Args:
            signal: 'BUY' or 'SELL'
            symbol: Trading symbol
            price: Execution price
            qty: Quantity to trade (auto-calculated if None via position sizer)
            risk_config: Risk management parameters (dict)
            reason: Reason for the trade (e.g., 'MACD_CROSS', 'SL_HIT')
            signal_snapshot: Strategy snapshot at signal time (for ML training)
            exchange: Exchange code (MCX, NFO, BFO)
        
        Returns:
            order_id if successful, None if failed
        """
        if not self.enabled:
            return None
        
        # 📅 Check if today is a trading day (v2.0 - Holiday Calendar)
        # Never block SELL/EXIT orders closing an open position!
        is_exit_signal = str(signal or '').upper() in ('SELL', 'EXIT', 'CLOSE', 'EXIT_AND_FLIP')
        if HOLIDAY_CALENDAR_AVAILABLE and not is_exit_signal:
            if not check_trading_day(exchange=exchange):
                logger.warning(f"[PAPER TRADE] 📅 NOT A TRADING DAY for {exchange} - trade blocked")
                return None
        
        # 📐 Dynamic Position Sizing (v2.0)
        if qty is None:
            if POSITION_SIZING_AVAILABLE and risk_config:
                try:
                    sizer = get_position_sizer(account_balance=self.balance)
                    
                    # Extract instrument from symbol (e.g., CRUDEOIL from CRUDEOIL25JUL5500CE)
                    instrument = self._extract_instrument(symbol)
                    stop_loss = risk_config.get('stop_loss', price * 0.98)  # Default 2% SL
                    
                    size_result = sizer.calculate_quantity(
                        instrument=instrument,
                        exchange=exchange,
                        entry_price=price,
                        stop_loss_price=stop_loss,
                        win_rate=self._calculate_win_rate(),
                        avg_win=self._get_avg_win(),
                        avg_loss=self._get_avg_loss()
                    )
                    qty = size_result.quantity
                    logger.info(f"[PAPER TRADE] 📐 Position sized: {size_result.lots} lots = {qty} qty "
                               f"(Risk: ₹{size_result.risk_amount:,.0f}, {size_result.risk_percent:.1%})")
                except Exception as e:
                    logger.warning(f"[PAPER TRADE] Position sizer error: {e}, using default qty=100")
                    qty = 100
            else:
                qty = 100  # Fallback to fixed quantity
        
        # 🔄 NOTE: GlobalTradingManager state is managed by signal_executor.py
        # Do NOT check/modify global_trader here - it causes double-calling bugs!
        # signal_executor already calls start_trade() before this and exit_trade() after.
        
        try:
            order_id = f"PAPER-AUTO-{int(time.time())}-{random.randint(100, 999)}"
            position_key = symbol
            
            if signal == 'BUY':
                result = self._execute_buy(
                    symbol, price, qty, order_id, risk_config,
                    reason=reason, signal_snapshot=signal_snapshot, exchange=exchange,
                    lot_size=lot_size,
                )
                return result
            elif signal in ('SELL', 'EXIT', 'CLOSE', 'EXIT_AND_FLIP'):
                result = self._execute_sell(symbol, price, qty, order_id, reason=reason, exchange=exchange)
                return result
            
        except Exception as e:
            logger.error(f"[PAPER TRADE] Error executing {signal}: {e}")
            return None
    
    def _compute_order_charges(self, side: str, price: float, qty: int, exchange: str = 'MCX'):
        """Calculate Angel One brokerage + statutory charges when enabled."""
        from src.trading.brokerage_charges import ZERO_CHARGES, calculate_angel_one_option_charges
        if not getattr(self, '_include_charges', False):
            return ZERO_CHARGES
        return calculate_angel_one_option_charges(
            side=side,
            price=price,
            quantity=qty,
            exchange=exchange or 'MCX',
            brokerage_per_order=float(CHARGES_CONFIG.get('brokerage_per_order', 20.0)),
        )

    def _execute_buy(
        self,
        symbol,
        price,
        qty,
        order_id,
        risk_config,
        order_source='STRATEGY',
        reason=None,
        signal_snapshot=None,
        exchange='MCX',
        lot_size=None,
    ):
        """Execute virtual BUY trade with realistic slippage & Angel One brokerage/charges."""
        # Audit fence: gate rejects are SIGNAL→REJECTED, never FILLED executions
        if is_entry_gate_reject_reason(reason):
            logger.warning(
                f"[PAPER TRADE] BUY blocked (gate reason={reason}) for {symbol} — recording REJECTED, no fill"
            )
            self.record_rejection(
                symbol=symbol,
                side='BUY',
                reason=str(reason),
                price=price,
                qty=qty,
                signal_source=order_source,
                detail='entry_gate_reject_on_execute',
                signal_snapshot=signal_snapshot,
            )
            return None

        # 🎯 Apply slippage (v9.0) - BUY executes at slightly higher price
        slippage = self._calculate_slippage()
        executed_price = price + slippage
        charges = self._compute_order_charges('BUY', executed_price, qty, exchange=exchange)
        
        total_cost = (executed_price * qty) + charges.total
        
        if slippage > 0:
            logger.info(f"[PAPER TRADE] Slippage applied: +₹{slippage:.2f} (executed @ ₹{executed_price:.2f})")
        
        # Check virtual balance (must cover premium + entry brokerage/taxes)
        if total_cost > self.balance:
            logger.warning(
                f"[PAPER TRADE] Insufficient balance for {symbol}: "
                f"Required ₹{total_cost:.2f}, Available ₹{self.balance:.2f}"
            )
            self.record_rejection(
                symbol=symbol,
                side='BUY',
                reason='insufficient_balance',
                price=price,
                qty=qty,
                signal_source=order_source,
                detail=f'required={total_cost:.2f} available={self.balance:.2f}',
            )
            return None
        
        # Execute virtual BUY
        with self.lock:
            self.balance -= total_cost
            self.stats['total_charges'] = round(self.stats.get('total_charges', 0.0) + charges.total, 2)
            
            if symbol in self.positions:
                # Average up existing position (avg_price tracks premium; entry_charges_remaining tracks unallocated buy fees)
                old_qty = self.positions[symbol]['qty']
                old_value = self.positions[symbol]['avg_price'] * old_qty
                new_value = executed_price * qty
                self.positions[symbol]['qty'] += qty
                self.positions[symbol]['avg_price'] = (old_value + new_value) / (old_qty + qty)
                self.positions[symbol]['entry_charges_remaining'] = (
                    float(self.positions[symbol].get('entry_charges_remaining', 0.0)) + charges.total
                )
            else:
                # Create new position with risk management
                self.positions[symbol] = {
                    'symbol': symbol,
                    'exchange': exchange or 'MCX',
                    'qty': qty,
                    'lot_size': lot_size,  # Partial exits must be whole lots (None = partial disabled)
                    'avg_price': executed_price,  # 🎯 Use slippage-adjusted price
                    'current_price': executed_price,
                    'entry_time': datetime.now(IST),
                    'pnl': 0.0,
                    'slippage_paid': slippage * qty,  # Track slippage cost
                    'entry_charges_remaining': charges.total,
                    'reason': reason,  # Store reason for entry
                    'signal_snapshot': signal_snapshot,
                }
                
                # Add risk management fields if config provided
                if risk_config:
                    self._setup_risk_management(self.positions[symbol], price, risk_config)
            
            # Update entry stats
            self.stats['entries_today'] += 1
            self.stats['open_positions'] = len(self.positions)
        
        # 📊 Record Prometheus metrics (BUY has no P&L yet)
        self._record_prometheus_metrics('BUY', symbol, 0, slippage)
        
        logger.info(
            f"[PAPER TRADE] BUY executed: {qty} {symbol} @ ₹{executed_price:.2f} "
            f"(signal: ₹{price:.2f}, slip: ₹{slippage:.2f}, charges: ₹{charges.total:.2f}, reason: {reason})"
        )
        order_mode = 'AUTO-STRATEGY' if order_source == 'STRATEGY' else 'MANUAL'
        fill_reason = reason
        if is_entry_gate_reject_reason(fill_reason):
            fill_reason = 'BUY'  # belt-and-suspenders — never stamp gate codes on fills
        self._record_order(
            order_id, symbol, 'BUY', qty, executed_price,
            mode=order_mode, signal_source=order_source, slippage=slippage,
            reason=fill_reason, signal_snapshot=signal_snapshot, charges=charges.to_dict(),
            status='FILLED', event_phase='EXECUTION',
        )
        return order_id

    def record_rejection(
        self,
        symbol,
        side='BUY',
        reason='entry_quality_reject',
        price=None,
        qty=None,
        signal_source='STRATEGY',
        detail=None,
        signal_snapshot=None,
    ):
        """
        Audit-only row: SIGNAL was rejected — does not move balance or positions.

        Lifecycle: SIGNAL → REJECTED (no ORDER / no EXECUTION).
        """
        order_id = f"PAPER-REJECT-{int(time.time())}-{random.randint(100, 999)}"
        self._record_order(
            order_id,
            symbol,
            side,
            int(qty or 0),
            float(price or 0.0),
            mode='AUTO-STRATEGY' if signal_source == 'STRATEGY' else 'MANUAL',
            signal_source=signal_source,
            slippage=0.0,
            reason=reason,
            signal_snapshot=signal_snapshot,
            status='REJECTED',
            event_phase='REJECTION',
            detail=detail,
        )
        logger.info(
            f"[PAPER AUDIT] REJECTED {side} {symbol} reason={reason}"
            f"{f' detail={detail}' if detail else ''}"
        )
        # Lifecycle Audit V1 (append-only; does not change strategy)
        if not _is_test_runtime():
            try:
                from src.core.order_lifecycle_audit import emit_paper_entry_rejected_chain
                is_flip = bool(detail and "flip" in str(detail).lower()) or (
                    str(reason or "").lower() == "entry_quality_reject"
                )
                emit_paper_entry_rejected_chain(
                    symbol=str(symbol),
                    price=float(price) if price is not None else None,
                    quantity=int(qty) if qty is not None else None,
                    reason_code=str(reason or "entry_quality_reject"),
                    mode="paper",
                    is_flip=is_flip,
                    detail=detail,
                )
            except Exception as life_err:
                logger.debug(f"lifecycle reject emit skipped: {life_err}")
        return order_id
    
    def _execute_sell(self, symbol, price, qty, order_id, order_source='STRATEGY', reason=None, exchange=None):
        """Execute virtual SELL trade (exit position) with realistic slippage & Angel One charges."""
        if symbol not in self.positions:
            logger.warning(f"[PAPER TRADE] No position found to sell for {symbol}")
            return None
        
        position = self.positions[symbol]
        pos_qty_before = position['qty']
        sell_qty = min(qty, pos_qty_before)  # Don't oversell
        
        if sell_qty <= 0:
            logger.warning(f"[PAPER TRADE] No quantity to sell for {symbol}")
            return None
        
        pos_exchange = exchange or position.get('exchange', 'MCX')
        
        entry_snapshot = position.get('signal_snapshot')
        entry_price = position.get('avg_price')
        entry_time = position.get('entry_time')
        
        # 🎯 Apply slippage (v9.0) - SELL executes at slightly lower price
        slippage = self._calculate_slippage()
        executed_price = price - slippage
        sell_charges = self._compute_order_charges('SELL', executed_price, sell_qty, exchange=pos_exchange)
        
        if slippage > 0:
            logger.info(f"[PAPER TRADE] Slippage applied: -₹{slippage:.2f} (executed @ ₹{executed_price:.2f})")
        
        # Allocate proportional entry charges + this leg's sell charges
        entry_charges_rem = float(position.get('entry_charges_remaining', 0.0))
        allocated_entry_charges = entry_charges_rem * (sell_qty / pos_qty_before) if pos_qty_before > 0 else 0.0
        round_trip_charges = round(allocated_entry_charges + sell_charges.total, 2)

        # Calculate gross & net proceeds / P&L
        proceeds = (executed_price * sell_qty) - sell_charges.total
        gross_pnl = (executed_price - position['avg_price']) * sell_qty
        net_pnl = round(gross_pnl - round_trip_charges, 2)
        pnl = net_pnl if getattr(self, '_include_charges', False) else gross_pnl
        pnl_pct = (pnl / (position['avg_price'] * sell_qty)) * 100
        
        # Update balance and position
        with self.lock:
            self.balance += proceeds
            position['qty'] -= sell_qty
            position['entry_charges_remaining'] = max(0.0, entry_charges_rem - allocated_entry_charges)
            
            # Remove empty position
            if position['qty'] <= 0:
                del self.positions[symbol]
            
            # Update stats
            self.stats['gross_pnl'] = round(self.stats.get('gross_pnl', 0.0) + gross_pnl, 2)
            self.stats['total_charges'] = round(self.stats.get('total_charges', 0.0) + sell_charges.total, 2)
            self.stats['net_pnl'] = round(self.stats.get('net_pnl', 0.0) + net_pnl, 2)
            self.stats['total_pnl'] += pnl
            self.stats['trades_today'] += 1
            
            if pnl > 0:
                self.stats['win_count'] += 1
                # 🔥 Update streak - was winning
                if self.stats['current_streak'] > 0:
                    self.stats['current_streak'] += 1
                else:
                    self.stats['current_streak'] = 1
                self.stats['streak_type'] = 'win'
                self.stats['max_win_streak'] = max(self.stats['max_win_streak'], self.stats['current_streak'])
            else:
                self.stats['loss_count'] += 1
                # 🔥 Update streak - was losing
                if self.stats['current_streak'] < 0:
                    self.stats['current_streak'] -= 1
                else:
                    self.stats['current_streak'] = -1
                self.stats['streak_type'] = 'loss'
                self.stats['max_loss_streak'] = max(self.stats['max_loss_streak'], abs(self.stats['current_streak']))
            
            # Update win rate and open positions count
            total = self.stats['win_count'] + self.stats['loss_count']
            self.stats['win_rate'] = (self.stats['win_count'] / total * 100) if total > 0 else 0.0
            self.stats['open_positions'] = len(self.positions)
        
        # 📊 Record Prometheus metrics
        self._record_prometheus_metrics('SELL', symbol, pnl, slippage)
        
        # 🔮 Log completed trade to PostgreSQL for ML training
        self._log_trade_to_db(
            symbol=symbol,
            entry_price=entry_price,
            exit_price=executed_price,
            pnl=pnl,
            reason=reason,
            signal_snapshot=entry_snapshot,
            entry_time=entry_time,
            quantity=sell_qty
        )
        
        logger.info(
            f"[PAPER TRADE] SELL executed: {sell_qty} {symbol} @ ₹{executed_price:.2f} (signal: ₹{price:.2f}), "
            f"Gross P&L: ₹{gross_pnl:.2f}, Charges: ₹{round_trip_charges:.2f}, Net P&L: ₹{net_pnl:.2f} ({pnl_pct:+.2f}%), "
            f"slip: ₹{slippage:.2f}, reason: {reason}"
        )
        
        order_mode = 'AUTO-STRATEGY' if order_source == 'STRATEGY' else 'MANUAL'
        self._record_order(
            order_id, symbol, 'SELL', sell_qty, executed_price,
            mode=order_mode, signal_source=order_source, slippage=slippage,
            reason=reason, pnl=pnl, gross_pnl=gross_pnl, net_pnl=net_pnl,
            charges=sell_charges.to_dict(), round_trip_charges=round_trip_charges,
            status='FILLED', event_phase='EXECUTION',
        )
        self._last_closed_fill = {
            'symbol': symbol,
            'qty': sell_qty,
            'entry_price': float(entry_price) if entry_price is not None else 0.0,
            'exit_price': executed_price,
            'pnl': pnl,
            'net_pnl': net_pnl,
            'gross_pnl': gross_pnl,
            'reason': reason,
            'fully_closed': symbol not in self.positions,
            'remaining_qty': int(self.positions[symbol]['qty']) if symbol in self.positions else 0,
        }
        # Keep global_trader quantity in sync on partials
        if self.global_trader and symbol in self.positions:
            try:
                self.global_trader.trade_quantity = int(self.positions[symbol]['qty'])
            except Exception:
                pass
        return order_id
    
    def _calculate_slippage(self, is_volatile=False) -> float:
        """
        🎯 Calculate realistic slippage for MCX Crude Oil (v9.0)
        
        MCX Crude Oil typical slippage:
        - Normal hours: ₹0.5 - ₹2.0 per lot
        - High volatility: ₹1.0 - ₹3.0 per lot
        - Off-hours: ₹1.0 - ₹2.5 per lot
        
        Returns:
            Slippage amount in rupees
        """
        if not SLIPPAGE_CONFIG.get('enabled', True):
            return 0.0
        
        min_slip = SLIPPAGE_CONFIG['min_slippage']
        max_slip = SLIPPAGE_CONFIG['max_slippage']
        
        # Base slippage (random within range)
        slippage = random.uniform(min_slip, max_slip)
        
        # Apply volatility multiplier if market is volatile
        if is_volatile:
            slippage *= SLIPPAGE_CONFIG.get('high_volatility_multiplier', 1.5)
        
        # Check market hours in IST (crude oil MCX: 9 AM - 11:30 PM IST) (v9.3 - fixed timezone)
        current_hour = datetime.now(IST).hour
        if current_hour < 9 or current_hour >= 23:
            slippage *= SLIPPAGE_CONFIG.get('off_hours_factor', 1.3)
        
        # Round to 2 decimal places (MCX tick size is 1 rupee, but slippage can be fractional)
        return round(slippage, 2)

    def manual_order(self, side, symbol, price, qty):
        """Execute manual paper trade irrespective of enabled flag."""
        if side not in {'BUY', 'SELL'}:
            raise ValueError("side must be BUY or SELL")
        if price is None:
            raise ValueError("price required for paper trade order")
        qty = int(qty)
        if qty <= 0:
            raise ValueError("qty must be positive")

        order_id = f"PAPER-MANUAL-{int(time.time())}-{random.randint(100, 999)}"
        if side == 'BUY':
            return self._execute_buy(symbol, price, qty, order_id, risk_config=None, order_source='MANUAL')
        return self._execute_sell(symbol, price, qty, order_id, order_source='MANUAL')
    
    def _setup_risk_management(self, position, price, risk_config):
        """Setup SL/Target/Trailing for position via shared src.core.exit_rules."""
        try:
            from src.core.exit_rules import resolve_stop_and_targets

            levels = resolve_stop_and_targets(
                entry_price=price,
                cfg=risk_config,
                atr=risk_config.get('atr'),
                atr_multiplier=risk_config.get('atr_multiplier', 1.0),
            )
            position.update({
                'sl_price': levels.stop_price,
                'tp_price': levels.target_price,
                'partial_target_price': levels.partial_price,
                'partial_exit_pct': levels.partial_exit_pct,
                'partial_done': False,
                'trail_active': False,
                'trailing_dist': levels.trail_distance,
                'stop_distance': levels.stop_distance,
                'peak_price': price,
                'risk_config': dict(risk_config),
            })
        except Exception as e:
            logger.warning(f"[PAPER TRADE] Risk setup failed: {e}")
    
    def update_prices(self, ce_price=None, pe_price=None, ce_symbol=None, pe_symbol=None):
        """
        Update current prices and check for auto-exits.
        
        Args:
            ce_price: Current CE option price
            pe_price: Current PE option price
            ce_symbol: Optional exact CE symbol (prevents cross-strike / cross-instrument updates)
            pe_symbol: Optional exact PE symbol
        """
        try:
            from src.core.exit_rules import infer_option_leg
            total_pnl = 0.0
            
            with self.lock:
                positions_list = list(self.positions.items())
            
            for symbol, position in positions_list:
                leg = infer_option_leg(symbol)
                # Exact-symbol marks only — never apply another instrument's CE/PE LTP
                if leg == 'CE' and ce_price is not None and ce_symbol and symbol == ce_symbol:
                    position['current_price'] = ce_price
                elif leg == 'PE' and pe_price is not None and pe_symbol and symbol == pe_symbol:
                    position['current_price'] = pe_price
                elif (ce_price is not None or pe_price is not None) and not (ce_symbol or pe_symbol):
                    logger.warning(
                        f"[PAPER TRADE] Refusing leg-only mark for {symbol} "
                        f"(pass ce_symbol/pe_symbol to avoid cross-instrument SL)"
                    )
                    continue
                elif (leg == 'CE' and ce_price is not None) or (leg == 'PE' and pe_price is not None):
                    # Price present but for a different symbol/leg — leave this position alone
                    continue
                
                # Update peak for trailing
                cur = position.get('current_price')
                if cur and (not position.get('peak_price') or cur > position['peak_price']):
                    position['peak_price'] = cur
                
                # Check auto-exits (SL/Target/Partial)
                self._check_auto_exits(symbol, position)
                
                # Calculate P&L (only if position is still open after auto-exit check)
                if symbol in self.positions:
                    pnl = (position['current_price'] - position['avg_price']) * position['qty']
                    position['pnl'] = pnl
                    total_pnl += pnl
            
            # Update stats - unrealized_pnl is for open positions
            self.stats['unrealized_pnl'] = total_pnl
            total_trades = self.stats['win_count'] + self.stats['loss_count']
            if total_trades > 0:
                self.stats['win_rate'] = (self.stats['win_count'] / total_trades) * 100
        
        except Exception as e:
            logger.error(f"[PAPER TRADE] Update error: {e}")
    
    def _check_auto_exits(self, symbol, position):
        """Check and execute automatic exits (SL/Target/Partial) using src.core.exit_rules."""
        try:
            from src.core.exit_rules import (
                partial_exit_quantity,
                profit_ladder_trail_distance,
                should_arm_trail,
                trailing_stop,
            )

            qty = position.get('qty', 0)
            cur = position.get('current_price', 0)
            avg = position.get('avg_price', 0)
            
            if qty <= 0 or cur <= 0 or avg <= 0:
                return

            risk_cfg = position.get('risk_config') or {}
            
            # Partial target exit. Sized in whole lots (exchange rule), and the
            # partial is only recorded as done once the sell really succeeded.
            if (not position.get('partial_done') and 
                position.get('partial_target_price') and 
                cur >= position['partial_target_price']):
                
                partial_pct = float(position.get('partial_exit_pct', 0.50))
                partial_qty = partial_exit_quantity(qty, position.get('lot_size'), partial_pct)
                if partial_qty <= 0:
                    # Cannot split this position into whole lots: hold it, keep the
                    # full-position stop and target. Logged so it is visible.
                    logger.warning(
                        f"[PAPER TRADE] Partial target reached for {symbol} but no whole-lot "
                        f"split exists (qty={qty}, lot_size={position.get('lot_size')}); holding full position"
                    )
                    position['partial_done'] = True  # do not re-log every tick
                    # 1-lot: still arm trail so winners are protected
                    position['trail_active'] = True
                    position['sl_price'] = max(float(position.get('sl_price') or 0), avg)
                else:
                    order_id = self.execute_signal('SELL', symbol, cur, partial_qty, reason='PARTIAL_TARGET')
                    if not order_id:
                        # Sell failed: leave partial_done False so the next tick retries it.
                        logger.error(f"[PAPER TRADE] Partial exit SELL failed for {symbol}; will retry")
                        return
                    
                    # Move SL to breakeven and activate trailing
                    position['partial_done'] = True
                    position['sl_price'] = max(position.get('sl_price', 0), avg)
                    position['trail_active'] = True
                qty = position.get('qty', 0)
                if qty <= 0:
                    self._notify_position_closed(symbol, cur, 'PARTIAL_TARGET')
                    return

            # Dynamic trail arm (R * stop_distance) — covers 1-lot and pre-partial
            if not position.get('trail_active'):
                stop_dist = position.get('stop_distance')
                if stop_dist is None and position.get('sl_price'):
                    try:
                        stop_dist = max(0.0, float(avg) - float(position['sl_price']))
                    except (TypeError, ValueError):
                        stop_dist = None
                if should_arm_trail(
                    avg,
                    cur,
                    stop_dist,
                    risk_cfg,
                    regime=risk_cfg.get('market_regime') or position.get('market_regime'),
                    iv=risk_cfg.get('iv') or position.get('iv'),
                    signal_score=risk_cfg.get('signal_score'),
                    threshold=risk_cfg.get('threshold'),
                    partial_price=position.get('partial_target_price'),
                ):
                    position['trail_active'] = True
                    logger.info(
                        f"[PAPER TRADE] Trail armed for {symbol}: entry=₹{avg:.2f} mark=₹{cur:.2f} "
                        f"stop_dist={stop_dist}"
                    )
            
            # Update trailing stop via shared exit_rules (supports profit_ladder tightening)
            if (position.get('trail_active') and 
                position.get('trailing_dist') and 
                position.get('peak_price')):
                eff_dist = profit_ladder_trail_distance(
                    avg,
                    position['peak_price'],
                    position.get('risk_config'),
                    default_distance=position['trailing_dist'],
                )
                position['sl_price'] = trailing_stop(
                    entry_price=avg,
                    peak_price=position['peak_price'],
                    current_stop=float(position.get('sl_price') or 0.0),
                    trail_distance=eff_dist,
                    trail_active=True,
                    partial_done=bool(position.get('partial_done', False)),
                )
            
            # Hard target hit
            if position.get('tp_price') and cur >= position['tp_price']:
                order_id = self.execute_signal('SELL', symbol, cur, qty, reason='TARGET_HIT')
                if order_id and symbol not in self.positions:
                    self._notify_position_closed(symbol, cur, 'TARGET_HIT')
                return
            
            # Hard stop loss hit
            if position.get('sl_price') and cur <= position['sl_price']:
                exit_reason = 'TRAILING_SL' if position.get('trail_active') else 'STOP_LOSS'
                order_id = self.execute_signal('SELL', symbol, cur, qty, reason=exit_reason)
                if order_id and symbol not in self.positions:
                    self._notify_position_closed(symbol, cur, exit_reason)
                return
        
        except Exception as e:
            # An exception here means the stop-loss / target check did not run for this tick.
            # That must be loud (error level, with traceback): a silent failure leaves a
            # position with no protection.
            self.stats['auto_exit_errors'] = self.stats.get('auto_exit_errors', 0) + 1
            logger.error(f"[PAPER TRADE] Auto-exit check FAILED for {symbol}: {e}", exc_info=True)

    def _notify_position_closed(self, symbol: str, exit_price: float, reason: str):
        """Sync GlobalTradingManager & strategy state when an auto-exit fully closes a paper position."""
        try:
            fill = self._last_closed_fill if isinstance(self._last_closed_fill, dict) else {}
            opt_type = 'CE' if symbol.upper().endswith('CE') else ('PE' if symbol.upper().endswith('PE') else None)
            realized = fill.get('pnl')
            qty = fill.get('qty')
            px = fill.get('exit_price', exit_price)
            entry_px = fill.get('entry_price')
            duration_s = fill.get('duration_seconds')
            # Capture entry/duration from global trader BEFORE exit_trade clears state
            if self.global_trader and opt_type and self.global_trader.current_trade == opt_type:
                if entry_px is None:
                    entry_px = getattr(self.global_trader, 'trade_entry_price', None)
                if duration_s is None and getattr(self.global_trader, 'trade_entry_time', None):
                    import time as _time
                    duration_s = max(0.0, _time.time() - float(self.global_trader.trade_entry_time))
                self.global_trader.exit_trade(
                    px,
                    reason,
                    realized_pnl=float(realized) if realized is not None else None,
                    quantity=int(qty) if qty is not None else None,
                )
            if callable(self.on_auto_exit):
                self.on_auto_exit(symbol, px, reason)
            # 📱 Telegram/Email: SL/TP auto-exits bypass signal_executor — page here
            try:
                from src.utils.notifier import get_notifier
                notifier = get_notifier()
                if notifier and opt_type:
                    notifier.notify_trade_exit(
                        option_type=opt_type,
                        symbol=symbol,
                        entry_price=float(entry_px or 0),
                        exit_price=float(px),
                        quantity=int(qty or 0),
                        pnl=float(realized if realized is not None else 0),
                        duration_seconds=float(duration_s) if duration_s is not None else None,
                        reason=str(reason or 'AUTO_EXIT'),
                    )
                    logger.info(f"📱 Telegram notification sent for PAPER AUTO-EXIT {opt_type} ({reason})")
            except Exception as notify_err:
                logger.warning(f"⚠️ Failed to send Telegram auto-exit notification: {notify_err}")
            # Ask websocket to refresh Strategy performance from paper stats
            parent = getattr(self.global_trader, 'parent_mcx', None) if self.global_trader else None
            if parent and hasattr(parent, '_emit_performance_update'):
                try:
                    parent._emit_performance_update()
                except Exception:
                    pass
        except Exception as e:
            logger.error(f"[PAPER TRADE] Auto-exit sync error for {symbol}: {e}", exc_info=True)
    
    def _log_trade_to_db(self, symbol, entry_price, exit_price, pnl, reason, signal_snapshot, entry_time=None, quantity=None):
        """
        🔮 Log completed trade to PostgreSQL for ML training.
        
        This stores the signal_snapshot that was active when the trade was entered,
        along with the outcome (P&L), so ML can learn which patterns lead to wins.
        
        Also notifies the AdaptiveWeightLearner for weight adjustment.
        """
        global _data_manager
        if not _data_manager:
            logger.warning("⚠️ _log_trade_to_db called but _data_manager is None! Trade NOT logged for ML.")
            return
        
        logger.info(f"🔮 _log_trade_to_db called: {symbol}, PnL=₹{pnl:.2f}, has_snapshot={signal_snapshot is not None}")
        
        try:
            # Determine option type strictly from symbol suffix (never substring match)
            from src.core.exit_rules import infer_option_leg
            option_type = infer_option_leg(symbol)
            
            # Lineage: stamp EQ + config version onto the closed trade row
            config_version = None
            eq_score = eq_band = eq_conf = regime = None
            q_comps = None
            versions = {
                'strategy': 'HighWinRate',
                'quality': 'entry_quality_v1',
                'execution': 'signal_executor_v1',
            }
            try:
                from src.core.strategy_config_manager import config_manager
                stats = getattr(config_manager, 'get_stats', lambda: {})() or {}
                config_version = stats.get('version') or stats.get('latest_version')
            except Exception:
                pass
            if isinstance(signal_snapshot, dict):
                scores = signal_snapshot.get('scores') or {}
                adaptive = signal_snapshot.get('adaptive') or {}
                eq_obj = adaptive.get('entry_quality') if isinstance(adaptive.get('entry_quality'), dict) else {}
                eq_score = scores.get('entry_quality') or eq_obj.get('quality')
                eq_band = scores.get('entry_quality_band') or eq_obj.get('band')
                eq_conf = scores.get('entry_quality_confidence') or eq_obj.get('confidence')
                regime = (
                    signal_snapshot.get('market_regime')
                    or (signal_snapshot.get('market') or {}).get('regime')
                )
                if eq_obj:
                    q_comps = {
                        'factors': eq_obj.get('factors'),
                        'engines': eq_obj.get('engines'),
                        'confidence_meta': eq_obj.get('confidence_meta'),
                    }

            trade_data = {
                'timestamp': datetime.now(IST),
                'symbol': symbol,
                'contract_type': option_type,
                'action': 'SELL',  # Closing fill (entry was BUY); analytics Side uses BUY
                'quantity': int(quantity) if quantity is not None else 10,
                'price': exit_price,
                'order_id': f"ML-{int(time.time())}-{random.randint(100, 999)}",
                'strategy_id': 'paper_trade',
                'pnl': pnl,
                'signal_snapshot': signal_snapshot,
                'entry_price': entry_price,
                'exit_price': exit_price,
                'exit_reason': reason,
                'entry_time': entry_time,
                'config_version': config_version,
                'entry_quality_score': eq_score,
                'entry_quality_band': eq_band,
                'entry_quality_confidence': eq_conf,
                'market_regime': regime,
                'quality_components': q_comps,
                'decision_versions': versions,
            }
            
            _data_manager.log_trade(trade_data)
            logger.info(f"🔮 Trade logged to DB for ML training: {symbol} P&L=₹{pnl:.2f}")
            # AdaptiveWeightLearner SSOT: GlobalTradingManager.exit_trade (avoids double-count)
            
        except Exception as e:
            logger.warning(f"Failed to log trade to DB: {e}")
    
    # ==========================================================================
    # 📐 POSITION SIZING HELPERS (v2.0)
    # ==========================================================================
    
    def _extract_instrument(self, symbol: str) -> str:
        """
        Extract base instrument from option symbol.
        
        Examples:
            CRUDEOIL25JUL5500CE -> CRUDEOIL
            NIFTY25JUL24000CE -> NIFTY
            BANKNIFTY25JUL51000PE -> BANKNIFTY
        """
        # Known instrument prefixes
        instruments = [
            'CRUDEOIL', 'CRUDEOILM', 'NATURALGAS', 
            'GOLD', 'GOLDM', 'SILVER', 'SILVERM',
            'COPPER', 'ZINC', 'ALUMINIUM',
            'BANKNIFTY', 'NIFTY', 'FINNIFTY', 'MIDCPNIFTY',
            'SENSEX', 'BANKEX'
        ]
        
        symbol_upper = symbol.upper()
        for inst in sorted(instruments, key=len, reverse=True):  # Match longest first
            if symbol_upper.startswith(inst):
                return inst
        
        # Fallback: return first alphabetic characters
        import re
        match = re.match(r'^([A-Z]+)', symbol_upper)
        return match.group(1) if match else symbol
    
    def _calculate_win_rate(self) -> float:
        """Calculate current win rate from stats."""
        with self.lock:
            wins = self.stats.get('win_count', 0)
            losses = self.stats.get('loss_count', 0)
            total = wins + losses
            if total == 0:
                return 0.50  # Default 50% if no history
            return wins / total
    
    def _get_avg_win(self) -> float:
        """Get average winning trade amount."""
        # Calculate from order history if available
        try:
            with self.lock:
                wins = [o for o in self.orders if o.get('side') == 'SELL' and o.get('pnl', 0) > 0]
                if wins:
                    return sum(o.get('pnl', 0) for o in wins) / len(wins)
        except Exception:
            pass
        
        # Default: assume 2:1 risk-reward
        return 200.0  # ₹200 average win per lot
    
    def _get_avg_loss(self) -> float:
        """Get average losing trade amount."""
        try:
            with self.lock:
                losses = [o for o in self.orders if o.get('side') == 'SELL' and o.get('pnl', 0) < 0]
                if losses:
                    return abs(sum(o.get('pnl', 0) for o in losses) / len(losses))
        except Exception:
            pass
        
        # Default: assume 1 unit risk
        return 100.0  # ₹100 average loss per lot
    
    def _record_order(
        self,
        order_id,
        symbol,
        side,
        qty,
        price,
        mode='AUTO-STRATEGY',
        signal_source='STRATEGY',
        slippage=0.0,
        reason=None,
        signal_snapshot=None,
        pnl=None,
        gross_pnl=None,
        net_pnl=None,
        charges=None,
        round_trip_charges=None,
        status='FILLED',
        event_phase=None,
        detail=None,
    ):
        """Record order/audit row and emit to WebSocket.

        status: FILLED (execution) | REJECTED (signal veto, no balance change)
        event_phase: SIGNAL | REJECTION | EXECUTION — for Paper Trade audit clarity
        """
        status_u = str(status or 'FILLED').upper()
        if status_u == 'FILLED' and is_entry_gate_reject_reason(reason):
            # Final fence: never emit FILLED + entry_quality_reject
            status_u = 'REJECTED'
            event_phase = 'REJECTION'  # override caller phase — reject is not EXECUTION
            logger.error(
                f"[PAPER AUDIT] Refusing FILLED stamp for gate reason={reason} on {symbol}; forcing REJECTED"
            )

        phase = event_phase or ('EXECUTION' if status_u == 'FILLED' else 'REJECTION')
        charges_dict = charges or {
            'brokerage': 0.0, 'stt_ctt': 0.0, 'exchange_txn_charge': 0.0,
            'sebi_fee': 0.0, 'stamp_duty': 0.0, 'gst': 0.0, 'total': 0.0,
        }
        try:
            px = float(price or 0.0)
        except (TypeError, ValueError):
            px = 0.0
        try:
            qn = int(qty or 0)
        except (TypeError, ValueError):
            qn = 0
        order_entry = {
            # Wall-clock IST (VPS container is UTC; naive now() looked like GMT on Paper Trade)
            'timestamp': datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S'),
            'order_id': order_id,
            'symbol': symbol,
            'side': side,
            'qty': qn,
            'price': px,
            'order_type': 'MARKET',
            'status': status_u,
            'event_phase': phase,
            'mode': mode,
            'total_cost': px * qn if status_u == 'FILLED' else 0.0,
            'signal_source': signal_source,
            'slippage': slippage if status_u == 'FILLED' else 0.0,
            'slippage_cost': (slippage * qn) if status_u == 'FILLED' else 0.0,
            'charges': charges_dict if status_u == 'FILLED' else {
                'brokerage': 0.0, 'stt_ctt': 0.0, 'exchange_txn_charge': 0.0,
                'sebi_fee': 0.0, 'stamp_duty': 0.0, 'gst': 0.0, 'total': 0.0,
            },
            'charges_total': float(charges_dict.get('total', 0.0)) if status_u == 'FILLED' else 0.0,
            'round_trip_charges': (
                float(round_trip_charges) if round_trip_charges is not None else float(charges_dict.get('total', 0.0))
            ) if status_u == 'FILLED' else 0.0,
            'reason': reason,
            'detail': detail,
            'pnl': 0.0 if status_u != 'FILLED' else (pnl if pnl is not None else 0.0),
            'gross_pnl': 0.0 if status_u != 'FILLED' else (
                gross_pnl if gross_pnl is not None else (pnl if pnl is not None else 0.0)
            ),
            'net_pnl': 0.0 if status_u != 'FILLED' else (
                net_pnl if net_pnl is not None else (pnl if pnl is not None else 0.0)
            ),
        }
        
        with self.lock:
            self.orders.append(order_entry)
            if len(self.orders) > 100:
                self.orders.pop(0)
        
        # Emit to WebSocket if available
        if self.sio:
            try:
                self.sio.start_background_task(self.sio.emit, 'order_update', order_entry)
            except Exception:
                pass
        
        # Persist to log file (automatically disabled in pytest unless log_dir/persist_orders set)
        if getattr(self, '_persist_orders', True):
            try:
                today = datetime.now(IST).strftime('%Y%m%d')
                target_dir = getattr(self, 'log_dir', Path('logs'))
                log_file = Path(target_dir) / f"paper-orders-{today}.jsonl"
                log_file.parent.mkdir(parents=True, exist_ok=True)
                
                import json
                with open(log_file, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(order_entry) + '\n')
            except Exception:
                pass

        # Lifecycle Audit V1 — FILLED only (rejects handled in record_rejection)
        if status_u == 'FILLED' and not _is_test_runtime():
            try:
                from src.core.order_lifecycle_audit import emit_paper_fill_chain
                emit_paper_fill_chain(
                    symbol=str(symbol),
                    action=str(side or '').upper(),
                    price=float(px),
                    quantity=int(qn),
                    reason_code=str(reason) if reason else None,
                    order_id=str(order_id),
                    mode="paper",
                    metadata={"signal_source": signal_source},
                )
            except Exception as life_err:
                logger.debug(f"lifecycle fill emit skipped: {life_err}")
    
    def get_stats(self):
        """Get current trading statistics."""
        return {
            'success': True,
            'enabled': self.enabled,
            'stats': self.stats,
            'balance': self.balance,
            'positions_count': len(self.positions),
            'orders_count': len(self.orders)
        }
    
    def get_orders(self):
        """Get order history."""
        with self.lock:
            return list(self.orders)
    
    def get_positions(self):
        """Get current positions."""
        with self.lock:
            return dict(self.positions)
    
    def reset(self, new_balance=500000.0):
        """Reset paper trader to initial state."""
        with self.lock:
            self.balance = new_balance
            self.positions.clear()
            self.orders.clear()
            self.stats = {
                'total_pnl': 0.0,
                'gross_pnl': 0.0,
                'net_pnl': 0.0,
                'total_charges': 0.0,
                'unrealized_pnl': 0.0,
                'trades_today': 0,
                'entries_today': 0,
                'win_count': 0,
                'loss_count': 0,
                'win_rate': 0.0,
                'open_positions': 0,
                'current_streak': 0,
                'max_win_streak': 0,
                'max_loss_streak': 0,
                'streak_type': 'none'
            }
        logger.info(f"[PAPER TRADE] Account reset to ₹{new_balance:,.2f}")

    def _record_prometheus_metrics(self, side: str, symbol: str, pnl: float, slippage: float):
        """
        📊 Record trade metrics to Prometheus for Grafana dashboards.
        
        Metrics recorded:
        - trades_total: Counter of all trades
        - daily_pnl: Current daily P&L
        - open_positions: Number of open positions
        - trade_pnl: P&L of last trade
        - slippage: Slippage amount (new metric)
        - win_rate: Current win rate percentage
        """
        if not PROMETHEUS_AVAILABLE:
            return
        
        try:
            metrics = get_metrics()
            if not metrics:
                return
            
            # Record trade
            metrics.record_trade(
                side=side,
                symbol=symbol,
                pnl=pnl,
                mode='paper',
                status='executed'
            )
            
            # Update daily P&L
            metrics.set_daily_pnl(self.stats['total_pnl'], mode='paper')
            
            # Update open positions count
            metrics.set_open_positions(len(self.positions), mode='paper')
            
            # Record slippage if available
            if hasattr(metrics, 'slippage_total'):
                metrics.slippage_total.labels(mode='paper').inc(slippage)
            
            # Record win rate if available
            if hasattr(metrics, 'win_rate'):
                metrics.win_rate.labels(mode='paper').set(self.stats['win_rate'])
            
            logger.debug(f"📊 Prometheus metrics recorded: {side} {symbol}, P&L=₹{pnl:.2f}")
            
        except Exception as e:
            logger.debug(f"Failed to record Prometheus metrics: {e}")
