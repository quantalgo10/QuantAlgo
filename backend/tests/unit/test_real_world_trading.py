"""
Unit Tests for Real-World Trading Engine Integrity & Reliability Fixes
Covers:
- Indicator cache key isolation (CE/PE/FUT never cross-contaminate)
- FastTickProcessor Redis hash separation (latest_ltp vs latest_ticks)
- Option-chain token isolation & single evaluation per ATM tick
- Exchange-aware trading hours & EOD square-off (MCX vs NFO/BFO)
- 1-minute candle aggregation + incremental volume delta + bootstrap_candles
- Underlying trend tracking, option-buying VWAP/depth symmetry, momentum gate & threshold floor
- SignalExecutor paper-mode risk limits, strategy Greeks lookup, lot_size sync, auto-exit sync
- Circuit breaker auto-clear on expiry & OrderValidator fail-closed margin check
"""
import json
import os
import sys
import time
from datetime import datetime, time as dt_time
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytz
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))


class TestIndicatorAndTickIsolation:
    def test_indicator_cache_key_isolates_ce_and_pe_with_same_len_and_close(self):
        from src.core.indicators import add_indicators_to_ohlc

        idx = pd.date_range("2026-11-27 22:00:00", periods=30, freq="1min")
        df_ce = pd.DataFrame({
            "open": np.linspace(300.0, 349.0, 30),
            "high": np.linspace(305.0, 355.0, 30),
            "low": np.linspace(298.0, 345.0, 30),
            "close": np.linspace(301.0, 350.0, 30),
            "volume": np.full(30, 100.0),
        }, index=idx)
        df_pe = pd.DataFrame({
            "open": np.linspace(410.0, 351.0, 30),
            "high": np.linspace(415.0, 355.0, 30),
            "low": np.linspace(405.0, 345.0, 30),
            "close": np.linspace(409.0, 350.0, 30),  # Identical length (30) and last close (350.0)!
            "volume": np.full(30, 500.0),
        }, index=idx)

        out_ce = add_indicators_to_ohlc(df_ce.copy())
        out_pe = add_indicators_to_ohlc(df_pe.copy())

        assert out_ce["rsi"].iloc[-1] != out_pe["rsi"].iloc[-1]
        assert out_ce["fast_ema"].iloc[-1] != out_pe["fast_ema"].iloc[-1]

    def test_fast_tick_processor_writes_latest_ltp_not_latest_ticks(self):
        from src.data.fast_tick_processor import FastTickProcessor, FastTick

        mock_redis = MagicMock()
        mock_pipe = MagicMock()
        mock_redis.pipeline.return_value = mock_pipe

        proc = FastTickProcessor(redis_client=mock_redis)
        tick = FastTick(
            token="586226",
            ltp=342.5,
            volume=1000,
            oi=500,
            tick_type="CE",
            timestamp=time.time(),
        )
        proc._redis_batch.append(tick)
        proc._flush_redis_batch()

        hset_calls = [c.args for c in mock_pipe.hset.call_args_list]
        assert any(args[0] == "latest_ltp" and args[1] == "586226" for args in hset_calls)
        assert not any(args[0] == "latest_ticks" for args in hset_calls)

    def test_option_chain_token_isolated_from_atm_strategy_and_writes_own_symbol(self):
        from src.ws_handler.crude_atm_websocket import CrudeATMWebSocket

        ws = CrudeATMWebSocket.__new__(CrudeATMWebSocket)
        ws.instrument_name = "CRUDEOILM"
        ws.exchange = "MCX"
        ws.tokens = ["576265", "586226", "586376"]
        ws.token_type_map = {"576265": "FUT", "586226": "CE", "586376": "PE"}
        ws.ce_info = {"token": "586226", "symbol": "CRUDEOILM16DEC267750CE", "exchange": "MCX"}
        ws.pe_info = {"token": "586376", "symbol": "CRUDEOILM16DEC267750PE", "exchange": "MCX"}
        ws.fut_info = {"token": "576265", "symbol": "CRUDEOILM18DEC26FUT", "exchange": "MCX"}
        ws._option_chain_tokens = {"586441"}
        ws._option_chain_meta = {
            "586441": {
                "symbol": "CRUDEOILM16DEC268500PE",
                "option_type": "PE",
                "strike": 8500.0,
                "expiry": "2026-12-16",
                "exchange": "MCX",
            }
        }
        ws.fast_tick_processor = MagicMock()
        ws.strategy_ce = MagicMock()
        ws.strategy_pe = MagicMock()
        ws.redis_tick_manager = MagicMock()
        mock_redis = MagicMock()
        ws.redis_tick_manager.redis_buffer = MagicMock(redis_client=mock_redis)
        ws.last_tick_time = 0
        ws._last_ws_msg_log = time.time()
        ws._phase2_subscribed = True
        ws.optimized_handler = None
        ws.paper_trader = None
        ws.signal_executor = None
        ws.live_engine = MagicMock(is_live_trading=False)
        ws.ohlc_ce = pd.DataFrame()
        ws.ohlc_pe = pd.DataFrame()
        ws.ohlc_fut = pd.DataFrame()

        ws.on_data(None, {
            "token": "586441",
            "last_traded_price": 88435,  # ₹884.35
            "volume_trade_for_the_day": 120,
            "open_interest": 340,
            "exchange_timestamp": int(time.time() * 1000),
        })

        # Option-chain-only token must NEVER hit FastTickProcessor or ATM strategy
        ws.fast_tick_processor.process_tick.assert_not_called()
        ws.strategy_ce.update_data.assert_not_called()
        ws.strategy_pe.update_data.assert_not_called()
        ws.strategy_ce.generate_signals.assert_not_called()
        ws.strategy_pe.generate_signals.assert_not_called()

        # And it MUST write its own real symbol JSON into Redis latest_ticks
        mock_redis.hset.assert_called_once()
        hash_name, tok_arg, json_str = mock_redis.hset.call_args.args
        assert hash_name == "latest_ticks"
        assert tok_arg == "586441"
        payload = json.loads(json_str)
        assert payload["symbol"] == "CRUDEOILM16DEC268500PE"
        assert payload["strike"] == 8500.0
        assert abs(payload["price"] - 884.35) < 1e-6


