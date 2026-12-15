"""Unit tests for the shared exit rule (src/core/exit_rules.py).

The configuration used here mirrors backend/src/config/strategy_params.json
(risk_management). The cases pin the behaviour the old paper-trader code got
wrong: the minimum-distance floor acted as a ceiling, so the 25% stop cap could
never bind.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from src.core.exit_rules import (  # noqa: E402
    build_levels,
    classify_iv_bucket,
    infer_option_leg,
    opposite_signal_ready,
    profit_ladder_trail_distance,
    resolve_dynamic_reward_R,
    resolve_flip_min_loss_R,
    resolve_stop_and_targets,
    resolve_trail_arm_R,
    should_arm_trail,
    should_reversal_flip,
    stop_distance,
    trailing_stop,
)

# Values copied from strategy_params.json risk_management (the live config).
LIVE_CFG = {
    "stop_loss_percentage": 0.25,
    "target_percentage": 0.40,
    "trailing_sl_distance": 0.10,
    "partial_exit_target": 0.15,
    "min_stop_distance_percentage": 0.01,
}


class TestStopDistance:
    def test_atr_inside_band_is_used_as_is(self):
        # entry 100, ATR 2 x 1.2 = 2.4, band [1.0, 25.0]
        assert stop_distance(100, 2, 1.2, 0.01, 0.25) == pytest.approx(2.4)

    def test_floor_applies_when_atr_is_small(self):
        # ATR x multiplier = 0.12, below the 1% floor of 1.0
        assert stop_distance(100, 0.1, 1.2, 0.01, 0.25) == pytest.approx(1.0)

    def test_cap_applies_when_atr_is_large(self):
        # ATR x multiplier = 100, above the 25% cap of 25.0.
        # This is the case the old code could never reach.
        assert stop_distance(100, 50, 2.0, 0.01, 0.25) == pytest.approx(25.0)

    def test_cap_is_reachable_with_live_config(self):
        levels = build_levels(100, 50, 2.0, LIVE_CFG)
        assert levels.stop_price == pytest.approx(75.0)

    def test_floor_is_never_crossed_by_a_tight_atr(self):
        levels = build_levels(100, 0.01, 1.2, LIVE_CFG)
        assert levels.stop_price == pytest.approx(99.0)

    @pytest.mark.parametrize("bad_atr", [None, 0, -1, float("nan"), "abc"])
    def test_missing_or_invalid_atr_raises_no_fallback(self, bad_atr):
        with pytest.raises(ValueError):
            stop_distance(100, bad_atr, 1.2, 0.01, 0.25)

    def test_floor_above_cap_is_refused(self):
        with pytest.raises(ValueError):
            stop_distance(100, 2, 1.2, 0.30, 0.25)

    def test_percentage_of_one_or_more_is_refused(self):
        with pytest.raises(ValueError):
            stop_distance(100, 2, 1.2, 0.01, 1.0)


class TestLevels:
    def test_target_and_partial_from_config(self):
        levels = build_levels(100, 2, 1.2, LIVE_CFG)
        assert levels.target_price == pytest.approx(140.0)
        assert levels.partial_price == pytest.approx(115.0)

    def test_trail_distance_from_config(self):
        levels = build_levels(100, 2, 1.2, LIVE_CFG)
        assert levels.trail_distance == pytest.approx(0.10)

    def test_missing_config_key_raises(self):
        cfg = dict(LIVE_CFG)
        del cfg["stop_loss_percentage"]
        with pytest.raises(KeyError):
            build_levels(100, 2, 1.2, cfg)


class TestTrailingStop:
    def test_inactive_trail_leaves_stop_unchanged(self):
        assert trailing_stop(100, 120, 95, 0.10, trail_active=False, partial_done=False) == 95

    def test_trail_follows_peak_upward(self):
        # peak 120 with 10% trail gives 108, above the current stop of 95
        assert trailing_stop(100, 120, 95, 0.10, True, False) == pytest.approx(108.0)

    def test_trail_never_moves_down(self):
        # the current stop is already 110, above the 108 candidate
        assert trailing_stop(100, 120, 110, 0.10, True, False) == pytest.approx(110.0)

    def test_after_partial_trail_never_drops_below_entry(self):
        # peak 105 with 10% trail gives 94.5, but partial is done, so floor at entry
        assert trailing_stop(100, 105, 90, 0.10, True, True) == pytest.approx(100.0)

    def test_invalid_trail_distance_raises(self):
        with pytest.raises(ValueError):
            trailing_stop(100, 120, 95, 1.5, True, False)


class TestInferOptionLegAndProfitLadder:
    def test_infer_option_leg_uses_strict_suffix_not_substring(self):
        assert infer_option_leg("CRUDEOIL26NOV6000CE") == "CE"
        assert infer_option_leg("CRUDEOIL26NOV6000PE") == "PE"
        assert infer_option_leg("CRUDEOIL-CE") == "CE"
        assert infer_option_leg("CRUDEOIL-PE") == "PE"
        # Substring traps that previously matched 'PE' or 'CE'
        assert infer_option_leg("COPPER26DEC850FUT") is None
        assert infer_option_leg("SUPER_INDEX") is None
        assert infer_option_leg("CEAT26NOV2800FUT") is None
        assert infer_option_leg("") is None
        assert infer_option_leg(None) is None

    def test_profit_ladder_tightens_trail_as_gain_grows(self):
        cfg = {
            **LIVE_CFG,
            "advanced_trailing": {
                "enabled": True,
                "profit_ladder": {
                    "enabled": True,
                    "levels": {
                        "0_20_percent": {"trailing_distance": 0.08},
                        "20_50_percent": {"trailing_distance": 0.06},
                        "50_100_percent": {"trailing_distance": 0.04},
                        "100_plus_percent": {"trailing_distance": 0.03},
                    },
                },
            },
        }
        assert profit_ladder_trail_distance(100, 110, cfg) == pytest.approx(0.08)
        assert profit_ladder_trail_distance(100, 132, cfg) == pytest.approx(0.06)
        assert profit_ladder_trail_distance(100, 155, cfg) == pytest.approx(0.04)
        assert profit_ladder_trail_distance(100, 205, cfg) == pytest.approx(0.03)

    def test_resolve_stop_and_targets_hybrid_vs_pct_fallback(self):
        # With ATR=10, mult=1.2 -> 12.0 inside [1.0, 25.0] -> SL = 88.0
        with_atr = resolve_stop_and_targets(100.0, LIVE_CFG, atr=10.0, atr_multiplier=1.2)
        assert with_atr.stop_price == pytest.approx(88.0)

        # Without ATR -> percentage stop (25%) -> SL = 75.0 (NOT 99.0!)
        no_atr = resolve_stop_and_targets(100.0, LIVE_CFG, atr=None)
        assert no_atr.stop_price == pytest.approx(75.0)


class TestUnifiedStrategyAndPaperTraderExits:
    """Verify Strategy, PaperTrader, and exit_rules evaluate identical Hybrid ATR + Trailing rules."""

    def test_strategy_calculate_stop_loss_uses_hybrid_atr_not_inverted_min_floor(self):
        from unittest.mock import MagicMock, patch
        import pandas as pd
        from src.strategies.strategy import HighWinRateStrategy

        with patch("atexit.register"):
            strat = HighWinRateStrategy(MagicMock())

        # Pin risk caps; clear venue key so CRUDE override (0.20) cannot replace the 25% cap
        strat._instrument_key = None
        strat.config.setdefault("risk_management", {})
        strat.config["risk_management"]["stop_loss_percentage"] = 0.25
        strat.config["risk_management"]["min_stop_distance_percentage"] = 0.01
        strat.market_regime = "RANGING"
        strat.volatility_factor = 1.0
        # Empty data refuses to guess ATR rather than inventing a silent fallback
        with pytest.raises(ValueError):
            strat.calculate_stop_loss(entry_price=100.0, direction="BUY")

        # Populate 20 candles with ATR=10.0 -> Entry=100, ATR=10, mult=1.2 => dist=12 => SL=88.0 (old bug returned 99.0!)
        strat.data = pd.DataFrame({
            "ltp": [100.0] * 20,
            "atr": [10.0] * 20,
        })
        assert strat.calculate_stop_loss(entry_price=100.0, direction="BUY") == pytest.approx(88.0)
        # Tiny ATR (0.1 * 1.2 = 0.12) clamps to 1% floor => SL=99.0
        strat.data = pd.DataFrame({"ltp": [100.0] * 20, "atr": [0.1] * 20})
        assert strat.calculate_stop_loss(entry_price=100.0, direction="BUY") == pytest.approx(99.0)
        # Huge ATR (50 * 1.2 = 60.0) clamps to 25% cap => SL=75.0
        strat.data = pd.DataFrame({"ltp": [100.0] * 20, "atr": [50.0] * 20})
        assert strat.calculate_stop_loss(entry_price=100.0, direction="BUY") == pytest.approx(75.0)

    def test_strategy_check_exit_conditions_trails_with_profit_ladder(self):
        from datetime import time as dtime
        from unittest.mock import MagicMock, patch
        import pandas as pd
        from src.strategies.strategy import HighWinRateStrategy

        with patch("atexit.register"):
            strat = HighWinRateStrategy(MagicMock())

        strat.eod_square_off_time = dtime(23, 59, 59)
        strat.trade_state = "OPEN"
        strat.entry_price = 100.0
        strat.market_regime = "RANGING"
        strat.volatility_factor = 1.0

        # 1) Initial tick at 100 with ATR=10 (mult 1.2 -> SL = 88.0): no exit
        strat.data = pd.DataFrame({"ltp": [100.0] * 20, "atr": [10.0] * 20})
        assert strat.check_exit_conditions() is None
        assert strat.stop_loss == pytest.approx(88.0)

        # 2) Rally to 135 (+35% gain, below +40% target): partial threshold (115) crossed
        # & 20_50_percent ladder tier (6% trail) active -> SL ratchets to 135 * (1 - 0.06) = 126.90
        strat.data = pd.DataFrame({"ltp": [100.0] * 19 + [135.0], "atr": [10.0] * 20})
        assert strat.check_exit_conditions() is None
        assert strat.stop_loss == pytest.approx(126.90)

        # 3) Pullback to 126.0 (<= 126.90): triggers EXIT with reason 'trailing_sl'
        strat.data = pd.DataFrame({"ltp": [100.0] * 19 + [126.0], "atr": [10.0] * 20})
        sig = strat.check_exit_conditions()
        assert sig == "EXIT"
        assert strat._last_exit_reason == "trailing_sl"

    def test_paper_trader_hybrid_atr_partial_pct_and_copper_symbol_isolation(self):
        from unittest.mock import MagicMock, patch
        from src.trading.paper_trader import PaperTrader

        with patch("atexit.register"), \
             patch("src.trading.paper_trader.PaperTrader._notify_position_closed"), \
             patch("src.trading.paper_trader.check_trading_day", return_value=True):
            trader = PaperTrader(initial_balance=100000.0)
            trader._record_order = MagicMock()

            cfg = {
                **LIVE_CFG,
                "partial_exit_percentage": 0.30,  # 30%, NOT hardcoded 50%
                "atr": 10.0,
                "atr_multiplier": 1.2,
            }
            with patch.object(trader, "_calculate_slippage", return_value=0.0):
                assert trader.execute_signal("BUY", "CRUDEOIL26NOV6000PE", 100.0, qty=10, risk_config=cfg, lot_size=1)
                # Inject a non-option symbol containing 'PE' ('COPPER...') to verify isolation
                trader.positions["COPPER26DEC850FUT"] = {
                    "qty": 1,
                    "avg_price": 850.0,
                    "current_price": 850.0,
                    "pnl": 0.0,
                }
                # Inject another PE strike to verify optional pe_symbol isolation
                trader.positions["CRUDEOIL26NOV5900PE"] = {
                    "qty": 5,
                    "avg_price": 60.0,
                    "current_price": 60.0,
                    "pnl": 0.0,
                }

                pos = trader.positions["CRUDEOIL26NOV6000PE"]
                assert pos["sl_price"] == pytest.approx(88.0)  # Hybrid ATR: 100 - 10*1.2

                # Update price to 120 for 6000PE only -> triggers 30% partial exit (3 of 10 qty)
                trader.update_prices(
                    ce_price=95.0,
                    pe_price=120.0,
                    pe_symbol="CRUDEOIL26NOV6000PE",
                )

            # COPPER must NOT have been overwritten with pe_price=120.0!
            assert trader.positions["COPPER26DEC850FUT"]["current_price"] == pytest.approx(850.0)
            # Other PE strike must NOT have been overwritten when pe_symbol was specified!
            assert trader.positions["CRUDEOIL26NOV5900PE"]["current_price"] == pytest.approx(60.0)
            # 6000PE executed 30% partial exit (remaining qty = 7) and moved SL >= breakeven
            assert trader.positions["CRUDEOIL26NOV6000PE"]["qty"] == 7
            assert trader.positions["CRUDEOIL26NOV6000PE"]["sl_price"] >= 100.0


class TestDynamicTrailArm:
    """Trail arms on R * stop_distance (regime/IV/score), not a fixed profit %."""

    ARM_CFG = {
        **LIVE_CFG,
        "trailing_sl_percentage": 0.20,
        "iv_auto_adjust": {
            "enabled": True,
            "high_iv_threshold": 0.45,
            "low_iv_threshold": 0.20,
        },
        "trail_arm": {
            "enabled": True,
            "R_multiple": 0.5,
            "regime_multipliers": {
                "trending": 1.3,
                "ranging": 1.0,
                "volatile": 0.8,
            },
            "iv_multipliers": {
                "high_iv": 1.25,
                "medium_iv": 1.0,
                "low_iv": 0.85,
            },
            "score_strength": {
                "enabled": True,
                "strong_edge_ratio": 1.15,
                "weak_edge_ratio": 1.0,
                "strong_R_mult": 1.15,
                "weak_R_mult": 0.85,
            },
        },
    }

    def test_classify_iv_bucket(self):
        assert classify_iv_bucket(0.50, self.ARM_CFG) == "high_iv"
        assert classify_iv_bucket(0.30, self.ARM_CFG) == "medium_iv"
        assert classify_iv_bucket(0.10, self.ARM_CFG) == "low_iv"

    def test_volatile_arms_earlier_than_trending(self):
        stop_dist = 20.0  # entry 100 → 20 point risk unit
        # Base R=0.5 → need +10; volatile 0.5*0.8=0.4 → need +8; trending 0.5*1.3=0.65 → need +13
        assert should_arm_trail(100, 109, stop_dist, self.ARM_CFG, regime="VOLATILE") is True
        assert should_arm_trail(100, 109, stop_dist, self.ARM_CFG, regime="UPTREND") is False
        assert should_arm_trail(100, 114, stop_dist, self.ARM_CFG, regime="UPTREND") is True

    def test_high_iv_delays_arm_vs_low_iv(self):
        stop_dist = 20.0
        # high_iv: 0.5*1.25=0.625 → need +12.5; low_iv: 0.5*0.85=0.425 → need +8.5
        assert should_arm_trail(100, 112, stop_dist, self.ARM_CFG, iv=0.10) is True
        assert should_arm_trail(100, 112, stop_dist, self.ARM_CFG, iv=0.50) is False

    def test_strong_score_lets_winner_run(self):
        stop_dist = 20.0
        # weak (score < thr): 0.5*0.85=0.425 → +8.5; strong edge 1.2: 0.5*1.15=0.575 → +11.5
        assert should_arm_trail(
            100, 110, stop_dist, self.ARM_CFG, signal_score=0.5, threshold=0.6
        ) is True
        assert should_arm_trail(
            100, 110, stop_dist, self.ARM_CFG, signal_score=0.72, threshold=0.6
        ) is False

    def test_partial_price_still_arms(self):
        assert should_arm_trail(
            100, 115, 50.0, self.ARM_CFG, partial_price=115.0
        ) is True

    def test_legacy_pct_fallback_when_no_stop_distance(self):
        # trailing_sl_percentage=0.20 → arm at 120
        assert should_arm_trail(100, 119, None, self.ARM_CFG) is False
        assert should_arm_trail(100, 120, None, self.ARM_CFG) is True

    def test_resolve_trail_arm_R_scales(self):
        base = resolve_trail_arm_R(self.ARM_CFG)
        assert base == pytest.approx(0.5)
        assert resolve_trail_arm_R(self.ARM_CFG, regime="VOLATILE") == pytest.approx(0.4)
        assert resolve_trail_arm_R(self.ARM_CFG, regime="UPTREND") == pytest.approx(0.65)


class TestDynamicExits:
    """Targets = R × stop_distance (automated), not fixed +40%."""

    DYN_CFG = {
        **LIVE_CFG,
        "dynamic_exits": {
            "enabled": True,
            "reward_R": 1.5,
            "partial_R": 0.75,
            "min_target_pct": 0.08,
            "max_target_pct": 0.32,
            "min_partial_pct": 0.05,
            "max_partial_pct": 0.16,
            "regime_reward_mult": {
                "trending": 1.25,
                "ranging": 1.0,
                "volatile": 0.85,
            },
            "iv_reward_mult": {
                "high_iv": 1.15,
                "medium_iv": 1.0,
                "low_iv": 0.9,
            },
            "score_strength": {"enabled": False},
        },
    }

    def test_legacy_fixed_pct_when_dynamic_disabled(self):
        levels = build_levels(100, 2, 1.2, LIVE_CFG)
        assert levels.target_price == pytest.approx(140.0)
        assert levels.partial_price == pytest.approx(115.0)

    def test_target_scales_with_stop_distance(self):
        # ATR path: dist = 2*1.2 = 2.4 → TP = 100 + 1.5*2.4 = 103.6 (above min 8% → 108)
        levels = resolve_stop_and_targets(100, self.DYN_CFG, atr=2.0, atr_multiplier=1.2)
        assert levels.stop_distance == pytest.approx(2.4)
        # 1.5R * 2.4 = 3.6 < 8% floor → clamped to +8
        assert levels.target_price == pytest.approx(108.0)
        assert levels.partial_price == pytest.approx(105.0)

    def test_volatile_pulls_target_closer_than_trending(self):
        # Wide stop so R multiple binds inside min/max band
        # dist = min(max(10*1.2, 1), 25) = 12
        wide = {**self.DYN_CFG}
        vol = resolve_stop_and_targets(
            100, wide, atr=10.0, atr_multiplier=1.2, regime="VOLATILE"
        )
        trend = resolve_stop_and_targets(
            100, wide, atr=10.0, atr_multiplier=1.2, regime="UPTREND"
        )
        # volatile 1.5*0.85=1.275R → 15.3; trending 1.5*1.25=1.875R → 22.5
        assert vol.target_price < trend.target_price
        assert vol.target_price == pytest.approx(100 + 12 * 1.5 * 0.85)
        assert trend.target_price == pytest.approx(100 + 12 * 1.5 * 1.25)

    def test_reward_R_resolves(self):
        r, p = resolve_dynamic_reward_R(self.DYN_CFG, regime="VOLATILE")
        assert r == pytest.approx(1.5 * 0.85)
        assert p == pytest.approx(min(0.75 * 0.85, r * 0.85))


class TestDynamicReversalFlip:
    """Flip gates from live opposite THR + R×stop — not fixed 0.70 / −10% / 30s."""

    FLIP_CFG = {
        "enabled": True,
        "mode": "dynamic_signal",
        "only_when_losing": True,
        "min_loss_R": 0.5,
        "min_hold_before_flip_seconds": 60,
        "max_flips_per_day": 3,
    }

    def _base_kwargs(self, **overrides):
        kwargs = dict(
            flip_cfg=self.FLIP_CFG,
            flips_today=0,
            hold_seconds=120.0,
            entry_price=100.0,
            current_price=90.0,  # −10 pts = 1.0R when stop_distance=10
            stop_distance=10.0,
            opposite_signal="BUY",
            opposite_reason="EMA_TREND | VWAP+",
            opposite_score=0.625,
            opposite_threshold=0.60,
            persistence_elapsed=45.0,
            persistence_required=30.0,
        )
        kwargs.update(overrides)
        return kwargs

    def test_min_loss_R_default(self):
        assert resolve_flip_min_loss_R(self.FLIP_CFG) == pytest.approx(0.5)

    def test_flip_when_opposite_buy_and_loss_R_met(self):
        # Matches the blocked CE 0.625 vs THR 0.60 case once PE is soft enough in R
        d = should_reversal_flip(**self._base_kwargs())
        assert d.should_flip is True
        assert d.loss_R == pytest.approx(1.0)

    def test_no_flip_when_score_below_dynamic_thr(self):
        d = should_reversal_flip(
            **self._base_kwargs(
                opposite_signal=None,
                opposite_reason="persistence_building",
                opposite_score=0.55,
                opposite_threshold=0.60,
            )
        )
        assert d.should_flip is False
        assert "score_below_dynamic_thr" in d.detail

    def test_no_flip_while_persistence_building(self):
        d = should_reversal_flip(
            **self._base_kwargs(
                opposite_signal=None,
                opposite_reason="persistence_building",
                persistence_elapsed=10.0,
                persistence_required=40.0,
            )
        )
        assert d.should_flip is False
        assert d.detail.startswith("persistence_building:")

    def test_no_flip_when_loss_R_too_small(self):
        # −4 pts on 10 stop = 0.4R < 0.5R (like ~−4.5% before SL depth)
        d = should_reversal_flip(**self._base_kwargs(current_price=96.0))
        assert d.should_flip is False
        assert "loss_R_low" in d.detail

    def test_no_flip_when_winning(self):
        d = should_reversal_flip(**self._base_kwargs(current_price=105.0))
        assert d.should_flip is False
        assert d.detail == "position_not_losing"

    def test_no_hardcoded_070_gate(self):
        # Old gate required 0.70; dynamic allows 0.625 >= live THR 0.60
        ready, detail = opposite_signal_ready(
            opposite_signal="BUY",
            opposite_reason="EMA_TREND | MACD+",
            opposite_score=0.625,
            opposite_threshold=0.60,
            persistence_elapsed=30.0,
            persistence_required=20.0,
        )
        assert ready is True
        assert detail == "opposite_buy"

    def test_entry_quality_reject_blocks_flip_ready(self):
        """H-A: EQ reject must not fall through to score_clears_dynamic_thr."""
        ready, detail = opposite_signal_ready(
            opposite_signal=None,
            opposite_reason="entry_quality_reject",
            opposite_score=0.72,
            opposite_threshold=0.60,
            persistence_elapsed=None,
            persistence_required=None,
        )
        assert ready is False
        assert detail == "opposite_rejected:entry_quality_reject"
        d = should_reversal_flip(
            **self._base_kwargs(
                opposite_signal=None,
                opposite_reason="entry_quality_reject",
                opposite_score=0.72,
                opposite_threshold=0.60,
                persistence_elapsed=None,
                persistence_required=None,
            )
        )
        assert d.should_flip is False
        assert "entry_quality_reject" in d.detail

    def test_stale_buy_cannot_bypass_entry_quality_reject(self):
        """Race: opposite_signal still BUY while reason/EQ says reject → no flip."""
        ready, detail = opposite_signal_ready(
            opposite_signal="BUY",
            opposite_reason="entry_quality_reject",
            opposite_score=0.80,
            opposite_threshold=0.55,
            persistence_elapsed=60.0,
            persistence_required=20.0,
        )
        assert ready is False
        assert detail == "opposite_rejected:entry_quality_reject"

        ready2, detail2 = opposite_signal_ready(
            opposite_signal="BUY",
            opposite_reason="EMA_TREND | VWAP+",
            opposite_score=0.80,
            opposite_threshold=0.55,
            persistence_elapsed=60.0,
            persistence_required=20.0,
            opposite_eq_reject=True,
        )
        assert ready2 is False
        assert "entry_quality_reject" in detail2

        d = should_reversal_flip(
            **self._base_kwargs(
                opposite_signal="BUY",
                opposite_reason="entry_quality_reject",
                opposite_score=0.80,
                opposite_threshold=0.55,
            )
        )
        assert d.should_flip is False

    def test_risk_caps_still_apply(self):
        d = should_reversal_flip(**self._base_kwargs(flips_today=3))
        assert d.should_flip is False
        assert d.detail == "max_flips_reached"
        d2 = should_reversal_flip(**self._base_kwargs(hold_seconds=30.0))
        assert d2.should_flip is False
        assert d2.detail.startswith("min_hold:")

    def test_missing_stop_distance_denies_when_min_loss_R(self):
        d = should_reversal_flip(**self._base_kwargs(stop_distance=None))
        assert d.should_flip is False
        assert d.detail == "missing_stop_distance"
        d0 = should_reversal_flip(**self._base_kwargs(stop_distance=0))
        assert d0.should_flip is False
        assert d0.detail == "missing_stop_distance"

