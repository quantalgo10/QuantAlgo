"""North-star: EQ auto-calibrate + fail-closed settings."""

from src.core.app_config_store import DEFAULT_STRATEGY_SETTINGS
from src.core.entry_quality import (
    DEFAULT_BANDS,
    EQBandCalibrator,
    calibrate_bands,
)


def test_calibrate_bands_principle_zero_thin_samples():
    assert calibrate_bands([60, 70, 80], min_samples=80) is None


def test_calibrate_bands_clamps_and_order():
    hist = [40 + i * 0.5 for i in range(100)]  # 40..89.5
    out = calibrate_bands(hist, min_samples=80, base_bands=DEFAULT_BANDS)
    assert out is not None
    assert out["reject_below"] <= out["caution"] <= out["good"] <= out["excellent"]
    assert 50 <= out["reject_below"] <= 70
    assert 55 <= out["caution"] <= 75


def test_eq_calibrator_noop_until_min_samples():
    cal = EQBandCalibrator()
    cfg = {
        "auto_calibrate": True,
        "auto_calibrate_min_samples": 50,
        "bands": dict(DEFAULT_BANDS),
    }
    for i in range(10):
        cal.record(55 + i, option_type="CE")
    bands = cal.resolve_bands(cfg, option_type="CE")
    assert bands["reject_below"] == DEFAULT_BANDS["reject_below"]


def test_default_strategy_settings_fail_closed_keys():
    # Filters must stay ON by default when DB is empty
    assert DEFAULT_STRATEGY_SETTINGS["confirmation_required"] is True
    assert DEFAULT_STRATEGY_SETTINGS["trend_alignment"] is True
    assert DEFAULT_STRATEGY_SETTINGS["use_greeks"] is True
