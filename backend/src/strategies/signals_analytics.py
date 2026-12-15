"""Advanced signal analytics helpers for live monitoring dashboards.

These functions transform raw strategy snapshots (EMA, OI, Greeks, IV, etc.)
into higher-level health diagnostics that the UI can display alongside the
base signal state.

All thresholds are loaded from Config (environment variables) for runtime tuning.
"""
from __future__ import annotations

from math import isfinite
from typing import Any, Dict, Optional

from src.utils.config import Config


def _get_thresholds() -> Dict[str, float]:
    """Load thresholds from config. Called on each evaluation for hot-reload support."""
    return {
        "volume_surge": getattr(Config, 'SIGNAL_VOLUME_SURGE_THRESHOLD', 1.5),
        "oi_surge": getattr(Config, 'SIGNAL_OI_SURGE_THRESHOLD', 1.2),
        "iv_low": getattr(Config, 'SIGNAL_IV_LOW', 0.15),
        "iv_high": getattr(Config, 'SIGNAL_IV_HIGH', 0.55),
        "delta_min_ce": getattr(Config, 'SIGNAL_DELTA_MIN_CE', 0.15),
        "delta_max_ce": getattr(Config, 'SIGNAL_DELTA_MAX_CE', 0.75),
        "delta_min_pe": getattr(Config, 'SIGNAL_DELTA_MIN_PE', -0.75),
        "delta_max_pe": getattr(Config, 'SIGNAL_DELTA_MAX_PE', -0.15),
        "theta_decay_max": getattr(Config, 'SIGNAL_THETA_DECAY_MAX', -5.0),
        "gamma_max": getattr(Config, 'SIGNAL_GAMMA_MAX', 0.10),
        "vega_high": getattr(Config, 'SIGNAL_VEGA_HIGH', 0.50),
    }


def _safe_float(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not isfinite(number):
        return None
    return number


def _option_type_from_snapshot(snapshot: Dict[str, Any]) -> Optional[str]:
    """Extract option type from snapshot. Returns None if unknown."""
    opt = (snapshot.get("option_type") or snapshot.get("type") or "").upper()
    if not opt and snapshot.get("symbol"):
        symbol = str(snapshot["symbol"])
        if symbol.endswith("CE"):
            return "CE"
        if symbol.endswith("PE"):
            return "PE"
    if opt in {"CE", "CALL"}:
        return "CE"
    if opt in {"PE", "PUT"}:
        return "PE"
    return None  # Unknown - don't assume


def evaluate_signal_health(snapshot: Dict[str, Any], latest_price: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Derive higher-level diagnostics (volume/oi surges, IV, Greeks quality).

    Returns a dictionary with numeric metrics, status booleans, and a compact
    summary string so the frontend can enhance the signal strength widget.
    
    All thresholds are dynamically loaded from Config for runtime tuning.
    """
    # Load thresholds from config (supports hot-reload via env vars)
    thresholds = _get_thresholds()
    
    indicators = snapshot.get("indicators", {}) or {}
    market = snapshot.get("market", {}) or {}
    greeks = snapshot.get("greeks", {}) or {}

    option_type = _option_type_from_snapshot(snapshot)

    volume = _safe_float(indicators.get("volume"))
    volume_ma = _safe_float(indicators.get("volume_ma"))
    volume_ratio = None
    volume_ok = None
    if volume is not None and volume_ma and volume_ma > 0:
        volume_ratio = volume / volume_ma
        volume_ok = volume_ratio >= thresholds["volume_surge"]

    oi = _safe_float(indicators.get("oi"))
    oi_ma = _safe_float(indicators.get("oi_ma"))
    oi_ratio = None
    oi_ok = None
    if oi is not None and oi_ma and oi_ma > 0:
        oi_ratio = oi / oi_ma
        oi_ok = oi_ratio >= thresholds["oi_surge"]

    iv = _safe_float(snapshot.get("iv") or market.get("iv") or market.get("implied_volatility"))
    iv_ok = None
    if iv is not None:
        iv_ok = thresholds["iv_low"] <= iv <= thresholds["iv_high"]

    vix = _safe_float(market.get("vix") or market.get("volatility_index") or market.get("underlying_volatility"))

    delta = _safe_float(greeks.get("delta") or greeks.get("Delta"))
    theta = _safe_float(greeks.get("theta") or greeks.get("Theta"))
    vega = _safe_float(greeks.get("vega") or greeks.get("Vega"))
    gamma = _safe_float(greeks.get("gamma") or greeks.get("Gamma"))

    greeks_ok = None
    vega_risk = False
    
    if delta is not None and option_type is not None:
        # Delta range check based on option type
        if option_type == "CE":
            greeks_ok = thresholds["delta_min_ce"] <= delta <= thresholds["delta_max_ce"]
        else:
            greeks_ok = thresholds["delta_min_pe"] <= delta <= thresholds["delta_max_pe"]
        
        # Theta check: for bought options, theta is negative (time decay costs money)
        # We check it's not excessively negative (bleeding too fast)
        if theta is not None:
            theta_reasonable = theta > thresholds["theta_decay_max"]
            greeks_ok = greeks_ok and theta_reasonable
        
        # Gamma check: high gamma means delta changes rapidly - can be risky
        if gamma is not None:
            gamma_reasonable = abs(gamma) < thresholds["gamma_max"]
            greeks_ok = greeks_ok and gamma_reasonable
    
    # Vega risk assessment: high vega + high IV = very sensitive to vol changes
    if vega is not None and iv is not None:
        vega_risk = abs(vega) > thresholds["vega_high"] and iv > 0.40

    health_components = [c for c in [volume_ok, oi_ok, iv_ok, greeks_ok] if c is not None]
    quality_score = sum(1 for c in health_components if c) / len(health_components) if health_components else 0.0

    summary_parts = []
    if volume_ratio is not None:
        summary_parts.append(f"Vol {volume_ratio:.1f}x")
    if oi_ratio is not None:
        trend_arrow = "↑" if oi_ratio >= 1 else "↓"
        summary_parts.append(f"OI {trend_arrow}{oi_ratio:.1f}x")
    if iv is not None:
        summary_parts.append(f"IV {iv * 100:.1f}%")
    if delta is not None:
        summary_parts.append(f"Δ {delta:+.2f}")
    if theta is not None:
        summary_parts.append(f"Θ {theta:+.2f}")
    if vega_risk:
        summary_parts.append("⚠️ High Vega")

    summary = " · ".join(summary_parts) if summary_parts else ""

    return {
        "option_type": option_type,
        "volume_ratio": round(volume_ratio, 3) if volume_ratio is not None else None,
        "volume_ok": volume_ok,
        "oi_ratio": round(oi_ratio, 3) if oi_ratio is not None else None,
        "oi_ok": oi_ok,
        "iv": round(iv, 4) if iv is not None else None,
        "iv_ok": iv_ok,
        "vix": round(vix, 4) if vix is not None else None,
        "greeks": {
            "delta": round(delta, 4) if delta is not None else None,
            "theta": round(theta, 4) if theta is not None else None,
            "vega": round(vega, 4) if vega is not None else None,
            "gamma": round(gamma, 4) if gamma is not None else None,
        },
        "greeks_ok": greeks_ok,
        "vega_risk": vega_risk,
        "quality_score": round(quality_score, 3),
        "summary": summary,
        "latest_price": latest_price or {},
    }


__all__ = ["evaluate_signal_health"]
