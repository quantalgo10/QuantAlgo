"""
North-star near-term slices — readiness for Monday live ticks.

Covers: fail-closed settings, both-legs warm gate, EQ telegram formatting,
trade lineage extraction, session:last resume offer, EQ auto-calibrate wiring.
"""
from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.core.app_config_store import DEFAULT_STRATEGY_SETTINGS
from src.core.entry_quality import (
    DEFAULT_BANDS,
    EQBandCalibrator,
    calibrate_bands,
    evaluate_entry_quality,
)
from src.core.signal_journey_tracker import FilterResult
from src.core.trade_store import insert_trade_sync
from src.utils.notifier import NotificationManager


# ── helpers ──────────────────────────────────────────────────────────────

def _make_executor(ce_bars=30, pe_bars=30, allow_single_leg_warm=False):
    from src.core.signal_executor import SignalExecutor

    live = MagicMock()
    live.ws = SimpleNamespace(
        strategy_ce=SimpleNamespace(data=pd.DataFrame({"c": range(ce_bars)})),
        strategy_pe=SimpleNamespace(data=pd.DataFrame({"c": range(pe_bars)})),
    )
    paper = MagicMock()
    ex = SignalExecutor(live, paper, {}, {}, app_ref=None, sio=None, notifier=None)
    return ex


def _strategy(min_bars=20, allow_single=False):
    return SimpleNamespace(
        config={
            "data_requirements": {"min_data_for_signals": min_bars},
            "entry_quality": {"allow_single_leg_warm": allow_single},
        }
    )


# ── fail-closed settings ─────────────────────────────────────────────────

class TestFailClosedSettings:
    def test_exception_returns_defaults_not_empty(self):
        from src.core.signal_executor import SignalExecutor

        ex = SignalExecutor(MagicMock(), MagicMock(), {}, {})
        with patch(
            "src.core.app_config_store.load_strategy_settings",
            side_effect=RuntimeError("db down"),
        ):
            settings = ex._get_strategy_settings()
        assert settings
        assert settings.get("confirmation_required") is True
        assert settings.get("use_greeks") is True
        assert settings.get("trend_alignment") is True
        assert settings != {}

    def test_defaults_match_ssot(self):
        assert DEFAULT_STRATEGY_SETTINGS["confirmation_required"] is True


# ── both-legs warm gate ──────────────────────────────────────────────────

class TestBothLegsWarmGate:
    def test_blocks_when_pe_cold(self):
        ex = _make_executor(ce_bars=40, pe_bars=5)
        tracker = MagicMock()
        with patch("src.core.signal_executor.get_tracker", return_value=tracker), patch(
            "src.core.strategy_config_manager.config_manager.get_category",
            return_value={},
        ):
            ok = ex._check_both_legs_warm("CE", _strategy(), "j1")
        assert ok is False
        assert tracker.add_filter_step.called
        args, kwargs = tracker.add_filter_step.call_args
        assert args[1] == "Both-Legs Warm Gate"
        assert args[2] == FilterResult.BLOCKED

    def test_passes_when_both_warm(self):
        ex = _make_executor(ce_bars=40, pe_bars=40)
        tracker = MagicMock()
        with patch("src.core.signal_executor.get_tracker", return_value=tracker), patch(
            "src.core.strategy_config_manager.config_manager.get_category",
            return_value={},
        ):
            ok = ex._check_both_legs_warm("CE", _strategy(), "j2")
        assert ok is True
        args, kwargs = tracker.add_filter_step.call_args
        assert args[2] == FilterResult.PASSED

    def test_skip_when_allow_single_leg_warm(self):
        ex = _make_executor(ce_bars=40, pe_bars=2)
        tracker = MagicMock()
        with patch("src.core.signal_executor.get_tracker", return_value=tracker), patch(
            "src.core.strategy_config_manager.config_manager.get_category",
            return_value={"allow_single_leg_warm": True},
        ):
            ok = ex._check_both_legs_warm("CE", _strategy(allow_single=True), "j3")
        assert ok is True
        args, kwargs = tracker.add_filter_step.call_args
        assert args[2] == FilterResult.SKIPPED

    def test_passes_without_ws(self):
        from src.core.signal_executor import SignalExecutor

        ex = SignalExecutor(MagicMock(ws=None), MagicMock(), {}, {})
        ex.live_engine.ws = None
        tracker = MagicMock()
        with patch("src.core.signal_executor.get_tracker", return_value=tracker), patch(
            "src.core.strategy_config_manager.config_manager.get_category",
            return_value={},
        ):
            ok = ex._check_both_legs_warm("PE", _strategy(), "j4")
        assert ok is True


