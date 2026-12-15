"""
Rebuild 1-minute OHLCV candles from ticks we already recorded in Redis `tick_stream`.

Used at startup (mid-session restart) instead of Angel's historical API, so the
strategy indicators can warm up without a getCandleData call.

Pure functions only: no Redis, no Angel, no globals. The caller reads the stream
and passes the raw entries in.
"""
import json
from datetime import datetime, timedelta
from typing import Dict, Iterable, List, Optional, Tuple

import pandas as pd

IST_OFFSET = timedelta(hours=5, minutes=30)


def _parse_fields(fields) -> Optional[dict]:
    """A stream entry stores the tick as a JSON string under 'data' (or as flat fields)."""
    if not isinstance(fields, dict):
        return None
    raw = fields.get("data")
    if raw is None:
        return fields
    if isinstance(raw, dict):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def _tick_price(tick: dict) -> Optional[float]:
    """Prefer 'price' (rupees). Fall back to 'last_traded_price' (paise, /100)."""
    for key in ("price",):
        val = tick.get(key)
        if val not in (None, ""):
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    ltp = tick.get("last_traded_price")
    if ltp not in (None, ""):
        try:
            return float(ltp) / 100.0
        except (TypeError, ValueError):
            return None
    return None


def _tick_time(tick: dict, entry_id: str) -> Optional[datetime]:
    """Tick time in IST (naive). Prefer exchange_timestamp (ms epoch), else the stream id."""
    ex = tick.get("exchange_timestamp")
    try:
        if ex not in (None, "", 0):
            return datetime.utcfromtimestamp(float(ex) / 1000.0) + IST_OFFSET
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    try:
        ms = int(str(entry_id).split("-")[0])
        return datetime.utcfromtimestamp(ms / 1000.0) + IST_OFFSET
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def ticks_from_entries(entries: Iterable[Tuple[str, object]]) -> List[dict]:
    """Flatten raw stream entries [(id, fields), ...] into tick dicts with price/time/token/volume."""
    out = []
    for entry_id, fields in entries:
        tick = _parse_fields(fields)
        if not tick:
            continue
        price = _tick_price(tick)
        when = _tick_time(tick, entry_id)
        if price is None or when is None or price <= 0:
            continue
        token = tick.get("token")
        if token in (None, ""):
            continue
        try:
            cum_vol = float(tick.get("volume_trade_for_the_day") or tick.get("volume") or 0)
        except (TypeError, ValueError):
            cum_vol = 0.0
        out.append({"token": str(token), "time": when, "price": price, "cum_volume": cum_vol})
    return out


def build_minute_candles(ticks: List[dict], since: datetime, until: Optional[datetime] = None) -> pd.DataFrame:
    """
    1-minute OHLCV bars for one instrument's ticks (already filtered to one token).

    Volume per bar = increase of the day's cumulative volume across the bar (never negative).
    The first bar's volume is 0 because there is no earlier reference tick.
    """
    if not ticks:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    rows = [t for t in ticks if t["time"] >= since and (until is None or t["time"] <= until)]
    if not rows:
        return pd.DataFrame(columns=["timestamp", "open", "high", "low", "close", "volume"])

    rows.sort(key=lambda t: t["time"])
    bars: Dict[datetime, dict] = {}
    prev_cum: Optional[float] = None
    for t in rows:
        minute = t["time"].replace(second=0, microsecond=0)
        bar = bars.get(minute)
        if bar is None:
            bar = {"open": t["price"], "high": t["price"], "low": t["price"], "close": t["price"], "volume": 0.0}
            bars[minute] = bar
        bar["high"] = max(bar["high"], t["price"])
        bar["low"] = min(bar["low"], t["price"])
        bar["close"] = t["price"]
        if prev_cum is not None:
            bar["volume"] += max(0.0, t["cum_volume"] - prev_cum)
        prev_cum = t["cum_volume"]

    df = pd.DataFrame(
        [{"timestamp": ts, **vals} for ts, vals in sorted(bars.items())],
        columns=["timestamp", "open", "high", "low", "close", "volume"],
    )
    return df


def candles_for_types(
    entries: Iterable[Tuple[str, object]],
    token_type_map: Dict[str, str],
    minutes_back: int = 60,
    now: Optional[datetime] = None,
) -> Dict[str, pd.DataFrame]:
    """
    For each option type (CE, PE, FUT, SPOT) pick the token with the most ticks in the window
    and return its 1-minute candles. Types with no ticks are omitted.
    """
    now = now or (datetime.utcnow() + IST_OFFSET)
    since = now - timedelta(minutes=minutes_back)
    ticks = [t for t in ticks_from_entries(entries) if t["token"] in token_type_map]

    by_token: Dict[str, List[dict]] = {}
    for t in ticks:
        by_token.setdefault(t["token"], []).append(t)

    best_by_type: Dict[str, Tuple[int, str]] = {}
    for token, toks in by_token.items():
        ttype = token_type_map.get(token)
        if not ttype:
            continue
        n = sum(1 for t in toks if t["time"] >= since)
        if n == 0:
            continue
        if ttype not in best_by_type or n > best_by_type[ttype][0]:
            best_by_type[ttype] = (n, token)

    result: Dict[str, pd.DataFrame] = {}
    for ttype, (_, token) in best_by_type.items():
        df = build_minute_candles(by_token[token], since=since, until=now)
        if not df.empty:
            result[ttype] = df
    return result


_CANDLE_COLS = ["timestamp", "open", "high", "low", "close", "volume"]


def save_candle_frame(path, df: pd.DataFrame) -> None:
    """Write one session's candles. `path` is a pathlib.Path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    keep = [c for c in _CANDLE_COLS if c in df.columns]
    df.loc[:, keep].to_csv(path, index=False)


def load_candle_frame(path) -> pd.DataFrame:
    """Read candles saved earlier today. Missing file -> empty frame."""
    empty = pd.DataFrame(columns=_CANDLE_COLS)
    if not path.exists():
        return empty
    df = pd.read_csv(path)
    if df.empty or "timestamp" not in df.columns:
        return empty
    df["timestamp"] = pd.to_datetime(df["timestamp"])
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df.dropna(subset=["open", "high", "low", "close"])
