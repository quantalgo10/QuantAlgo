"""Journey chips: green pass / red block — never grey SKIPPED when filters ON."""

from src.core.signal_executor import SignalExecutor


def test_setting_on_defaults_true_and_coerces_strings():
    assert SignalExecutor._setting_on({}, "confirmation_required", True) is True
    assert SignalExecutor._setting_on({"confirmation_required": False}, "confirmation_required", True) is False
    assert SignalExecutor._setting_on({"confirmation_required": "true"}, "confirmation_required", True) is True
    assert SignalExecutor._setting_on({"confirmation_required": "false"}, "confirmation_required", True) is False


def test_get_strategy_settings_never_returns_empty(monkeypatch):
    ex = SignalExecutor.__new__(SignalExecutor)

    def boom(*_a, **_k):
        raise RuntimeError("no db")

    monkeypatch.setattr(
        "src.core.app_config_store.load_strategy_settings",
        boom,
        raising=False,
    )
    # Force import path to fail → fail-closed defaults
    settings = ex._get_strategy_settings()
    assert settings.get("confirmation_required") is True
    assert settings.get("trend_alignment") is True
    assert settings.get("use_greeks") is True
