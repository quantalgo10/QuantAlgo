"""
Signal Execution Module - Coordinates strategy signals with trading execution
Handles signal validation, profit bias filtering, and routing to paper/live trading
"""
import logging
import threading
from datetime import datetime
import pytz
from src.core.signal_journey_tracker import get_tracker, FilterResult, SignalStatus

logger = logging.getLogger(__name__)


class SignalExecutor:
    """
    Coordinates signal processing and execution between strategy and trading engines.
    Handles validation, filtering, and routing to appropriate execution mode.
    
    This is the SINGLE SOURCE OF TRUTH for signal processing with journey tracking.
    """
    
    def __init__(self, live_engine, paper_trader, ce_info, pe_info, app_ref=None, sio=None, notifier=None):
        """
        Initialize signal executor.
        
        Args:
            live_engine: LiveTradingEngine instance
            paper_trader: PaperTrader instance
            ce_info: CE option information dict
            pe_info: PE option information dict
            app_ref: FastAPI app reference for profit reports
            sio: SocketIO instance for WebSocket emissions
            notifier: TelegramNotifier instance for notifications
        """
        self.live_engine = live_engine
        self.paper_trader = paper_trader
        self.ce_info = ce_info
        self.pe_info = pe_info
        self.app_ref = app_ref
        self.sio = sio
        self.notifier = notifier
        
        # Signal blocking tracking (thread-safe, v9.3)
        self._blocked_signals_lock = threading.Lock()
        self.blocked_signals = []
    
    def update_option_info(self, ce_info, pe_info):
        """Update option info dynamically (called before each signal)."""
        self.ce_info = ce_info
        self.pe_info = pe_info
    
    def handle_signal(self, option_type, signal, current_price, strategy):
        """
        Main signal processing pipeline.
        
        Args:
            option_type: 'CE' or 'PE'
            signal: 'BUY', 'SELL', or 'EXIT'
            current_price: Current option price
            strategy: Strategy instance for state tracking
        
        Returns:
            bool: True if signal was executed, False if blocked/failed
        """
        # Start journey tracking
        tracker = get_tracker()
        info = self.ce_info if option_type == "CE" else self.pe_info
        symbol = info.get('symbol', f'CRUDE_{option_type}') if info else f'CRUDE_{option_type}'
        
        # Get score from strategy snapshot (proper location)
        snapshot = strategy.get_signal_snapshot() if hasattr(strategy, 'get_signal_snapshot') else {}
        scores = snapshot.get('scores', {}) if snapshot else {}
        score = (
            scores.get('signal_score', 0.0)
            or scores.get('score', 0.0)
            or getattr(strategy, '_last_signal_score', 0.0)
            or getattr(strategy, 'last_score', 0.0)
        )
        
        journey_id = tracker.start_journey(
            signal_id=f"{symbol}_{datetime.now().timestamp()}",
            symbol=symbol,
            option_type=option_type,
            action=signal,
            score=score
        )
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 1: Signal Validation
        # ═══════════════════════════════════════════════════════════════════════
        if not self._validate_signal(signal, option_type, journey_id):
            tracker.complete_journey(journey_id, SignalStatus.IGNORED, "Invalid signal type")
            return False
        
        logger.info(f"🎯 PROCESSING SIGNAL: {signal} for {option_type} at ₹{float(current_price):.2f}")
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 2: Risk Limits (daily trades, daily P&L, circuit breaker)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_risk_limits(option_type, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Risk limits exceeded")
                return False
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 3: Signal Confirmation (persistence check)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_signal_confirmation(strategy, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Signal confirmation failed")
                return False
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 4: Trend Alignment (option type vs underlying trend)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_trend_alignment(option_type, strategy, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Trend misalignment")
                return False

        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 4b: FUT / index direction gate (always enforced when available)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_fut_direction_gate(option_type, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "FUT direction gate")
                return False
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 5: Greeks Analysis (delta, theta, vega checks)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_greeks_analysis(option_type, info, journey_id, current_price, strategy=strategy):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Greeks filter blocked")
                return False
        
        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 6: Profit Bias Filter (market sentiment)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_profit_bias(option_type, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Profit bias filter")
                return False

        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 6b: Dual-BUY arbitration — higher EQ, then score (not first-tick wins)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_dual_buy_arbitration(option_type, strategy, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Dual-BUY arbitration")
                return False

        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 6c: Both-legs warm — don't BUY CE while PE still insufficient_data
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_both_legs_warm(option_type, strategy, journey_id):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Both-legs warm gate")
                return False

        # ═══════════════════════════════════════════════════════════════════════
        # FILTER 6d: Spread / liquidity soft gate (never skips SL; soft block only)
        # ═══════════════════════════════════════════════════════════════════════
        if signal == 'BUY':
            if not self._check_spread_liquidity(option_type, info, current_price, journey_id, strategy=strategy):
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Spread/liquidity soft gate")
                return False
        
        # ═══════════════════════════════════════════════════════════════════════
        # EXECUTION: Route to appropriate trading mode
        # ═══════════════════════════════════════════════════════════════════════
        is_live_mode = self.live_engine.is_live_trading
        is_exit_signal = signal in ('SELL', 'EXIT', 'CLOSE', 'EXIT_AND_FLIP')
        # Entry risk gates (daily loss limit, max trades/day, circuit breaker, hours)
        # apply ONLY to new entries (BUY). Closing an open position reduces risk and
        # must never be blocked by entry limits.
        can_execute = True if is_exit_signal else self.live_engine.can_trade()
        
        logger.info(
            f"🔀 ROUTING: is_live_trading={is_live_mode}, signal={signal}, "
            f"is_exit={is_exit_signal}, can_trade={can_execute}"
        )
        
        if is_live_mode:
            # 🚨 LIVE MODE: Either execute LIVE or BLOCK - NEVER fall back to paper!
            if can_execute:
                result = self._execute_live_signal(option_type, signal, current_price, strategy, journey_id)
                mode = "LIVE"
            else:
                # 🛑 BLOCK: Don't silently fall back to paper trading in LIVE mode!
                logger.error(f"🛑 LIVE MODE BLOCKED: can_trade() returned False - NOT falling back to paper!")
                tracker.add_filter_step(journey_id, "Live Trading Check", FilterResult.BLOCKED,
                                       reason="Live trading safety check failed (check daily limits, circuit breaker, trading hours)")
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Live trading safety check failed")
                return False
        else:
            # Paper mode — respect PaperTrader.enabled for new entries; exits always allowed
            paper_enabled = True
            if self.paper_trader is not None:
                paper_enabled = bool(getattr(self.paper_trader, 'enabled', True))
            if signal == 'BUY' and not paper_enabled:
                tracker.add_filter_step(
                    journey_id, "Paper Trading", FilterResult.BLOCKED,
                    reason="Paper trading disabled",
                )
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Paper trading disabled")
                return False
            # Same entry gates (hours, max trades, loss/profit caps, CB)
            if can_execute:
                result = self._execute_paper_signal(option_type, signal, current_price, strategy, journey_id)
                mode = "PAPER"
            else:
                tracker.add_filter_step(
                    journey_id, "Trading Check", FilterResult.BLOCKED,
                    reason="Safety check failed (hours, limits, or circuit breaker)",
                )
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Paper trading safety check failed")
                return False
        
        # Complete journey — live BUY/EXIT that only dispatched → DISPATCHED;
        # broker ack upgrades to EXECUTED via update_journey_status in callbacks.
        # If broker ack was faster than this return path, journey may already be EXECUTED.
        if result:
            if is_live_mode:
                if journey_id in tracker.active_journeys:
                    tracker.complete_journey(
                        journey_id,
                        SignalStatus.DISPATCHED,
                        final_reason=f"LIVE {signal} dispatched at ₹{float(current_price):.2f}",
                        trade_id=f"{symbol}_{signal}",
                    )
            else:
                tracker.complete_journey(
                    journey_id,
                    SignalStatus.EXECUTED,
                    final_reason=f"{mode} {signal} executed at ₹{float(current_price):.2f}",
                    trade_id=f"{symbol}_{signal}",
                )
        else:
            if journey_id in tracker.active_journeys:
                tracker.complete_journey(journey_id, SignalStatus.BLOCKED, "Execution failed")
        
        return result
    
    def _check_risk_limits(self, option_type, journey_id):
        """
        Check risk limits: daily trades, daily P&L, circuit breaker.
        """
        tracker = get_tracker()
        
        # Get risk limit settings
        live_engine = self.live_engine
        gt = live_engine.global_trader if live_engine else None
        is_live_mode = bool(getattr(live_engine, 'is_live_trading', False))
        
        # Check circuit breaker
        if gt:
            cb_status = gt.get_circuit_breaker_status()
            if cb_status.get('active'):
                tracker.add_filter_step(journey_id, "Risk Limits", FilterResult.BLOCKED,
                                       reason=f"Circuit breaker active ({cb_status.get('remaining_seconds', 0)}s remaining)",
                                       context={'circuit_breaker': True, 'remaining': cb_status.get('remaining_seconds', 0)})
                return False
        
        # Check daily trade count (Paper mode uses PaperTrader stats, Live mode uses live_engine)
        if is_live_mode:
            trades_today = live_engine.trades_today if live_engine else 0
        else:
            trades_today = self.paper_trader.stats.get('trades_today', 0) if self.paper_trader else 0
        max_trades = getattr(live_engine, 'max_trades_per_day', 50) if live_engine else 50
        if trades_today >= max_trades:
            tracker.add_filter_step(journey_id, "Risk Limits", FilterResult.BLOCKED,
                                   reason=f"Max daily trades reached ({trades_today}/{max_trades})",
                                   context={'trades_today': trades_today, 'max_trades': max_trades})
            return False
        
        # Check daily P&L — paper uses PaperTrader SSOT; live uses global_trader
        if is_live_mode and gt is not None:
            daily_pnl = gt.daily_pnl
        elif self.paper_trader is not None:
            daily_pnl = self.paper_trader.stats.get('total_pnl', 0.0)
        elif gt is not None:
            daily_pnl = gt.daily_pnl
        else:
            daily_pnl = 0.0
        daily_loss_limit = getattr(live_engine, 'daily_loss_limit', 25000) if live_engine else 25000
        daily_profit_target = getattr(live_engine, 'daily_profit_target', 0) if live_engine else 0
        if daily_pnl < -daily_loss_limit:
            tracker.add_filter_step(journey_id, "Risk Limits", FilterResult.BLOCKED,
                                   reason=f"Daily loss limit exceeded (₹{daily_pnl:.0f} < -₹{daily_loss_limit})",
                                   context={'daily_pnl': round(daily_pnl, 2), 'limit': daily_loss_limit})
            return False

        if daily_profit_target and daily_pnl >= daily_profit_target:
            tracker.add_filter_step(
                journey_id, "Risk Limits", FilterResult.BLOCKED,
                reason=f"Daily profit target reached (₹{daily_pnl:.0f} >= ₹{daily_profit_target})",
                context={'daily_pnl': round(daily_pnl, 2), 'target': daily_profit_target},
            )
            return False
        
        # All risk checks passed
        tracker.add_filter_step(journey_id, "Risk Limits", FilterResult.PASSED,
                               context={
                                   'mode': 'LIVE' if is_live_mode else 'PAPER',
                                   'trades_today': f"{trades_today}/{max_trades}",
                                   'daily_pnl': f"₹{daily_pnl:.0f}",
                                   'circuit_breaker': 'inactive'
                               })
        return True
    
    def _get_strategy_settings(self):
        """
        Get strategy settings from PostgreSQL app_config table.
        Returns dict with confirmation_required, trend_alignment, use_greeks, etc.
        Caches result for 60 seconds to avoid repeated DB calls.
        """
        import time
        
        # Check cache first (60 second TTL)
        cache_key = '_strategy_settings_cache'
        cache_time_key = '_strategy_settings_cache_time'
        
        cached = getattr(self, cache_key, None)
        cached_time = getattr(self, cache_time_key, 0)
        
        if cached is not None and (time.time() - cached_time) < 60:
            return cached
        
        # Match Filter Health / Settings UI defaults (ON). Never return {} —
        # empty dict made Confirmation/Trend/Greeks look grey SKIPPED while Health said active.
        _fail_closed = {
            "confirmation_required": True,
            "trend_alignment": True,
            "use_greeks": True,
            "profit_bias_enabled": False,
            "min_confirmations": 2,
        }
        try:
            from src.core.app_config_store import load_strategy_settings, DEFAULT_STRATEGY_SETTINGS
            settings = load_strategy_settings(seed_if_missing=True)
            if not settings:
                settings = dict(DEFAULT_STRATEGY_SETTINGS)
            setattr(self, cache_key, settings)
            setattr(self, cache_time_key, time.time())
            logger.debug(
                f"📋 Loaded strategy settings from DB: confirmation={settings.get('confirmation_required')}, "
                f"trend={settings.get('trend_alignment')}, greeks={settings.get('use_greeks')}"
            )
            return settings
        except Exception as e:
            logger.warning(f"Could not fetch strategy settings from DB: {e}")

        try:
            from src.core.app_config_store import DEFAULT_STRATEGY_SETTINGS
            defaults = dict(DEFAULT_STRATEGY_SETTINGS)
        except Exception:
            defaults = dict(_fail_closed)
        setattr(self, cache_key, defaults)
        setattr(self, cache_time_key, time.time())
        logger.warning("⚠️ Strategy settings unavailable — using fail-closed defaults (filters ON)")
        return defaults

    @staticmethod
    def _setting_on(settings: dict, key: str, default: bool = True) -> bool:
        """Coerce DB/JSON toggles; empty/missing → default (filters ON to match Health)."""
        if not settings or key not in settings:
            return default
        val = settings.get(key)
        if isinstance(val, bool):
            return val
        if isinstance(val, (int, float)):
            return bool(val)
        if isinstance(val, str):
            return val.strip().lower() in ("1", "true", "yes", "on")
        return default

    def _check_both_legs_warm(self, option_type, strategy, journey_id):
        """
        Don't BUY one leg while the opposite still has insufficient candle history
        (unless entry_quality.allow_single_leg_warm=True).
        """
        tracker = get_tracker()
        try:
            eq_cfg = {}
            try:
                from src.core.strategy_config_manager import config_manager
                eq_cfg = config_manager.get_category('entry_quality') or {}
            except Exception:
                eq_cfg = {}
            if not eq_cfg:
                eq_cfg = (getattr(strategy, 'config', None) or {}).get('entry_quality') or {}
            if eq_cfg.get('allow_single_leg_warm', False):
                tracker.add_filter_step(
                    journey_id, "Both-Legs Warm Gate", FilterResult.SKIPPED,
                    reason="allow_single_leg_warm=true",
                )
                return True

            min_req = 20
            try:
                min_req = int(
                    (getattr(strategy, 'config', None) or {})
                    .get('data_requirements', {})
                    .get('min_data_for_signals', 20)
                )
            except Exception:
                min_req = 20

            ws = getattr(self.live_engine, 'ws', None) if self.live_engine else None
            if ws is None and self.app_ref is not None:
                ws = getattr(self.app_ref, 'ws', None)

            if ws is None:
                tracker.add_filter_step(
                    journey_id, "Both-Legs Warm Gate", FilterResult.PASSED,
                    reason="no ws handle — cannot cross-check opposite leg",
                )
                return True

            ce_strat = getattr(ws, 'strategy_ce', None)
            pe_strat = getattr(ws, 'strategy_pe', None)
            # Do not use `data or []` — pandas DataFrame truthiness is ambiguous.
            def _bar_count(strat):
                data = getattr(strat, 'data', None) if strat is not None else None
                if data is None:
                    return 0
                try:
                    return int(len(data))
                except Exception:
                    return 0

            ce_n = _bar_count(ce_strat)
            pe_n = _bar_count(pe_strat)
            ctx = {'ce_bars': ce_n, 'pe_bars': pe_n, 'min_required': min_req, 'leg': option_type}

            if ce_n >= min_req and pe_n >= min_req:
                tracker.add_filter_step(
                    journey_id, "Both-Legs Warm Gate", FilterResult.PASSED,
                    reason=f"CE={ce_n} PE={pe_n} ≥ {min_req}",
                    context=ctx,
                )
                return True

            cold = []
            if ce_n < min_req:
                cold.append(f"CE={ce_n}")
            if pe_n < min_req:
                cold.append(f"PE={pe_n}")
            reason = f"opposite_leg_insufficient_data ({', '.join(cold)} < {min_req})"
            tracker.add_filter_step(
                journey_id, "Both-Legs Warm Gate", FilterResult.BLOCKED,
                reason=reason,
                context=ctx,
            )
            return False
        except Exception as e:
            logger.debug(f"Both-legs warm gate error (pass-through): {e}")
            tracker.add_filter_step(
                journey_id, "Both-Legs Warm Gate", FilterResult.PASSED,
                reason=f"gate error: {e}",
            )
            return True

    def _check_spread_liquidity(self, option_type, info, current_price, journey_id, strategy=None):
        """
        Soft spread/liquidity gate (pillar D). Never skips SL.

        Uses bid/ask from info/snapshot when present. Wide spread → soft block.
        Missing book data → pass (depth feed not fully wired — no false hard veto).
        """
        tracker = get_tracker()
        bid = ask = None
        try:
            if info:
                bid = info.get('bid') or info.get('best_bid')
                ask = info.get('ask') or info.get('best_ask')
            if (bid is None or ask is None) and strategy and hasattr(strategy, 'get_signal_snapshot'):
                snap = strategy.get_signal_snapshot() or {}
                mkt = snap.get('market') or {}
                bid = bid if bid is not None else mkt.get('bid')
                ask = ask if ask is not None else mkt.get('ask')
            if bid is None or ask is None:
                tracker.add_filter_step(
                    journey_id, "Spread/Liquidity", FilterResult.PASSED,
                    reason="no bid/ask yet — soft pass (depth feed partial)",
                    context={'bid': bid, 'ask': ask, 'ltp': current_price},
                )
                return True
            bid_f, ask_f = float(bid), float(ask)
            mid = (bid_f + ask_f) / 2.0 if (bid_f + ask_f) else float(current_price or 0)
            if mid <= 0:
                tracker.add_filter_step(
                    journey_id, "Spread/Liquidity", FilterResult.PASSED,
                    reason="invalid mid — soft pass",
                )
                return True
            spread_pct = (ask_f - bid_f) / mid
            # Soft block only when spread is extreme (>8% of mid)
            if spread_pct > 0.08:
                tracker.add_filter_step(
                    journey_id, "Spread/Liquidity", FilterResult.BLOCKED,
                    reason=f"spread too wide ({spread_pct:.1%} > 8%)",
                    context={'bid': bid_f, 'ask': ask_f, 'spread_pct': round(spread_pct, 4)},
                )
                return False
            tracker.add_filter_step(
                journey_id, "Spread/Liquidity", FilterResult.PASSED,
                reason=f"spread ok ({spread_pct:.1%})",
                context={'bid': bid_f, 'ask': ask_f, 'spread_pct': round(spread_pct, 4)},
            )
            return True
        except Exception as e:
            tracker.add_filter_step(
                journey_id, "Spread/Liquidity", FilterResult.PASSED,
                reason=f"gate error soft-pass: {e}",
            )
            return True
    
    def _check_signal_confirmation(self, strategy, journey_id):
        """
        Check signal confirmation/persistence requirements.
        """
        tracker = get_tracker()
        
        # Get confirmation settings from database
        settings = self._get_strategy_settings()
        confirmation_required = self._setting_on(settings, 'confirmation_required', True)
        min_confirmations = settings.get('min_confirmations', 2)
        
        logger.debug(f"🔍 Signal Confirmation check: enabled={confirmation_required}, settings={settings.keys() if settings else 'empty'}")
        
        if not confirmation_required:
            # Disabled → omit chip (no grey). Health card already shows disabled.
            return True
        
        # Check persistence from strategy snapshot & live strategy attributes
        snapshot = strategy.get_signal_snapshot() if hasattr(strategy, 'get_signal_snapshot') else {}
        adaptive = snapshot.get('adaptive', {}) if snapshot else {}
        persistence_seconds = float(
            adaptive.get('persistence_elapsed')
            or getattr(strategy, '_signal_persistence_seconds', 0)
            or 0
        )
        persistence_required = float(
            adaptive.get('persistence_required')
            or getattr(strategy, '_required_persistence_seconds', 0)
            or getattr(strategy, 'signal_persistence_threshold', 15)
        )
        
        if persistence_seconds < persistence_required:
            tracker.add_filter_step(journey_id, "Signal Confirmation", FilterResult.BLOCKED,
                                   reason=f"Persistence {persistence_seconds:.1f}s < {persistence_required:.1f}s required",
                                   context={
                                       'persistence': f"{persistence_seconds:.1f}s",
                                       'required': f"{persistence_required:.1f}s",
                                       'min_confirmations': min_confirmations
                                   })
            return False
        
        tracker.add_filter_step(journey_id, "Signal Confirmation", FilterResult.PASSED,
                               context={
                                   'persistence': f"{persistence_seconds:.1f}s",
                                   'required': f"{persistence_required:.1f}s"
                               })
        return True
    
    def _check_fut_direction_gate(self, option_type, journey_id):
        """Enforce FUT/index direction gate on BUY when gate meta is available.

        LONG → CE only; SHORT → PE only. NEUTRAL / missing → allow (no block).
        """
        tracker = get_tracker()
        gate_meta = {}
        try:
            # Prefer class callback dict (same object mutated by mcx._evaluate_fut_gate)
            from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket
            gate_meta = getattr(CrudeATMWebSocket, '_gate_meta', None) or {}
            if not gate_meta:
                ws = getattr(self.app_ref, 'ws', None) if self.app_ref else None
                if ws is not None:
                    gate_meta = getattr(ws, '_gate_meta', None) or {}
        except Exception:
            gate_meta = {}

        gate_dir = str(gate_meta.get('direction', '') or '').upper()
        if gate_dir not in ('LONG', 'SHORT'):
            # Neutral / not warm yet → allow, but show green PASSED (not grey SKIPPED)
            tracker.add_filter_step(
                journey_id, "FUT Direction Gate", FilterResult.PASSED,
                reason="Gate neutral / not set — allowed",
                context={'option_type': option_type, 'gate_direction': gate_dir or 'NEUTRAL'},
            )
            return True

        blocked = (
            (option_type == 'CE' and gate_dir == 'SHORT')
            or (option_type == 'PE' and gate_dir == 'LONG')
        )
        if blocked:
            tracker.add_filter_step(
                journey_id, "FUT Direction Gate", FilterResult.BLOCKED,
                reason=f"{option_type} blocked by FUT gate {gate_dir}",
                context={'option_type': option_type, 'gate_direction': gate_dir},
            )
            self._record_block('fut_direction_gate', {
                'option_type': option_type,
                'gate_direction': gate_dir,
            })
            logger.warning(f"🚫 FUT gate blocked {option_type} BUY (gate={gate_dir})")
            return False

        tracker.add_filter_step(
            journey_id, "FUT Direction Gate", FilterResult.PASSED,
            context={'option_type': option_type, 'gate_direction': gate_dir},
        )
        return True

    @staticmethod
    def _leg_bar_count(strategy) -> int:
        data = getattr(strategy, 'data', None) if strategy is not None else None
        if data is None:
            return 0
        try:
            return int(len(data))
        except Exception:
            return 0

    @staticmethod
    def _leg_candidate_metrics(strategy, option_type: str):
        """
        Return (is_competing_buy, eq_quality, signal_score) for dual-BUY compare.

        Opposite may veto only when warm + ready (persistence complete / confirmed BUY).
        Mid-build raw_signal=BUY_* must NOT count as competing.
        """
        if strategy is None:
            return False, 0.0, 0.0
        snap = {}
        try:
            if hasattr(strategy, 'get_signal_snapshot'):
                snap = strategy.get_signal_snapshot() or {}
        except Exception:
            snap = {}
        scores = snap.get('scores') or {}
        eq = getattr(strategy, '_last_entry_quality', None) or {}
        if not isinstance(eq, dict):
            eq = {}
        quality = eq.get('quality')
        if quality is None:
            quality = scores.get('entry_quality')
        try:
            quality = float(quality if quality is not None else 0.0)
        except (TypeError, ValueError):
            quality = 0.0
        try:
            score = float(
                scores.get('signal_score')
                or getattr(strategy, '_last_signal_score', 0.0)
                or 0.0
            )
        except (TypeError, ValueError):
            score = 0.0
        try:
            thr = float(scores.get('threshold') or getattr(strategy, '_last_threshold', 0.0) or 0.0)
        except (TypeError, ValueError):
            thr = 0.0
        band = str(eq.get('band') or scores.get('entry_quality_band') or '').lower()
        raw = str(snap.get('raw_signal') or '').upper()
        want = f'BUY_{option_type}'.upper()
        signal = str(snap.get('signal') or '').upper()
        reason = str(snap.get('reason') or '').lower()
        accepted = bool(snap.get('accepted'))
        adaptive = snap.get('adaptive') or {}

        # Warm: opposite needs enough candle history to be a real candidate
        min_req = 20
        try:
            min_req = int(
                (getattr(strategy, 'config', None) or {})
                .get('data_requirements', {})
                .get('min_data_for_signals', 20)
            )
        except Exception:
            min_req = 20
        if SignalExecutor._leg_bar_count(strategy) < min_req:
            return False, quality, score

        # Not ready: still building / grace / blocked / cooldown
        if reason in (
            'persistence_building',
            'waiting_persistence',
            'trend_misaligned',
            'trend_misaligned_grace',
            'signal_cooldown',
        ):
            return False, quality, score

        try:
            pers_remaining = adaptive.get('persistence_remaining')
            if pers_remaining is not None and float(pers_remaining) > 0:
                return False, quality, score
        except (TypeError, ValueError):
            pass
        try:
            pers_pct = adaptive.get('persistence_pct')
            if pers_pct is not None and float(pers_pct) < 99.0:
                return False, quality, score
        except (TypeError, ValueError):
            pass

        # Active persistence window ⇒ not ready to veto the other leg
        if getattr(strategy, '_signal_persistence_start_time', None) is not None:
            return False, quality, score

        # Momentum must clear the same soft floor used in generate_signals
        comps = scores.get('component_scores') or {}
        try:
            mom = comps.get('price_momentum')
            if mom is not None and float(mom) < 0.30:
                return False, quality, score
        except (TypeError, ValueError):
            pass

        eq_ok = band not in ('reject',) and not (eq.get('reject') is True)
        score_ok = score > thr > 0
        ready_buy = (
            (accepted and signal == 'BUY')
            or signal == 'BUY'
            or raw in (want, 'BUY')
        )
        competing = bool(ready_buy and eq_ok and score_ok)
        return competing, quality, score

    def _opposite_strategy(self, option_type: str):
        """Resolve the other leg's strategy instance from websocket/app."""
        opposite = 'PE' if option_type == 'CE' else 'CE'
        ws = getattr(self.app_ref, 'ws', None) if self.app_ref else None
        if ws is None:
            return None, opposite
        strat = getattr(ws, 'strategy_ce', None) if opposite == 'CE' else getattr(ws, 'strategy_pe', None)
        return strat, opposite

    def _check_dual_buy_arbitration(self, option_type, strategy, journey_id):
        """
        If both CE and PE are competing BUY candidates, allow the higher Entry Quality;
        ties break on signal score. Prevents first-tick race favoritism.
        """
        tracker = get_tracker()
        opp_strat, opposite = self._opposite_strategy(option_type)
        _, my_eq, my_score = self._leg_candidate_metrics(strategy, option_type)
        opp_competing, opp_eq, opp_score = self._leg_candidate_metrics(opp_strat, opposite)

        if not opp_competing:
            tracker.add_filter_step(
                journey_id, "Dual-BUY Arbitration", FilterResult.PASSED,
                reason="No competing opposite BUY",
                context={'option_type': option_type, 'eq': my_eq, 'score': round(my_score, 3)},
            )
            return True

        eps = 0.5  # EQ is 0-100; half-point ties → score
        if my_eq > opp_eq + eps:
            winner, reason = option_type, 'higher_entry_quality'
            allow = True
        elif opp_eq > my_eq + eps:
            winner, reason = opposite, 'opposite_higher_entry_quality'
            allow = False
        elif my_score >= opp_score:
            winner, reason = option_type, 'eq_tie_higher_or_equal_score'
            allow = True
        else:
            winner, reason = opposite, 'eq_tie_opposite_higher_score'
            allow = False

        ctx = {
            'option_type': option_type,
            'my_eq': round(my_eq, 1),
            'opp_eq': round(opp_eq, 1),
            'my_score': round(my_score, 3),
            'opp_score': round(opp_score, 3),
            'winner': winner,
            'reason': reason,
        }
        if allow:
            tracker.add_filter_step(
                journey_id, "Dual-BUY Arbitration", FilterResult.PASSED,
                reason=f"Won dual-BUY ({reason})",
                context=ctx,
            )
            logger.info(
                f"✅ Dual-BUY arb: {option_type} wins vs {opposite} "
                f"(EQ {my_eq:.1f}/{opp_eq:.1f}, score {my_score:.3f}/{opp_score:.3f})"
            )
            return True

        tracker.add_filter_step(
            journey_id, "Dual-BUY Arbitration", FilterResult.BLOCKED,
            reason=f"Lost dual-BUY to {opposite} ({reason})",
            context=ctx,
        )
        self._record_block('dual_buy_arbitration', ctx)
        logger.warning(
            f"🚫 Dual-BUY arb: blocked {option_type} — {opposite} preferred "
            f"(EQ {my_eq:.1f}/{opp_eq:.1f}, score {my_score:.3f}/{opp_score:.3f})"
        )
        return False

    def _check_trend_alignment(self, option_type, strategy, journey_id):
        """
        Check if option type aligns with underlying trend.
        CE should align with bullish trend, PE with bearish.
        """
        tracker = get_tracker()
        
        # Get trend alignment setting from database
        settings = self._get_strategy_settings()
        trend_alignment_enabled = self._setting_on(settings, 'trend_alignment', True)
        
        logger.debug(f"🔍 Trend Alignment check: enabled={trend_alignment_enabled}")
        
        if not trend_alignment_enabled:
            # Disabled → omit chip (no grey)
            return True
        
        # Get underlying trend from strategy, or fallback to FUT direction gate if strategy trend isn't warm
        underlying_trend = getattr(strategy, '_underlying_trend', None)
        ema_check = getattr(strategy, '_ema_check', None)
        if underlying_trend is None and self.app_ref and hasattr(self.app_ref, 'ws'):
            gate_meta = getattr(self.app_ref.ws, '_gate_meta', None) or {}
            gate_dir = str(gate_meta.get('direction', '')).upper()
            if gate_dir == 'LONG':
                underlying_trend = 'bullish'
                ema_check = 'FUT gate LONG'
            elif gate_dir == 'SHORT':
                underlying_trend = 'bearish'
                ema_check = 'FUT gate SHORT'
        
        if underlying_trend is None:
            # Fail closed when filter is enabled but trend data is missing
            tracker.add_filter_step(
                journey_id, "Trend Alignment", FilterResult.BLOCKED,
                reason="Trend filter ON but no underlying trend data",
            )
            return False
        
        # Check alignment
        aligned = True
        if option_type == 'CE' and underlying_trend == 'bearish':
            aligned = False
        elif option_type == 'PE' and underlying_trend == 'bullish':
            aligned = False
        
        if not aligned:
            tracker.add_filter_step(journey_id, "Trend Alignment", FilterResult.BLOCKED,
                                   reason=f"{option_type} misaligned with {underlying_trend} trend",
                                   context={
                                       'option_type': option_type,
                                       'underlying_trend': underlying_trend,
                                       'ema_check': ema_check
                                   })
            return False
        
        tracker.add_filter_step(journey_id, "Trend Alignment", FilterResult.PASSED,
                               context={
                                   'option_type': option_type,
                                   'underlying_trend': underlying_trend,
                                   'aligned': True
                               })
        return True
    
    def _check_greeks_analysis(self, option_type, info, journey_id, current_price=None, strategy=None):
        """
        Check Greeks-based filters (delta, theta, vega).
        Uses strategy's Black-76/BS Greeks first, then Redis option chain / local GreeksEngine / Angel API.
        """
        tracker = get_tracker()
        
        # Get Greeks settings from database
        settings = self._get_strategy_settings()
        use_greeks = self._setting_on(settings, 'use_greeks', True)
        
        logger.debug(f"🔍 Greeks Analysis check: enabled={use_greeks}")
        
        if not use_greeks:
            # Disabled → omit chip (no grey)
            return True
        
        # 1. Check strategy's latest snapshot Greeks first (already calculated on live tick)
        delta = theta = vega = None
        if strategy and hasattr(strategy, 'get_signal_snapshot'):
            snap = strategy.get_signal_snapshot() or {}
            snap_greeks = snap.get('greeks') or {}
            if snap_greeks.get('delta') is not None:
                delta = snap_greeks.get('delta')
                theta = snap_greeks.get('theta')
                vega = snap_greeks.get('vega')
        
        # 2. Fallback to info dict
        if delta is None and info:
            delta = info.get('delta')
            theta = info.get('theta')
            vega = info.get('vega')
        
        # 3. Fetch from Redis option chain / Angel API / local GreeksEngine
        if delta is None and info:
            greeks_data = self._fetch_greeks(option_type, info, current_price, strategy=strategy)
            if greeks_data:
                delta = greeks_data.get('delta')
                theta = greeks_data.get('theta')
                vega = greeks_data.get('vega')
                logger.debug(f"✅ Fetched Greeks for {option_type}: δ={delta:.3f}" if delta else f"⚠️ Greeks fetch returned no delta")
        
        # If Greeks data is still not available, fail closed when filter is ON
        if delta is None or delta == 0:
            tracker.add_filter_step(
                journey_id, "Greeks Analysis", FilterResult.BLOCKED,
                reason="Greeks filter ON but delta unavailable",
                context={'delta': 'N/A', 'theta': 'N/A', 'vega': 'N/A'},
            )
            logger.warning(
                f"🚫 Greeks unavailable for {(info or {}).get('symbol', 'unknown')} — blocking entry"
            )
            return False
        
        # Greeks thresholds (configurable)
        min_delta = 0.20
        
        # Check delta (should have meaningful directional exposure)
        if abs(delta) < min_delta:
            tracker.add_filter_step(journey_id, "Greeks Analysis", FilterResult.BLOCKED,
                                   reason=f"Delta too low ({delta:.2f} < {min_delta})",
                                   context={'delta': round(delta, 3), 'theta': round(theta or 0, 3), 'vega': round(vega or 0, 3)})
            return False
        
        tracker.add_filter_step(journey_id, "Greeks Analysis", FilterResult.PASSED,
                               context={
                                   'delta': round(delta, 3),
                                   'theta': round(theta or 0, 3),
                                   'vega': round(vega or 0, 3)
                               })
        return True
    
    def _fetch_greeks(self, option_type, info, current_price=None, strategy=None):
        """
        Fetch Greeks from Option Chain Worker (Redis), Angel API, or compute locally via Black-76.
        Returns dict with delta, theta, vega, gamma, iv or None.
        """
        try:
            strike = info.get('strike')
            expiry = info.get('expiry')
            exchange = info.get('exchange', 'MCX')
            symbol = info.get('symbol', '')
            
            if not strike:
                logger.warning(f"🔴 GREEKS FETCH FAILED: Missing strike in info for {symbol}")
                return None
            
            fetch_attempts = []
            
            # 🎯 ATTEMPT 1: Read from Option Chain Worker's Redis data
            try:
                import redis
                import os
                import json
                
                redis_url = os.getenv('REDIS_URL')
                if redis_url:
                    r = redis.from_url(redis_url, decode_responses=True)
                else:
                    r = redis.Redis(
                        host=os.getenv('REDIS_HOST', 'localhost'),
                        port=int(os.getenv('REDIS_PORT', 6379)),
                        db=int(os.getenv('REDIS_DB', 0)),
                        decode_responses=True
                    )
                
                instrument = None
                symbol_upper = symbol.upper()
                try:
                    session_raw = r.get('session:current')
                    if session_raw:
                        session = json.loads(session_raw)
                        if session.get('active'):
                            instrument = session.get('instrument', '').upper()
                except Exception as sess_err:
                    fetch_attempts.append(f"Session read failed: {sess_err}")
                
                if not instrument:
                    import re
                    match = re.match(r'^([A-Z]+)', symbol_upper)
                    if match:
                        instrument = match.group(1)
                        if 'BANKNIFTY' in symbol_upper:
                            instrument = 'BANKNIFTY'
                        elif 'FINNIFTY' in symbol_upper:
                            instrument = 'FINNIFTY'
                        elif 'MIDCPNIFTY' in symbol_upper:
                            instrument = 'MIDCPNIFTY'
                        elif 'CRUDEOILM' in symbol_upper:
                            instrument = 'CRUDEOILM'
                
                if instrument:
                    redis_key = f"{instrument.lower()}:option_chain"
                    chain_data = r.get(redis_key)
                    if chain_data:
                        chain = json.loads(chain_data)
                        rows = chain.get('rows', [])
                        for row in rows:
                            row_strike = row.get('Strike') or row.get('strike') or row.get('StrikePrice')
                            if row_strike and abs(float(row_strike) - float(strike)) < 1:
                                if option_type == 'CE':
                                    delta = row.get('CE Δ') or row.get('CE_Delta') or row.get('ce_delta') or row.get('delta_ce')
                                    gamma = row.get('CE Γ') or row.get('CE_Gamma') or row.get('ce_gamma') or row.get('gamma_ce')
                                    theta = row.get('CE Θ') or row.get('CE_Theta') or row.get('ce_theta') or row.get('theta_ce')
                                    vega = row.get('CE Vega') or row.get('CE_Vega') or row.get('ce_vega') or row.get('vega_ce')
                                    iv = row.get('CE IV%') or row.get('CE_IV') or row.get('ce_iv') or row.get('iv_ce')
                                else:
                                    delta = row.get('PE Δ') or row.get('PE_Delta') or row.get('pe_delta') or row.get('delta_pe')
                                    gamma = row.get('PE Γ') or row.get('PE_Gamma') or row.get('pe_gamma') or row.get('gamma_pe')
                                    theta = row.get('PE Θ') or row.get('PE_Theta') or row.get('pe_theta') or row.get('theta_pe')
                                    vega = row.get('PE Vega') or row.get('PE_Vega') or row.get('pe_vega') or row.get('vega_pe')
                                    iv = row.get('PE IV%') or row.get('PE_IV') or row.get('pe_iv') or row.get('iv_pe')
                                if delta is not None and delta != "N/A":
                                    return {
                                        'delta': float(delta),
                                        'gamma': float(gamma) if gamma and gamma != "N/A" else 0.0,
                                        'theta': float(theta) if theta and theta != "N/A" else 0.0,
                                        'vega': float(vega) if vega and vega != "N/A" else 0.0,
                                        'iv': float(iv) if iv and iv != "N/A" else 0.0,
                                    }
                                break
                    else:
                        fetch_attempts.append(f"No Redis data at key '{redis_key}'")
            except Exception as redis_err:
                fetch_attempts.append(f"Redis error: {redis_err}")

            # 🎯 ATTEMPT 2: Local Black-76 computation if strategy + underlying price available
            if strategy and current_price and float(current_price) > 0:
                try:
                    snap = strategy.get_signal_snapshot() or {}
                    underlying = snap.get('market', {}).get('underlying')
                    if not underlying and self.app_ref and hasattr(self.app_ref, 'ws'):
                        underlying = getattr(self.app_ref.ws, '_last_fut_price', None)
                    if underlying and float(underlying) > 0:
                        from src.utils.option_chain_greeks import GreeksEngine
                        ge = GreeksEngine()
                        dte_days = snap.get('market', {}).get('time_to_expiry_days') or 7.0
                        ttl_years = max(float(dte_days) / 365.0, 1e-4)
                        opt_kind = 'call' if option_type == 'CE' else 'put'
                        iv = ge.implied_volatility(float(current_price), float(underlying), float(strike), ttl_years, opt_kind)
                        if iv:
                            calc = ge.calculate_greeks(float(underlying), float(strike), ttl_years, iv, opt_kind)
                            if calc and calc.get('delta') is not None:
                                calc['iv'] = iv * 100.0
                                return calc
                except Exception as local_err:
                    fetch_attempts.append(f"Local Black-76 failed: {local_err}")
            
            # 🎯 ATTEMPT 3: Try Angel API (for NSE/BSE instruments)
            if exchange in ['NSE', 'NFO', 'BSE', 'BFO']:
                try:
                    from src.brokers.angel_greeks import get_angel_greeks_api
                    angel_api = get_angel_greeks_api()
                    greeks_data = angel_api.get_greeks_for_crudeoil(
                        strike=strike,
                        option_type=option_type,
                        expiry_date=expiry
                    )
                    if greeks_data and greeks_data.get('delta') is not None:
                        return greeks_data
                    fetch_attempts.append("Angel API returned no data")
                except Exception as api_err:
                    fetch_attempts.append(f"Angel API error: {api_err}")
            
            logger.warning(f"🔴 GREEKS FETCH FAILED for {symbol} {option_type} strike={strike}: {fetch_attempts}")
            return None
        except Exception as e:
            logger.error(f"🔴 GREEKS FETCH EXCEPTION: {e}")
            return None
    
    def _validate_signal(self, signal, option_type, journey_id):
        """Validate signal before processing."""
        tracker = get_tracker()
        
        # Skip None or invalid signals
        if signal is None or signal == 'NONE':
            tracker.add_filter_step(journey_id, "Signal Validation", FilterResult.BLOCKED, 
                                   reason="None or empty signal")
            return False
        
        # Only process valid trading signals
        if signal not in ['BUY', 'SELL', 'EXIT', 'EXIT_AND_FLIP']:
            logger.warning(f"⚠️ IGNORING INVALID SIGNAL: {signal} for {option_type}")
            tracker.add_filter_step(journey_id, "Signal Validation", FilterResult.BLOCKED,
                                   reason=f"Invalid signal type: {signal}")
            self._record_block('invalid_signal_type', {'raw_signal': signal})
            return False
        
        tracker.add_filter_step(journey_id, "Signal Validation", FilterResult.PASSED,
                               reason=f"Valid {signal} signal for {option_type}",
                               context={'signal': signal, 'option_type': option_type})
        return True
    
    def _check_profit_bias(self, option_type, journey_id):
        """
        Check profit analytics bias filter.
        Blocks trades that conflict with profit maximizer analysis.
        
        Args:
            option_type: 'CE' or 'PE'
            journey_id: Journey tracking ID
        
        Returns:
            bool: True if signal passes filter, False if blocked
        """
        tracker = get_tracker()
        
        if not self.app_ref:
            # Don't add filter step - no app reference means filter can't run
            return True
        
        profit_report = getattr(self.app_ref, 'latest_profit_report', None)
        
        # 🚀 Check if profit bias is enabled (from settings)
        profit_bias_enabled = getattr(self.app_ref, 'profit_bias_enabled', False)
        
        if not profit_bias_enabled:
            # Don't add filter step when disabled - keeps journey clean
            logger.debug("✅ Profit bias DISABLED - skipping filter")
            return True
        
        if not profit_report:
            tracker.add_filter_step(
                journey_id, "Profit Bias Filter", FilterResult.BLOCKED,
                reason="Profit bias ON but no profit report available",
            )
            return False
        
        # Check market bias (only if enabled)
        market = profit_report.get('market_sentiment', {})
        bias = str(market.get('trade_bias', '')).upper()
        pcr = market.get('pcr_ratio', 0.0)
        
        if bias == 'CALLS' and option_type == 'PE':
            logger.info("⚖️ Profit bias CALLS — blocking PE BUY")
            tracker.add_filter_step(journey_id, "Profit Bias Filter", FilterResult.BLOCKED,
                                   reason="Market bias favors CALLS, blocking PE",
                                   context={'bias': bias, 'pcr': round(pcr, 2)})
            self._record_block('profit_bias_calls', {'bias': bias})
            return False
        
        if bias == 'PUTS' and option_type == 'CE':
            logger.info("⚖️ Profit bias PUTS — blocking CE BUY")
            tracker.add_filter_step(journey_id, "Profit Bias Filter", FilterResult.BLOCKED,
                                   reason="Market bias favors PUTS, blocking CE",
                                   context={'bias': bias, 'pcr': round(pcr, 2)})
            self._record_block('profit_bias_puts', {'bias': bias})
            return False
        
        # Check top profit trades ranking
        top_trades = profit_report.get('top_profit_trades', [])
        if top_trades:
            if not self._check_profit_ranking(option_type, top_trades, journey_id):
                return False
        
        # Passed all profit bias checks
        tracker.add_filter_step(journey_id, "Profit Bias Filter", FilterResult.PASSED,
                               context={'bias': bias, 'pcr': round(pcr, 2)})
        return True
    
    def _opposite_leg_has_live_signal(self, option_type: str) -> bool:
        """True only if the opposite CE/PE strategy currently has an actionable BUY setup."""
        ws = getattr(self.app_ref, 'ws', None) if self.app_ref else None
        if not ws:
            return False
        opposite = 'PE' if str(option_type).upper() == 'CE' else 'CE'
        strat = getattr(ws, 'strategy_ce' if opposite == 'CE' else 'strategy_pe', None)
        if not strat or not hasattr(strat, 'get_signal_snapshot'):
            return False
        snap = strat.get_signal_snapshot() or {}
        raw = str(snap.get('raw_signal') or '').upper()
        if 'BUY' in raw:
            return True
        signal = str(snap.get('signal') or '').upper()
        if snap.get('accepted') and 'BUY' in signal:
            return True
        scores = snap.get('scores') or {}
        try:
            score = scores.get('signal_score')
            thr = scores.get('threshold')
            if score is not None and thr is not None and float(score) >= float(thr):
                return True
        except (TypeError, ValueError):
            pass
        return False

    def _check_profit_ranking(self, option_type, top_trades, journey_id):
        """Check if option type is favored in profit rankings."""
        tracker = get_tracker()
        
        def _to_float(val):
            try:
                return float(str(val))
            except Exception:
                return 0.0
        
        # Find best trade for each type
        best_by_type = {}
        for trade in top_trades:
            t_type = str(trade.get('type', '')).upper()
            if not t_type:
                continue
            if t_type not in best_by_type:
                best_by_type[t_type] = trade
        
        target_trade = best_by_type.get(option_type)
        competitor_trades = [
            trade for t_type, trade in best_by_type.items() 
            if t_type != option_type
        ]
        
        # Block if no trade found for this type but competitors exist —
        # only when the opposite strategy also has a live BUY (else ranking veto is noise)
        if not target_trade and competitor_trades:
            favoured = [str(t.get('type')).upper() for t in competitor_trades]
            if not self._opposite_leg_has_live_signal(option_type):
                logger.info(
                    "⚖️ Profit ranking lists %s, but opposite has no live signal — allowing %s",
                    favoured, option_type,
                )
                tracker.add_filter_step(
                    journey_id, "Profit Ranking", FilterResult.PASSED,
                    reason="Opposite ranked but no live opposite signal — skip veto",
                    context={'favoured_types': favoured, 'veto_skipped': True},
                )
                return True
            logger.info("⚖️ Profit ranking favours the opposite leg — blocking")
            tracker.add_filter_step(journey_id, "Profit Ranking", FilterResult.BLOCKED,
                                   reason="Opposite leg favored in rankings",
                                   context={'favoured_types': favoured})
            self._record_block('profit_bias_top_rank', {
                'favoured_types': favoured
            })
            return False
        
        # Block if competitor has significantly better score
        if target_trade and competitor_trades:
            current_score = _to_float(target_trade.get('profit_score'))
            competitor_score = max(
                _to_float(t.get('profit_score')) for t in competitor_trades
            )
            
            if competitor_score > current_score * 1.20:  # Require 20% edge
                logger.info("⚖️ Opposite leg has stronger profit score — blocking")
                tracker.add_filter_step(journey_id, "Profit Ranking", FilterResult.BLOCKED,
                                       reason="Opposite leg has 20%+ better profit score",
                                       context={
                                           'this_score': round(current_score, 3),
                                           'better_score': round(competitor_score, 3)
                                       })
                self._record_block('profit_bias_weaker', {
                    'this_score': round(current_score, 3),
                    'better_score': round(competitor_score, 3)
                })
                return False
        
        return True
    
    def _execute_live_signal(self, option_type, signal, current_price, strategy, journey_id):
        """Execute signal in LIVE trading mode."""
        import time
        tracker = get_tracker()
        logger.info(f"🚀 LIVE TRADING MODE: Attempting REAL trade: {signal} {option_type}")
        
        # Debug current state
        logger.info(f"🔍 DEBUG: Global trader current_trade: {self.live_engine.global_trader.current_trade}")
        logger.info(f"🔍 DEBUG: Live engine active positions: {list(self.live_engine.active_positions.keys())}")
        
        # Get option info
        info = self.ce_info if option_type == "CE" else self.pe_info
        symbol = info.get('symbol', f'CRUDE_{option_type}') if info else f'CRUDE_{option_type}'
        lot_size = int(info.get('lotsize', 100)) if info else 100
        
        # Register strategy reference on engine so async BUY/EXIT callbacks can sync/rollback it
        if not isinstance(getattr(self.live_engine, '_last_strategy_by_leg', None), dict):
            self.live_engine._last_strategy_by_leg = {}
        self.live_engine._last_strategy_by_leg[option_type] = strategy

        is_exit_sig = signal in ('EXIT', 'SELL', 'CLOSE', 'EXIT_AND_FLIP')
        captured_entry_price = self.live_engine.global_trader.trade_entry_price or current_price
        captured_entry_time = getattr(strategy, 'entry_time', time.time())
        live_snapshot = strategy.get_signal_snapshot() if hasattr(strategy, 'get_signal_snapshot') else {}

        # Handle BUY signal
        if signal == 'BUY':
            if not self.live_engine.global_trader.can_start_new_trade():
                logger.warning(
                    f"🚫 CANNOT START {option_type} TRADE - "
                    f"Already holding {self.live_engine.global_trader.current_trade} position!"
                )
                tracker.add_filter_step(journey_id, "Position Limits", FilterResult.BLOCKED,
                                       reason=f"Already holding {self.live_engine.global_trader.current_trade} position")
                self._record_block('global_trade_lock', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'LIVE'
                })
                return False
            
            tracker.add_filter_step(journey_id, "Position Limits", FilterResult.PASSED)
            
            # Start trade tracking (snapshot feeds adaptive weight learning on exit)
            if not self.live_engine.global_trader.start_trade(
                option_type, current_price, signal, symbol, signal_snapshot=live_snapshot
            ):
                logger.warning(f"❌ Failed to start {option_type} trade tracking")
                tracker.add_filter_step(journey_id, "Trade Tracking", FilterResult.BLOCKED,
                                       reason="Failed to start trade tracking")
                self._record_block('global_trade_start_failed', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'LIVE'
                })
                return False
            
            # Update strategy state for SL/Target tracking
            strategy.trade_state = 'OPEN'
            strategy.entry_price = current_price
            strategy.entry_time = time.time()
            logger.info(f"✅ Strategy state updated: trade_state=OPEN, entry_price=₹{current_price:.2f}")
        
        # Handle EXIT signal
        elif is_exit_sig:
            if self.live_engine.global_trader.current_trade != option_type:
                logger.warning(
                    f"🚫 CANNOT EXIT {option_type} - No active {option_type} position! "
                    f"Current: {self.live_engine.global_trader.current_trade}"
                )
                self._record_block('no_active_trade', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'LIVE'
                })
                return False

        manages_async_exit = getattr(self.live_engine, '_manages_async_exit_state', False) is True

        def _notify_live_exit(_order_id=None):
            tracker.update_journey_status(
                journey_id,
                SignalStatus.EXECUTED,
                final_reason=f"LIVE EXIT confirmed (order {_order_id})",
                trade_id=str(_order_id) if _order_id else None,
            )
            self._emit_signal_event(option_type, signal, symbol, current_price, 'LIVE', 'executed')
            if not self.notifier:
                return
            try:
                pnl = (current_price - captured_entry_price) * lot_size
                duration = time.time() - captured_entry_time if captured_entry_time else 0
                eq = getattr(strategy, '_last_entry_quality', None) or {}
                self.notifier.notify_trade_exit(
                    option_type=option_type, symbol=symbol,
                    entry_price=float(captured_entry_price), exit_price=float(current_price),
                    quantity=lot_size, pnl=float(pnl), duration_seconds=duration,
                    reason=signal if signal != 'EXIT' else 'STRATEGY_SIGNAL',
                    entry_quality=eq,
                )
                logger.info(f"📱 Telegram notification sent for LIVE EXIT {option_type}")
            except Exception as e:
                logger.warning(f"⚠️ Failed to send Telegram notification: {e}")

        def _on_live_buy_confirmed(order_id=None):
            tracker.update_journey_status(
                journey_id,
                SignalStatus.EXECUTED,
                final_reason=f"LIVE BUY confirmed (order {order_id})",
                trade_id=str(order_id) if order_id else None,
            )
            self._emit_signal_event(option_type, signal, symbol, current_price, 'LIVE', 'executed')
            if not self.notifier:
                return
            try:
                score = getattr(strategy, '_last_signal_score', None)
                if score is None:
                    score = getattr(strategy, 'last_score', 0.0)
                sl_price = getattr(strategy, 'stop_loss', current_price * 0.97) or current_price * 0.97
                target_price = getattr(strategy, 'target', current_price * 1.03) or current_price * 1.03
                self.notifier.notify_signal_confirmed(
                    option_type=option_type, symbol=symbol, signal=signal,
                    score=score, threshold=0, persistence=0, price=float(current_price)
                )
                eq = getattr(strategy, '_last_entry_quality', None) or {}
                self.notifier.notify_trade_entry(
                    option_type=option_type, symbol=symbol, price=float(current_price),
                    quantity=lot_size, stop_loss=float(sl_price), target=float(target_price),
                    score=score, strategy='HighWinRate', entry_quality=eq,
                )
                logger.info(f"📱 Telegram notification sent for LIVE BUY {option_type}")
            except Exception as e:
                logger.warning(f"⚠️ Failed to send Telegram notification: {e}")

        def _on_live_order_failed(error_msg=None):
            tracker.update_journey_status(
                journey_id,
                SignalStatus.BLOCKED,
                final_reason=f"LIVE order rejected: {error_msg or 'unknown'}",
            )
            self._emit_signal_event(option_type, signal, symbol, current_price, 'LIVE', 'rejected')
            self._record_block('broker_rejected', {'mode': 'LIVE', 'error': str(error_msg)})

        # Execute broker order — BUY/EXIT confirmations upgrade DISPATCHED → EXECUTED
        if is_exit_sig and manages_async_exit:
            success = self.live_engine.execute_live_trade(
                option_type, signal, current_price,
                on_confirmed=_notify_live_exit,
                on_failed=_on_live_order_failed,
            )
        elif signal == 'BUY':
            success = self.live_engine.execute_live_trade(
                option_type, signal, current_price,
                on_confirmed=_on_live_buy_confirmed,
                on_failed=_on_live_order_failed,
            )
        else:
            success = self.live_engine.execute_live_trade(option_type, signal, current_price)
        
        if success:
            logger.info(f"📤 LIVE TRADE DISPATCHED: {signal} {option_type} at ₹{current_price}")
            self.live_engine.global_trader.update_current_price(current_price)
            
            # Handle EXIT cleanup ONLY when engine does not manage async broker-confirmed exit state
            if is_exit_sig and not manages_async_exit:
                self.live_engine.global_trader.exit_trade(
                    current_price, signal if signal != 'EXIT' else 'STRATEGY_SIGNAL'
                )
                strategy.trade_state = 'IDLE'
                strategy.entry_price = None
                strategy.entry_time = None
                logger.info("✅ Strategy state reset: trade_state=IDLE after EXIT")
                _notify_live_exit()
            
            self._emit_signal_event(option_type, signal, symbol, current_price, 'LIVE', 'dispatched')
            return True
        else:
            # Rollback on failure (v9.3 - comprehensive rollback)
            logger.error("❌ LIVE TRADE EXECUTION FAILED - Rolling back all state")
            if signal == 'BUY' and self.live_engine.global_trader.current_trade == option_type:
                logger.warning(f"🔄 ROLLING BACK: Clearing {option_type} trade from global trader")
                self.live_engine.global_trader.current_trade = None
                self.live_engine.global_trader.trade_entry_time = None
                self.live_engine.global_trader.trade_entry_price = 0
                self.live_engine.global_trader.trade_type = None
                self.live_engine.global_trader.trade_symbol = None
                self.live_engine.global_trader.trade_quantity = 0
                
                # 🔄 CRITICAL: Also rollback strategy state (v9.3)
                strategy.trade_state = 'IDLE'
                strategy.entry_price = None
                strategy.last_signal_time = None  # Reset signal time for retry
                logger.warning(f"🔄 ROLLING BACK: Strategy state reset to IDLE")
            
            self._record_block('execution_failed', {'mode': 'LIVE', 'status': 'execution_failed'})
            return False
    
    def _execute_paper_signal(self, option_type, signal, current_price, strategy, journey_id):
        """Execute signal in PAPER trading mode."""
        import time
        tracker = get_tracker()
        logger.info(f"📄 PAPER TRADING MODE: Simulating trade: {signal} {option_type}")
        
        # Get option info
        info = self.ce_info if option_type == "CE" else self.pe_info
        symbol = info.get('symbol', f'CRUDE_{option_type}') if info else f'CRUDE_{option_type}'
        lot_size = int(info.get('lotsize', 100)) if info else 100
        exchange = info.get('exchange', 'MCX') if info else 'MCX'
        snapshot = strategy.get_signal_snapshot() if hasattr(strategy, 'get_signal_snapshot') else {}
        reason = snapshot.get('reason') if snapshot else None
        # Flip BUYs often inherit stale gate codes (entry_quality_reject). Use rich tags.
        if str(signal).upper() == 'BUY' and strategy is not None:
            if hasattr(strategy, 'get_entry_reason_for_order'):
                reason = strategy.get_entry_reason_for_order(fallback=reason)
            elif getattr(strategy, '_last_score_details', None):
                reason = " | ".join(str(d) for d in strategy._last_score_details if d)

        # Audit fence: EQ / gate reject on snapshot → REJECTED row, never paper FILLED
        if str(signal).upper() == 'BUY':
            from src.trading.paper_trader import is_entry_gate_reject_reason
            adaptive = (snapshot or {}).get('adaptive') or {}
            eq = adaptive.get('entry_quality') or {}
            snap_reason = str((snapshot or {}).get('reason') or '')
            eq_rejected = (
                bool(eq.get('reject'))
                or adaptive.get('threshold_mode') == 'entry_quality_reject'
                or snap_reason == 'entry_quality_reject'
                or is_entry_gate_reject_reason(snap_reason)
            )
            if eq_rejected:
                reject_reason = snap_reason if is_entry_gate_reject_reason(snap_reason) else 'entry_quality_reject'
                logger.warning(
                    f"🛑 PAPER BUY blocked for {option_type}: {reject_reason} "
                    f"(audit REJECTED, no fill)"
                )
                tracker.add_filter_step(
                    journey_id, "Entry Quality", FilterResult.BLOCKED,
                    reason=reject_reason,
                )
                info = self.ce_info if option_type == "CE" else self.pe_info
                symbol = info.get('symbol', f'CRUDE_{option_type}') if info else f'CRUDE_{option_type}'
                if self.paper_trader and hasattr(self.paper_trader, 'record_rejection'):
                    self.paper_trader.record_rejection(
                        symbol=symbol,
                        side='BUY',
                        reason=reject_reason,
                        price=current_price,
                        qty=int(info.get('lotsize', 100)) if info else 100,
                        detail='signal_executor_eq_gate',
                        signal_snapshot=snapshot,
                    )
                self._record_block('entry_quality_reject', {'option_type': option_type, 'mode': 'PAPER'})
                return False

        # Keep PaperTrader auto-exits synced back to strategy state (always rebind)
        def _sync_strategy_on_auto_exit(closed_sym, exit_px, exit_rsn):
            try:
                ws = getattr(self.app_ref, 'ws', None) if self.app_ref else None
                if not ws:
                    return
                if str(closed_sym).upper().endswith('CE') and getattr(ws, 'strategy_ce', None):
                    ws.strategy_ce.trade_state = 'IDLE'
                    ws.strategy_ce.entry_price = None
                    ws.strategy_ce.entry_time = None
                    ws.strategy_ce._tracked_entry_for_exit = None
                elif str(closed_sym).upper().endswith('PE') and getattr(ws, 'strategy_pe', None):
                    ws.strategy_pe.trade_state = 'IDLE'
                    ws.strategy_pe.entry_price = None
                    ws.strategy_pe.entry_time = None
                    ws.strategy_pe._tracked_entry_for_exit = None
                if hasattr(ws, '_emit_performance_update'):
                    ws._emit_performance_update()
            except Exception as sync_err:
                logger.warning(f"Paper auto-exit strategy sync failed: {sync_err}")
        if self.paper_trader:
            self.paper_trader.on_auto_exit = _sync_strategy_on_auto_exit
            if getattr(self.paper_trader, 'global_trader', None) is None and self.live_engine:
                self.paper_trader.global_trader = self.live_engine.global_trader
        
        # Handle BUY signal
        if signal == 'BUY':
            if not self.live_engine.global_trader.can_start_new_trade():
                logger.warning(
                    f"🚫 CANNOT START PAPER {option_type} TRADE - "
                    f"Already holding {self.live_engine.global_trader.current_trade} position!"
                )
                tracker.add_filter_step(journey_id, "Position Limits", FilterResult.BLOCKED,
                                       reason=f"Already holding {self.live_engine.global_trader.current_trade} position")
                self._record_block('global_trade_lock', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'PAPER'
                })
                return False
            
            # Position check passed
            tracker.add_filter_step(journey_id, "Position Limits", FilterResult.PASSED,
                                   context={'current_position': 'None', 'can_trade': True})
            
            # Start trade tracking (snapshot feeds adaptive weight learning on exit)
            if not self.live_engine.global_trader.start_trade(
                option_type, current_price, signal, symbol, signal_snapshot=snapshot
            ):
                logger.warning(f"❌ Failed to start paper {option_type} trade tracking")
                self._record_block('global_trade_start_failed', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'PAPER'
                })
                return False
            # Sync exact instrument lot_size onto GlobalTradingManager so daily_pnl matches PaperTrader 1:1
            self.live_engine.global_trader.trade_quantity = lot_size

            risk_config = None
            try:
                from src.core.strategy_config_manager import config_manager
                risk_config = config_manager.get_category('risk_management')
                instrument_key = getattr(strategy, '_instrument_key', None) if strategy else None
                risk_config = config_manager.merge_instrument_risk(risk_config, instrument_key)
            except Exception:
                risk_config = getattr(strategy, 'config', {}).get('risk_management') if strategy else None
                if strategy is not None and hasattr(strategy, 'effective_risk_management'):
                    try:
                        risk_config = strategy.effective_risk_management()
                    except Exception:
                        pass

            if isinstance(risk_config, dict):
                risk_config = dict(risk_config)
                if strategy is not None and hasattr(strategy, '_current_atr_and_multiplier'):
                    try:
                        atr_val, atr_mult = strategy._current_atr_and_multiplier()
                        if atr_val is not None and atr_val > 0:
                            risk_config['atr'] = atr_val
                            risk_config['atr_multiplier'] = atr_mult
                    except Exception:
                        pass
                # Dynamic trail-arm context (regime / IV / score) — not fixed %
                if strategy is not None:
                    risk_config['market_regime'] = getattr(strategy, 'market_regime', None)
                    risk_config['signal_score'] = getattr(strategy, '_last_signal_score', None)
                    risk_config['threshold'] = getattr(strategy, '_last_threshold', None)
                    try:
                        data = getattr(strategy, 'data', None)
                        if data is not None and not data.empty and 'iv' in data.columns:
                            iv_raw = data['iv'].iloc[-1]
                            if iv_raw is not None and iv_raw == iv_raw:
                                risk_config['iv'] = float(iv_raw)
                    except Exception:
                        pass
            
            # Update strategy state
            strategy.trade_state = 'OPEN'
            strategy.entry_price = current_price
            strategy.entry_time = time.time()
            logger.info(f"✅ Strategy state updated: trade_state=OPEN, entry_price=₹{current_price:.2f}")
            
            # Execute paper BUY with full risk config & snapshot for ML + auto SL/TP
            order_id = self.paper_trader.execute_signal(
                'BUY', symbol, current_price, lot_size,
                risk_config=risk_config,
                reason=reason,
                signal_snapshot=snapshot,
                exchange=exchange,
                lot_size=lot_size,
            )
            if order_id:
                logger.info(f"✅ PAPER BUY SUCCESS: {lot_size} {symbol} @ ₹{current_price:.2f} (ID: {order_id})")
                self.live_engine.global_trader.update_current_price(current_price)
                
                # 📱 TELEGRAM NOTIFICATION: Paper Trade Entry
                if self.notifier:
                    try:
                        score = getattr(strategy, '_last_signal_score', None)
                        if score is None:
                            score = getattr(strategy, 'last_score', 0.0)
                        sl_price = getattr(strategy, 'stop_loss', current_price * 0.97) or current_price * 0.97
                        target_price = getattr(strategy, 'target', current_price * 1.03) or current_price * 1.03
                        
                        eq = getattr(strategy, '_last_entry_quality', None) or {}
                        self.notifier.notify_trade_entry(
                            option_type=option_type, symbol=symbol, price=float(current_price),
                            quantity=lot_size, stop_loss=float(sl_price), target=float(target_price),
                            score=score, strategy='HighWinRate (PAPER)', entry_quality=eq,
                        )
                        logger.info(f"📱 Telegram notification sent for PAPER BUY {option_type}")
                    except Exception as e:
                        logger.warning(f"⚠️ Failed to send Telegram notification: {e}")
                
                self._emit_signal_event(option_type, signal, symbol, current_price, 'PAPER', 'simulated')
                return True
            else:
                # 🔄 ROLLBACK: Paper trade failed, reset global_trader state
                logger.error(f"❌ PAPER BUY FAILED for {symbol} - Rolling back global_trader state")
                self.live_engine.global_trader.current_trade = None
                self.live_engine.global_trader.trade_entry_time = None
                self.live_engine.global_trader.trade_entry_price = None
                self.live_engine.global_trader.trade_type = None
                self.live_engine.global_trader.trade_symbol = None
                strategy.trade_state = 'IDLE'
                strategy.entry_price = None
                strategy.entry_time = None
                return False
        
        # Handle EXIT/SELL/CLOSE/EXIT_AND_FLIP signal
        elif signal in ('SELL', 'EXIT', 'CLOSE', 'EXIT_AND_FLIP'):
            if self.live_engine.global_trader.current_trade != option_type:
                logger.info(
                    f"ℹ️ No {option_type} position to exit "
                    f"(currently holding: {self.live_engine.global_trader.current_trade})"
                )
                self._record_block('no_active_trade', {
                    'current_trade': self.live_engine.global_trader.current_trade,
                    'mode': 'PAPER'
                })
                return False
            
            # Execute paper SELL (preserve explicit strategy exit reason such as 'reversal_flip' or 'stop_loss')
            exit_reason = getattr(strategy, '_last_exit_reason', None) or reason or signal
            order_id = self.paper_trader.execute_signal('SELL', symbol, current_price, lot_size, reason=exit_reason, exchange=exchange)
            
            if order_id:
                entry_price = self.live_engine.global_trader.trade_entry_price or current_price
                entry_time = getattr(strategy, 'entry_time', time.time())
                
                logger.info(f"✅ PAPER SELL SUCCESS: {lot_size} {symbol} @ ₹{current_price:.2f} (ID: {order_id})")

                # Prefer PaperTrader fill P&L (slippage + charges) over raw LTP math
                fill = getattr(self.paper_trader, '_last_closed_fill', None) or {}
                realized = fill.get('pnl')
                fill_qty = fill.get('qty')
                fill_px = fill.get('exit_price', current_price)
                self.live_engine.global_trader.exit_trade(
                    fill_px,
                    exit_reason,
                    realized_pnl=float(realized) if realized is not None else None,
                    quantity=int(fill_qty) if fill_qty is not None else None,
                )
                
                # Reset strategy state
                strategy.trade_state = 'IDLE'
                strategy.entry_price = None
                strategy.entry_time = None
                logger.info(f"🏁 PAPER TRADE EXITED: {option_type} @ ₹{current_price:.2f} (Strategy reset to IDLE)")
                
                # 📱 TELEGRAM NOTIFICATION: Paper Trade Exit
                if self.notifier:
                    try:
                        pnl = (current_price - entry_price) * lot_size
                        duration = time.time() - entry_time if entry_time else 0
                        
                        eq = getattr(strategy, '_last_entry_quality', None) or {}
                        exit_reason = getattr(strategy, '_last_exit_reason', None) or 'STRATEGY_SIGNAL (PAPER)'
                        self.notifier.notify_trade_exit(
                            option_type=option_type, symbol=symbol,
                            entry_price=float(entry_price), exit_price=float(current_price),
                            quantity=lot_size, pnl=float(pnl), duration_seconds=duration,
                            reason=str(exit_reason),
                            entry_quality=eq,
                        )
                        logger.info(f"📱 Telegram notification sent for PAPER EXIT {option_type}")
                    except Exception as e:
                        logger.warning(f"⚠️ Failed to send Telegram notification: {e}")
                
                self._emit_signal_event(option_type, 'EXIT', symbol, current_price, 'PAPER', 'simulated')
                return True
            else:
                logger.error(f"❌ PAPER SELL FAILED for {symbol} - Position may be stuck!")
                return False
        
        return False
    
    def _emit_signal_event(self, option_type, signal, symbol, price, mode, status):
        """Emit signal execution event to WebSocket."""
        if not self.sio:
            return
        
        try:
            ist_time = datetime.now(pytz.timezone('Asia/Kolkata')).strftime('%H:%M:%S')
            self.sio.start_background_task(self.sio.emit, 'strategy_signal', {
                'timestamp': ist_time,
                'signal': signal,
                'option_type': option_type,
                'symbol': symbol,
                'price': float(price),
                'mode': mode,
                'status': status,
                'message': f"{'🎯' if mode == 'LIVE' else '📈'} {mode} {signal} {option_type} @ ₹{float(price):.2f}"
            })
        except Exception as e:
            logger.debug(f"Failed to emit signal event: {e}")
    
    def _record_block(self, reason, metadata):
        """Record blocked signal for analytics (thread-safe)."""
        with self._blocked_signals_lock:
            self.blocked_signals.append({
                'timestamp': datetime.now().isoformat(),
                'reason': reason,
                'metadata': metadata
            })
            
            # Keep only last 100 blocks
            if len(self.blocked_signals) > 100:
                self.blocked_signals.pop(0)
    
    def get_blocked_signals(self):
        """Get recent blocked signals (thread-safe)."""
        with self._blocked_signals_lock:
            return list(self.blocked_signals)
