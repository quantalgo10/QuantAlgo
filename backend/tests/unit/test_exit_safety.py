"""Unit tests for QuantAlgo live & exit safety fixes (one-by-one audit).

Note: `trade_logger`, `atexit.register`, and `get_notifier` are patched in every
test here so unit tests never write to production logs or send Telegram alerts.
"""
import os
import sys
import time
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytz
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

IST = pytz.timezone("Asia/Kolkata")


def _make_ws_mock():
    ws = MagicMock()
    ws.atm_strike = 6750
    ws.expiry = "16DEC26"
    ws.token_type_map = {"111": "FUT", "222": "CE", "333": "PE"}
    ws.ce_info = {
        "symbol": "CRUDEOILM16DEC266750CE",
        "token": "222",
        "lotsize": 10,
        "exchange": "MCX",
        "strike": 6750,
        "expiry": "16DEC26",
    }
    ws.pe_info = {
        "symbol": "CRUDEOILM16DEC266750PE",
        "token": "333",
        "lotsize": 10,
        "exchange": "MCX",
        "strike": 6750,
        "expiry": "16DEC26",
    }
    ws.sio = None
    ws.broker = MagicMock()
    ws.broker.place_market_order.return_value = {"success": True, "order_id": "ANGEL-EXIT-1"}
    return ws


class TestItem1ExitNeverBlockedByEntryGates:
    """Item #1: Entry gates (max trades, daily loss, circuit breaker, shutdown,
    rate limit, after-hours) must block new BUY entries, NEVER EXIT orders
    closing an open live position.
    """

    @pytest.mark.parametrize(
        "blocker",
        ["max_trades", "daily_loss", "circuit_breaker", "shutdown", "rate_limit", "after_hours"],
    )
    def test_live_engine_allows_exit_when_entry_gates_trip(self, blocker):
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        fixed_dt = IST.localize(datetime(2026, 11, 27, 23, 45, 0)) if blocker == "after_hours" else IST.localize(datetime(2026, 11, 27, 14, 0, 0))

        class _FakeDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed_dt.astimezone(tz) if tz else fixed_dt.replace(tzinfo=None)

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch(
            "src.engines.live_engine.get_notifier", return_value=MagicMock()
        ), patch.object(le_mod, "datetime", _FakeDatetime):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True

            # Seed an open CE position on the engine
            sk = f"CE_{ws.atm_strike}_{ws.expiry}"
            engine.active_positions[sk] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 200.0,
                "entry_time": datetime(2026, 11, 27, 13, 55, 0),
                "token": "222",
                "symbol": "CRUDEOILM16DEC266750CE",
                "exchange": "MCX",
                "order_id": "ANGEL-BUY-1",
                "status": "OPEN",
            }
            engine.entry_prices[sk] = 200.0

            if blocker == "max_trades":
                engine.max_trades_per_day = 5
                engine.trades_today = 5
                assert engine.can_trade() is False
            elif blocker == "daily_loss":
                engine.daily_loss_limit = 2000.0
                engine.daily_pnl = -2500.0
                assert engine.can_trade() is False
            elif blocker == "circuit_breaker":
                engine.global_trader._circuit_breaker_active = True
                engine.global_trader._circuit_breaker_until = time.time() + 300
                assert engine.can_trade() is False
            elif blocker == "shutdown":
                engine._shutdown_event.set()
                assert engine.can_trade() is False
            elif blocker == "rate_limit":
                engine.min_order_gap_seconds = 60
                engine.last_order_time = time.time()
            elif blocker == "after_hours":
                assert engine.can_trade() is False

            # A new BUY on the opposite leg MUST be blocked
            pe_buy_ok = engine.execute_live_trade("PE", "BUY", 180.0)
            assert pe_buy_ok is False

            # Closing the open CE position MUST succeed and call broker SELL
            exit_ok = engine.execute_live_trade("CE", "EXIT", 170.0, reason="STOP_LOSS")
            assert exit_ok is True

            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

            ws.broker.place_market_order.assert_called_once_with(
                symbol_token="222",
                trading_symbol="CRUDEOILM16DEC266750CE",
                transaction_type="SELL",
                quantity=10,
                exchange="MCX",
            )

    def test_signal_executor_routes_live_exit_even_when_can_trade_is_false(self):
        from src.core.signal_executor import SignalExecutor
        from src.engines.global_trader import GlobalTradingManager

        gt = GlobalTradingManager()
        gt.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
        gt.trade_quantity = 10

        live_engine = MagicMock()
        live_engine.is_live_trading = True
        live_engine.can_trade.return_value = False  # e.g. daily loss or max trades tripped
        live_engine.global_trader = gt
        live_engine.active_positions = {"CE_6750_16DEC26": {"symbol": "CRUDEOILM16DEC266750CE"}}
        live_engine.execute_live_trade.return_value = True

        strat = MagicMock()
        strat.trade_state = "OPEN"
        strat.entry_price = 200.0
        strat.entry_time = time.time() - 30
        strat.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.4}}

        ce_info = {"symbol": "CRUDEOILM16DEC266750CE", "lotsize": 10, "exchange": "MCX"}
        pe_info = {"symbol": "CRUDEOILM16DEC266750PE", "lotsize": 10, "exchange": "MCX"}

        executor = SignalExecutor(live_engine, MagicMock(), ce_info, pe_info)

        ok = executor.handle_signal("CE", "EXIT", 175.0, strat)
        assert ok is True
        live_engine.execute_live_trade.assert_called_once_with("CE", "EXIT", 175.0)
        assert gt.current_trade is None
        assert strat.trade_state == "IDLE"