# ── telegram EQ formatting ───────────────────────────────────────────────

class TestTelegramEQ:
    def test_format_from_label(self):
        line = NotificationManager._format_eq_line(
            {"label": "EQ=78:GOOD:C0.62", "quality": 78}
        )
        assert line == "EQ=78:GOOD:C0.62"

    def test_format_from_parts(self):
        line = NotificationManager._format_eq_line(
            {"quality": 65.4, "band": "caution", "confidence": 0.48}
        )
        assert "65" in line
        assert "CAUTION" in line
        assert "C0.48" in line

    def test_format_empty(self):
        assert NotificationManager._format_eq_line(None) == ""
        assert NotificationManager._format_eq_line({}) == ""


# ── EQ auto-calibrate ────────────────────────────────────────────────────

class TestEQAutoCalibrate:
    def test_principle_zero_thin(self):
        assert calibrate_bands(list(range(20)), min_samples=80) is None

    def test_calibrator_applies_after_min_samples(self):
        cal = EQBandCalibrator()
        cfg = {
            "auto_calibrate": True,
            "auto_calibrate_min_samples": 50,
            "bands": dict(DEFAULT_BANDS),
            "auto_calibrate_clamps": {
                "reject_below_min": 50,
                "reject_below_max": 70,
                "caution_min": 55,
                "caution_max": 75,
            },
        }
        for i in range(60):
            cal.record(50 + (i % 40), option_type="CE" if i % 2 == 0 else "PE")
        bands = cal.resolve_bands(cfg, option_type="CE")
        assert bands["reject_below"] != DEFAULT_BANDS["reject_below"] or bands["caution"] >= 55
        assert bands["reject_below"] <= bands["caution"] <= bands["good"] <= bands["excellent"]

    def test_evaluate_respects_injected_bands(self):
        eq = evaluate_entry_quality(
            option_type="CE",
            component_scores={
                "macd_confirmation": 0.9,
                "price_momentum": 0.8,
                "rsi_confirmation": 0.7,
                "volume_surge": 0.6,
                "greeks_edge": 0.5,
                "oi_momentum": 0.4,
            },
            score_details=["MACD+", "EMA_TREND", "VWAP+"],
            underlying_trend="bullish",
            config={
                "enabled": True,
                "bands": {"reject_below": 90, "caution": 91, "good": 92, "excellent": 95},
            },
        )
        # High reject_below forces reject for normal scores
        assert eq["reject"] is True or eq["band"] == "reject"


# ── trade lineage extraction ─────────────────────────────────────────────

class TestTradeLineage:
    def test_insert_extracts_eq_from_snapshot(self, monkeypatch):
        captured = {}

        class FakeCursor:
            def execute(self, sql, params=None):
                captured["sql"] = sql
                captured["params"] = params

            def close(self):
                pass

        class FakeConn:
            def cursor(self):
                return FakeCursor()

            def commit(self):
                pass

            def close(self):
                pass

        monkeypatch.setattr("psycopg2.connect", lambda **kw: FakeConn())
        monkeypatch.setattr(
            "src.core.trade_store.ensure_trade_table", lambda: True
        )

        snap = {
            "scores": {
                "entry_quality": 77.0,
                "entry_quality_band": "good",
                "entry_quality_confidence": 0.66,
            },
            "adaptive": {
                "entry_quality": {
                    "quality": 77.0,
                    "band": "good",
                    "confidence": 0.66,
                    "factors": {"rsi": 0.7},
                    "engines": {"underlying": 80},
                }
            },
            "market": {"regime": "TRENDING"},
        }
        ok = insert_trade_sync(
            {
                "symbol": "CRUDEOIL25APRFUT",
                "contract_type": "CE",
                "action": "SELL",
                "quantity": 100,
                "price": 120.5,
                "order_id": "TEST-LINEAGE-1",
                "pnl": 500.0,
                "entry_price": 100.0,
                "exit_price": 120.5,
                "exit_reason": "TARGET",
                "signal_snapshot": snap,
            }
        )
        assert ok is True
        params = captured["params"]
        # config_version, eq_score, eq_band, eq_conf, regime are after entry_time
        assert 77.0 in params
        assert "good" in params
        assert 0.66 in params
        assert "TRENDING" in params
        assert "entry_quality_score" in captured["sql"]


# ── session last / resume offer ──────────────────────────────────────────

