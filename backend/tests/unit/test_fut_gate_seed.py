"""FUT direction gate history-fill (1m → 5m) warm-up helper."""
from datetime import datetime, timedelta

import pytz


def test_resample_1m_to_5m_builds_enough_bars_for_warm():
    from mcx import _resample_1m_to_5m

    ist = pytz.timezone("Asia/Kolkata")
    start = ist.localize(datetime(2026, 12, 10, 9, 15, 0))
    bars_1m = []
    px = 84000.0
    for i in range(130):
        ts_close = start + timedelta(minutes=i + 1)
        o = px
        c = px + (1 if i % 2 == 0 else -0.5)
        bars_1m.append({
            "ts": ts_close,
            "o": o,
            "h": max(o, c) + 1,
            "l": min(o, c) - 1,
            "c": c,
            "v": 10.0,
        })
        px = c

    bars_5m = _resample_1m_to_5m(bars_1m)
    assert len(bars_1m) >= 110
    assert len(bars_5m) >= 22


def test_seed_fut_direction_gate_from_1m_bars_warms_gate(monkeypatch):
    import mcx

    # Avoid strategy_params dependency during evaluate
    monkeypatch.setattr(
        mcx,
        "_get_gate_cfg",
        lambda: {
            "enabled": True,
            "ema_fast_1m": 5,
            "ema_slow_1m": 21,
            "ema_fast_5m": 5,
            "ema_slow_5m": 21,
            "vwap_min_dist": 0.0,
            "vwap_max_dist": 0.02,
            "atr_min_pct": 0.0,
            "atr_max_pct": 0.05,
        },
    )

    mcx.reset_fut_direction_gate(reason="unit_test")
    ist = pytz.timezone("Asia/Kolkata")
    start = ist.localize(datetime(2026, 12, 10, 9, 15, 0))
    rows = []
    px = 84000.0
    for i in range(150):
        # Angel-style bar *start* timestamps
        ts = start + timedelta(minutes=i)
        o = px
        c = px + 2.0  # gentle uptrend so LONG can assert
        rows.append({
            "timestamp": ts.isoformat(),
            "open": o,
            "high": c + 1,
            "low": o - 1,
            "close": c,
            "volume": 100,
        })
        px = c

    status = mcx.seed_fut_direction_gate_from_1m_bars(rows, source="unit_test", replace=True)
    assert status["n_1m"] >= 22
    assert status["n_5m"] >= 22
    assert status["warm"] is True
    assert status["seed_source"] == "unit_test"