def _make_fixed_daytime_datetime():
    fixed_dt = IST.localize(datetime(2026, 11, 27, 14, 0, 0))

    class _FakeDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed_dt.astimezone(tz) if tz else fixed_dt.replace(tzinfo=None)

    return _FakeDatetime


class TestItem2LiveExitClaimAndRejectionSafety:
    """Item #2: Live EXIT must NOT delete active_positions, book daily_pnl, or reset
    global_trader / strategy until Angel One confirms order_id; on rejection/error it
    must release the claim so the next tick retries closing the position.
    """

    def test_rejected_live_exit_keeps_position_open_then_next_tick_closes_it(self):
        from src.core.signal_executor import SignalExecutor
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        strat = MagicMock()
        strat.trade_state = "OPEN"
        strat.entry_price = 200.0
        strat.entry_time = time.time() - 45
        strat.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.3}}
        ws.strategy_ce = strat

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch(
            "src.engines.live_engine.get_notifier", return_value=MagicMock()
        ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            engine.global_trader.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
            engine.global_trader.trade_quantity = 10

            sk = "CE_6750_16DEC26"
            engine.active_positions[sk] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 200.0,
                "entry_time": datetime(2026, 11, 27, 13, 55, 0),
                "token": "222",
                "symbol": "CRUDEOILM16DEC266750CE",
                "exchange": "MCX",
                "order_id": "ANGEL-BUY-1",
                "status": "CONFIRMED",
            }
            engine.entry_prices[sk] = 200.0

            executor = SignalExecutor(engine, MagicMock(), ws.ce_info, ws.pe_info)

            # 1) Broker rejects the SELL order -> position MUST stay open & managed!
            ws.broker.place_market_order.return_value = {"error": "Order rejected by RMS"}
            executor.handle_signal("CE", "EXIT", 180.0, strat)
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

            assert sk in engine.active_positions
            assert engine.active_positions[sk]["status"] == "CONFIRMED"
            assert engine.daily_pnl == 0
            assert engine.global_trader.current_trade == "CE"
            assert strat.trade_state == "OPEN"

            # 2) Next tick: broker accepts SELL -> now state commits cleanly
            ws.broker.place_market_order.return_value = {"order_id": "ANGEL-EXIT-99"}
            executor.handle_signal("CE", "EXIT", 180.0, strat)
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

            assert sk not in engine.active_positions
            assert engine.daily_pnl == pytest.approx(-200.0)
            assert engine.global_trader.current_trade is None
            assert strat.trade_state == "IDLE"

    def test_duplicate_concurrent_exit_is_blocked_while_exiting(self):
        import threading as _th
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        gate = _th.Event()

        def _slow_broker_sell(**_kwargs):
            gate.wait(timeout=2.0)
            return {"order_id": "ANGEL-EXIT-SLOW"}

        ws.broker.place_market_order.side_effect = _slow_broker_sell

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch.object(
            le_mod, "datetime", _make_fixed_daytime_datetime()
        ):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            sk = "CE_6750_16DEC26"
            engine.active_positions[sk] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 200.0,
                "entry_time": datetime(2026, 11, 27, 13, 55, 0),
                "token": "222",
                "symbol": "CRUDEOILM16DEC266750CE",
                "exchange": "MCX",
                "status": "CONFIRMED",
            }

            first = engine.execute_live_trade("CE", "EXIT", 190.0)
            second = engine.execute_live_trade("CE", "EXIT", 189.0)  # arrives while first is in flight
            assert first is True
            assert second is False  # Duplicate SELL prevented!

            gate.set()
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)
            assert ws.broker.place_market_order.call_count == 1

    def test_exit_finds_open_position_even_after_atm_strike_roll(self):
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch.object(
            le_mod, "datetime", _make_fixed_daytime_datetime()
        ):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            # Opened when ATM was 6700
            engine.active_positions["CE_6700_16DEC26"] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 220.0,
                "entry_time": datetime(2026, 11, 27, 13, 50, 0),
                "token": "219",
                "symbol": "CRUDEOILM16DEC266700CE",
                "exchange": "MCX",
                "status": "CONFIRMED",
            }
            # ATM later rolled to 6750 on ws
            ws.atm_strike = 6750
            ok = engine.execute_live_trade("CE", "EXIT", 240.0)
            assert ok is True
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)
            assert "CE_6700_16DEC26" not in engine.active_positions
            ws.broker.place_market_order.assert_called_once_with(
                symbol_token="219",
                trading_symbol="CRUDEOILM16DEC266700CE",
                transaction_type="SELL",
                quantity=10,
                exchange="MCX",
            )


