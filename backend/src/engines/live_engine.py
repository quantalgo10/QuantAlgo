import atexit
import logging
import os
import threading
import time
from datetime import datetime
from functools import wraps

import pytz

from src.engines.global_trader import GlobalTradingManager
from src.utils.trade_logger import get_trade_logger
from src.utils.websocket_helpers import safe_emit_from_thread
from src.utils.notifier import get_notifier
from src.validators.order_validator import OrderValidator

# 📊 Prometheus metrics integration
try:
    from src.core.metrics import get_metrics, PROMETHEUS_AVAILABLE
except ImportError:
    PROMETHEUS_AVAILABLE = False
    def get_metrics(): return None

logger = logging.getLogger(__name__)
trade_logger = get_trade_logger()

# 🔄 Retry configuration (v9.2)
def _safe_int(val: str, default: int) -> int:
    """Safely parse int from env var with fallback (v9.2)"""
    try:
        return int(val)
    except (ValueError, TypeError):
        logger.warning(f"⚠️ Invalid int env var '{val}', using default {default}")
        return default

def _safe_float(val: str, default: float) -> float:
    """Safely parse float from env var with fallback (v9.2)"""
    try:
        return float(val)
    except (ValueError, TypeError):
        logger.warning(f"⚠️ Invalid float env var '{val}', using default {default}")
        return default

MAX_ORDER_RETRIES = _safe_int(os.getenv('MAX_ORDER_RETRIES', '3'), 3)
RETRY_DELAY_SECONDS = _safe_float(os.getenv('RETRY_DELAY_SECONDS', '0.5'), 0.5)
BROKER_API_TIMEOUT = _safe_float(os.getenv('BROKER_API_TIMEOUT', '10.0'), 10.0)