class TestSessionLastResume:
    def test_get_last_session_offers_when_restart_marker(self, monkeypatch):
        from src.core.session_manager import SessionManager

        store = {
            "session:last": json.dumps(
                {"exchange": "MCX", "instrument": "CRUDEOIL", "saved_at": "2026-12-04T10:00:00"}
            ),
            "backend:restart_timestamp": "2026-12-04T10:01:00",
        }

        class FakeRedis:
            def get(self, key):
                return store.get(key)

            def set(self, *a, **k):
                pass

            def setex(self, *a, **k):
                pass

            def delete(self, *a, **k):
                return 0

            def keys(self, *a, **k):
                return []

        sm = SessionManager()
        sm._redis_client = FakeRedis()
        out = sm.get_last_session()
        assert out["offer_resume"] is True
        assert out["instrument"] == "CRUDEOIL"
        assert out["exchange"] == "MCX"

    def test_no_offer_without_restart_marker(self):
        from src.core.session_manager import SessionManager

        store = {
            "session:last": json.dumps({"exchange": "NFO", "instrument": "NIFTY"}),
        }

        class FakeRedis:
            def get(self, key):
                return store.get(key)

        sm = SessionManager()
        sm._redis_client = FakeRedis()
        out = sm.get_last_session()
        assert out["offer_resume"] is False
        assert out.get("instrument") == "NIFTY"

    def test_remember_last_from_current(self):
        from src.core.session_manager import SessionManager

        store = {
            "session:current": json.dumps(
                {"active": True, "exchange": "NFO", "instrument": "NIFTY", "started_at": "x"}
            )
        }

        class FakeRedis:
            def get(self, key):
                return store.get(key)

            def set(self, key, val):
                store[key] = val

        sm = SessionManager()
        sm._redis_client = FakeRedis()
        sm._remember_last_session()
        last = json.loads(store["session:last"])
        assert last["instrument"] == "NIFTY"


# ── angel bootstrap order ────────────────────────────────────────────────

class TestBootstrapOrder:
    def test_alternate_ce_pe_rank(self):
        """Document expected ordering logic used in bootstrap_historical_data."""
        def leg_rank(tt, retry_n):
            u = str(tt).upper()
            if retry_n % 2 == 1:
                return 0 if u == "PE" else (1 if u == "CE" else 2)
            return 0 if u == "CE" else (1 if u == "PE" else 2)

        items = [("1", "CE"), ("2", "PE"), ("3", "SPOT")]
        even = sorted(items, key=lambda p: leg_rank(p[1], 0))
        odd = sorted(items, key=lambda p: leg_rank(p[1], 1))
        assert [t for _, t in even][:2] == ["CE", "PE"]
        assert [t for _, t in odd][:2] == ["PE", "CE"]

    def test_session_start_does_not_race_oc_before_history(self):
        from pathlib import Path

        src = (Path(__file__).resolve().parents[2] / "mcx.py").read_text(encoding="utf-8")
        fn = src.split("def initialize_websocket_for_session", 1)[1].split("\ndef ", 1)[0]
        assert "subscribe_option_chain_delayed" not in fn
        assert "OC subscribe deferred until ATM history" in fn

    def test_angel_backoff_defaults_are_patient(self):
        from pathlib import Path

        src = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "ws_handler"
            / "crude_atm_websocket.py"
        ).read_text(encoding="utf-8")
        assert "ANGEL_BOOTSTRAP_GAP_SEC', '7.0'" in src or 'ANGEL_BOOTSTRAP_GAP_SEC", "7.0"' in src
        assert "ANGEL_BOOTSTRAP_BACKOFF_SEC" in src
        assert "delay_sec: float = 90.0" in src
        assert "PHASE2_OC_GAP_SEC', '8'" in src or 'PHASE2_OC_GAP_SEC", "8"' in src


# ── Redis LTP scaling (NFO price_divisor=1 must still ÷100) ───────────────

class TestRedisLtpScaling:
    def test_rupees_from_redis_tick_always_divides_ltp(self):
        from src.data.solid_symbol_manager import SolidSymbolManager

        # NIFTY-style paise in Redis with mistaken divisor=1 historically
        tick = {"last_traded_price": 24_050_00}  # ₹24050.00 stored ×100
        assert SolidSymbolManager._rupees_from_redis_tick(tick, price_divisor=1) == pytest.approx(24050.0)
        assert SolidSymbolManager._rupees_from_redis_tick(tick, price_divisor=100) == pytest.approx(24050.0)

    def test_prefers_scaled_price_field(self):
        from src.data.solid_symbol_manager import SolidSymbolManager

        tick = {"last_traded_price": 24_050_00, "price": 24050.0}
        assert SolidSymbolManager._rupees_from_redis_tick(tick, 1) == pytest.approx(24050.0)

    def test_nfo_live_option_chain_config_divisor_100(self):
        from src.data.live_option_chain import LiveOptionChainBuilder

        for sym in ("NIFTY", "BANKNIFTY", "FINNIFTY", "SENSEX"):
            assert LiveOptionChainBuilder.INSTRUMENT_CONFIG[sym]["price_divisor"] == 100


