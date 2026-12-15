"""app_config ensure + strategy_settings defaults (Settings ↔ Signal Analysis)."""
from src.core.app_config_store import DEFAULT_STRATEGY_SETTINGS


def test_default_strategy_settings_match_settings_ui():
    # Settings Signal Analyzers: confirmation/trend/greeks ON, profit bias OFF
    assert DEFAULT_STRATEGY_SETTINGS["confirmation_required"] is True
    assert DEFAULT_STRATEGY_SETTINGS["trend_alignment"] is True
    assert DEFAULT_STRATEGY_SETTINGS["use_greeks"] is True
    assert DEFAULT_STRATEGY_SETTINGS["profit_bias_enabled"] is False


def test_filter_health_uses_app_config_store():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "mcx.py").read_text(encoding="utf-8")
    assert "load_strategy_settings" in text
    assert "confirmation_required', True)" in text or 'confirmation_required", True)' in text
