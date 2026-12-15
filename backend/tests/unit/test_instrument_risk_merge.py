"""Venue SL/TP/weight overrides must bind into live risk/scoring dicts."""
from src.core.strategy_config_manager import StrategyConfigManager


def test_merge_instrument_risk_maps_pct_fields():
    mgr = StrategyConfigManager.__new__(StrategyConfigManager)
    base = {
        "stop_loss_percentage": 0.25,
        "target_percentage": 0.40,
        "trailing_sl_distance": 0.10,
    }
    ov = {"stop_loss_pct": 0.20, "target_pct": 0.40}
    merged = mgr.merge_instrument_risk(base, "MCX_CRUDEOIL", overrides=ov)
    assert merged["stop_loss_percentage"] == 0.20
    assert merged["target_percentage"] == 0.40
    assert merged["trailing_sl_distance"] == 0.10
    # original untouched
    assert base["stop_loss_percentage"] == 0.25


def test_merge_instrument_risk_nifty_keeps_25():
    mgr = StrategyConfigManager.__new__(StrategyConfigManager)
    base = {"stop_loss_percentage": 0.25, "target_percentage": 0.40}
    ov = {"stop_loss_pct": 0.25, "target_pct": 0.40}
    merged = mgr.merge_instrument_risk(base, "NFO_NIFTY", overrides=ov)
    assert merged["stop_loss_percentage"] == 0.25


def test_merge_instrument_risk_empty_override_noop():
    mgr = StrategyConfigManager.__new__(StrategyConfigManager)
    base = {"stop_loss_percentage": 0.25}
    assert mgr.merge_instrument_risk(base, "MCX_CRUDEOIL", overrides={})["stop_loss_percentage"] == 0.25
    assert mgr.merge_instrument_risk(base, None, overrides=None)["stop_loss_percentage"] == 0.25


def test_merge_instrument_signal_weights():
    mgr = StrategyConfigManager.__new__(StrategyConfigManager)
    base = {"price_momentum": 0.23, "greeks_edge": 0.25}
    ov = {"signal_weights": {"price_momentum": 0.28, "greeks_edge": 0.20}}
    merged = mgr.merge_instrument_signal_weights(base, "MCX_CRUDEOIL", overrides=ov)
    assert merged["price_momentum"] == 0.28
    assert merged["greeks_edge"] == 0.20
    assert base["price_momentum"] == 0.23
