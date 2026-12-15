"""North-star mid/long-term unit coverage."""
from __future__ import annotations

from src.core.engine_contracts import ExecutionDecision, QualityAssessment, SignalCandidate
from src.core.entry_quality import DEFAULT_WEIGHTS, evaluate_entry_quality
from src.core.p_target_modifier import soft_threshold_boost
from src.engines.learning_promotion import LearningPromotionStore, PromotionStage


def test_engine_contracts_immutable():
    sig = SignalCandidate(
        direction="BUY",
        option_type="CE",
        strength=0.6,
        threshold=0.5,
        evidence=("EMA_TREND",),
        regime="VOLATILE",
    )
    q = QualityAssessment.from_eq_dict(
        {"quality": 72, "confidence": 0.8, "band": "good", "reject": False}
    )
    ex = ExecutionDecision(approved=True, action="BUY", reason="ok")
    assert sig.to_dict()["direction"] == "BUY"
    assert q.band == "good"
    assert ex.approved is True


def test_eq_iv_gamma_factors_present():
    assert "iv_regime" in DEFAULT_WEIGHTS
    assert "gamma_responsiveness" in DEFAULT_WEIGHTS
    eq = evaluate_entry_quality(
        option_type="CE",
        component_scores={
            "price_momentum": 0.8,
            "macd_confirmation": 1.0,
            "rsi_confirmation": 0.7,
            "volume_surge": 0.5,
            "greeks_edge": 0.6,
            "oi_momentum": 0.5,
            "volatility_edge": 0.7,
        },
        score_details=["EMA_TREND", "VWAP+", "MACD+", "IV=25%", "g=0.004"],
        underlying_trend="bullish",
        market_regime="RANGING",
    )
    assert eq["enabled"] is True
    assert "iv_regime" in eq["factors"]
    assert "gamma_responsiveness" in eq["factors"]
    assert eq["factors"]["iv_regime"] >= 0.65
    assert eq["factors"]["gamma_responsiveness"] >= 0.7
    assert eq.get("market_regime") == "RANGING"


def test_p_target_soft_boost_principle_zero_thin():
    # Without DB / thin → boost 0
    boost, meta = soft_threshold_boost(min_samples=10_000)
    assert boost == 0.0
    assert meta.get("reason") in (
        "insufficient_samples",
        "query_failed",
        "no_decided_exits",
        "p_ok_no_boost",
        "weak_p_soft_boost",
    )


def test_learning_promotion_stages(tmp_path):
    store = LearningPromotionStore(persist_path=str(tmp_path / "promo.json"))
    # Manual proposal inject (bypass learner sample gate)
    from src.engines.learning_promotion import WeightProposal

    prop = WeightProposal(
        proposal_id="prop-test",
        weights={"price_momentum": 0.2, "greeks_edge": 0.2, "volume_surge": 0.15,
                 "oi_momentum": 0.1, "volatility_edge": 0.1, "rsi_confirmation": 0.1,
                 "macd_confirmation": 0.1, "market_depth_bonus": 0.05},
        stage=PromotionStage.VALIDATED.value,
        samples=100,
        ce_samples=40,
        pe_samples=40,
        risk_bounds_ok=True,
        oos_ok=True,
        created_at="t0",
        updated_at="t0",
    )
    store._proposals[prop.proposal_id] = prop
    store._save()
    approved = store.approve("prop-test")
    assert approved and approved.stage == PromotionStage.APPROVED.value
    shadowed = store.start_shadow("prop-test")
    assert shadowed and shadowed.stage == PromotionStage.SHADOW.value
    store.record_shadow_compare(live_signal=True, shadow_signal=True)
    assert store._proposals["prop-test"].shadow_agreements >= 1