class TestItem3LiveBuyAsyncRollback:
    """Item #3: When Angel One rejects an async BUY or throws an exception,
    active_positions, trades_today, global_trader, AND strategy.trade_state must
    ALL roll back cleanly to IDLE/None.
    """

    @pytest.mark.parametrize("failure_mode", ["rejected", "exception"])
    def test_failed_async_buy_rolls_back_engine_global_trader_and_strategy(self, failure_mode):
        from src.core.signal_executor import SignalExecutor
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        ws.broker.get_funds_cached.return_value = {"availablecash": 100000.0}
        if failure_mode == "rejected":
            ws.broker.place_market_order.return_value = {"error": "Insufficient margin for order"}
        else:
            ws.broker.place_market_order.side_effect = RuntimeError("Unexpected broker SDK crash")

        strat = MagicMock()
        strat.trade_state = "IDLE"
        strat.entry_price = None
        strat._underlying_trend = "bullish"
        strat._signal_persistence_seconds = 25.0
        strat._required_persistence_seconds = 15.0
        strat.get_signal_snapshot.return_value = {
            "scores": {"signal_score": 0.80, "threshold": 0.50},
            "adaptive": {"persistence_elapsed": 25.0, "persistence_required": 15.0},
            "greeks": {"delta": 0.50, "theta": -2.0, "vega": 3.5},
            "reason": "score_above_threshold",
        }
        ws.strategy_ce = strat

        mock_validator = MagicMock()
        mock_validator.validate_order.return_value = (True, "")

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch(
            "src.engines.live_engine.OrderValidator", return_value=mock_validator
        ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True

            app_ref = MagicMock(ws=ws, profit_bias_enabled=False)
            executor = SignalExecutor(engine, MagicMock(), ws.ce_info, ws.pe_info, app_ref=app_ref)
            executor._get_strategy_settings = lambda: {
                "confirmation_required": False,
                "trend_alignment": False,
                "use_greeks": False,
            }

            executor.handle_signal("CE", "BUY", 200.0, strat)
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

            assert engine.active_positions == {}
            assert engine.trades_today == 0
            assert engine.global_trader.current_trade is None
            assert strat.trade_state == "IDLE"
            assert strat.entry_price is None


class TestItem4BrokerPositionSyncAndReconcile:
    """Item #4: Startup sync_with_broker and periodic _reconcile_positions must keep
    global_trader, live_engine.active_positions, AND strategy.trade_state in 3-way sync,
    never clobber in-flight orders, and never misread 'COPPER...FUT' as 'PE'.
    """

    def test_startup_sync_with_broker_hydrates_all_three_layers_and_allows_exit(self):
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        strat_ce = MagicMock()
        strat_ce.trade_state = "IDLE"
        strat_ce.entry_price = None
        strat_ce.entry_time = None
        ws.strategy_ce = strat_ce
        ws.broker.get_positions.return_value = [
            {
                "tradingsymbol": "CRUDEOILM16DEC266750CE",
                "symboltoken": "222",
                "exchange": "MCX",
                "netqty": 10,
                "averageprice": 215.0,
                "lotsize": 10,
            }
        ]

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch.object(
            le_mod, "datetime", _make_fixed_daytime_datetime()
        ):
            engine = LiveTradingEngine(ws)
            ws.live_engine = engine
            engine.is_live_trading = True

            assert engine.global_trader.sync_with_broker(ws.broker) is True
            assert engine.global_trader.current_trade == "CE"
            assert strat_ce.trade_state == "OPEN"
            assert strat_ce.entry_price == pytest.approx(215.0)
            assert len(engine.active_positions) == 1

            # Now an EXIT signal must find the recovered position and close it at the broker!
            assert engine.execute_live_trade("CE", "EXIT", 230.0) is True
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

            ws.broker.place_market_order.assert_called_once_with(
                symbol_token="222",
                trading_symbol="CRUDEOILM16DEC266750CE",
                transaction_type="SELL",
                quantity=10,
                exchange="MCX",
            )
            assert engine.active_positions == {}
            assert engine.global_trader.current_trade is None
            assert strat_ce.trade_state == "IDLE"

    def test_reconcile_skips_in_flight_orders_clears_ghosts_and_ignores_copper_fut(self):
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        strat_ce = MagicMock(trade_state="OPEN", entry_price=200.0, entry_time=time.time())
        ws.strategy_ce = strat_ce
        # Broker holds a COPPER futures contract ('COPPER' contains 'PE', must NOT be misread as PE option!)
        ws.broker.get_positions.return_value = [
            {"tradingsymbol": "COPPER26DEC850FUT", "netqty": 2500, "averageprice": 845.0}
        ]

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch(
            "src.engines.live_engine.get_notifier", return_value=MagicMock()
        ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            engine.global_trader.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
            sk = "CE_6750_16DEC26"
            engine.active_positions[sk] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 200.0,
                "token": "222",
                "symbol": "CRUDEOILM16DEC266750CE",
                "status": "DISPATCHING",
            }

            # 1) While DISPATCHING, reconcile MUST NOT wipe the in-flight order as a ghost
            engine._reconcile_positions()
            assert sk in engine.active_positions
            assert engine.global_trader.current_trade == "CE"
            assert strat_ce.trade_state == "OPEN"

            # 2) Once status is CONFIRMED and broker still shows no CE (e.g. closed in Angel app),
            #    reconcile clears ALL THREE layers and ignores COPPER...FUT!
            engine.active_positions[sk]["status"] = "CONFIRMED"
            engine._reconcile_positions()
            assert engine.active_positions == {}
            assert engine.global_trader.current_trade is None
            assert strat_ce.trade_state == "IDLE"


class TestItem8EodAutoSquareOffSync:
    """Item #8: EOD auto square-off must close PaperTrader positions + reset strategy
    in Paper mode, and must fail loudly if Angel One rejects EOD square-off in Live mode.
    """

    @pytest.mark.asyncio
    async def test_eod_square_off_closes_paper_trader_and_resets_strategy(self):
        import pandas as pd
        from src.engines.live_engine import LiveTradingEngine
        from src.services.scheduler import TradingScheduler
        from src.trading.paper_trader import PaperTrader

        ws = _make_ws_mock()
        ws.exchange = "MCX"
        # Static ce_info has NO 'ltp', price comes from strategy_ce.data['ltp']
        strat_ce = MagicMock()
        strat_ce.trade_state = "OPEN"
        strat_ce.entry_price = 200.0
        strat_ce.data = pd.DataFrame([{"ltp": 225.0}])
        ws.strategy_ce = strat_ce
        ws.strategy_pe = MagicMock(trade_state="IDLE", data=pd.DataFrame())

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.atexit.register"
        ), patch("src.trading.paper_trader.check_trading_day", return_value=True), patch.object(
            PaperTrader, "_record_order"
        ), patch("src.utils.notifier.get_notifier", return_value=MagicMock()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = False
            ws.live_engine = engine

            pt = PaperTrader(initial_balance=100000.0, global_trader=engine.global_trader)
            pt.execute_signal("BUY", "CRUDEOILM16DEC266750CE", 200.0, 10, exchange="MCX")
            engine.global_trader.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
            engine.global_trader.trade_quantity = 10

            app_ref = MagicMock(ws=ws, paper_trader=pt)
            sched = TradingScheduler()
            sched._app_reference = app_ref

            await sched._square_off_job("MCX")

            assert "CRUDEOILM16DEC266750CE" not in pt.positions
            assert engine.global_trader.current_trade is None
            assert strat_ce.trade_state == "IDLE"

    @pytest.mark.asyncio
    async def test_eod_square_off_raises_if_live_broker_rejects_exit(self):
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine
        from src.services.scheduler import TradingScheduler

        ws = _make_ws_mock()
        ws.exchange = "MCX"
        ws.broker.place_market_order.return_value = {"error": "Broker RMS timeout"}
        ws.strategy_ce = MagicMock(trade_state="OPEN", entry_price=200.0, data=MagicMock(empty=True))
        ws.ohlc_ce = MagicMock(empty=True)

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.trade_logger", MagicMock()
        ), patch("src.engines.live_engine.atexit.register"), patch(
            "src.utils.notifier.get_notifier", return_value=MagicMock()
        ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            ws.live_engine = engine
            engine.global_trader.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
            engine.global_trader._current_price = 195.0
            engine.active_positions["CE_6750_16DEC26"] = {
                "option_type": "CE",
                "lots": 1,
                "lot_size": 10,
                "entry_price": 200.0,
                "entry_time": datetime(2026, 11, 27, 13, 55, 0),
                "token": "222",
                "symbol": "CRUDEOILM16DEC266750CE",
                "exchange": "MCX",
                "status": "CONFIRMED",
            }

            sched = TradingScheduler()
            sched._app_reference = MagicMock(ws=ws, paper_trader=None)

            with pytest.raises(RuntimeError, match="Broker rejected or failed EOD square-off"):
                await sched._square_off_job("MCX")

            # Position stays tracked so operator knows it is still open!
            assert engine.global_trader.current_trade == "CE"
            assert "CE_6750_16DEC26" in engine.active_positions


class TestItem5ReversalFlipEndToEnd:
    """Item #5: EXIT_AND_FLIP must close the losing leg and enter the opposite leg in
    both Paper and Live modes, and must ABORT the opposite BUY if the Live exit fails.
    """

    def test_paper_exit_and_flip_closes_ce_and_opens_pe(self):
        import pandas as pd
        from src.core.signal_executor import SignalExecutor
        from src.engines.live_engine import LiveTradingEngine
        from src.trading.paper_trader import PaperTrader
        from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket

        ws = _make_ws_mock()
        strat_ce = MagicMock(
            trade_state="IDLE", entry_price=None, _last_exit_reason="reversal_flip",
            pending_flip_direction="PE", flips_today=0,
        )
        strat_ce.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.75}, "reason": "score_above_threshold"}
        strat_pe = MagicMock(trade_state="IDLE", entry_price=None, data=pd.DataFrame([{"ltp": 185.0}]))
        strat_pe.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.78}, "reason": "score_above_threshold"}
        ws.strategy_ce = strat_ce
        ws.strategy_pe = strat_pe

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "src.engines.live_engine.atexit.register"
        ), patch("src.trading.paper_trader.check_trading_day", return_value=True), patch.object(
            PaperTrader, "_record_order"
        ):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = False
            ws.live_engine = engine
            pt = PaperTrader(initial_balance=100000.0, global_trader=engine.global_trader)
            app_ref = MagicMock(ws=ws, profit_bias_enabled=False)
            executor = SignalExecutor(engine, pt, ws.ce_info, ws.pe_info, app_ref=app_ref)
            executor._get_strategy_settings = lambda: {
                "confirmation_required": False, "trend_alignment": False, "use_greeks": False
            }
            ws.signal_executor = executor
            ws._handle_signal = lambda opt, sig, px=None: executor.handle_signal(
                opt, sig, px, strat_ce if opt == "CE" else strat_pe
            )

            # 1) Enter CE in paper mode
            assert ws._handle_signal("CE", "BUY", 210.0) is True
            assert "CRUDEOILM16DEC266750CE" in pt.positions
            assert engine.global_trader.current_trade == "CE"

            # 2) Trigger EXIT_AND_FLIP on CE -> closes CE and opens PE
            assert ws._handle_signal("CE", "EXIT_AND_FLIP", 190.0) is True
            assert CrudeATMWebSocket._execute_reversal_flip_entry(ws, "CE", "PE") is True

            assert "CRUDEOILM16DEC266750CE" not in pt.positions
            assert "CRUDEOILM16DEC266750PE" in pt.positions
            assert engine.global_trader.current_trade == "PE"
            assert strat_ce.trade_state == "IDLE"
            assert strat_pe.trade_state == "OPEN"
            assert strat_ce.flips_today == 1

    def test_live_exit_and_flip_waits_for_exit_ack_then_opens_opposite_or_aborts_on_reject(self):
        import pandas as pd
        from src.core.signal_executor import SignalExecutor
        from src.engines import live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine
        from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket

        for exit_accepted in (True, False):
            ws = _make_ws_mock()
            ws.broker.get_funds_cached.return_value = {"availablecash": 100000.0}
            if exit_accepted:
                ws.broker.place_market_order.side_effect = [
                    {"order_id": "ANGEL-EXIT-CE-1"},
                    {"order_id": "ANGEL-BUY-PE-2"},
                ]
            else:
                ws.broker.place_market_order.return_value = {"error": "RMS reject on CE exit"}

            strat_ce = MagicMock(
                trade_state="OPEN", entry_price=200.0, entry_time=time.time() - 200,
                _last_exit_reason="reversal_flip", pending_flip_direction="PE", flips_today=0,
            )
            strat_ce.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.4}}
            strat_pe = MagicMock(trade_state="IDLE", entry_price=None, data=pd.DataFrame([{"ltp": 190.0}]))
            strat_pe.get_signal_snapshot.return_value = {"scores": {"signal_score": 0.80}}
            ws.strategy_ce = strat_ce
            ws.strategy_pe = strat_pe

            mock_validator = MagicMock()
            mock_validator.validate_order.return_value = (True, "")

            with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
                "src.engines.live_engine.trade_logger", MagicMock()
            ), patch("src.engines.live_engine.atexit.register"), patch(
                "src.engines.live_engine.OrderValidator", return_value=mock_validator
            ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
                engine = LiveTradingEngine(ws)
                engine.is_live_trading = True
                engine.last_order_time = time.time() - 200  # CE bought 200s ago
                ws.live_engine = engine
                engine.global_trader.start_trade("CE", 200.0, "BUY", "CRUDEOILM16DEC266750CE")
                engine.global_trader.trade_quantity = 10
                engine.active_positions["CE_6750_16DEC26"] = {
                    "option_type": "CE", "lots": 1, "lot_size": 10, "entry_price": 200.0,
                    "entry_time": datetime(2026, 11, 27, 13, 55, 0), "token": "222",
                    "symbol": "CRUDEOILM16DEC266750CE", "exchange": "MCX", "status": "CONFIRMED",
                }

                app_ref = MagicMock(ws=ws, profit_bias_enabled=False)
                executor = SignalExecutor(engine, MagicMock(), ws.ce_info, ws.pe_info, app_ref=app_ref)
                executor._get_strategy_settings = lambda: {
                    "confirmation_required": False, "trend_alignment": False, "use_greeks": False
                }
                ws._handle_signal = lambda opt, sig, px=None: executor.handle_signal(
                    opt, sig, px, strat_ce if opt == "CE" else strat_pe
                )

                assert ws._handle_signal("CE", "EXIT_AND_FLIP", 180.0) is True
                CrudeATMWebSocket._execute_reversal_flip_entry(ws, "CE", "PE")

                # Join exit + flip + buy threads
                for _ in range(3):
                    for t in list(engine._active_order_threads):
                        t.join(timeout=2.0)

                if exit_accepted:
                    assert engine.global_trader.current_trade == "PE"
                    assert "CE_6750_16DEC26" not in engine.active_positions
                    assert "PE_6750_16DEC26" in engine.active_positions
                    assert strat_ce.flips_today == 1
                else:
                    # Exit failed -> PE BUY MUST NOT have been sent!
                    assert ws.broker.place_market_order.call_count == 1
                    assert engine.global_trader.current_trade == "CE"
                    assert "CE_6750_16DEC26" in engine.active_positions
                    assert "PE_6750_16DEC26" not in engine.active_positions
                    assert strat_ce.flips_today == 0


class TestItem9SessionAutoRefreshAndFundsEnvelope:
    """Verify Angel One Invalid Token (AG8001) auto-refreshes across REST + Greeks and LiveEngine unwraps funds envelope."""

    def test_broker_get_funds_and_positions_self_heal_on_invalid_token_with_angel_one_env(self, monkeypatch):
        from src.brokers.broker import Broker
        from src.brokers.angel_greeks import get_angel_greeks_api

        # Ensure ONLY ANGEL_ONE_* env vars are set (matching .env), NOT legacy ANGEL_*
        monkeypatch.delenv("ANGEL_TOTP_SECRET", raising=False)
        monkeypatch.delenv("ANGEL_PASSWORD", raising=False)
        monkeypatch.delenv("ANGEL_CLIENT_CODE", raising=False)
        monkeypatch.setenv("ANGEL_ONE_CLIENT_CODE", "R182159")
        monkeypatch.setenv("ANGEL_ONE_PASSWORD", "1010")
        monkeypatch.setenv("ANGEL_ONE_TOTP_SECRET", "JBSWY3DPEHPK3PXP")

        smart_api = MagicMock()
        smart_api.api_key = "test_key"
        smart_api.client_code = None
        smart_api.jwtToken = None
        smart_api.feedToken = None

        # 1st rmsLimit call returns AG8001 Invalid Token, 2nd succeeds after generateSession
        smart_api.rmsLimit.side_effect = [
            {"status": False, "message": "Invalid Token", "errorcode": "AG8001", "data": None},
            {"status": True, "data": {"availablecash": "55000.00", "availablemargin": "0.00", "net": "55000.00"}},
        ]
        smart_api.generateSession.return_value = {
            "status": True,
            "data": {
                "jwtToken": "Bearer NEW_JWT_TOKEN_123",
                "feedToken": "NEW_FEED_456",
                "refreshToken": "NEW_REFRESH_789",
            },
        }

        with patch.object(Broker, "_initialize_order_websocket"):
            broker = Broker(smart_api)

        propagated = {}
        broker.register_token_refresh_callback(
            lambda jwt_t, feed_t, ref_t: propagated.update(jwt=jwt_t, feed=feed_t, refresh=ref_t)
        )

        funds = broker.get_funds_cached()
        assert funds["status"] is True
        assert funds["data"]["availablecash"] == "55000.00"
        assert smart_api.generateSession.call_count == 1
        # SmartConnect adds "Bearer " itself, so the raw JWT must be stored (AG8001 double-prefix fix).
        smart_api.setAccessToken.assert_called_once_with("NEW_JWT_TOKEN_123")
        smart_api.setFeedToken.assert_called_once_with("NEW_FEED_456")
        assert propagated["jwt"] == "Bearer NEW_JWT_TOKEN_123"
        assert propagated["feed"] == "NEW_FEED_456"
        # AngelGreeksAPI must receive normalized JWT without double "Bearer " prefix
        assert get_angel_greeks_api().jwt_token == "NEW_JWT_TOKEN_123"

        # check_sufficient_funds must succeed even when availablemargin == 0 because cash/net is 55000
        suff = broker.check_sufficient_funds("111", qty=10, estimated_price=200.0)
        assert suff["sufficient"] is True

    def test_initialize_positions_does_not_lock_out_when_session_refresh_fails_then_recovers(self, monkeypatch):
        from src.brokers.broker import Broker

        monkeypatch.delenv("ANGEL_ONE_TOTP_SECRET", raising=False)
        monkeypatch.delenv("ANGEL_TOTP_SECRET", raising=False)

        smart_api = MagicMock()
        smart_api.position.side_effect = [
            {"status": False, "message": "Invalid Token", "errorcode": "AG8001"},
            {
                "status": True,
                "data": [{
                    "tradingsymbol": "CRUDEOILM16DEC266750PE",
                    "symboltoken": "333",
                    "netqty": "10",
                    "buyqty": "10",
                    "sellqty": "0",
                    "buyavgprice": "210.0",
                    "sellavgprice": "0.0",
                    "ltp": "225.0",
                    "realised": "0.0",
                    "unrealised": "150.0",
                    "exchange": "MCX",
                }],
            },
        ]

        with patch.object(Broker, "_initialize_order_websocket"):
            broker = Broker(smart_api)

        # First call fails because TOTP secret is missing -> _positions_initialized must stay False!
        assert broker.initialize_positions() is False
        assert broker._positions_initialized is False

        # Second call succeeds and hydrates position with strict suffix option_type
        assert broker.initialize_positions() is True
        assert broker._positions_initialized is True
        positions = broker.get_positions()
        assert len(positions) == 1
        assert positions[0]["option_type"] == "PE"

    def test_angel_greeks_api_refreshes_token_and_retries_on_ag8001(self):
        from src.brokers.angel_greeks import AngelGreeksAPI

        api = AngelGreeksAPI()
        api.api_key = "test_key"
        api.set_session_tokens("Bearer EXPIRED_TOKEN")
        assert api.jwt_token == "EXPIRED_TOKEN"

        expired_resp = MagicMock(status_code=200)
        expired_resp.json.return_value = {"status": False, "errorcode": "AG8001", "message": "Invalid Token"}

        valid_resp = MagicMock(status_code=200)
        valid_resp.json.return_value = {
            "status": True,
            "data": {"delta": "0.52", "gamma": "0.0012", "theta": "-4.5", "vega": "3.2", "iv": "31.4"},
        }

        def _fake_refresh():
            api.set_session_tokens("Bearer FRESH_TOKEN")
            return True

        api.set_token_refresh_callback(_fake_refresh)
        api._min_request_interval = 0.0

        with patch.object(api._session, "post", side_effect=[expired_resp, valid_resp]) as mock_post:
            res = api.get_option_greeks("CRUDEOIL", "16DEC2026", 6750, "CE")

        assert res is not None
        assert res["delta"] == pytest.approx(0.52)
        assert mock_post.call_count == 2
        # Verify 2nd call used Bearer FRESH_TOKEN (no double Bearer)
        second_headers = mock_post.call_args_list[1].kwargs["headers"]
        assert second_headers["Authorization"] == "Bearer FRESH_TOKEN"

    def test_live_engine_buy_accepts_real_broker_funds_envelope(self):
        import src.engines.live_engine as le_mod
        from src.engines.live_engine import LiveTradingEngine

        ws = _make_ws_mock()
        # Real Broker.get_funds_cached() returns {"status": True, "data": {...}} with availablemargin=0
        ws.broker.get_funds_cached.return_value = {
            "status": True,
            "data": {"availablecash": "50000.00", "availablemargin": "0.00", "net": "50000.00"},
        }
        ws.broker.place_market_order.return_value = {"order_id": "ORD_LIVE_ENV_1"}
        mock_validator = MagicMock()
        mock_validator.validate_order.return_value = (True, "OK")

        with patch.object(LiveTradingEngine, "_start_reconciliation_loop"), patch(
            "atexit.register"
        ), patch("src.engines.live_engine.trade_logger", MagicMock()), patch(
            "src.engines.live_engine.OrderValidator", return_value=mock_validator
        ), patch.object(le_mod, "datetime", _make_fixed_daytime_datetime()):
            engine = LiveTradingEngine(ws)
            engine.is_live_trading = True
            ok = engine.execute_live_trade("CE", "BUY", 200.0)
            for t in list(engine._active_order_threads):
                t.join(timeout=2.0)

        assert ok is True
        assert ws.broker.place_market_order.call_count == 1
        assert "CE_6750_16DEC26" in engine.active_positions


class TestItem10TestLogAndHolidayIsolation:
    """Verify pytest runs never pollute production JSONL logs and holiday gate never traps Paper SELL exits."""

    def test_paper_trader_skips_prod_logs_under_pytest_and_allows_sell_on_non_trading_day(self, tmp_path):
        from pathlib import Path
        from src.trading.paper_trader import PaperTrader
        from src.utils.trade_logger import TradeLogger

        prod_trades_dir = (Path(__file__).resolve().parent.parent.parent / "logs" / "trades").resolve()
        tl = TradeLogger()
        assert tl.log_dir.resolve() != prod_trades_dir

        # Default PaperTrader under pytest does not persist to ./logs
        pt_default = PaperTrader(initial_balance=100000.0)
        assert pt_default._persist_orders is False

        # Explicit tmp_path persists ONLY to tmp_path
        pt = PaperTrader(initial_balance=100000.0, log_dir=tmp_path)
        assert pt._persist_orders is True
        with patch.object(pt, "_calculate_slippage", return_value=0.0):
            assert pt.execute_signal("BUY", "CRUDEOIL26NOV6000CE", 100.0, qty=10) is not None

            # Simulate midnight / holiday rollover: new BUY is blocked, but SELL closing open position MUST succeed!
            with patch("src.trading.paper_trader.check_trading_day", return_value=False):
                assert pt.execute_signal("BUY", "CRUDEOIL26NOV6000PE", 100.0, qty=10) is None
                sell_id = pt.execute_signal("SELL", "CRUDEOIL26NOV6000CE", 115.0, qty=10)
                assert sell_id is not None
                assert "CRUDEOIL26NOV6000CE" not in pt.positions

        written_files = list(tmp_path.glob("paper-orders-*.jsonl"))
        assert len(written_files) == 1
        lines = written_files[0].read_text(encoding="utf-8").strip().splitlines()
        assert len(lines) == 2


class TestItem11AngelOneBrokerageAndStatutoryCharges:
    """Verify Angel One MCX/NFO option brokerage & statutory taxes turn fake micro-scalps into real net P&L."""

    def test_itemized_angel_one_mcx_and_nfo_option_charges(self):
        from src.trading.brokerage_charges import calculate_angel_one_option_charges

        # BUY 100 qty @ ₹200 on MCX (turnover = ₹20,000):
        # Brokerage = 20.00, CTT = 0.00 (BUY exempt), MCX txn = 20000*0.000418 = 8.36,
        # SEBI = 20000*0.000001 = 0.02, Stamp = 20000*0.00003 = 0.60,
        # GST = 18% * (20 + 8.36 + 0.02) = 5.11 => Total = 34.09
        buy_mcx = calculate_angel_one_option_charges("BUY", 200.0, 100, exchange="MCX")
        assert buy_mcx.brokerage == pytest.approx(20.0)
        assert buy_mcx.stt_ctt == pytest.approx(0.0)
        assert buy_mcx.exchange_txn_charge == pytest.approx(8.36)
        assert buy_mcx.sebi_fee == pytest.approx(0.02)
        assert buy_mcx.stamp_duty == pytest.approx(0.60)
        assert buy_mcx.gst == pytest.approx(5.11)
        assert buy_mcx.total == pytest.approx(34.09)

        # SELL 100 qty @ ₹210 on MCX (turnover = ₹21,000):
        # Brokerage = 20.00, CTT = 21.00 (0.10%), MCX txn = 8.78, SEBI = 0.02, Stamp = 0.00,
        # GST = 18% * (20 + 8.78 + 0.02) = 5.18 => Total = 54.98
        sell_mcx = calculate_angel_one_option_charges("SELL", 210.0, 100, exchange="MCX")
        assert sell_mcx.stt_ctt == pytest.approx(21.0)
        assert sell_mcx.stamp_duty == pytest.approx(0.0)
        assert sell_mcx.total == pytest.approx(54.98)

        # NFO exchange txn rate (0.03503%) is lower than MCX (0.0418%)
        buy_nfo = calculate_angel_one_option_charges("BUY", 200.0, 100, exchange="NFO")
        assert buy_nfo.exchange_txn_charge == pytest.approx(7.01)

    def test_paper_trader_charges_reconcile_balance_and_expose_micro_scalp_net_loss(self):
        import src.trading.paper_trader as pt_mod
        from src.trading.paper_trader import PaperTrader

        # Production runtime enables charges automatically
        with patch.object(pt_mod, "_is_test_runtime", return_value=False):
            prod_pt = PaperTrader(initial_balance=100000.0, persist_orders=False)
            assert prod_pt._include_charges is True

        # Micro-scalp: BUY 10 @ 100, SELL 10 @ 103 (+₹30 gross, but ~₹48+ Angel One round-trip charges -> NET LOSS!)
        pt = PaperTrader(initial_balance=100000.0, include_charges=True)
        with patch.object(pt, "_calculate_slippage", return_value=0.0):
            assert pt.execute_signal("BUY", "CRUDEOIL26NOV6000CE", 100.0, qty=10, exchange="MCX") is not None
            assert pt.execute_signal("SELL", "CRUDEOIL26NOV6000CE", 103.0, qty=10, exchange="MCX") is not None

        assert pt.stats["gross_pnl"] == pytest.approx(30.0)
        assert pt.stats["total_charges"] > 45.0
        assert pt.stats["net_pnl"] == pytest.approx(30.0 - pt.stats["total_charges"], abs=0.02)
        assert pt.stats["total_pnl"] == pytest.approx(pt.stats["net_pnl"])
        # Because net_pnl < 0 after brokerage & taxes, win_count MUST be 0 and loss_count MUST be 1!
        assert pt.stats["win_count"] == 0
        assert pt.stats["loss_count"] == 1
        # Exact cash reconciliation: ending balance == initial + gross_pnl - total_charges
        assert pt.balance == pytest.approx(100000.0 + pt.stats["net_pnl"], abs=0.02)

    def test_partial_exit_allocates_entry_charges_proportionally(self):
        from src.trading.paper_trader import PaperTrader

        pt = PaperTrader(initial_balance=100000.0, include_charges=True)
        with patch.object(pt, "_calculate_slippage", return_value=0.0):
            pt.execute_signal("BUY", "CRUDEOIL26NOV6000PE", 100.0, qty=20, exchange="MCX")
            pt.execute_signal("SELL", "CRUDEOIL26NOV6000PE", 120.0, qty=10, exchange="MCX")
            pt.execute_signal("SELL", "CRUDEOIL26NOV6000PE", 130.0, qty=10, exchange="MCX")

        # Gross: 10*(120-100) + 10*(130-100) = 200 + 300 = 500
        assert pt.stats["gross_pnl"] == pytest.approx(500.0)
        # 3 executed orders (1 BUY + 2 SELLs => 3 * ₹20 = ₹60 brokerage + taxes)
        assert pt.stats["total_charges"] > 70.0
        assert pt.stats["net_pnl"] == pytest.approx(500.0 - pt.stats["total_charges"], abs=0.02)
        assert pt.balance == pytest.approx(100000.0 + pt.stats["net_pnl"], abs=0.02)