class TestStrategyRealWorldBehavior:
    def _make_strategy(self):
        from src.strategies.strategy import HighWinRateStrategy
        strat = HighWinRateStrategy(contract_hub=None)
        return strat

    def test_exchange_aware_trading_hours(self):
        strat = self._make_strategy()

        strat.set_instrument("MCX", "CRUDEOILM")
        assert strat.trading_start_time == dt_time(9, 0)
        assert strat.trading_end_time == dt_time(23, 30)
        assert strat.eod_square_off_time == dt_time(23, 25)

        strat.set_instrument("NFO", "NIFTY")
        assert strat.trading_start_time == dt_time(9, 15)
        assert strat.trading_end_time == dt_time(15, 30)
        assert strat.eod_square_off_time == dt_time(15, 25)

    def test_1min_candle_aggregation_and_incremental_volume_delta(self):
        strat = self._make_strategy()
        ist = pytz.timezone("Asia/Kolkata")
        base_dt = ist.localize(datetime(2026, 11, 27, 14, 10, 5))
        base_ms = int(base_dt.timestamp() * 1000)

        # Two ticks inside 14:10 minute bucket
        strat.update_data({
            "exchange_timestamp": base_ms,
            "last_traded_price": 35000,  # ₹350.00
            "high_price_of_the_day": 45000,  # Day high should NOT leak into 1m bar high
            "low_price_of_the_day": 25000,   # Day low should NOT leak into 1m bar low
            "volume_trade_for_the_day": 10000,
            "open_interest": 500,
            "total_buy_quantity": 100,
            "total_sell_quantity": 80,
        })
        strat.update_data({
            "exchange_timestamp": base_ms + 15000,
            "last_traded_price": 35500,  # ₹355.00
            "high_price_of_the_day": 45000,
            "low_price_of_the_day": 25000,
            "volume_trade_for_the_day": 10050,
            "open_interest": 510,
            "total_buy_quantity": 120,
            "total_sell_quantity": 70,
        })
        # Third tick in 14:11 minute bucket
        strat.update_data({
            "exchange_timestamp": base_ms + 65000,
            "last_traded_price": 35800,  # ₹358.00
            "high_price_of_the_day": 45000,
            "low_price_of_the_day": 25000,
            "volume_trade_for_the_day": 10120,
            "open_interest": 525,
            "total_buy_quantity": 130,
            "total_sell_quantity": 60,
        })

        assert len(strat.data) == 2
        assert strat.data["open"].iloc[0] == pytest.approx(350.0)
        assert strat.data["high"].iloc[0] == pytest.approx(355.0)
        assert strat.data["low"].iloc[0] == pytest.approx(350.0)
        assert strat.data["close"].iloc[0] == pytest.approx(355.0)
        assert strat.data["volume"].iloc[0] == pytest.approx(50.0)  # Incremental delta, NOT 10050!
        assert strat.data["volume"].iloc[1] == pytest.approx(70.0)

    def test_bootstrap_candles_and_underlying_trend(self):
        strat = self._make_strategy()
        idx = pd.date_range("2026-11-27 21:00:00", periods=30, freq="1min", tz="Asia/Kolkata")
        df = pd.DataFrame({
            "timestamp": idx,
            "open": np.linspace(320.0, 350.0, 30),
            "high": np.linspace(322.0, 352.0, 30),
            "low": np.linspace(319.0, 349.0, 30),
            "close": np.linspace(321.0, 351.0, 30),
            "volume": np.full(30, 100.0),
        })
        assert strat.bootstrap_candles(df) is True
        assert len(strat.data) == 30
        assert not strat.data["fast_ema"].isna().any()

        for p in np.linspace(7700.0, 7740.0, 12):
            strat._update_underlying_trend(p)
        assert strat._underlying_trend == "bullish"

        for p in np.linspace(7740.0, 7690.0, 15):
            strat._update_underlying_trend(p)
        assert strat._underlying_trend == "bearish"

    def test_pe_vwap_depth_symmetry_and_threshold_floor(self):
        strat = self._make_strategy()
        # Feed flat/low scores to history and verify threshold stays >= 0.50
        for _ in range(30):
            strat._score_history.append(0.32)
        thresh = strat._get_dynamic_threshold(iv=0.30, greeks={"delta": -0.5}, current_rsi=50.0, option_type="PE")
        assert thresh >= 0.50

        # Buying PE above option VWAP with positive bid depth scores higher than below VWAP with negative depth
        s_above, _, comp_above = strat._calculate_advanced_signal_score(
            current_fast=360.0, current_slow=350.0, prev_fast=349.0, prev_slow=350.0,
            current_rsi=58.0, current_volume=100.0, current_volume_ma=100.0,
            current_oi=1000.0, current_oi_ma=1000.0, current_price=362.0, current_vwap=355.0,
            greeks={"delta": -0.5, "theta": -2.0, "gamma": 0.004}, iv=0.30,
            depth_signal=1.0, is_ce=False, symbol="CRUDEOILM16DEC267750PE",
        )
        s_below, _, comp_below = strat._calculate_advanced_signal_score(
            current_fast=360.0, current_slow=350.0, prev_fast=349.0, prev_slow=350.0,
            current_rsi=58.0, current_volume=100.0, current_volume_ma=100.0,
            current_oi=1000.0, current_oi_ma=1000.0, current_price=348.0, current_vwap=355.0,
            greeks={"delta": -0.5, "theta": -2.0, "gamma": 0.004}, iv=0.30,
            depth_signal=-1.0, is_ce=False, symbol="CRUDEOILM16DEC267750PE",
        )
        assert comp_above["volume_surge"] == 0.0  # ratio == 1.0 no longer awards free points
        assert comp_above["market_depth_bonus"] == 1.0
        assert comp_below["market_depth_bonus"] == 0.0
        assert s_above > s_below