def retry_broker_order(max_retries: int = MAX_ORDER_RETRIES, delay: float = RETRY_DELAY_SECONDS):
    """
    🔄 Decorator for retrying broker orders with exponential backoff (v9.2)
    
    Retries on network errors, not on business logic rejections (insufficient funds, etc.)
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    result = func(*args, **kwargs)
                    # Check if result indicates a retryable error
                    if result and isinstance(result, dict):
                        error = result.get('error', '') or result.get('message', '')
                        # Don't retry business logic errors
                        if any(x in str(error).lower() for x in ['insufficient', 'fund', 'margin', 'limit', 'reject']):
                            return result
                    return result
                except (ConnectionError, TimeoutError, OSError) as e:
                    last_exception = e
                    wait_time = delay * (2 ** attempt)  # Exponential backoff
                    logger.warning(f"🔄 Order attempt {attempt + 1}/{max_retries} failed: {e}. Retrying in {wait_time:.1f}s...")
                    time.sleep(wait_time)
                except Exception as e:
                    # Non-retryable error
                    logger.error(f"❌ Order failed with non-retryable error: {e}")
                    raise
            
            # All retries exhausted
            logger.error(f"❌ Order failed after {max_retries} attempts")
            if last_exception:
                raise last_exception
            return None
        return wrapper
    return decorator


class LiveTradingEngine:
    """Live Trading Engine for MCX Crude Oil Options"""

    def __init__(self, websocket_instance):
        self.ws = websocket_instance  # Reference to CrudeATMWebSocket
        
        # 🚀 Default to PAPER trading mode - user must explicitly enable live trading
        # This prevents accidental live trades when broker is connected
        self.is_live_trading = False  # Default to paper mode
        
        self.trades_today = 0
        self.daily_pnl = 0
        self.total_pnl = 0

        # 🎯 GLOBAL TRADING MANAGER - REAL TRADING LOGIC
        self.global_trader = GlobalTradingManager()
        # Set parent reference for performance updates
        self.global_trader.parent_mcx = websocket_instance

        # 📊 CONFIGURABLE RISK LIMITS (env defaults, Postgres overlay)
        self.max_trades_per_day = _safe_int(os.getenv('MAX_TRADES_PER_DAY', '50'), 50)
        self.daily_profit_target = _safe_float(os.getenv('DAILY_PROFIT_TARGET', '50000'), 50000)
        self.daily_loss_limit = _safe_float(os.getenv('DAILY_LOSS_LIMIT', '25000'), 25000)
        self.min_order_gap_seconds = _safe_int(os.getenv('MIN_ORDER_GAP_SECONDS', '5'), 5)
        self.last_order_time = 0
        self.max_risk_per_trade = _safe_float(os.getenv('MAX_RISK_PER_TRADE', '0.02'), 0.02)  # 2% default

        # Overlay persisted Postgres risk_settings when available
        try:
            from src.core.risk_settings_store import load_risk_settings
            _rs = load_risk_settings() or {}
            if _rs.get('max_trades_per_day') is not None:
                self.max_trades_per_day = int(_rs['max_trades_per_day'])
            if _rs.get('daily_profit_target') is not None:
                self.daily_profit_target = float(_rs['daily_profit_target'])
            if _rs.get('daily_loss_limit') is not None:
                self.daily_loss_limit = float(_rs['daily_loss_limit'])
            if _rs.get('max_risk_per_trade') is not None:
                self.max_risk_per_trade = float(_rs['max_risk_per_trade'])
            if _rs.get('min_order_gap_seconds') is not None:
                self.min_order_gap_seconds = int(_rs['min_order_gap_seconds'])
        except Exception as _rs_err:
            logger.debug(f"risk_settings DB overlay skipped: {_rs_err}")
        
        # 🛡️ Daily loss / profit tracking
        self._daily_loss_exceeded = False
        self._daily_profit_reached = False
        # Suspend new live BUYs without flipping trading mode (e.g. insufficient funds)
        self._live_entries_suspended = False
        self._live_entries_suspend_reason = None

        # 🔒 Thread safety (v9.2) - Protect shared state from race conditions
        self._state_lock = threading.RLock()

        # Live trading state
        self.active_positions = {}
        self.entry_prices = {}
        # Signals to SignalExecutor that live EXIT finalization (global_trader + strategy reset)
        # happens ONLY after broker confirms the SELL order in _async_place_exit.
        self._manages_async_exit_state = True
        
        # � v10.0: Register callback for broker fill price updates
        self._register_fill_price_callback()
        
        # � Position rreconciliation (v9.1)
        self._reconciliation_thread = None
        self._stop_reconciliation = None
        
        # 🛑 Track active order threads for graceful shutdown (v9.2)
        self._active_order_threads = []
        self._shutdown_event = threading.Event()
        
        # Register shutdown hook (v9.2)
        atexit.register(self._graceful_shutdown)

        # Check if broker is connected for logging
        has_broker = hasattr(websocket_instance, 'broker') and websocket_instance.broker is not None
        if has_broker:
            logger.info("🚀 LIVE TRADING ENGINE INITIALIZED - BROKER CONNECTED")
            logger.info(f"📊 Risk Limits: max_trades={self.max_trades_per_day}, daily_loss=₹{self.daily_loss_limit}, profit_target=₹{self.daily_profit_target}")
            # Start position reconciliation
            self._start_reconciliation_loop()
        else:
            logger.info("📄 PAPER TRADING ENGINE INITIALIZED - No broker connected")
            logger.info("🔌 Connect broker to enable live trading")

    def _register_fill_price_callback(self):
        """🔧 v10.0: Register callback with broker to get actual fill prices (ATP)."""
        try:
            if hasattr(self.ws, 'broker') and self.ws.broker:
                self.ws.broker.set_fill_price_callback(self.update_entry_price_from_fill)
                logger.info("✅ Registered fill price callback with broker for ATP sync")
        except Exception as e:
            logger.warning(f"⚠️ Could not register fill callback: {e}")

    def can_trade(self) -> bool:
        """Check if live trading is allowed with safety checks (v9.2)"""
        
        # 🛡️ CHECK 1: Daily loss limit (v9.2 - integrated)
        if self.check_daily_loss_limit():
            logger.warning("🛡️ CAN_TRADE FAILED: Daily loss limit exceeded")
            return False

        # 🛡️ CHECK 1b: Daily profit target — stop new entries when target hit
        if self.check_daily_profit_target():
            logger.warning("🛡️ CAN_TRADE FAILED: Daily profit target reached")
            return False

        # 🛡️ CHECK 1c: Operator/system suspension (e.g. insufficient funds) — stay in LIVE mode
        if getattr(self, '_live_entries_suspended', False):
            logger.warning(
                f"🛡️ CAN_TRADE FAILED: Live entries suspended "
                f"({getattr(self, '_live_entries_suspend_reason', 'unknown')})"
            )
            return False
        
        # 🛡️ CHECK 2: Circuit breaker ONLY (not position check)
        # NOTE: Position check (can_start_new_trade) is handled by signal_executor
        # Checking it here fails because signal_executor already called start_trade()
        if self.global_trader:
            cb_status = self.global_trader.get_circuit_breaker_status()
            if cb_status.get('active'):
                logger.warning(f"🛡️ CAN_TRADE FAILED: Circuit breaker active - {cb_status.get('remaining_seconds', 0)}s remaining")
                return False
        
        # 🛡️ CHECK 3: Max trades per day
        if self.trades_today >= self.max_trades_per_day:
            logger.warning(f"🛡️ CAN_TRADE FAILED: Max trades per day reached: {self.trades_today}/{self.max_trades_per_day}")
            return False
        
        # 🛡️ CHECK 4: Trading hours (IST) - FAIL-SAFE: block on error
        try:
            now_ist = datetime.now(pytz.timezone('Asia/Kolkata')).time()
            start = datetime.strptime('09:00', '%H:%M').time()
            end = datetime.strptime('23:30', '%H:%M').time()
            if not (start <= now_ist <= end):
                logger.warning(f"⏰ CAN_TRADE FAILED: Outside trading hours window (09:00-23:30 IST), current: {now_ist}")
                return False
        except Exception as e:
            # v9.2: FAIL-SAFE - Block trading if we can't verify hours
            logger.error(f"🚨 CAN_TRADE FAILED: Trading hours check error - BLOCKING TRADE for safety: {e}")
            return False

        # NOTE: Removed auto-enable of is_live_trading - respect user's mode setting!
        # Mode is set via /api/trading/mode (legacy alias: /api/paper_trade)

        # 🛑 Check shutdown flag (v9.2)
        if self._shutdown_event.is_set():
            logger.warning("🛑 CAN_TRADE FAILED: Shutdown in progress - blocking new trades")
            return False

        logger.debug("✅ CAN TRADE - All safety checks passed")
        return True

    def execute_live_trade(self, option_type: str, signal: str, current_price: float, lifecycle_meta: dict = None, reason: str = None, on_confirmed: callable = None, symbol_key: str = None, on_failed: callable = None):
        """Execute live trade based on strategy signal
        
        Args:
            option_type: 'CE' or 'PE'
            signal: 'BUY' or 'EXIT'
            current_price: Current market price
            lifecycle_meta: Timing metadata for latency tracking
            reason: Reason for the trade
            on_confirmed: Callback function called when broker confirms order (v9.4)
                         Signature: on_confirmed(order_id: str)
            symbol_key: Optional pre-calculated symbol key (v10.2)
        """
        
        # 🔧 v10.0: Ensure fill price callback is registered (may have missed at init)
        self._register_fill_price_callback()
        
        # Initialize lifecycle tracking if not provided
        if lifecycle_meta is None:
            lifecycle_meta = {'t0_signal': time.time()}
        
        lifecycle_meta['t1_dispatch'] = time.time()

        #  COMPREHENSIVE DEBUG LOGGING FOR TRADE EXECUTION
        logger.info("🎯 [TRADE DEBUG] Starting execute_live_trade:")
        logger.info(f"🎯 [TRADE DEBUG] - Option Type: {option_type}")
        logger.info(f"🎯 [TRADE DEBUG] - Signal: {signal}")
        logger.info(f"🎯 [TRADE DEBUG] - Reason: {reason}")
        logger.info(f"🎯 [TRADE DEBUG] - Current Price: ₹{current_price}")
        logger.info(f"🎯 [TRADE DEBUG] - Live Trading Enabled: {self.is_live_trading}")
        logger.info(f"🎯 [TRADE DEBUG] - Broker Available: {self.ws.broker is not None}")
        logger.info(f"🎯 [TRADE DEBUG] - Can Trade Check: {self.can_trade()}")

        # 🚨 CRITICAL PRE-FLIGHT CHECKS
        # (Live trading check moved to specific execution block to allow paper trading)

        if not self.ws.broker:
            logger.error("❌ [TRADE DEBUG] NO BROKER CONNECTION - Cannot place orders")
            return False

        if not hasattr(self.ws, 'token_type_map') or not self.ws.token_type_map:
            logger.error("❌ [TRADE DEBUG] NO TOKEN MAP - Options tokens not loaded")
            return False

        # 🛡️ CHECK: Verify CE/PE tokens are loaded (Phase 2 complete)
        has_ce = any(t == 'CE' for t in self.ws.token_type_map.values())
        has_pe = any(t == 'PE' for t in self.ws.token_type_map.values())
        if not has_ce or not has_pe:
            logger.error(f"❌ [TRADE DEBUG] OPTIONS NOT LOADED - Still in Phase 1. Map: {self.ws.token_type_map}")
            logger.error(f"❌ [TRADE DEBUG] CE loaded: {has_ce}, PE loaded: {has_pe} - Wait for ATM calculation")
            return False

        # 🛡️ RATE LIMITING & ENTRY GATES FOR REAL MONEY
        # ⚠️ CRITICAL: EXIT orders bypass rate limits AND entry risk gates
        # (daily loss limit, max trades/day, circuit breaker, trading hours, shutdown)
        # so an open live position can always be closed by SL, TP, EOD, or emergency exit.
        current_time = time.time()
        is_exit_order = signal in ('SELL', 'EXIT', 'CLOSE', 'EXIT_AND_FLIP')
        
        if not is_exit_order and current_time - self.last_order_time < self.min_order_gap_seconds:
            time_remaining = self.min_order_gap_seconds - (current_time - self.last_order_time)
            logger.warning(f"🛡️ ORDER RATE LIMITED - Wait {time_remaining:.1f}s before next order")
            return False
        elif is_exit_order:
            logger.info("🚨 EXIT ORDER - Bypassing rate limit and entry risk gates for position close")

        if not is_exit_order and not self.can_trade():
            logger.warning("🚫 [TRADE DEBUG] can_trade() returned False - BUY trade blocked")
            return False

        try:
            if not symbol_key:
                symbol_key = f"{option_type}_{self.ws.atm_strike}_{self.ws.expiry}"
            logger.info(f"🎯 [TRADE DEBUG] Symbol Key: {symbol_key}")

            if signal == 'BUY' and symbol_key not in self.active_positions:
                logger.info("🎯 [TRADE DEBUG] Processing BUY signal for new position")

                # Calculate position size
                info = self.ws.ce_info if option_type == "CE" else self.ws.pe_info
                lot_size = int(info.get('lotsize', 100))  # Default MCX lot size
                logger.info(f"🎯 [TRADE DEBUG] Lot size: {lot_size}")

                # BUG-003 / ISSUE-009 FIX: use cached funds API (broker.get_funds_cached())
                # Properly unwrap both Broker envelope {"status": True, "data": {...}} and flat dicts.
                try:
                    funds_resp = self.ws.broker.get_funds_cached() if hasattr(self.ws.broker, 'get_funds_cached') else None
                    available_cash = 0.0

                    if isinstance(funds_resp, dict):
                        payload = funds_resp.get('data') if isinstance(funds_resp.get('data'), dict) else funds_resp
                        cash_val = float(payload.get('availablecash', 0) or 0)
                        margin_val = float(payload.get('availablemargin', 0) or 0)
                        net_val = float(payload.get('net', cash_val) or cash_val)
                        available_cash = margin_val if margin_val > 0 else max(cash_val, net_val)
                    elif getattr(self.ws.broker, 'smart_api', None):
                        raw_rms = (
                            self.ws.broker.get_funds()
                            if hasattr(self.ws.broker, 'get_funds')
                            else self.ws.broker.smart_api.rmsLimit()
                        )
                        logger.info(f"🎯 [TRADE DEBUG] Funds response (fallback): {raw_rms}")
                        if isinstance(raw_rms, dict) and raw_rms.get('status') and isinstance(raw_rms.get('data'), dict):
                            payload = raw_rms['data']
                            available_cash = max(
                                float(payload.get('availablecash', 0) or 0),
                                float(payload.get('availablemargin', 0) or 0),
                                float(payload.get('net', 0) or 0),
                            )

                    logger.info(f"🎯 [TRADE DEBUG] Available cash: ₹{available_cash:.2f}")

                    if available_cash < 1000:  # Minimum ₹1000 required
                        logger.error(f"🚫 BLOCKING ORDER: Insufficient funds ₹{available_cash:.2f} < ₹1000 minimum")
                        return False  # 🛡️ CRITICAL: Block order to prevent broker rejection
                    required_margin = current_price * lot_size * 1.2  # 20% buffer for margin
                    max_affordable_lots = max(1, int(available_cash / required_margin))
                    final_lots = min(max_affordable_lots, 1)  # Start with 1 lot only

                    logger.info(f"💰 Available: ₹{available_cash:.2f}, Required: ₹{required_margin:.2f}, Lots: {final_lots}")

                except Exception as e:
                    logger.warning(f"Could not get funds info: {e}")
                    final_lots = 1  # Default to 1 lot

                # Keep global trade state quantity aligned with the actual order quantity.
                # Without this, UI fallbacks can show the GlobalTradingManager default (100).
                try:
                    if hasattr(self, 'global_trader') and self.global_trader:
                        self.global_trader.trade_quantity = int(final_lots) * int(lot_size)
                except Exception:
                    pass

                # Get token for this active ATM option (prefer direct info token, fallback to token_type_map)
                token_key = str(info.get('token')) if info and info.get('token') else None
                if not token_key:
                    token_key = next((tok for tok, typ in self.ws.token_type_map.items() if typ == option_type), None)
                logger.info(f"🎯 [TRADE DEBUG] Token key found: {token_key}")
                logger.info(f"🎯 [TRADE DEBUG] Token type map: {self.ws.token_type_map}")

                # 🛡️ CRITICAL: Check if token was found
                if not token_key:
                    logger.error(f"❌ [TRADE DEBUG] NO TOKEN FOR {option_type} - token_type_map missing this option type!")
                    logger.error(f"❌ [TRADE DEBUG] Available types: {list(self.ws.token_type_map.values())}")
                    return False

                # 🔧 FIX: Get exchange from option info BEFORE async function (for use in active_positions)
                order_exchange = info.get('exchange', 'MCX')
                logger.info(f"🎯 [TRADE DEBUG] Using exchange: {order_exchange}")

                # 🛡️ CRITICAL FIX: Only place real broker orders in live trading mode
                if token_key and self.ws.broker and self.is_live_trading:
                    # ✅ PRE-TRADE VALIDATION: Prevent broker rejections (fixes 105 Sentry errors)
                    try:
                        validator = OrderValidator(self.ws.broker.smart_api)
                        is_valid, error_msg = validator.validate_order(
                            symbol=info.get('symbol', option_type),
                            quantity=final_lots * lot_size,
                            price=current_price,
                            order_type='BUY',
                            exchange=order_exchange  # Dynamic exchange - no hardcoding!
                        )
                        
                        if not is_valid:
                            logger.warning(f"❌ Order validation failed: {error_msg}")
                            # Emit validation error to frontend UI
                            # BUG-001 FIX: LiveTradingEngine has self.ws.sio, not self.sio
                            try:
                                safe_emit_from_thread(
                                    self.ws.sio,
                                    'validation_error',
                                    {'error': error_msg, 'symbol': info.get('symbol'), 'timestamp': datetime.now().isoformat()},
                                    namespace='/live'
                                )
                            except Exception as emit_err:
                                logger.debug(f"Could not emit validation error: {emit_err}")
                            return False  # Block order before broker rejection
                        
                        logger.info("✅ Order validated - proceeding to broker")
                    except Exception as val_err:
                        logger.error(f"❌ Order validation error (blocking live order for safety): {val_err}")
                        return False
                    
                    logger.info("🚀 [TRADE DEBUG] PLACING LIVE ORDER via broker API (Async)")
                    logger.info(
                        f"🚀 [TRADE DEBUG] Order params: token={token_key}, "
                        f"symbol={info.get('symbol', option_type)}, qty={final_lots * lot_size}, exchange={order_exchange}"
                    )

                    # 🚀 ASYNC EXECUTION: Don't block the WebSocket thread!
                    # BUG-002 FIX: Capture symbol_key NOW (at dispatch time) so the async
                    # thread always rolls back the correct position, even if ATM has rolled.
                    captured_symbol_key = symbol_key
                    def _async_place_order(meta, _sk=captured_symbol_key):
                        meta['t2_broker_send'] = time.time()
                        try:
                            # 🔄 Place BUY order with retry logic (v9.2)
                            # order_exchange is captured from outer scope
                            
                            order_resp = self._place_order_with_retry(
                                symbol_token=str(token_key),
                                trading_symbol=info.get('symbol', option_type),
                                transaction_type='BUY',
                                quantity=final_lots * lot_size,
                                exchange=order_exchange,
                            )
                            
                            meta['t3_broker_ack'] = time.time()
                            
                            # ⏱️ CALCULATE & LOG LATENCY
                            internal_lag = (meta['t1_dispatch'] - meta['t0_signal']) * 1000
                            dispatch_lag = (meta['t2_broker_send'] - meta['t1_dispatch']) * 1000
                            network_lag = (meta['t3_broker_ack'] - meta['t2_broker_send']) * 1000
                            total_latency = (meta['t3_broker_ack'] - meta['t0_signal']) * 1000
                            
                            logger.info(f"🚀 [SPEED REPORT] ⚡ Total: {total_latency:.1f}ms | Internal: {internal_lag:.1f}ms | Dispatch: {dispatch_lag:.1f}ms | Broker Network: {network_lag:.1f}ms")

                            # 📡 EMIT LATENCY UPDATE TO FRONTEND
                            latency_data = {
                                'timestamp': meta['t0_signal'],
                                'total_latency': total_latency,
                                'internal_lag': internal_lag,
                                'dispatch_lag': dispatch_lag,
                                'network_lag': network_lag,
                                'symbol': info.get('symbol', option_type),
                                'order_id': order_resp.get('order_id', 'N/A') if order_resp else 'N/A'
                            }
                            safe_emit_from_thread(self.ws.sio, 'trade_latency_update', latency_data)

                            logger.info(f"🚀 [TRADE DEBUG] Broker order response: {order_resp}")

                            # 🛡️ CHECK IF ORDER WAS SUCCESSFUL
                            if order_resp and order_resp.get('order_id') and not order_resp.get('error'):
                                # ✅ ORDER SUCCESSFUL
                                order_id = order_resp.get('order_id', 'Unknown')
                                logger.info(f"✅ ASYNC ORDER CONFIRMED: ID {order_id}")
                                
                                # Update order ID in the active position record
                                # BUG-002 FIX: Use _sk (dispatch-time key), not outer symbol_key
                                if _sk in self.active_positions:
                                    self.active_positions[_sk]['order_id'] = order_id
                                    self.active_positions[_sk]['status'] = 'CONFIRMED'
                                
                                # 🔄 v9.4: Call confirmation callback to update global_trader and strategy
                                if on_confirmed:
                                    try:
                                        on_confirmed(order_id)
                                        logger.info(f"✅ on_confirmed callback executed for order {order_id}")
                                    except Exception as cb_err:
                                        logger.error(f"❌ on_confirmed callback failed: {cb_err}")
                                
                                # � v9.5:  Update broker's position tracking immediately (don't wait for WebSocket)
                                # This ensures Live Trade page shows positions even if broker WS is slow/disconnected
                                try:
                                    broker = self.ws.broker
                                    if broker and hasattr(broker, '_live_positions') and hasattr(broker, '_positions_lock'):
                                        symbol = info.get('symbol', option_type)
                                        with broker._positions_lock:
                                            if symbol not in broker._live_positions:
                                                broker._live_positions[symbol] = {
                                                    'symbol': symbol,
                                                    'symbol_token': str(token_key),
                                                    'quantity': final_lots * lot_size,
                                                    'avg_price': current_price,
                                                    'ltp': current_price,
                                                    'unrealized_pnl': 0.0,
                                                    'realized_pnl': 0.0,
                                                    'option_type': option_type,
                                                    'exchange': order_exchange,
                                                    '_source': 'live_engine_immediate',
                                                    '_sync_time': time.time()
                                                }
                                            else:
                                                # Add to existing position
                                                pos = broker._live_positions[symbol]
                                                old_qty = pos.get('quantity', 0)
                                                old_avg = pos.get('avg_price', 0)
                                                new_qty = old_qty + (final_lots * lot_size)
                                                if new_qty > 0:
                                                    pos['avg_price'] = ((old_avg * old_qty) + (current_price * final_lots * lot_size)) / new_qty
                                                pos['quantity'] = new_qty
                                        logger.info(f"✅ Updated broker._live_positions for {symbol}: qty={final_lots * lot_size}, price={current_price}")
                                except Exception as pos_err:
                                    logger.warning(f"⚠️ Failed to update broker positions: {pos_err}")
                                
                                # 🚀 v9.5: Emit order_update and position_update events immediately
                                # ⚠️ Note: price here is signal LTP, broker WS will send actual ATP later
                                try:
                                    symbol = info.get('symbol', option_type)
                                    order_entry = {
                                        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                        'order_id': order_id,
                                        'symbol': symbol,
                                        'symbol_token': str(token_key),
                                        'side': 'BUY',
                                        'qty': final_lots * lot_size,
                                        'order_type': 'MARKET',
                                        'price': current_price,  # Signal LTP - will be updated by broker WS with ATP
                                        'status': 'PENDING_FILL',  # Mark as pending until broker confirms with actual price
                                        'reason': reason or 'Strategy Signal',
                                        'source': 'LIVE_ENGINE',
                                    }
                                    safe_emit_from_thread(self.ws.sio, 'order_update', order_entry)
                                    
                                    position_payload = {
                                        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                        'symbol': symbol,
                                        'quantity': final_lots * lot_size,
                                        'avg_price': current_price,
                                        'current_price': current_price,
                                        'unrealized_pnl': 0.0,
                                        'status': 'OPEN',
                                        'source': 'LIVE_ENGINE',
                                        'current_position': symbol,
                                        'entry_price': current_price,
                                    }
                                    safe_emit_from_thread(self.ws.sio, 'position_update', position_payload)
                                    logger.info(f"📡 Emitted order_update and position_update for {symbol}")
                                except Exception as emit_err:
                                    logger.warning(f"⚠️ Failed to emit order/position updates: {emit_err}")
                                
                                # 📝 LOG TO TRADE AUDIT FILE
                                trade_logger.log_order_placed(
                                    symbol=info.get('symbol', option_type),
                                    side='BUY',
                                    quantity=final_lots * lot_size,
                                    price=current_price,
                                    mode='LIVE',
                                    order_id=order_id,
                                    signal_source='STRATEGY',
                                    option_type=option_type,
                                    lots=final_lots,
                                    reason=reason
                                )
                            else:
                                # ❌ ORDER FAILED OR REJECTED
                                error_msg = order_resp.get('error', 'Unknown error') if order_resp else 'No response'
                                logger.warning(f"❌ BROKER ORDER REJECTED (Async): {error_msg}")
                                
                                # 📝 LOG REJECTION
                                trade_logger.log_order_rejected(
                                    symbol=info.get('symbol', option_type),
                                    side='BUY',
                                    quantity=final_lots * lot_size,
                                    price=current_price,
                                    reason=str(error_msg),
                                    mode='LIVE'
                                )

                                # 🚨 Insufficient funds — suspend NEW entries without silently flipping to paper
                                if 'fund' in str(error_msg).lower() or 'insufficient' in str(error_msg).lower():
                                    logger.error(
                                        "💰 INSUFFICIENT FUNDS — suspending new live entries "
                                        "(mode stays LIVE; operator must resolve)"
                                    )
                                    self._live_entries_suspended = True
                                    self._live_entries_suspend_reason = str(error_msg)
                                    try:
                                        safe_emit_from_thread(self.ws.sio if self.ws else None, 'risk_alert', {
                                            'type': 'INSUFFICIENT_FUNDS',
                                            'message': str(error_msg),
                                            'timestamp': time.time(),
                                        })
                                    except Exception:
                                        pass
                                
                                # 🔄 ROLLBACK: Complete rollback across engine, global_trader, and strategy
                                logger.warning("🔄 Async BUY order failed - Rolling back optimistic state")
                                self._rollback_failed_buy(_sk, option_type)
                                if on_failed:
                                    try:
                                        on_failed(error_msg)
                                    except Exception as fail_cb_err:
                                        logger.error(f"❌ on_failed callback failed: {fail_cb_err}")

                        except Exception as e:
                            logger.error(f"❌ ASYNC ORDER EXCEPTION: {e}")
                            import traceback
                            logger.error(traceback.format_exc())
                            self._rollback_failed_buy(_sk, option_type)
                            if on_failed:
                                try:
                                    on_failed(str(e))
                                except Exception as fail_cb_err:
                                    logger.error(f"❌ on_failed callback failed: {fail_cb_err}")
                            logger.warning(f"🔄 Exception rollback completed for {_sk}")


                    # 🛡️ UPDATE ORDER TIME TRACKING (before dispatch to prevent rapid re-entry)
                    self.last_order_time = time.time()
                    
                    # 🔒 Thread-safe state update BEFORE dispatch (v9.3)
                    # Mark as DISPATCHING to prevent duplicate orders while async runs
                    with self._state_lock:
                        self.active_positions[symbol_key] = {
                            'option_type': option_type,
                            'lots': final_lots,
                            'lot_size': lot_size,
                            'entry_price': current_price,
                            'entry_time': datetime.now(),
                            'token': token_key,
                            'symbol': info.get('symbol', option_type),  # 🔧 Store symbol for EXIT
                            'exchange': order_exchange,  # 🔧 Store exchange for EXIT
                            'order_id': 'DISPATCHING',  # Will be updated by async thread
                            'status': 'DISPATCHING',
                            'reason': reason
                        }
                        self.entry_prices[symbol_key] = current_price
                        self.trades_today += 1
                    
                    # Start the order thread (v9.2: track for graceful shutdown)
                    order_thread = threading.Thread(target=_async_place_order, args=(lifecycle_meta,), daemon=True, name=f"Order-{option_type}-{int(time.time())}")
                    order_thread.start()
                    self._active_order_threads.append(order_thread)
                    # Cleanup finished threads
                    self._active_order_threads = [t for t in self._active_order_threads if t.is_alive()]
                    
                    trade_logger.log_position_opened(
                        symbol=info.get('symbol', option_type),
                        side='BUY',
                        quantity=final_lots * lot_size,
                        entry_price=current_price,
                        mode='LIVE',
                        reason=reason
                    )

                    logger.info(f"🚀 LIVE TRADE DISPATCHED (Async): BUY {final_lots} lots {option_type} at ₹{current_price} (Reason: {reason})")
                    return True

                elif token_key:
                    # Paper fills belong exclusively to PaperTrader via SignalExecutor.
                    logger.error(
                        "🚫 LiveEngine.execute_live_trade BUY refused — not in live mode "
                        "(use PaperTrader / SignalExecutor for paper)"
                    )
                    return False
                else:
                    logger.error(f"❌ [TRADE DEBUG] No token key found for {option_type}!")

            elif is_exit_order:
                # Claim the open position under lock (supports ATM-rolled symbol_key lookup
                # and prevents duplicate concurrent SELL orders on consecutive ticks).
                with self._state_lock:
                    resolved_key = symbol_key if symbol_key in self.active_positions else next(
                        (k for k, p in self.active_positions.items() if p.get('option_type') == option_type),
                        None,
                    )
                    if not resolved_key:
                        logger.warning(f"🚫 [EXIT DEBUG] No active {option_type} position found in active_positions")
                        return False
                    position = self.active_positions[resolved_key]
                    if position.get('status') == 'EXITING':
                        logger.warning(f"⏳ [EXIT DEBUG] Exit already in flight for {resolved_key} - skipping duplicate SELL")
                        return False
                    symbol_key = resolved_key
                    if self.ws.broker and self.is_live_trading:
                        position['status'] = 'EXITING'
                    pos_snapshot = dict(position)

                quantity = pos_snapshot['lots'] * pos_snapshot['lot_size']
                entry_price = pos_snapshot['entry_price']
                entry_time = pos_snapshot.get('entry_time')
                duration_seconds = (datetime.now() - entry_time).total_seconds() if entry_time else None

                # Get exchange from position or option info
                info = self.ws.ce_info if option_type == "CE" else self.ws.pe_info
                order_exchange = pos_snapshot.get('exchange') or (info.get('exchange', 'MCX') if info else 'MCX')
                logger.info(f"🎯 [EXIT DEBUG] Using exchange: {order_exchange}")

                # 🛡️ CRITICAL FIX: Only place real broker orders in live trading mode
                if self.ws.broker and self.is_live_trading:
                    pnl = (current_price - entry_price) * quantity
                    pnl_percent = ((current_price - entry_price) / entry_price) * 100 if entry_price else 0

                    # Snapshot everything needed by the async thread (closure safety)
                    _exit_symbol = pos_snapshot.get('symbol', option_type)
                    _exit_token = str(pos_snapshot['token'])
                    _exit_qty = quantity
                    _exit_sk = symbol_key

                    def _async_place_exit(
                        _sym=_exit_symbol, _tok=_exit_token, _qty=_exit_qty,
                        _sk=_exit_sk, _ep=entry_price, _pnl=pnl, _pnl_pct=pnl_percent,
                        _dur=duration_seconds, _exch=order_exchange, _pos=pos_snapshot
                    ):
                        try:
                            order_resp = self._place_order_with_retry(
                                symbol_token=_tok,
                                trading_symbol=_sym,
                                transaction_type='SELL',
                                quantity=_qty,
                                exchange=_exch,
                            )

                            # NOTE: Do NOT update self.last_order_time on EXIT — last_order_time
                            # enforces min_order_gap_seconds between BUY entries so an EXIT_AND_FLIP
                            # can immediately open the opposite leg once the exit is confirmed.

                            # 🛡️ VERIFY BROKER ACTUALLY ACCEPTED THE EXIT ORDER
                            if order_resp and order_resp.get('order_id') and not order_resp.get('error'):
                                exit_order_id = order_resp.get('order_id')
                                self._finalize_confirmed_exit(
                                    symbol_key=_sk,
                                    option_type=option_type,
                                    exit_price=current_price,
                                    pnl=_pnl,
                                    reason=reason or signal,
                                )

                                if on_confirmed:
                                    try:
                                        on_confirmed(exit_order_id)
                                    except Exception as cb_err:
                                        logger.error(f"❌ Exit on_confirmed callback failed: {cb_err}")

                                # 📝 LOG POSITION CLOSE TO AUDIT FILE
                                trade_logger.log_order_placed(
                                    symbol=_sym, side='SELL', quantity=_qty, price=current_price,
                                    mode='LIVE', order_id=exit_order_id,
                                    signal_source='STRATEGY', reason=reason
                                )
                                trade_logger.log_position_closed(
                                    symbol=_sym, side='SELL', quantity=_qty,
                                    entry_price=_ep, exit_price=current_price, pnl=_pnl,
                                    pnl_percent=_pnl_pct, mode='LIVE',
                                    exit_reason=reason or 'EXIT_SIGNAL', duration_seconds=_dur
                                )

                                logger.info(f"💰 LIVE TRADE CLOSED: SELL {_pos.get('lots')} lots {option_type} at ₹{current_price} (Reason: {reason})")
                                logger.info(f"📈 TRADE P&L: ₹{_pnl:,.0f} | Daily P&L: ₹{self.daily_pnl:,.0f}")
                                logger.info(f"📊 Order Response: {order_resp}")

                                # Update broker position tracking
                                try:
                                    broker = self.ws.broker
                                    if broker and hasattr(broker, '_live_positions') and hasattr(broker, '_positions_lock'):
                                        with broker._positions_lock:
                                            if _sym in broker._live_positions:
                                                pos = broker._live_positions[_sym]
                                                pos['quantity'] = pos.get('quantity', 0) - _qty
                                                pos['realized_pnl'] = pos.get('realized_pnl', 0) + _pnl
                                                if pos['quantity'] <= 0:
                                                    del broker._live_positions[_sym]
                                                    logger.info(f"✅ Removed closed position from broker._live_positions: {_sym}")
                                                else:
                                                    logger.info(f"✅ Updated broker._live_positions for {_sym}: qty={pos['quantity']}")
                                except Exception as pos_err:
                                    logger.warning(f"⚠️ Failed to update broker positions on EXIT: {pos_err}")

                                # Emit WebSocket events
                                try:
                                    order_entry = {
                                        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                        'order_id': exit_order_id,
                                        'symbol': _sym, 'symbol_token': _tok, 'side': 'SELL',
                                        'qty': _qty, 'order_type': 'MARKET', 'price': current_price,
                                        'status': 'COMPLETE', 'reason': reason or 'EXIT Signal', 'source': 'LIVE_ENGINE',
                                    }
                                    safe_emit_from_thread(self.ws.sio, 'order_update', order_entry)
                                    position_payload = {
                                        'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                        'symbol': _sym, 'quantity': 0, 'avg_price': _ep,
                                        'current_price': current_price, 'unrealized_pnl': 0.0,
                                        'realized_pnl': _pnl, 'status': 'CLOSED', 'source': 'LIVE_ENGINE',
                                        'current_position': None, 'entry_price': _ep,
                                    }
                                    safe_emit_from_thread(self.ws.sio, 'position_update', position_payload)
                                    logger.info(f"📡 Emitted order_update and position_update for EXIT {_sym}")
                                except Exception as emit_err:
                                    logger.warning(f"⚠️ Failed to emit order/position updates on EXIT: {emit_err}")

                                self._record_prometheus_trade_metrics(
                                    side='SELL', symbol=_sym, pnl=_pnl, mode='live', duration_seconds=_dur
                                )
                            else:
                                err_msg = order_resp.get('error', 'Unknown broker rejection') if order_resp else 'Empty broker response'
                                logger.error(f"❌ LIVE EXIT REJECTED BY BROKER for {_sym}: {err_msg} - Keeping position OPEN and managed!")
                                self._release_failed_exit_claim(
                                    symbol_key=_sk, error_msg=str(err_msg),
                                    symbol=_sym, quantity=_qty, price=current_price,
                                )
                                if on_failed:
                                    try:
                                        on_failed(str(err_msg))
                                    except Exception as fail_cb_err:
                                        logger.error(f"❌ Exit on_failed callback failed: {fail_cb_err}")

                        except Exception as exit_err:
                            logger.error(f"❌ ASYNC EXIT ORDER EXCEPTION: {exit_err}")
                            import traceback
                            logger.error(traceback.format_exc())
                            self._release_failed_exit_claim(
                                symbol_key=_sk, error_msg=str(exit_err),
                                symbol=_sym, quantity=_qty, price=current_price,
                            )
                            if on_failed:
                                try:
                                    on_failed(str(exit_err))
                                except Exception as fail_cb_err:
                                    logger.error(f"❌ Exit on_failed callback failed: {fail_cb_err}")

                    exit_thread = threading.Thread(target=_async_place_exit, daemon=True, name=f"Exit-{option_type}-{int(time.time())}")
                    exit_thread.start()
                    self._active_order_threads.append(exit_thread)
                    self._active_order_threads = [t for t in self._active_order_threads if t.is_alive()]

                    logger.info(f"🚀 LIVE EXIT DISPATCHED (Async): SELL {quantity} {option_type} at ₹{current_price} (Reason: {reason})")
                    return True

                else:
                    logger.error(
                        "🚫 LiveEngine.execute_live_trade SELL refused — not in live mode "
                        "(use PaperTrader for paper exits)"
                    )
                    # Drop any leftover non-live ghost claim so it cannot block later exits
                    with self._state_lock:
                        if symbol_key in self.active_positions and not self.is_live_trading:
                            self.active_positions.pop(symbol_key, None)
                            self.entry_prices.pop(symbol_key, None)
                    return False

        except Exception as e:
            logger.error(f"❌ Live trade execution error: {e}")
            import traceback
            logger.error(traceback.format_exc())

        return False

    def _get_strategy_for_leg(self, option_type: str):
        """Resolve the strategy instance managing CE or PE (from explicit map or ws)."""
        by_leg = getattr(self, '_last_strategy_by_leg', None) or {}
        if option_type in by_leg and by_leg[option_type] is not None:
            return by_leg[option_type]
        attr = 'strategy_ce' if option_type == 'CE' else 'strategy_pe'
        return getattr(self.ws, attr, None) if self.ws else None

    def _rollback_failed_buy(self, symbol_key: str, option_type: str):
        """Roll back optimistic state across engine, global_trader, and strategy when BUY fails."""
        with self._state_lock:
            if symbol_key in self.active_positions:
                del self.active_positions[symbol_key]
                logger.warning(f"🔄 Removed failed BUY position from active_positions: {symbol_key}")
            if symbol_key in self.entry_prices:
                del self.entry_prices[symbol_key]
            if self.trades_today > 0:
                self.trades_today -= 1
                logger.warning(f"🔄 Decremented trades_today to {self.trades_today}")

        if self.global_trader:
            try:
                with self.global_trader._lock:
                    if self.global_trader.current_trade == option_type:
                        self.global_trader.current_trade = None
                        self.global_trader.trade_entry_price = None
                        self.global_trader.trade_entry_time = None
                        self.global_trader.trade_type = None
                        self.global_trader.trade_symbol = None
                        self.global_trader.trade_order_id = None
                        logger.warning(f"🔄 Rolled back global_trader state for {option_type}")
            except Exception as rb_err:
                logger.error(f"❌ Rollback of global_trader failed: {rb_err}")

        strat = self._get_strategy_for_leg(option_type)
        if strat is not None:
            try:
                strat.trade_state = 'IDLE'
                strat.entry_price = None
                strat.entry_time = None
                strat.last_signal_time = None
                logger.warning(f"🔄 Rolled back {option_type} strategy state to IDLE")
            except Exception as st_err:
                logger.error(f"❌ Rollback of strategy state failed: {st_err}")

    def _finalize_confirmed_exit(self, symbol_key: str, option_type: str, exit_price: float, pnl: float, reason: str):
        """Commit position closure across engine, global_trader, and strategy ONLY after broker confirms SELL."""
        with self._state_lock:
            if symbol_key in self.active_positions:
                del self.active_positions[symbol_key]
            if symbol_key in self.entry_prices:
                del self.entry_prices[symbol_key]
            self.daily_pnl += pnl
            self.total_pnl += pnl

        if self.global_trader:
            try:
                if self.global_trader.current_trade == option_type:
                    self.global_trader.exit_trade(exit_price, reason or 'STRATEGY_SIGNAL')
            except Exception as gt_err:
                logger.error(f"❌ Failed to finalize global_trader exit for {option_type}: {gt_err}")

        strat = self._get_strategy_for_leg(option_type)
        if strat is not None:
            try:
                strat.trade_state = 'IDLE'
                strat.entry_price = None
                strat.entry_time = None
            except Exception as st_err:
                logger.error(f"❌ Failed to reset {option_type} strategy after confirmed exit: {st_err}")

    def _release_failed_exit_claim(self, symbol_key: str, error_msg: str, symbol: str, quantity: int, price: float):
        """Release EXITING claim when broker rejects/errors on SELL so position stays open and managed."""
        with self._state_lock:
            if symbol_key in self.active_positions:
                self.active_positions[symbol_key]['status'] = 'CONFIRMED'

        try:
            trade_logger.log_order_rejected(
                symbol=symbol, side='SELL', quantity=quantity,
                price=price, reason=error_msg, mode='LIVE'
            )
        except Exception:
            pass

        try:
            safe_emit_from_thread(self.ws.sio if self.ws else None, 'risk_alert', {
                'type': 'EXIT_ORDER_REJECTED',
                'symbol': symbol,
                'message': f'Broker rejected EXIT order for {symbol}: {error_msg}',
                'timestamp': time.time(),
            })
        except Exception:
            pass

    def force_test_trade(self):
        """Disabled for safety: never bypass paper mode or static-IP checks."""
        logging.error("🛑 force_test_trade is disabled; use paper mode or verified VPS static IP for live orders")
        return False

    def _place_order_with_retry(self, symbol_token: str, trading_symbol: str, 
                                  transaction_type: str, quantity: int,
                                  exchange: str = "MCX") -> dict:
        """
        🔄 Place broker order with retry logic (v9.2)
        
        Retries on network errors with exponential backoff.
        Does NOT retry on business logic errors (insufficient funds, etc.)
        """
        last_error = None
        
        for attempt in range(MAX_ORDER_RETRIES):
            try:
                logger.info(f"🔄 Order attempt {attempt + 1}/{MAX_ORDER_RETRIES} on {exchange}")
                
                order_resp = self.ws.broker.place_market_order(
                    symbol_token=symbol_token,
                    trading_symbol=trading_symbol,
                    transaction_type=transaction_type,
                    quantity=quantity,
                    exchange=exchange,
                )
                
                # Check for retryable errors
                if order_resp:
                    error_msg = str(order_resp.get('error', '') or order_resp.get('message', '')).lower()
                    
                    # Don't retry business logic errors
                    if any(x in error_msg for x in ['insufficient', 'fund', 'margin', 'limit', 'reject', 'invalid']):
                        logger.warning(f"❌ Order rejected (not retrying): {error_msg}")
                        return order_resp
                    
                    # Success or unknown response - return it
                    if order_resp.get('order_id') or not error_msg:
                        return order_resp
                    
                    # Retryable error
                    logger.warning(f"⚠️ Retryable error: {error_msg}")
                    last_error = error_msg
                else:
                    return order_resp
                    
            except (ConnectionError, TimeoutError, OSError) as e:
                last_error = str(e)
                logger.warning(f"🔄 Network error on attempt {attempt + 1}: {e}")
            except Exception as e:
                # Non-retryable exception
                logger.error(f"❌ Order failed with exception: {e}")
                return {'error': str(e), 'order_id': None}
            
            # Wait before retry (exponential backoff)
            if attempt < MAX_ORDER_RETRIES - 1:
                wait_time = RETRY_DELAY_SECONDS * (2 ** attempt)
                logger.info(f"⏳ Waiting {wait_time:.1f}s before retry...")
                time.sleep(wait_time)
        
        # All retries exhausted
        logger.error(f"❌ Order failed after {MAX_ORDER_RETRIES} attempts. Last error: {last_error}")
        return {'error': f'Failed after {MAX_ORDER_RETRIES} retries: {last_error}', 'order_id': None}

    def update_entry_price_from_fill(self, symbol: str, fill_price: float, transaction_type: str):
        """
        🔧 v10.0: Update entry_price with ACTUAL broker fill price (ATP).
        This fixes P&L calculation mismatch between app and broker.
        
        Args:
            symbol: Trading symbol (e.g., 'NIFTY06JAN2626150CE')
            fill_price: Actual average fill price from broker
            transaction_type: 'BUY' or 'SELL'
        """
        if transaction_type != 'BUY':
            return  # Only update entry price on BUY fills

        try:
            fill_price = float(fill_price)
        except (TypeError, ValueError):
            return
        if fill_price <= 0:
            return

        try:
            matched = None
            with self._state_lock:
                # Find matching position by symbol
                for symbol_key, position in self.active_positions.items():
                    if position.get('symbol') == symbol:
                        old_price = float(position.get('entry_price') or 0)
                        position['entry_price'] = fill_price
                        self.entry_prices[symbol_key] = fill_price
                        matched = (symbol_key, position.get('option_type'), old_price)
                        break

            if matched is None:
                logger.debug(f"⚠️ No active position found for symbol {symbol} to update fill price")
                return

            _symbol_key, option_type, old_price = matched

            # SL/TP/PnL read strategy + global_trader, not only active_positions.
            if self.global_trader and option_type:
                try:
                    with self.global_trader._lock:
                        if self.global_trader.current_trade == option_type:
                            self.global_trader.trade_entry_price = fill_price
                except Exception as gt_err:
                    logger.warning(f"⚠️ ATP sync to global_trader failed: {gt_err}")

            strat = self._get_strategy_for_leg(option_type) if option_type else None
            if strat is not None and getattr(strat, 'trade_state', None) == 'OPEN':
                strat.entry_price = fill_price
                # Next check_exit rebuilds stop/target from ATP (not the signal LTP).
                strat._tracked_entry_for_exit = None

            logger.info(
                f"💰 [FILL PRICE UPDATE] {symbol}: "
                f"Signal Price ₹{old_price:.2f} → ATP ₹{fill_price:.2f} "
                f"(Slippage: ₹{fill_price - old_price:.2f})"
            )
        except Exception as e:
            logger.error(f"❌ Error updating entry price from fill: {e}")

    def get_status(self) -> dict:
        """Get live trading status"""
        return {
            'is_live_trading': self.is_live_trading,
            'trades_today': self.trades_today,
            'daily_pnl': self.daily_pnl,
            'total_pnl': self.total_pnl,
            'active_positions': len(self.active_positions),
            'position_details': self.active_positions,
            'can_trade': self.can_trade(),
            'daily_loss_exceeded': self._daily_loss_exceeded,
            'circuit_breaker': self.global_trader.get_circuit_breaker_status() if self.global_trader else None,
            'thread_health': self.get_thread_health(),  # v9.2
        }

    def print_trading_status(self):
        """🔍 COMPREHENSIVE TRADING STATUS FOR DEBUGGING"""
        print("\n" + "=" * 60)
        print("🔍 COMPREHENSIVE TRADING STATUS DEBUG")
        print("=" * 60)

        print(f"🚀 Live Trading Enabled: {self.is_live_trading}")
        print(f"📊 Trades Today: {self.trades_today}/{self.max_trades_per_day}")
        print(f"💰 Daily P&L: ₹{self.daily_pnl:,.0f}")
        print(f"🎯 Daily Target: ₹{self.daily_profit_target:,.0f}")
        print(f"⚠️ Daily Loss Limit: ₹{self.daily_loss_limit:,.0f}")
        print(f"✅ Can Trade: {self.can_trade()}")
        print(f"🔢 Active Positions: {len(self.active_positions)}")

        # Strategy status
        if hasattr(self.ws, 'strategy_ce'):
            ce_data_len = len(self.ws.strategy_ce.data) if hasattr(self.ws.strategy_ce, 'data') else 0
            print(f"📈 CE Strategy Data Length: {ce_data_len}")
            print(f"📈 CE Trade State: {getattr(self.ws.strategy_ce, 'trade_state', 'UNKNOWN')}")

        if hasattr(self.ws, 'strategy_pe'):
            pe_data_len = len(self.ws.strategy_pe.data) if hasattr(self.ws.strategy_pe, 'data') else 0
            print(f"📉 PE Strategy Data Length: {pe_data_len}")
            print(f"📉 PE Trade State: {getattr(self.ws.strategy_pe, 'trade_state', 'UNKNOWN')}")

        print("=" * 60)
        print("🎯 If no trades: Check logs for signal generation issues")
        print("=" * 60 + "\n")

    def simulate_fund_addition(self, amount=25000):
        """🧪 EMERGENCY: Simulate fund addition for testing"""
        logger.info(f"🧪 SIMULATING FUND ADDITION: ₹{amount:,}")

        # This is for testing only - shows what would happen with funds
        if hasattr(self.ws, 'broker') and self.ws.broker:
            logger.info("💰 In real trading, you would:")
            logger.info("   1. Transfer funds to your trading account")
            logger.info("   2. Wait for settlement (T+1 for bank transfer)")
            logger.info("   3. Check available margin in broker app")
            logger.info("   4. Current requirement: ~₹16,000-20,000 per lot")

        return f"Simulated ₹{amount:,} fund addition complete"

    def enable_live_trading(self):
        """🚀 Enable live trading with real money"""
        self.is_live_trading = True
        logger.info("🚀 LIVE TRADING ENABLED - REAL MONEY MODE ACTIVATED!")
        logger.info(f"🎯 Daily Target: ₹{self.daily_profit_target:,}")
        logger.info(f"⚠️ Daily Loss Limit: ₹{self.daily_loss_limit:,}")
        logger.info(f"📊 Max Trades Today: {self.max_trades_per_day}")
        return True

    def disable_live_trading(self):
        """🛑 Disable live trading - switch to paper trading only"""
        self.is_live_trading = False
        logger.info("🛑 LIVE TRADING DISABLED - Switched to paper trading mode")
        return True

    def toggle_live_trading(self):
        """🔄 Toggle live trading on/off"""
        if self.is_live_trading:
            return self.disable_live_trading()
        return self.enable_live_trading()

    # ═══════════════════════════════════════════════════════════════════════════
    # 🔄 POSITION RECONCILIATION (v9.1 - Production Safety)
    # ═══════════════════════════════════════════════════════════════════════════

    def _start_reconciliation_loop(self):
        """Start background position reconciliation with broker"""
        import threading
        
        if self._reconciliation_thread and self._reconciliation_thread.is_alive():
            logger.warning("🔄 Reconciliation loop already running")
            return
        
        self._stop_reconciliation = threading.Event()
        self._reconciliation_thread = threading.Thread(
            target=self._reconciliation_worker,
            daemon=True,
            name="PositionReconciliation"
        )
        self._reconciliation_thread.start()
        logger.info("🔄 Position reconciliation loop started (60s interval)")

    def _stop_reconciliation_loop(self):
        """Stop the reconciliation background thread"""
        if self._stop_reconciliation:
            self._stop_reconciliation.set()
        if self._reconciliation_thread:
            self._reconciliation_thread.join(timeout=5.0)
        logger.info("🛑 Position reconciliation loop stopped")

    def _reconciliation_worker(self):
        """
        Background worker that periodically syncs position state with broker.
        
        CRITICAL: Detects and handles:
        - Orphaned positions (broker has position, we don't track it)
        - Ghost positions (we track position, broker doesn't have it)
        - Quantity mismatches
        """
        reconcile_interval = int(os.getenv('RECONCILE_INTERVAL_SECONDS', '60'))
        
        # Initial sync on startup
        time.sleep(5)  # Wait for system to stabilize
        self._reconcile_positions()
        
        while not self._stop_reconciliation.is_set():
            try:
                self._stop_reconciliation.wait(reconcile_interval)
                if self._stop_reconciliation.is_set():
                    break
                self._reconcile_positions()
            except Exception as e:
                logger.error(f"❌ Reconciliation worker error: {e}")

    def _session_instrument(self) -> str:
        return str(getattr(self.ws, 'instrument_name', '') or '').upper().strip()

    def _broker_symbol_matches_session(self, symbol: str) -> bool:
        """
        Only import broker positions for the active session underlying.
        Prevents SENSEX CE from marking NIFTY strategy trade_state=OPEN (paper/UI ghost).
        """
        instrument = self._session_instrument()
        sym = str(symbol or '').upper()
        if not instrument or not sym:
            return False
        return sym.startswith(instrument)

    def _sync_imported_position_state(self, option_type: str, broker_pos: dict):
        """Hydrate active_positions + entry_prices + strategy state for an imported broker position."""
        # Paper mode must never inherit LIVE broker legs into strategy OPEN
        if not self.is_live_trading:
            logger.info(
                "⏭️ Skip broker position hydrate — not in LIVE trading mode "
                f"(would poison paper strategy state)"
            )
            return

        symbol = broker_pos.get('tradingsymbol') or broker_pos.get('symbol') or option_type
        if not self._broker_symbol_matches_session(symbol):
            logger.warning(
                f"⏭️ Skip foreign broker position {symbol} — session is "
                f"{self._session_instrument() or 'UNKNOWN'} (do not set strategy OPEN)"
            )
            return

        qty = abs(int(broker_pos.get('netqty', 0) or broker_pos.get('quantity', 0) or broker_pos.get('qty', 0)))
        avg_price = float(
            broker_pos.get('averageprice', 0)
            or broker_pos.get('avgprice', 0)
            or broker_pos.get('avg_price', 0)
            or 0
        )
        info = (self.ws.ce_info if option_type == 'CE' else self.ws.pe_info) if self.ws else None
        token = (
            broker_pos.get('symboltoken')
            or broker_pos.get('symbol_token')
            or broker_pos.get('token')
            or (info.get('token') if info else None)
        )
        exchange = broker_pos.get('exchange') or (info.get('exchange', 'MCX') if info else 'MCX')
        lot_size = int(broker_pos.get('lotsize') or (info.get('lotsize', 0) if info else 0) or qty or 1)
        if lot_size > 0 and qty % lot_size == 0:
            lots = max(1, qty // lot_size)
        else:
            # Exact quantity fallback so lots * lot_size == qty on EXIT
            lots = 1
            lot_size = max(1, qty)

        atm = getattr(self.ws, 'atm_strike', None) or 'IMPORTED'
        exp = getattr(self.ws, 'expiry', None) or 'IMPORTED'
        sk = f"{option_type}_{atm}_{exp}"

        with self._state_lock:
            # Replace any stale non-in-flight entry for this leg
            for existing_k in [k for k, v in self.active_positions.items() if v.get('option_type') == option_type]:
                if self.active_positions[existing_k].get('status') in ('DISPATCHING', 'EXITING'):
                    return
                del self.active_positions[existing_k]
                self.entry_prices.pop(existing_k, None)

            self.active_positions[sk] = {
                'option_type': option_type,
                'lots': lots,
                'lot_size': lot_size,
                'entry_price': avg_price,
                'entry_time': datetime.now(),
                'token': str(token) if token is not None else '',
                'symbol': symbol,
                'exchange': exchange,
                'order_id': 'IMPORTED_FROM_BROKER',
                'status': 'CONFIRMED',
                'reason': 'BROKER_SYNC',
            }
            self.entry_prices[sk] = avg_price

        strat = self._get_strategy_for_leg(option_type)
        if strat is not None:
            strat.trade_state = 'OPEN'
            strat.entry_price = avg_price
            if not getattr(strat, 'entry_time', None):
                strat.entry_time = time.time()

    def _reconcile_positions(self):
        """
        Sync local position state with broker's actual positions.
        
        Handles:
        1. Orphaned positions - import into global_trader, active_positions, AND strategy
        2. Ghost positions - clear global_trader, active_positions, AND strategy (unless order in flight)
        3. Quantity mismatches - update both global_trader and active_positions
        """
        if not self.is_live_trading or not self.ws.broker:
            return
        
        try:
            # Never clobber state while an async BUY or SELL is actively in flight to the broker
            with self._state_lock:
                in_flight = any(
                    p.get('status') in ('DISPATCHING', 'EXITING')
                    for p in self.active_positions.values()
                )
            if in_flight:
                logger.debug("⏳ Skipping position reconciliation while order is in flight")
                return

            # Get broker positions (strict suffix match .endswith('CE'/'PE') so 'COPPER' is never misread as 'PE')
            broker_positions = {}
            if hasattr(self.ws.broker, 'get_positions'):
                positions = self.ws.broker.get_positions()
                for pos in positions or []:
                    symbol = pos.get('tradingsymbol', '') or pos.get('symbol', '')
                    qty = int(pos.get('netqty', 0) or pos.get('quantity', 0))
                    symbol_upper = symbol.upper()
                    
                    if qty != 0 and (symbol_upper.endswith('CE') or symbol_upper.endswith('PE')):
                        option_type = 'CE' if symbol_upper.endswith('CE') else 'PE'
                        broker_positions[option_type] = {
                            **pos,
                            'symbol': symbol,
                            'qty': qty,
                            'avg_price': float(pos.get('averageprice', 0) or pos.get('avgprice', 0) or pos.get('avg_price', 0) or 0),
                        }
            
            # Check global_trader state
            gt = self.global_trader
            local_position = gt.current_trade  # 'CE', 'PE', or None
            
            # Case 1: Broker has position, we don't track it (ORPHANED) — or active_positions lost it
            for opt_type, broker_pos in broker_positions.items():
                broker_sym = broker_pos.get('symbol') or ''
                if not self._broker_symbol_matches_session(broker_sym):
                    logger.info(
                        f"⏭️ Reconcile skip foreign {broker_sym} "
                        f"(session={self._session_instrument()})"
                    )
                    continue
                has_engine_pos = any(
                    p.get('option_type') == opt_type for p in self.active_positions.values()
                )
                if local_position != opt_type or not has_engine_pos:
                    logger.warning(f"⚠️ ORPHANED POSITION DETECTED: {opt_type} {broker_pos['qty']} @ ₹{broker_pos['avg_price']:.2f}")
                    logger.warning("🔄 Importing orphaned position into global_trader, live_engine, and strategy...")
                    
                    gt.current_trade = opt_type
                    gt.trade_entry_price = broker_pos['avg_price']
                    gt.trade_symbol = broker_pos['symbol']
                    gt.trade_quantity = abs(broker_pos['qty'])
                    gt.trade_entry_time = gt.trade_entry_time or time.time()
                    gt.trade_type = 'BUY' if broker_pos['qty'] > 0 else 'SELL'
                    gt.current_trade_id += 1

                    self._sync_imported_position_state(opt_type, broker_pos)
                    
                    logger.info(f"✅ Imported: {opt_type} position now fully tracked")
                    
                    try:
                        notifier = get_notifier()
                        notifier.notify_orphaned_position_detected(
                            option_type=opt_type,
                            qty=abs(broker_pos['qty']),
                            avg_price=broker_pos['avg_price'],
                            symbol=broker_pos['symbol']
                        )
                    except Exception as e:
                        logger.error(f"❌ Failed to send orphaned position Telegram alert: {e}")
                    break  # Only one active leg managed at a time
            
            # Case 2: We track position, broker doesn't have it (GHOST — e.g. manually closed in Angel app)
            if local_position and local_position not in broker_positions:
                ghost_symbol = gt.trade_symbol  # Capture before clearing
                logger.warning(f"⚠️ GHOST POSITION DETECTED: Tracking {local_position} but broker shows no position!")
                logger.warning("🔄 Clearing ghost position from global_trader, live_engine, and strategy...")
                
                gt.current_trade = None
                gt.trade_entry_price = None
                gt.trade_symbol = None
                gt.trade_quantity = 0
                gt.trade_entry_time = None
                gt.trade_type = None
                gt.trade_order_id = None

                with self._state_lock:
                    for k in [k for k, v in self.active_positions.items() if v.get('option_type') == local_position]:
                        del self.active_positions[k]
                        self.entry_prices.pop(k, None)

                strat = self._get_strategy_for_leg(local_position)
                if strat is not None:
                    strat.trade_state = 'IDLE'
                    strat.entry_price = None
                    strat.entry_time = None
                
                logger.info("✅ Ghost position cleared across all engines - System is flat")
                
                try:
                    notifier = get_notifier()
                    notifier.notify_ghost_position_detected(
                        option_type=local_position,
                        symbol=ghost_symbol
                    )
                except Exception as e:
                    logger.error(f"❌ Failed to send ghost position Telegram alert: {e}")
            
            # Case 3: Quantity mismatch
            if local_position and local_position in broker_positions:
                broker_qty = abs(broker_positions[local_position]['qty'])
                if gt.trade_quantity != broker_qty:
                    logger.warning(f"⚠️ QUANTITY MISMATCH: Local={gt.trade_quantity}, Broker={broker_qty}")
                    gt.trade_quantity = broker_qty
                    logger.info(f"✅ Updated quantity to match broker: {broker_qty}")
                with self._state_lock:
                    for pos in self.active_positions.values():
                        if pos.get('option_type') == local_position:
                            ls = int(pos.get('lot_size') or 1)
                            if ls > 0 and broker_qty % ls == 0:
                                pos['lots'] = max(1, broker_qty // ls)
                            else:
                                pos['lots'] = 1
                                pos['lot_size'] = max(1, broker_qty)
            
            logger.debug("🔄 Position reconciliation complete")
            
        except Exception as e:
            logger.error(f"❌ Position reconciliation failed: {e}")

    def check_daily_profit_target(self) -> bool:
        """
        Check if daily profit target has been reached.
        Returns True if new entries should be blocked (exits still allowed).
        """
        if getattr(self, '_daily_profit_reached', False):
            return True
        target = float(getattr(self, 'daily_profit_target', 0) or 0)
        if target <= 0:
            return False
        gt_pnl = self.global_trader.daily_pnl if self.global_trader else 0.0
        # Use the more optimistic P&L so we stop once either ledger hits target
        effective_daily_pnl = max(float(self.daily_pnl or 0.0), float(gt_pnl or 0.0))
        if effective_daily_pnl >= target:
            self._daily_profit_reached = True
            logger.critical(
                f"🎯 DAILY PROFIT TARGET REACHED: ₹{effective_daily_pnl:,.0f} >= ₹{target:,.0f}"
            )
            safe_emit_from_thread(self.ws.sio if self.ws else None, 'risk_alert', {
                'type': 'DAILY_PROFIT_TARGET',
                'message': f'Daily profit target reached: ₹{effective_daily_pnl:,.0f}',
                'daily_pnl': effective_daily_pnl,
                'limit': target,
                'timestamp': time.time(),
            })
            return True
        return False

    def check_daily_loss_limit(self) -> bool:
        """
        Check if daily loss limit has been exceeded.
        Returns True if trading should be blocked.
        """
        if self._daily_loss_exceeded:
            return True
        
        # Check both engine daily_pnl and global_trader daily_pnl so neither can drift past the cap
        gt_pnl = self.global_trader.daily_pnl if self.global_trader else 0.0
        effective_daily_pnl = min(float(self.daily_pnl or 0.0), float(gt_pnl or 0.0))
        if effective_daily_pnl <= -self.daily_loss_limit:
            self._daily_loss_exceeded = True
            logger.critical(f"🚨 DAILY LOSS LIMIT EXCEEDED: ₹{effective_daily_pnl:,.0f} <= -₹{self.daily_loss_limit:,.0f}")
            logger.critical("🛑 ALL NEW TRADES BLOCKED FOR TODAY")
            
            # Emit alert to frontend
            safe_emit_from_thread(self.ws.sio, 'risk_alert', {
                'type': 'DAILY_LOSS_LIMIT',
                'message': f'Daily loss limit exceeded: ₹{effective_daily_pnl:,.0f}',
                'daily_pnl': effective_daily_pnl,
                'limit': self.daily_loss_limit,
                'timestamp': time.time()
            })
            
            # 🚨 Send Telegram alert (v9.3)
            try:
                notifier = get_notifier()
                notifier.notify_daily_loss_limit_hit(
                    current_pnl=effective_daily_pnl,
                    limit=self.daily_loss_limit
                )
            except Exception as e:
                logger.error(f"❌ Failed to send daily loss limit Telegram alert: {e}")
            
            return True
        
        return False

    def reset_daily_limits(self):
        """Reset daily limits (call at start of trading day)"""
        self._daily_loss_exceeded = False
        self._daily_profit_reached = False
        self.trades_today = 0
        self.daily_pnl = 0
        self.global_trader.reset_daily_stats()
        logger.info("📊 Daily limits reset - Ready for new trading day")

    # ═══════════════════════════════════════════════════════════════════════════
    # 🛑 GRACEFUL SHUTDOWN (v9.2 - Production Safety)
    # ═══════════════════════════════════════════════════════════════════════════

    def _graceful_shutdown(self):
        """
        🛑 Graceful shutdown handler (v9.2)
        
        Called on process exit to:
        1. Stop accepting new trades
        2. Wait for pending order threads to complete
        3. Stop reconciliation loop
        4. Log final state
        """
        logger.info("🛑 GRACEFUL SHUTDOWN INITIATED...")
        
        # Signal shutdown
        self._shutdown_event.set()
        
        # Stop reconciliation loop
        self._stop_reconciliation_loop()
        
        # Wait for active order threads (max 10 seconds total)
        active_threads = [t for t in self._active_order_threads if t.is_alive()]
        if active_threads:
            logger.info(f"⏳ Waiting for {len(active_threads)} pending order thread(s)...")
            for thread in active_threads:
                thread.join(timeout=3.0)
                if thread.is_alive():
                    logger.warning(f"⚠️ Order thread {thread.name} did not complete in time")
        
        # Log final state
        logger.info(f"📊 Final state: trades_today={self.trades_today}, daily_pnl=₹{self.daily_pnl:,.0f}")
        logger.info(f"📊 Active positions at shutdown: {len(self.active_positions)}")
        
        if self.active_positions:
            logger.warning("⚠️ POSITIONS STILL OPEN AT SHUTDOWN:")
            for key, pos in self.active_positions.items():
                logger.warning(f"   - {key}: {pos.get('lots', '?')} lots @ ₹{pos.get('entry_price', '?')}")
        
        logger.info("✅ Graceful shutdown complete")

    def get_thread_health(self) -> dict:
        """
        📊 Get health status of background threads (v9.2)
        
        Returns status of reconciliation and order threads for monitoring.
        """
        active_order_threads = [t for t in self._active_order_threads if t.is_alive()]
        
        return {
            'reconciliation_thread': {
                'alive': self._reconciliation_thread.is_alive() if self._reconciliation_thread else False,
                'name': self._reconciliation_thread.name if self._reconciliation_thread else None,
            },
            'active_order_threads': len(active_order_threads),
            'order_thread_names': [t.name for t in active_order_threads],
            'shutdown_requested': self._shutdown_event.is_set(),
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # 📊 PROMETHEUS METRICS (v9.3 - Enhanced Observability)
    # ═══════════════════════════════════════════════════════════════════════════

    def _record_prometheus_trade_metrics(self, side: str, symbol: str, pnl: float, 
                                          mode: str = "live", duration_seconds: float = 0):
        """
        📊 Record trade metrics to Prometheus for Grafana dashboards.
        
        Metrics recorded:
        - trades_total: Counter of all trades
        - daily_pnl: Current daily P&L
        - trade_duration: How long position was held
        - win_rate: Current win rate
        - drawdown: Current drawdown from peak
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
                mode=mode,
                status='executed'
            )
            
            # Update daily P&L
            metrics.set_daily_pnl(self.daily_pnl, mode=mode)
            
            # Update open positions count
            metrics.set_open_positions(len(self.active_positions), mode=mode)
            
            # Record trade duration
            if duration_seconds > 0:
                result = 'win' if pnl > 0 else 'loss'
                metrics.record_trade_duration(duration_seconds, mode=mode, result=result)
            
            # Track peak P&L and drawdown
            if not hasattr(self, '_peak_daily_pnl'):
                self._peak_daily_pnl = 0
            
            if self.daily_pnl > self._peak_daily_pnl:
                self._peak_daily_pnl = self.daily_pnl
                metrics.set_peak_pnl(self._peak_daily_pnl, mode=mode)
            
            # Calculate drawdown
            if self._peak_daily_pnl > 0:
                drawdown = ((self._peak_daily_pnl - self.daily_pnl) / self._peak_daily_pnl) * 100
                metrics.set_drawdown(drawdown, mode=mode)
            
            logger.debug(f"📊 Prometheus metrics recorded: {side} {symbol}, P&L=₹{pnl:.2f}, mode={mode}")
            
        except Exception as e:
            logger.debug(f"Failed to record Prometheus metrics: {e}")
