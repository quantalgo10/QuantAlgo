"""
Directional Intelligence → Signal (North Star pillar A).

Soft fusion only — never a hard single-indicator veto.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence


def _f(x: Any, default: float = 0.0) -> float:
    try:
        v = float(x)
        if v != v:  # NaN
            return default
        return v
    except (TypeError, ValueError):
        return default


def underlying_trend_beyond_fut(
    *,
    spot_or_fut_closes: Optional[Sequence[float]] = None,
    fut_gate_dir: Optional[str] = None,
    ema_fast: Optional[float] = None,
    ema_slow: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Trend beyond FUT gate alone: slope of last N closes + EMA stack + gate agree.
    Returns soft score 0–1 and label.
    """
    closes = [ _f(c) for c in (spot_or_fut_closes or []) if _f(c) > 0 ]
    slope_score = 0.5
    slope = 0.0
    if len(closes) >= 5:
        window = closes[-8:] if len(closes) >= 8 else closes
        slope = (window[-1] - window[0]) / max(abs(window[0]), 1e-9)
        if slope > 0.002:
            slope_score = min(1.0, 0.55 + slope * 40)
        elif slope < -0.002:
            slope_score = max(0.0, 0.45 + slope * 40)
        else:
            slope_score = 0.5

    ema_score = 0.5
    ef, es = _f(ema_fast), _f(ema_slow)
    if ef > 0 and es > 0:
        if ef > es * 1.001:
            ema_score = 0.85
        elif ef < es * 0.999:
            ema_score = 0.15
        else:
            ema_score = 0.5

    gate = (fut_gate_dir or "neutral").lower()
    gate_score = {"bullish": 0.85, "bearish": 0.15, "up": 0.85, "down": 0.15}.get(gate, 0.5)

    # Soft blend — FUT gate is one vote, not the only vote
    score = 0.40 * slope_score + 0.35 * ema_score + 0.25 * gate_score
    if score >= 0.62:
        label = "TREND_BULL"
        direction = "bullish"
    elif score <= 0.38:
        label = "TREND_BEAR"
        direction = "bearish"
    else:
        label = "TREND_NEUTRAL"
        direction = "neutral"
    return {
        "score": round(score, 3),
        "label": label,
        "direction": direction,
        "slope": round(slope, 6),
        "components": {
            "slope": round(slope_score, 3),
            "ema": round(ema_score, 3),
            "fut_gate": round(gate_score, 3),
        },
    }


def momentum_acceleration(
    *,
    macd_hist: Optional[Sequence[float]] = None,
    closes: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Rate-of-change of momentum (MACD hist delta or price ROC acceleration)."""
    hist = [ _f(h) for h in (macd_hist or []) ]
    if len(hist) >= 3:
        d1 = hist[-1] - hist[-2]
        d2 = hist[-2] - hist[-3]
        accel = d1 - d2
        # Normalize softly
        score = max(0.0, min(1.0, 0.5 + accel * 8))
        label = "MOM_ACCEL+" if accel > 0 else ("MOM_ACCEL-" if accel < 0 else "MOM_FLAT")
        return {"score": round(score, 3), "label": label, "accel": round(accel, 6)}

    c = [ _f(x) for x in (closes or []) if _f(x) > 0 ]
    if len(c) >= 6:
        roc1 = (c[-1] - c[-3]) / max(abs(c[-3]), 1e-9)
        roc0 = (c[-3] - c[-5]) / max(abs(c[-5]), 1e-9)
        accel = roc1 - roc0
        score = max(0.0, min(1.0, 0.5 + accel * 25))
        label = "MOM_ACCEL+" if accel > 0 else ("MOM_ACCEL-" if accel < 0 else "MOM_FLAT")
        return {"score": round(score, 3), "label": label, "accel": round(accel, 6)}

    return {"score": 0.5, "label": "MOM_UNK", "accel": 0.0}


def breakout_probability(
    *,
    closes: Optional[Sequence[float]] = None,
    highs: Optional[Sequence[float]] = None,
    lows: Optional[Sequence[float]] = None,
    volume: Optional[float] = None,
    volume_ma: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Soft P(breakout): price near N-bar high/low + volume confirmation.
    """
    c = [ _f(x) for x in (closes or []) if _f(x) > 0 ]
    if len(c) < 8:
        return {"score": 0.45, "label": "BRK_THIN", "probability": 0.45}

    window = c[-20:] if len(c) >= 20 else c
    hi = max([_f(x) for x in (highs or window)][-len(window):] or window)
    lo = min([_f(x) for x in (lows or window)][-len(window):] or window)
    last = window[-1]
    rng = max(hi - lo, 1e-9)
    dist_hi = (hi - last) / rng
    dist_lo = (last - lo) / rng

    near_high = dist_hi <= 0.08
    near_low = dist_lo <= 0.08
    vol = _f(volume)
    vma = _f(volume_ma)
    vol_ok = (vma > 0 and vol / vma >= 1.2) if vma > 0 else False

    if near_high:
        p = 0.55 + (0.25 if vol_ok else 0.0) + max(0.0, 0.15 * (1 - dist_hi / 0.08))
        label = "BRK_HIGH"
    elif near_low:
        p = 0.55 + (0.25 if vol_ok else 0.0) + max(0.0, 0.15 * (1 - dist_lo / 0.08))
        label = "BRK_LOW"
    else:
        p = 0.35
        label = "BRK_MID"

    p = max(0.0, min(1.0, p))
    return {
        "score": round(p, 3),
        "probability": round(p, 3),
        "label": label,
        "near_high": near_high,
        "near_low": near_low,
        "volume_confirm": vol_ok,
    }


def fuse_directional(
    *,
    trend: Dict[str, Any],
    mom: Dict[str, Any],
    brk: Dict[str, Any],
) -> Dict[str, Any]:
    """Soft fused directional strength 0–1 + evidence tags."""
    t = _f(trend.get("score"), 0.5)
    m = _f(mom.get("score"), 0.5)
    b = _f(brk.get("score"), 0.45)
    fused = 0.45 * t + 0.30 * m + 0.25 * b
    tags: List[str] = []
    if trend.get("label"):
        tags.append(str(trend["label"]))
    if mom.get("label") and mom["label"] != "MOM_UNK":
        tags.append(str(mom["label"]))
    if brk.get("label") and brk["label"] != "BRK_THIN":
        tags.append(str(brk["label"]))
    return {
        "score": round(fused, 3),
        "tags": tags,
        "trend": trend,
        "momentum": mom,
        "breakout": brk,
    }