class TestRiskAndExecutionSafety:
    def test_circuit_breaker_auto_clears_after_expiry(self):
        from src.engines.global_trader import GlobalTradingManager

        gt = GlobalTradingManager()
        gt._circuit_breaker_active = True
        gt._circuit_breaker_until = time.time() - 5.0
        gt._recent_losses.extend([time.time() - 10, time.time() - 8, time.time() - 6])

        status = gt.get_circuit_breaker_status()
        assert status["active"] is False
        assert status["remaining_seconds"] == 0
        assert len(gt._recent_losses) == 0

    def test_order_validator_margin_check_fails_closed(self):
        from src.validators.order_validator import OrderValidator

        broker_api = MagicMock()
        broker_api.rmsLimit.side_effect = RuntimeError("Network timeout")
        validator = OrderValidator(broker_api)

        has_margin, avail = validator._check_margin_available()
        assert has_margin is False
        assert avail == 0.0

    def test_signal_executor_paper_lot_sync_and_auto_exit_sync(self):
        from src.core.signal_executor import SignalExecutor
        from src.engines.global_trader import GlobalTradingManager
        from src.trading.paper_trader import PaperTrader

        gt = GlobalTradingManager()
        pt = PaperTrader(initial_balance=100000.0, global_trader=gt)

        live_engine = MagicMock()
        live_engine.is_live_trading = False
        live_engine.can_trade.return_value = True
        live_engine.trades_today = 0
        live_engine.max_trades_per_day = 50
        live_engine.daily_loss_limit = 25000
        live_engine.global_trader = gt

        ce_info = {"symbol": "CRUDEOILM16DEC267750CE", "lotsize": 10, "exchange": "MCX", "strike": 7750}
        pe_info = {"symbol": "CRUDEOILM16DEC267750PE", "lotsize": 10, "exchange": "MCX", "strike": 7750}

        strat = MagicMock()
        strat.trade_state = "IDLE"
        strat._underlying_trend = "bullish"
        strat._signal_persistence_seconds = 20.0
        strat._required_persistence_seconds = 15.0
        strat.get_signal_snapshot.return_value = {
            "scores": {"signal_score": 0.72, "threshold": 0.52},
            "adaptive": {"persistence_elapsed": 20.0, "persistence_required": 15.0},
            "greeks": {"delta": 0.52, "theta": -2.1, "vega": 4.2},
            "reason": "score_above_threshold",
        }

        app_ref = MagicMock()
        app_ref.ws = MagicMock(strategy_ce=strat, strategy_pe=MagicMock())
        app_ref.profit_bias_enabled = False

        executor = SignalExecutor(live_engine, pt, ce_info, pe_info, app_ref=app_ref)
        executor._get_strategy_settings = lambda: {
            "confirmation_required": True,
            "trend_alignment": True,
            "use_greeks": True,
        }

        ok = executor.handle_signal("CE", "BUY", 350.0, strat)
        assert ok is True
        assert gt.trade_quantity == 10  # Synced to lot_size=10, NOT 100!
        assert strat.trade_state == "OPEN"
        assert "CRUDEOILM16DEC267750CE" in pt.positions
        pos = pt.positions["CRUDEOILM16DEC267750CE"]
        assert "sl_price" in pos and "tp_price" in pos

        # Simulate price dropping below SL -> PaperTrader auto-exits -> global_trader & strategy return IDLE
        pt.update_prices(ce_price=100.0)
        assert "CRUDEOILM16DEC267750CE" not in pt.positions
        assert gt.current_trade is None
        assert strat.trade_state == "IDLE"