# ── Dual-BUY: opposite must be warm + ready ───────────────────────────────

class TestDualBuyReadyGate:
    def _leg(self, *, bars=40, snap=None, eq=None, score=0.8, thr=0.5, start=None):
        return SimpleNamespace(
            data=pd.DataFrame({"c": range(bars)}),
            config={"data_requirements": {"min_data_for_signals": 20}},
            _last_entry_quality=eq or {"quality": 70.0, "band": "good", "reject": False},
            _last_signal_score=score,
            _last_threshold=thr,
            _signal_persistence_start_time=start,
            get_signal_snapshot=lambda: snap or {},
        )

    def test_building_opposite_not_competing(self):
        from src.core.signal_executor import SignalExecutor

        pe = self._leg(
            snap={
                "raw_signal": "BUY_PE",
                "signal": None,
                "accepted": False,
                "reason": "persistence_building",
                "scores": {"signal_score": 0.9, "threshold": 0.5},
                "adaptive": {"persistence_pct": 40, "persistence_remaining": 12},
            }
        )
        competing, _, _ = SignalExecutor._leg_candidate_metrics(pe, "PE")
        assert competing is False

    def test_cold_opposite_not_competing(self):
        from src.core.signal_executor import SignalExecutor

        pe = self._leg(
            bars=5,
            snap={
                "raw_signal": "BUY_PE",
                "signal": "BUY",
                "accepted": True,
                "reason": "score_above_threshold",
                "scores": {"signal_score": 0.9, "threshold": 0.5},
                "adaptive": {"persistence_pct": 100, "persistence_remaining": 0},
            },
        )
        competing, _, _ = SignalExecutor._leg_candidate_metrics(pe, "PE")
        assert competing is False

    def test_ready_confirmed_is_competing(self):
        from src.core.signal_executor import SignalExecutor

        pe = self._leg(
            snap={
                "raw_signal": "BUY_PE",
                "signal": "BUY",
                "accepted": True,
                "status": "generated",
                "reason": "score_above_threshold",
                "scores": {"signal_score": 0.9, "threshold": 0.5},
                "adaptive": {"persistence_pct": 100, "persistence_remaining": 0},
            },
            start=None,
        )
        competing, eq, score = SignalExecutor._leg_candidate_metrics(pe, "PE")
        assert competing is True
        assert eq == pytest.approx(70.0)
        assert score == pytest.approx(0.9)

    def test_active_persistence_timer_blocks_compete(self):
        from src.core.signal_executor import SignalExecutor

        pe = self._leg(
            snap={
                "raw_signal": "BUY_PE",
                "signal": None,
                "accepted": False,
                "reason": "trend_misaligned_grace",
                "scores": {"signal_score": 0.9, "threshold": 0.5},
            },
            start=12345.0,
        )
        competing, _, _ = SignalExecutor._leg_candidate_metrics(pe, "PE")
        assert competing is False


# ── FUT gate reset wiring (avoid importing heavy mcx module) ──────────────

class TestFutGateReset:
    def test_reset_helper_wired_into_session_start(self):
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "mcx.py"
        text = src.read_text(encoding="utf-8")
        assert "def reset_fut_direction_gate(" in text
        assert "reset_fut_direction_gate(" in text.split("def initialize_websocket_for_session", 1)[1]
        assert "_fut_1m = []" in text
        assert "_gate_direction = None" in text

    def test_trend_grace_does_not_fall_through_to_buy(self):
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "src" / "strategies" / "strategy.py"
        text = src.read_text(encoding="utf-8")
        assert "trend_misaligned_grace" in text
        # Grace path must return — never comment "Continue with signal"
        assert "Continue with signal - don't return here" not in text
        assert "return finalize(None, False, 'trend_misaligned_grace')" in text

    def test_strong_trend_keeps_fut_bias(self):
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "mcx.py"
        text = src.read_text(encoding="utf-8")
        assert "strong_trend" in text
        assert "vwap_allows" in text
        assert "bias_reason" in text


# ── P1 gating coherence ──────────────────────────────────────────────────

