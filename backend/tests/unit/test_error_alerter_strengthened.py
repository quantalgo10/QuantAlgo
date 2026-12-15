"""Strengthened error alerter: noise filter, dual channel, IST config."""

from src.services import error_alerter as ea_mod


def test_noise_filter_suppresses_on_close_and_429():
    assert ea_mod._is_noise(
        {"message": "SmartWebSocketV2._on_close() takes 2 positional arguments but 4 were given"}
    )
    assert ea_mod._is_noise(
        {"message": "HTTP ERROR 429 Invalid Request. Connection Limit Exceeded."}
    )
    assert not ea_mod._is_noise(
        {"message": "FATAL: Failed to resolve tokens - system stopped", "level": "critical"}
    )


def test_should_alert_requires_error_level(monkeypatch):
    alerter = ea_mod.ErrorAlerter()
    # Force channels on without sending
    monkeypatch.setattr(alerter, "alerts_enabled", True)
    monkeypatch.setattr(alerter, "telegram_enabled", True)
    monkeypatch.setattr(alerter, "email_enabled", True)
    monkeypatch.setattr(alerter, "_daily_alert_count", 0)
    monkeypatch.setattr(alerter, "_alert_history", {})

    assert not alerter.should_alert({"level": "warning", "message": "slow", "fingerprint": "w1"})
    assert alerter.should_alert(
        {"level": "error", "message": "DB connection refused", "fingerprint": "e1"}
    )
    assert not alerter.should_alert(
        {
            "level": "error",
            "message": "Connection Limit Exceeded",
            "fingerprint": "noise1",
        }
    )


def test_get_config_exposes_email_flag():
    cfg = ea_mod.error_alerter.get_config()
    assert "telegram_enabled" in cfg
    assert "email_enabled" in cfg
    assert "spike_threshold" in cfg
