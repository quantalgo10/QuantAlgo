"""
Unit tests for dual-engine entry quality (underlying + option premium).
"""
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from src.core.entry_quality import (
    DEFAULT_WEIGHTS,
    classify_band,
    compute_premium_sma_features,
    evaluate_entry_quality,
    underlying_alignment_score,
)


CFG = {
    "enabled": True,
    "weights": {
        "underlying_trend_alignment": 20,
        "option_macd_momentum": 15,
        "ema_trend": 15,
        "vwap_confirmation": 15,
        "rsi": 10,
        "volume_confirmation": 10,
        "greeks_delta_quality": 10,
        "oi_confirmation": 5,
    },
    "bands": {"excellent": 80, "good": 70, "caution": 60, "reject_below": 60},
    "caution": {"threshold_boost": 0.05, "persistence_mult": 1.25},
    "confidence": {
        "min_for_full_trust": 0.55,
        "reject_below": 0.30,
        "engine_agree_bonus": 0.08,
        "engine_disagree_penalty": 0.12,
        "weights": {
            "underlying_known": 0.20,
            "macd_tag": 0.15,
            "ema_tag": 0.15,
            "vwap_tag": 0.15,
            "rsi_present": 0.08,
            "volume_present": 0.09,
            "greeks_present": 0.09,
            "oi_present": 0.09,
        },
    },
}


def _strong_comps():
    return {
        "price_momentum": 0.9,
        "macd_confirmation": 0.85,
        "rsi_confirmation": 0.8,
        "volume_surge": 0.75,
        "greeks_edge": 0.8,
        "oi_momentum": 0.7,
    }


class TestUnderlyingAlignment:
    def test_ce_bullish_full(self):
        assert underlying_alignment_score("CE", "bullish") == 1.0

    def test_ce_bearish_low(self):
        assert underlying_alignment_score("CE", "bearish") == 0.15

    def test_pe_bearish_full(self):
        assert underlying_alignment_score("PE", "bearish") == 1.0

    def test_pe_bullish_low(self):
        assert underlying_alignment_score("PE", "bullish") == 0.15

    def test_neutral_mid(self):
        assert underlying_alignment_score("CE", "neutral") == 0.55
        assert underlying_alignment_score("PE", None) == 0.55


class TestBands:
    def test_excellent_good_caution_reject(self):
        bands = CFG["bands"]
        assert classify_band(85, bands) == "excellent"
        assert classify_band(75, bands) == "good"
        assert classify_band(65, bands) == "caution"
        assert classify_band(50, bands) == "reject"


class TestEvaluateEntryQuality:
    def test_disabled_passes_through(self):
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores={},
            config={"enabled": False},
        )
        assert out["enabled"] is False
        assert out["reject"] is False
        assert out["quality"] == 100.0

    def test_macd_alone_does_not_force_reject(self):
        """MACD- alone must not veto when other engines are healthy."""
        comps = _strong_comps()
        comps["macd_confirmation"] = 0.0
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores=comps,
            score_details=["EMA_CROSS", "VWAP+"],
            underlying_trend="bullish",
            config=CFG,
        )
        assert out["reject"] is False
        assert out["band"] in ("excellent", "good", "caution")
        assert out["factors"]["option_macd_momentum"] == 0.0

    def test_strong_aligned_is_excellent_or_good(self):
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores=_strong_comps(),
            score_details=["EMA_CROSS", "VWAP+", "MACD+"],
            underlying_trend="bullish",
            config=CFG,
        )
        assert out["quality"] >= 70
        assert out["band"] in ("excellent", "good")
        assert out["reject"] is False
        assert out["confidence"] >= 0.55
        assert out["threshold_boost"] == 0.0
        assert "EQ=" in out["label"]
        assert ":C" in out["label"]

    def test_thin_evidence_low_confidence_rejects(self):
        """Flat/missing evidence → low confidence reject even if quality mid-lucky."""
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores={
                "price_momentum": 0.0,
                "macd_confirmation": 0.0,
                "rsi_confirmation": 0.0,
                "volume_surge": 0.0,
                "greeks_edge": 0.0,
                "oi_momentum": 0.0,
            },
            score_details=[],
            underlying_trend="neutral",
            config=CFG,
        )
        assert out["confidence"] < 0.30
        assert out["reject"] is True
        assert out["band"] == "reject"

    def test_strong_scores_without_tags_forces_caution(self):
        """High factor scores but no confirmation tags → low confidence soft-caution."""
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores=_strong_comps(),
            score_details=[],
            underlying_trend="neutral",
            config=CFG,
        )
        assert out["confidence"] < 0.55
        assert out["low_confidence"] is True
        assert out["reject"] is False
        assert out["threshold_boost"] == pytest.approx(0.05)
        assert out["persistence_mult"] == pytest.approx(1.25)

    def test_misaligned_weak_premium_rejects(self):
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores={
                "price_momentum": 0.1,
                "macd_confirmation": 0.0,
                "rsi_confirmation": 0.1,
                "volume_surge": 0.0,
                "greeks_edge": 0.1,
                "oi_momentum": 0.0,
            },
            score_details=[],
            underlying_trend="bearish",
            config=CFG,
        )
        assert out["reject"] is True
        assert out["band"] == "reject"

    def test_caution_applies_soft_boost(self):
        # Tune factors into ~60–70 caution window
        comps = {
            "price_momentum": 0.55,
            "macd_confirmation": 0.45,
            "rsi_confirmation": 0.5,
            "volume_surge": 0.4,
            "greeks_edge": 0.5,
            "oi_momentum": 0.4,
        }
        out = evaluate_entry_quality(
            option_type="CE",
            component_scores=comps,
            score_details=["EMA_TREND", "VWAP+"],
            underlying_trend="neutral",
            config=CFG,
        )
        if out["band"] == "caution":
            assert out["threshold_boost"] == pytest.approx(0.05)
            assert out["persistence_mult"] == pytest.approx(1.25)
            assert out["reject"] is False

    def test_engines_keys_present(self):
        out = evaluate_entry_quality(
            option_type="PE",
            component_scores=_strong_comps(),
            score_details=["EMA_CROSS", "VWAP+"],
            underlying_trend="bearish",
            config=CFG,
        )
        assert "underlying" in out["engines"]
        assert "option_premium" in out["engines"]
        assert out["engines"]["underlying"] == 100.0


