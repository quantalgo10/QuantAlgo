"""Rebuild 1-minute candles from recorded Redis ticks (no Angel, no Redis)."""
import json
from datetime import datetime, timedelta

import pandas as pd

from src.data.tick_candle_builder import (
    build_minute_candles,
    candles_for_types,
    ticks_from_entries,
)

NOW = datetime(2026, 11, 30, 22, 0, 0)  # IST, naive


def _entry(token, when_ist, price, cum_vol):
    ms = int((when_ist - timedelta(hours=5, minutes=30) - datetime(1970, 1, 1)).total_seconds() * 1000)
    tick = {
        "token": token,
        "symbol": f"SYM{token}",
        "price": price,
        "last_traded_price": int(round(price * 100)),
        "volume_trade_for_the_day": cum_vol,
        "exchange_timestamp": ms,
    }
    return (f"{ms}-0", {"data": json.dumps(tick)})


def test_parses_price_and_time_from_json_entry():
    ticks = ticks_from_entries([_entry("111", NOW, 313.8, 100)])
    assert len(ticks) == 1
    assert ticks[0]["token"] == "111"
    assert abs(ticks[0]["price"] - 313.8) < 1e-9
    assert ticks[0]["time"] == NOW


def test_falls_back_to_paise_when_price_missing():
    ms = int((NOW - timedelta(hours=5, minutes=30) - datetime(1970, 1, 1)).total_seconds() * 1000)
    tick = {"token": "7", "last_traded_price": 31380, "exchange_timestamp": ms}
    ticks = ticks_from_entries([(f"{ms}-0", {"data": json.dumps(tick)})])
    assert abs(ticks[0]["price"] - 313.8) < 1e-9


def test_skips_bad_entries_without_raising():
    bad = [("1-0", {"data": "not json"}), ("2-0", {"data": json.dumps({"token": "9"})})]
    assert ticks_from_entries(bad) == []


def test_ohlc_per_minute_bucket():
    base = NOW
    entries = [
        _entry("1", base + timedelta(seconds=5), 100.0, 10),
        _entry("1", base + timedelta(seconds=20), 105.0, 15),
        _entry("1", base + timedelta(seconds=40), 98.0, 18),
        _entry("1", base + timedelta(seconds=55), 101.0, 20),
    ]
    df = build_minute_candles(ticks_from_entries(entries), since=base, until=base + timedelta(minutes=5))
    assert len(df) == 1
    row = df.iloc[0]
    assert (row.open, row.high, row.low, row.close) == (100.0, 105.0, 98.0, 101.0)
    assert row.timestamp == base.replace(second=0, microsecond=0)


def test_volume_is_delta_of_cumulative_and_never_negative():
    base = NOW
    entries = [
        _entry("1", base + timedelta(seconds=5), 100.0, 1000),
        _entry("1", base + timedelta(seconds=30), 100.0, 1040),   # +40 in minute 0
        _entry("1", base + timedelta(seconds=70), 101.0, 1100),   # +60 in minute 1
        _entry("1", base + timedelta(seconds=80), 101.0, 1090),   # reset/backwards -> 0
    ]
    df = build_minute_candles(ticks_from_entries(entries), since=base, until=base + timedelta(minutes=5))
    vols = list(df["volume"])
    assert vols[0] == 40.0
    assert vols[1] == 60.0
    assert all(v >= 0 for v in vols)


def test_window_excludes_old_ticks():
    base = NOW
    entries = [
        _entry("1", base - timedelta(hours=3), 50.0, 1),
        _entry("1", base - timedelta(minutes=10), 100.0, 5),
    ]
    df = build_minute_candles(ticks_from_entries(entries), since=base - timedelta(minutes=60), until=base)
    assert len(df) == 1
    assert df.iloc[0].close == 100.0


def test_picks_busiest_token_per_type_and_ignores_unknown_tokens():
    base = NOW - timedelta(minutes=30)
    entries = []
    for i in range(20):  # token 'CE_A' busy
        entries.append(_entry("CE_A", base + timedelta(minutes=i), 100 + i, 10 * i))
    entries.append(_entry("CE_B", base + timedelta(minutes=5), 50.0, 1))   # quiet CE
    entries.append(_entry("ZZZ", base + timedelta(minutes=5), 9.0, 1))     # not in map
    token_map = {"CE_A": "CE", "CE_B": "CE", "PE_1": "PE"}

    out = candles_for_types(entries, token_map, minutes_back=60, now=NOW)
    assert "CE" in out and "PE" not in out
    assert len(out["CE"]) == 20  # CE_A chosen, not CE_B
    assert isinstance(out["CE"], pd.DataFrame)
    assert list(out["CE"].columns) == ["timestamp", "open", "high", "low", "close", "volume"]


def test_empty_input_returns_empty_result():
    assert candles_for_types([], {"1": "CE"}, now=NOW) == {}
    empty = build_minute_candles([], since=NOW)
    assert empty.empty


def test_candle_file_roundtrip(tmp_path):
    from src.data.tick_candle_builder import load_candle_frame, save_candle_frame

    df = pd.DataFrame(
        [{"timestamp": NOW, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 10.0}]
    )
    path = tmp_path / "2026-11-30" / "CE.csv"
    save_candle_frame(path, df)
    loaded = load_candle_frame(path)
    assert len(loaded) == 1
    assert float(loaded.iloc[0].close) == 1.5
    assert load_candle_frame(tmp_path / "missing.csv").empty
