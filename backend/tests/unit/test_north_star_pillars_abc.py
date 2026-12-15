"""North Star pillars A/B/C soft intelligence — unit coverage."""
from __future__ import annotations

from src.core.directional_intelligence import (
    breakout_probability,
    fuse_directional,
    momentum_acceleration,
    underlying_trend_beyond_fut,
)
from src.core.entry_quality import evaluate_entry_quality
from src.core.iv_surface_soft import fuse_iv_into_reasons, iv_surface_soft, soft_threshold_from_surface
from src.core.probability_intelligence import (
    expected_reward_risk,
    premium_expansion_probability,
    soft_quality_modifiers,
)


def test_trend_beyond_fut_bullish_slope():
    closes = [100, 101, 102, 103, 104, 105, 106, 107]
    t = underlying_trend_beyond_fut(
        spot_or_fut_closes=closes,
        fut_gate_dir="bullish",
        ema_fast=107,
        ema_slow=100,
    )
    assert t["direction"] == "bullish"
    assert t["score"] >= 0.62
    assert t["label"] == "TREND_BULL"


def test_momentum_acceleration_from_hist():
    m = momentum_acceleration(macd_hist=[0.1, 0.2, 0.5])
    assert m["label"] == "MOM_ACCEL+"
    assert m["score"] > 0.5


def test_breakout_near_high_with_volume():
    closes = list(range(80, 100))
    b = breakout_probability(closes=closes, volume=200, volume_ma=100)
    assert b["label"] == "BRK_HIGH"
    assert b["probability"] >= 0.55


def test_fuse_directional_tags():
    fused = fuse_directional(
        trend={"score": 0.8, "label": "TREND_BULL", "direction": "bullish"},
        mom={"score": 0.7, "label": "MOM_ACCEL+"},
        brk={"score": 0.6, "label": "BRK_HIGH"},
    )
    assert fused["score"] >= 0.65
    assert "TREND_BULL" in fused["tags"]
    assert "MOM_ACCEL+" in fused["tags"]


def test_iv_surface_mid_soft():
    s = iv_surface_soft(iv=0.25, gamma_exposure=-1.0)
    assert "IV_MID" in s["tags"]
    assert s["quality_adj"] > 0
    assert soft_threshold_from_surface(s) == 0.0
    assert "IV_MID" in fuse_iv_into_reasons("EMA_TREND", s)


def test_iv_surface_hi_raises_threshold():
    s = iv_surface_soft(iv=0.70)
    assert "IV_HI" in s["tags"]
    assert soft_threshold_from_surface(s) == 0.03


def test_premium_expansion_and_rr_thin():
    exp = premium_expansion_probability(
        score_details=["MACD+", "VWAP+", "VOL+", "OI+"],
        component_scores={"volatility_edge": 0.8, "macd_confirmation": 1.0},
        iv=0.25,
    )
    assert exp["probability"] >= 0.65
    rr = expected_reward_risk(days=1, min_samples=10_000)
    assert rr["ratio"] == 1.0
    reason = str(rr.get("reason") or "")
    assert reason.startswith(("insufficient_samples", "query_failed", "default"))


def test_soft_quality_modifiers_high_expansion():
    boost, q_adj, meta = soft_quality_modifiers(
        score_details=["MACD+", "VWAP+", "VOL+", "OI+", "IV=25%"],
        component_scores={"volatility_edge": 0.9, "macd_confirmation": 1.0},
        iv=0.22,
    )
    assert meta["premium_expansion"]["probability"] >= 0.65
    assert q_adj >= 3.0
    assert boost >= 0.0


def test_eq_accepts_soft_quality_adj():
    base = evaluate_entry_quality(
        option_type="CE",
        component_scores={
            "price_momentum": 0.7,
            "macd_confirmation": 0.8,
            "rsi_confirmation": 0.6,
            "volume_surge": 0.5,
            "greeks_edge": 0.5,
            "oi_momentum": 0.5,
            "volatility_edge": 0.5,
        },
        score_details=["EMA_TREND", "MACD+"],
        underlying_trend="bullish",
        soft_quality_adj=0.0,
    )
    nudged = evaluate_entry_quality(
        option_type="CE",
        component_scores={
            "price_momentum": 0.7,
            "macd_confirmation": 0.8,
            "rsi_confirmation": 0.6,
            "volume_surge": 0.5,
            "greeks_edge": 0.5,
            "oi_momentum": 0.5,
            "volatility_edge": 0.5,
        },
        score_details=["EMA_TREND", "MACD+"],
        underlying_trend="bullish",
        soft_quality_adj=8.0,
    )
    assert nudged["quality"] >= base["quality"]
    assert nudged["soft_quality_adj"] == 8.0