class TestPremiumSmaEvidence:
    def test_insufficient_bars_neutral(self):
        feat = compute_premium_sma_features(list(range(10)), use_completed_only=True)
        assert feat["ready"] is False
        assert feat["premium_sma_momentum"] == pytest.approx(0.5)
        assert feat["premium_sma18_align"] == pytest.approx(0.5)

    def test_uptrend_above_sma18_positive(self):
        # Strict uptrend: enough bars for SMA18 on completed candles
        closes = [float(40 + i) for i in range(40)]
        feat = compute_premium_sma_features(closes, use_completed_only=True)
        assert feat["ready"] is True
        assert feat["premium_sma18_align"] > 0.6
        assert feat["premium_sma_momentum"] > 0.55
        assert "SMA18+" in feat["tags"]

    def test_downtrend_below_sma18_weak(self):
        closes = [float(80 - i) for i in range(40)]
        feat = compute_premium_sma_features(closes, use_completed_only=True)
        assert feat["ready"] is True
        assert feat["premium_sma18_align"] < 0.5
        assert "SMA18-" in feat["tags"] or "SMA18~" in feat["tags"]

    def test_sma_improves_eq_vs_neutral_not_a_hard_gate(self):
        comps = _strong_comps()
        comps["premium_sma_momentum"] = 0.9
        cfg = dict(CFG)
        cfg["weights"] = dict(DEFAULT_WEIGHTS)
        strong = evaluate_entry_quality(
            option_type="CE",
            component_scores=comps,
            score_details=["EMA_CROSS", "VWAP+", "MACD+", "SMA18+"],
            underlying_trend="bullish",
            config=cfg,
        )
        comps_n = _strong_comps()
        comps_n["premium_sma_momentum"] = 0.5
        neutral = evaluate_entry_quality(
            option_type="CE",
            component_scores=comps_n,
            score_details=["EMA_CROSS", "VWAP+", "MACD+"],
            underlying_trend="bullish",
            config=cfg,
        )
        assert "premium_sma_momentum" in strong["factors"]
        assert strong["quality"] >= neutral["quality"]
        # Weak SMA alone must not force reject when other engines are strong
        comps_w = _strong_comps()
        comps_w["premium_sma_momentum"] = 0.15
        weak = evaluate_entry_quality(
            option_type="CE",
            component_scores=comps_w,
            score_details=["EMA_CROSS", "VWAP+", "MACD+", "SMA18-"],
            underlying_trend="bullish",
            config=cfg,
        )
        assert weak["reject"] is False

    def test_default_weights_sum_100(self):
        assert abs(sum(DEFAULT_WEIGHTS.values()) - 100) < 0.01
        assert "premium_sma_momentum" in DEFAULT_WEIGHTS


class TestStrategyParamsEntryQuality:
    def test_config_block_present_and_sane(self):
        config_path = Path("src/config/strategy_params.json")
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        config = json.loads(config_path.read_text())
        eq = config.get("entry_quality") or {}
        assert eq.get("enabled") is True
        weights = {k: v for k, v in (eq.get("weights") or {}).items() if not str(k).startswith("_")}
        assert abs(sum(weights.values()) - 100) < 0.01
        assert "premium_sma_momentum" in weights
        bands = eq.get("bands") or {}
        assert bands["excellent"] >= bands["good"] >= bands["caution"]
        assert bands["reject_below"] <= bands["caution"]
        caution = eq.get("caution") or {}
        assert float(caution.get("threshold_boost", 0)) >= 0
        assert float(caution.get("persistence_mult", 1)) >= 1.0
        conf = eq.get("confidence") or {}
        assert float(conf.get("min_for_full_trust", 0)) > 0
        assert float(conf.get("reject_below", 0)) > 0
        assert "sma_tag" in (conf.get("weights") or {})
        assert float(conf.get("reject_below")) < float(conf.get("min_for_full_trust"))