class TestScoreHistoryNoCensor:
    def test_score_history_appends_unconditionally(self):
        from pathlib import Path

        src = Path(__file__).resolve().parents[2] / "src" / "strategies" / "strategy.py"
        text = src.read_text(encoding="utf-8")
        assert "candidate_floor = max(0.40" not in text
        assert "self._score_history.append(float(normalized_score))" in text

    def test_health_metrics_none_safe(self):
        from collections import deque
        from src.strategies.strategy import HighWinRateStrategy

        # Minimal stub — avoid full ctor if heavy; call method on bare instance
        s = object.__new__(HighWinRateStrategy)
        s._eval_count = 0
        s.data = __import__("pandas").DataFrame()
        s.trade_state = "IDLE"
        s.trades_today = 0
        s.daily_pnl = 0.0
        s.market_regime = "UNKNOWN"
        s._signal_persistence_counter = 0
        s._last_signal_direction = None
        s._last_signal_score = 0.0
        s._last_threshold = None
        out = HighWinRateStrategy.get_health_metrics(s)
        assert out["last_threshold"] is None


class TestStreamingVolatilitySlice:
    def test_volatility_slice_lengths_match(self):
        import numpy as np
        from src.streaming.streaming_indicators import StreamingIndicators

        # Build enough ticks so calculate_all takes the volatility branch
        ind = StreamingIndicators(window_size=100)
        for i in range(55):
            px = 100.0 + i * 0.1
            ind.update({"ltp": px, "volume": 1, "oi": 0, "high": px, "low": px})
        out = ind.calculate_all()
        assert out is not None
        assert "volatility" in out
        assert isinstance(out["volatility"], (int, float, np.floating))


class TestFastAtrWarmup:
    def test_short_series_initialized(self):
        import numpy as np
        from src.core.numba_indicators import fast_atr

        high = np.array([10.0, 11.0, 12.0], dtype=np.float64)
        low = np.array([9.0, 9.5, 10.0], dtype=np.float64)
        close = np.array([9.5, 10.5, 11.0], dtype=np.float64)
        atr = fast_atr(high, low, close, period=14)
        assert len(atr) == 3
        assert np.all(np.isfinite(atr))
        assert atr[0] == pytest.approx(1.0)


# ── live fill ATP → strategy / global SL anchor ───────────────────────────

class TestFillAtpPropagation:
    def test_buy_fill_updates_strategy_and_global(self):
        import threading
        from src.engines.live_engine import LiveTradingEngine

        eng = object.__new__(LiveTradingEngine)
        eng._state_lock = threading.Lock()
        eng.active_positions = {
            "CE_k": {"symbol": "NIFTY06JAN2626150CE", "option_type": "CE", "entry_price": 100.0}
        }
        eng.entry_prices = {"CE_k": 100.0}

        class GT:
            def __init__(self):
                self._lock = threading.Lock()
                self.current_trade = "CE"
                self.trade_entry_price = 100.0

        eng.global_trader = GT()
        strat = SimpleNamespace(
            trade_state="OPEN", entry_price=100.0, _tracked_entry_for_exit=100.0
        )
        eng.ws = SimpleNamespace(strategy_ce=strat, strategy_pe=None)
        eng._last_strategy_by_leg = {}

        eng.update_entry_price_from_fill("NIFTY06JAN2626150CE", 102.5, "BUY")

        assert eng.active_positions["CE_k"]["entry_price"] == pytest.approx(102.5)
        assert eng.entry_prices["CE_k"] == pytest.approx(102.5)
        assert eng.global_trader.trade_entry_price == pytest.approx(102.5)
        assert strat.entry_price == pytest.approx(102.5)
        assert strat._tracked_entry_for_exit is None

    def test_sell_fill_does_not_move_entry(self):
        import threading
        from src.engines.live_engine import LiveTradingEngine

        eng = object.__new__(LiveTradingEngine)
        eng._state_lock = threading.Lock()
        eng.active_positions = {
            "CE_k": {"symbol": "NIFTYCE", "option_type": "CE", "entry_price": 100.0}
        }
        eng.entry_prices = {"CE_k": 100.0}
        eng.global_trader = None
        eng.ws = None
        eng.update_entry_price_from_fill("NIFTYCE", 90.0, "SELL")
        assert eng.active_positions["CE_k"]["entry_price"] == pytest.approx(100.0)

    def test_exit_reads_iv_before_atr_multiplier(self):
        from pathlib import Path

        src = (
            Path(__file__).resolve().parents[2]
            / "src"
            / "strategies"
            / "strategy.py"
        ).read_text(encoding="utf-8")
        fn = src.split("def check_exit_conditions", 1)[1].split("def ", 1)[0]
        iv_at = fn.find("current_iv = float(self.data['iv'].iloc[-1])")
        atr_at = fn.find("_current_atr_and_multiplier(current_iv)")
        assert iv_at != -1 and atr_at != -1
        assert iv_at < atr_at
