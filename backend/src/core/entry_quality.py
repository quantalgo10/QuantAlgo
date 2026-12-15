"""
Entry Quality — dual momentum engines + soft graded gate.

Architecture (BUY-only CE/PE):
  1) Underlying engine — CE prefers bullish underlying, PE prefers bearish
  2) Option premium engine — both legs prefer rising premium (MACD+, EMA, VWAP…)

No single-indicator hard reject (e.g. MACD- alone). Weights/bands from config.
"""
from __future__ import annotations

import math
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

DEFAULT_WEIGHTS = {
    "underlying_trend_alignment": 17,
    "option_macd_momentum": 11,
    "ema_trend": 11,
    "vwap_confirmation": 11,
    "rsi": 8,
    "volume_confirmation": 8,
    "greeks_delta_quality": 7,
    "oi_confirmation": 5,
    # Pillar B — Options Intelligence soft factors (no hard veto)
    "iv_regime": 7,
    "gamma_responsiveness": 6,
    # Premium SMA evidence (CE/PE independently) — quality only, never a hard gate.
    # Weight kept near MACD/EMA but not larger — limits double-counting momentum.
    "premium_sma_momentum": 9,
}

DEFAULT_BANDS = {
    "excellent": 80,
    "good": 70,
    "caution": 60,
    "reject_below": 60,
}

DEFAULT_CAUTION = {
    "threshold_boost": 0.05,
    "persistence_mult": 1.25,
}

# Confidence: thin evidence must not look like a strong EQ score (Principle Zero).
DEFAULT_CONFIDENCE = {
    "min_for_full_trust": 0.55,   # below → force caution modifiers
    "reject_below": 0.30,        # below → soft reject (insufficient evidence)
    # Evidence coverage weights (tags/known trend ≠ quality factor strength)
    "weights": {
        "underlying_known": 0.20,
        "macd_tag": 0.14,
        "ema_tag": 0.14,
        "vwap_tag": 0.14,
        "sma_tag": 0.08,
        "rsi_present": 0.08,
        "volume_present": 0.08,
        "greeks_present": 0.08,
        "oi_present": 0.08,
    },
    "engine_agree_bonus": 0.08,
    "engine_disagree_penalty": 0.12,
}


# SMA evidence periods (premium candles only — never spot/futures).
SMA_PERIODS = (18, 50, 200)
# Neutral contribution when bars insufficient (Principle Zero).
_SMA_NEUTRAL = 0.5


def compute_premium_sma_features(
    closes,
    *,
    use_completed_only: bool = True,
) -> Dict[str, Any]:
    """
    Per-leg premium SMA evidence for Entry Quality (soft fusion only).

    Features (0–1, missing → 0.5 neutral):
      premium_sma18_align, premium_sma50_trend, premium_sma200_trend,
      premium_sma_alignment, premium_sma_choppiness,
      premium_sma_momentum (blended EQ factor)

    Safeguards: completed candles by default; never raises; never a hard gate.
    """
    out: Dict[str, Any] = {
        "premium_sma18_align": _SMA_NEUTRAL,
        "premium_sma50_trend": _SMA_NEUTRAL,
        "premium_sma200_trend": _SMA_NEUTRAL,
        "premium_sma_alignment": _SMA_NEUTRAL,
        "premium_sma_choppiness": _SMA_NEUTRAL,
        "premium_sma_momentum": _SMA_NEUTRAL,
        "ready": False,
        "tags": [],
    }
    try:
        vals = [float(x) for x in list(closes or []) if x is not None]
    except Exception:
        return out
    if use_completed_only and len(vals) >= 2:
        vals = vals[:-1]  # drop forming bar
    if len(vals) < 18:
        return out

    def _sma(period: int) -> Optional[float]:
        if len(vals) < period:
            return None
        window = vals[-period:]
        return sum(window) / float(period)

    def _sma_slope(period: int) -> Optional[float]:
        """Signed slope: current SMA vs SMA one bar earlier (needs period+1 closes)."""
        if len(vals) < period + 1:
            return None
        cur = sum(vals[-period:]) / float(period)
        prev = sum(vals[-(period + 1) : -1]) / float(period)
        return cur - prev

    def _align_factor(period: int) -> float:
        """Price above rising SMA → high; below falling → low; mixed → mid."""
        s = _sma(period)
        slope = _sma_slope(period)
        if s is None or s <= 0:
            return _SMA_NEUTRAL
        price = vals[-1]
        above = price >= s
        rising = True if slope is None else slope >= 0
        if above and rising:
            # How far above (capped) + slope bonus
            dist = _clamp01((price - s) / max(s * 0.08, 1e-9))
            return _clamp01(0.72 + 0.28 * dist)
        if (not above) and (not rising):
            dist = _clamp01((s - price) / max(s * 0.08, 1e-9))
            return _clamp01(0.28 - 0.20 * dist)
        # Mixed (above+falling or below+rising) — soft mid
        return 0.55 if above else 0.45

    sma18 = _align_factor(18)
    sma50 = _align_factor(50) if len(vals) >= 50 else _SMA_NEUTRAL
    sma200 = _align_factor(200) if len(vals) >= 200 else _SMA_NEUTRAL

    # Alignment across horizons that have enough bars (agreement of lean)
    leans: List[float] = []
    if len(vals) >= 18:
        leans.append(1.0 if sma18 >= 0.55 else 0.0)
    if len(vals) >= 50:
        leans.append(1.0 if sma50 >= 0.55 else 0.0)
    if len(vals) >= 200:
        leans.append(1.0 if sma200 >= 0.55 else 0.0)
    if len(leans) >= 2:
        agree = sum(1 for x in leans if x == leans[0]) / float(len(leans))
        alignment = _clamp01(0.35 + 0.65 * agree)
    else:
        alignment = _SMA_NEUTRAL

    # Choppiness: fraction of SMA18 crosses in last N completed bars (high → bad for quality)
    chop = _SMA_NEUTRAL
    if len(vals) >= 24:
        look = min(18, len(vals) - 18)
        crosses = 0
        for i in range(look):
            end = len(vals) - look + i + 1
            if end < 18:
                continue
            window = vals[end - 18 : end]
            s = sum(window) / 18.0
            prev_window = vals[end - 19 : end - 1] if end >= 19 else None
            if not prev_window or len(prev_window) < 18:
                continue
            ps = sum(prev_window) / 18.0
            px, ppx = vals[end - 1], vals[end - 2]
            if (ppx - ps) * (px - s) < 0:
                crosses += 1
        chop_raw = crosses / float(max(look, 1))  # 0 calm → 1 choppy
        # Store as quality-friendly: high value = calm (low chop); evaluate uses (1-chop) blend
        chop = _clamp01(1.0 - chop_raw)

    # Blended EQ factor: 18 moderate, 50 mild, 200 very mild; chop dampens
    momentum = (
        0.55 * sma18
        + 0.25 * sma50
        + 0.10 * sma200
        + 0.10 * alignment
    )
    momentum = _clamp01(momentum * (0.55 + 0.45 * chop))

    tags: List[str] = []
    s18 = _sma(18)
    slope18 = _sma_slope(18)
    if s18 is not None:
        if vals[-1] >= s18 and (slope18 is None or slope18 >= 0):
            tags.append("SMA18+")
        elif vals[-1] < s18 and slope18 is not None and slope18 < 0:
            tags.append("SMA18-")
        else:
            tags.append("SMA18~")
    if chop < 0.45 and len(vals) >= 24:
        tags.append("SMA_CHOP")

    out.update(
        {
            "premium_sma18_align": round(sma18, 4),
            "premium_sma50_trend": round(sma50, 4),
            "premium_sma200_trend": round(sma200, 4),
            "premium_sma_alignment": round(alignment, 4),
            "premium_sma_choppiness": round(chop, 4),  # high = calm
            "premium_sma_momentum": round(momentum, 4),
            "ready": True,
            "tags": tags,
        }
    )
    return out

DEFAULT_AUTO_CALIBRATE = {
    "auto_calibrate": False,
    "auto_calibrate_min_samples": 80,
    "auto_calibrate_clamps": {
        "reject_below_min": 50.0,
        "reject_below_max": 70.0,
        "caution_min": 55.0,
        "caution_max": 75.0,
    },
    # Percentile targets on recent EQ qualities → band edges (Principle Zero clamps)
    "percentile_targets": {
        "reject_below": 35,
        "caution": 50,
        "good": 70,
        "excellent": 90,
    },
}


def _clamp01(x: float) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, min(1.0, v))


def underlying_alignment_score(option_type: str, underlying_trend: Optional[str]) -> float:
    """Engine #1: CE↔bullish, PE↔bearish. Neutral / unknown → mid (no hard punish)."""
    leg = (option_type or "").upper()
    trend = (underlying_trend or "neutral").lower()
    if trend in ("", "neutral", "unknown", "none"):
        return 0.55
    if leg == "CE":
        if trend == "bullish":
            return 1.0
        if trend == "bearish":
            return 0.15
        return 0.55
    if leg == "PE":
        if trend == "bearish":
            return 1.0
        if trend == "bullish":
            return 0.15
        return 0.55
    return 0.55


def _ema_factor(details: List[str], price_momentum: float) -> float:
    d = " ".join(details or [])
    if "EMA_CROSS" in d:
        return 1.0
    if "EMA_TREND" in d:
        return 0.85
    if "EMA_RECOVER" in d:
        return 0.45
    # Fallback from blended momentum (EMA portion ~0–0.6 before VWAP)
    return _clamp01(price_momentum)


def _vwap_factor(details: List[str]) -> float:
    d = " ".join(details or [])
    if "VWAP+" in d:
        return 1.0
    return 0.25


def _percentile(sorted_vals: List[float], pct: float) -> float:
    """Linear percentile; pct in 0–100. Requires non-empty sorted ascending list."""
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    p = max(0.0, min(100.0, float(pct))) / 100.0
    idx = p * (len(sorted_vals) - 1)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(sorted_vals[lo])
    w = idx - lo
    return float(sorted_vals[lo]) * (1.0 - w) + float(sorted_vals[hi]) * w


def calibrate_bands(
    history: List[float],
    *,
    base_bands: Optional[Dict[str, Any]] = None,
    clamps: Optional[Dict[str, Any]] = None,
    min_samples: int = 80,
    percentile_targets: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, float]]:
    """
    Derive EQ band edges from recent quality distribution.

    Principle Zero: returns None (NO CHANGE) when samples < min_samples.
    Clamps keep reject/caution inside safe ranges so auto-calibrate cannot
    silently disable the soft gate.
    """
    samples = [float(x) for x in (history or []) if x is not None]
    if len(samples) < int(min_samples):
        return None

    bands = dict(DEFAULT_BANDS)
    if base_bands:
        bands.update({k: float(v) for k, v in base_bands.items() if k in DEFAULT_BANDS})

    targets = dict(DEFAULT_AUTO_CALIBRATE["percentile_targets"])
    if percentile_targets:
        targets.update({k: float(v) for k, v in percentile_targets.items() if k in targets})

    clamp_cfg = dict(DEFAULT_AUTO_CALIBRATE["auto_calibrate_clamps"])
    if clamps:
        clamp_cfg.update({k: float(v) for k, v in clamps.items() if k in clamp_cfg})

    ordered = sorted(samples)
    reject = _percentile(ordered, targets["reject_below"])
    caution = _percentile(ordered, targets["caution"])
    good = _percentile(ordered, targets["good"])
    excellent = _percentile(ordered, targets["excellent"])

    reject = max(float(clamp_cfg["reject_below_min"]), min(float(clamp_cfg["reject_below_max"]), reject))
    caution = max(float(clamp_cfg["caution_min"]), min(float(clamp_cfg["caution_max"]), caution))
    # Keep ordering: reject ≤ caution ≤ good ≤ excellent
    caution = max(caution, reject)
    good = max(good, caution + 1.0)
    excellent = max(excellent, good + 1.0)
    excellent = min(95.0, excellent)
    good = min(excellent - 1.0, good)

    return {
        "reject_below": round(reject, 1),
        "caution": round(caution, 1),
        "good": round(good, 1),
        "excellent": round(excellent, 1),
    }


class EQBandCalibrator:
    """Runtime EQ quality history → optional band auto-calibrate (clamped)."""

    def __init__(self, maxlen: int = 500):
        self._all: Deque[float] = deque(maxlen=maxlen)
        self._ce: Deque[float] = deque(maxlen=maxlen)
        self._pe: Deque[float] = deque(maxlen=maxlen)
        self._last_bands: Optional[Dict[str, float]] = None

    def record(self, quality: float, option_type: Optional[str] = None) -> None:
        try:
            q = float(quality)
        except (TypeError, ValueError):
            return
        self._all.append(q)
        leg = (option_type or "").upper()
        if leg == "CE":
            self._ce.append(q)
        elif leg == "PE":
            self._pe.append(q)

    def resolve_bands(self, config: Optional[Dict[str, Any]], option_type: Optional[str] = None) -> Dict[str, float]:
        """Return effective bands: calibrated when enabled+enough samples, else config/defaults."""
        cfg = dict(config or {})
        base = dict(DEFAULT_BANDS)
        base.update({k: float(v) for k, v in (cfg.get("bands") or {}).items() if k in DEFAULT_BANDS})

        if not cfg.get("auto_calibrate", False):
            return base

        min_samples = int(cfg.get("auto_calibrate_min_samples") or DEFAULT_AUTO_CALIBRATE["auto_calibrate_min_samples"])
        clamps = cfg.get("auto_calibrate_clamps") or DEFAULT_AUTO_CALIBRATE["auto_calibrate_clamps"]
        pct = (cfg.get("percentile_targets") or DEFAULT_AUTO_CALIBRATE["percentile_targets"])

        if cfg.get("separate_ce_pe_history"):
            leg = (option_type or "").upper()
            hist = list(self._ce if leg == "CE" else self._pe if leg == "PE" else self._all)
        else:
            hist = list(self._all)

        calibrated = calibrate_bands(
            hist,
            base_bands=base,
            clamps=clamps,
            min_samples=min_samples,
            percentile_targets=pct,
        )
        if calibrated is None:
            return base
        self._last_bands = calibrated
        return calibrated


def classify_band(quality: float, bands: Dict[str, Any]) -> str:
    excellent = float(bands.get("excellent", 80))
    good = float(bands.get("good", 70))
    caution = float(bands.get("caution", 60))
    reject_below = float(bands.get("reject_below", 60))
    if quality >= excellent:
        return "excellent"
    if quality >= good:
        return "good"
    if quality >= caution and quality >= reject_below:
        return "caution"
    return "reject"


def compute_confidence(
    *,
    underlying_trend: Optional[str],
    factors: Dict[str, float],
    details: List[str],
    engines: Dict[str, float],
    conf_cfg: Optional[Dict[str, Any]] = None,
) -> Tuple[float, Dict[str, Any]]:
    """
    Evidence completeness 0–1 from tags / known trend / channel presence — not factor strength.
    Quality can score high on momentum alone; confidence stays low without confirmation tags.
    """
    cfg = dict(DEFAULT_CONFIDENCE)
    if conf_cfg:
        cfg.update({k: conf_cfg[k] for k in conf_cfg if k in ("engine_agree_bonus", "engine_disagree_penalty")})
        if isinstance(conf_cfg.get("weights"), dict):
            w = dict(DEFAULT_CONFIDENCE["weights"])
            w.update({k: float(v) for k, v in conf_cfg["weights"].items() if k in w})
            cfg["weights"] = w
    w = cfg["weights"]
    agree_bonus = float(cfg.get("engine_agree_bonus", 0.08))
    disagree_pen = float(cfg.get("engine_disagree_penalty", 0.12))

    detail_s = " ".join(details or [])
    trend = (underlying_trend or "neutral").lower()
    pieces: Dict[str, float] = {}

    pieces["underlying_known"] = float(w["underlying_known"]) if trend in ("bullish", "bearish") else 0.0
    pieces["macd_tag"] = float(w.get("macd_tag", 0)) if "MACD+" in detail_s else 0.0
    pieces["ema_tag"] = (
        float(w.get("ema_tag", 0))
        if ("EMA_CROSS" in detail_s or "EMA_TREND" in detail_s or "EMA_RECOVER" in detail_s)
        else 0.0
    )
    pieces["vwap_tag"] = float(w.get("vwap_tag", 0)) if "VWAP+" in detail_s else 0.0
    pieces["sma_tag"] = (
        float(w.get("sma_tag", 0))
        if ("SMA18+" in detail_s or "SMA18~" in detail_s or "SMA18-" in detail_s)
        else 0.0
    )
    # Secondary channels: any non-zero reading = data arrived (not how strong)
    pieces["rsi_present"] = float(w.get("rsi_present", 0)) if float(factors.get("rsi") or 0) > 0 else 0.0
    pieces["volume_present"] = float(w.get("volume_present", 0)) if float(factors.get("volume_confirmation") or 0) > 0 else 0.0
    pieces["greeks_present"] = float(w.get("greeks_present", 0)) if float(factors.get("greeks_delta_quality") or 0) > 0 else 0.0
    pieces["oi_present"] = float(w.get("oi_present", 0)) if float(factors.get("oi_confirmation") or 0) > 0 else 0.0

    base = sum(pieces.values())

    und_e = float(engines.get("underlying") or 0.0)
    prem_e = float(engines.get("option_premium") or 0.0)
    agreement = 0.0
    if und_e >= 55 and prem_e >= 55:
        agreement = agree_bonus
    elif (und_e >= 70 and prem_e <= 40) or (prem_e >= 70 and und_e <= 40):
        agreement = -disagree_pen
    confidence = _clamp01(base + agreement)

    return confidence, {
        "pieces": {k: round(v, 3) for k, v in pieces.items()},
        "engine_agreement_adj": round(agreement, 3),
    }


def _iv_regime_factor(details: List[str], comps: Dict[str, float]) -> float:
    """IV expansion/contraction soft score from tags + volatility_edge component."""
    detail_s = " ".join(details or [])
    base = _clamp01(comps.get("volatility_edge", 0.0))
    if "IV=" in detail_s:
        return max(base, 0.85)
    if "IV~" in detail_s:
        return max(base, 0.65)
    if "IV_LOW" in detail_s:
        return max(base, 0.45)
    if "IV_HI" in detail_s:
        return min(base, 0.35) if base else 0.25
    return base


def _gamma_factor(details: List[str], comps: Dict[str, float]) -> float:
    """Gamma responsiveness from g= tags + greeks_edge."""
    detail_s = " ".join(details or [])
    base = _clamp01(comps.get("greeks_edge", 0.0))
    for tok in detail_s.replace("|", " ").split():
        if tok.startswith("g=") or tok.startswith("g~"):
            try:
                g = float(tok.split("=", 1)[-1].split("~")[-1])
                if g >= 0.003:
                    return max(base, 0.9)
                if g >= 0.001:
                    return max(base, 0.7)
                return max(base, 0.4)
            except Exception:
                break
    return base * 0.85


def evaluate_entry_quality(
    *,
    option_type: str,
    component_scores: Dict[str, float],
    score_details: Optional[List[str]] = None,
    underlying_trend: Optional[str] = None,
    config: Optional[Dict[str, Any]] = None,
    market_regime: Optional[str] = None,
    soft_quality_adj: float = 0.0,
) -> Dict[str, Any]:
    """
    Returns quality 0–100, confidence 0–1, band, per-factor breakdown, soft-gate hints.
    soft_quality_adj: soft nudge from IV surface / P(expansion) (clamped ±12).
    """
    cfg = dict(config or {})
    if not cfg.get("enabled", True):
        return {
            "enabled": False,
            "quality": 100.0,
            "confidence": 1.0,
            "band": "excellent",
            "engines": {},
            "factors": {},
            "reject": False,
            "threshold_boost": 0.0,
            "persistence_mult": 1.0,
            "label": "EQ=off",
            "confidence_meta": {},
            "market_regime": market_regime,
            "soft_quality_adj": 0.0,
        }

    weights = dict(DEFAULT_WEIGHTS)
    weights.update({k: float(v) for k, v in (cfg.get("weights") or {}).items() if k in DEFAULT_WEIGHTS})
    bands = dict(DEFAULT_BANDS)
    bands.update({k: float(v) for k, v in (cfg.get("bands") or {}).items() if k in DEFAULT_BANDS})
    caution_cfg = dict(DEFAULT_CAUTION)
    caution_cfg.update({k: float(v) for k, v in (cfg.get("caution") or {}).items() if k in DEFAULT_CAUTION})
    # Dynamic caution from closed outcomes (clamped; Principle Zero inside adaptor)
    try:
        from src.core.caution_adaptor import adapt_caution

        caution_cfg, _cmeta = adapt_caution(caution_cfg)
    except Exception:
        pass
    raw_conf = dict(cfg.get("confidence") or {})
    conf_cfg: Dict[str, Any] = {
        "min_for_full_trust": float(raw_conf.get("min_for_full_trust", DEFAULT_CONFIDENCE["min_for_full_trust"])),
        "reject_below": float(raw_conf.get("reject_below", DEFAULT_CONFIDENCE["reject_below"])),
        "engine_agree_bonus": float(raw_conf.get("engine_agree_bonus", DEFAULT_CONFIDENCE["engine_agree_bonus"])),
        "engine_disagree_penalty": float(
            raw_conf.get("engine_disagree_penalty", DEFAULT_CONFIDENCE["engine_disagree_penalty"])
        ),
        "weights": dict(DEFAULT_CONFIDENCE["weights"]),
    }
    if isinstance(raw_conf.get("weights"), dict):
        conf_cfg["weights"].update(
            {k: float(v) for k, v in raw_conf["weights"].items() if k in DEFAULT_CONFIDENCE["weights"]}
        )

    comps = component_scores or {}
    details = list(score_details or [])

    # Engine #1 — underlying
    und = underlying_alignment_score(option_type, underlying_trend)
    # Engine #2 — option premium (symmetric for CE/PE buys)
    macd = _clamp01(comps.get("macd_confirmation", 0.0))
    ema = _ema_factor(details, comps.get("price_momentum", 0.0))
    vwap = _vwap_factor(details)
    rsi = _clamp01(comps.get("rsi_confirmation", 0.0))
    vol = _clamp01(comps.get("volume_surge", 0.0))
    greeks = _clamp01(comps.get("greeks_edge", 0.0))
    oi = _clamp01(comps.get("oi_momentum", 0.0))
    iv_f = _iv_regime_factor(details, comps)
    gamma_f = _gamma_factor(details, comps)
    # Premium SMA: prefer precomputed factor; else neutral (never hard-fail)
    sma_f = comps.get("premium_sma_momentum", None)
    if sma_f is None:
        sma_f = _SMA_NEUTRAL
    else:
        sma_f = _clamp01(sma_f)

    factors = {
        "underlying_trend_alignment": und,
        "option_macd_momentum": macd,
        "ema_trend": ema,
        "vwap_confirmation": vwap,
        "rsi": rsi,
        "volume_confirmation": vol,
        "greeks_delta_quality": greeks,
        "oi_confirmation": oi,
        "iv_regime": iv_f,
        "gamma_responsiveness": gamma_f,
        "premium_sma_momentum": sma_f,
    }

    total_w = sum(weights.values()) or 100.0
    quality = 0.0
    for key, w in weights.items():
        quality += (w / total_w) * 100.0 * _clamp01(factors.get(key, 0.0))

    # Soft external adj (IV surface / P(premium expansion)) — never hard veto alone
    try:
        adj = max(-12.0, min(12.0, float(soft_quality_adj or 0.0)))
    except (TypeError, ValueError):
        adj = 0.0
    if adj:
        quality = max(0.0, min(100.0, quality + adj))

    engines = {
        "underlying": round(und * 100, 1),
        "option_premium": round(
            (
                weights.get("option_macd_momentum", 0) * macd
                + weights.get("ema_trend", 0) * ema
                + weights.get("vwap_confirmation", 0) * vwap
                + weights.get("rsi", 0) * rsi
                + weights.get("volume_confirmation", 0) * vol
                + weights.get("premium_sma_momentum", 0) * sma_f
            )
            / max(
                1e-9,
                (
                    weights.get("option_macd_momentum", 0)
                    + weights.get("ema_trend", 0)
                    + weights.get("vwap_confirmation", 0)
                    + weights.get("rsi", 0)
                    + weights.get("volume_confirmation", 0)
                    + weights.get("premium_sma_momentum", 0)
                ),
            )
            * 100,
            1,
        ),
    }

    confidence, conf_meta = compute_confidence(
        underlying_trend=underlying_trend,
        factors=factors,
        details=details,
        engines=engines,
        conf_cfg=conf_cfg,
    )

    band = classify_band(quality, bands)
    reject_below = float(bands.get("reject_below", 60))
    reject = quality < reject_below

    # Thin evidence: never treat as excellent; low confidence → caution or reject
    conf_reject = float(conf_cfg.get("reject_below", 0.30))
    conf_trust = float(conf_cfg.get("min_for_full_trust", 0.55))
    low_confidence = confidence < conf_trust
    if confidence < conf_reject:
        reject = True
        band = "reject"
    elif low_confidence and band in ("excellent", "good"):
        band = "caution"

    threshold_boost = 0.0
    persistence_mult = 1.0
    if (band == "caution" or low_confidence) and not reject:
        threshold_boost = float(caution_cfg.get("threshold_boost", 0.05))
        persistence_mult = float(caution_cfg.get("persistence_mult", 1.25))

    label = f"EQ={quality:.0f}:{band.upper()}:C{confidence:.2f}"
    # Shared regime stamp for EQ + threshold consumers
    regime = (market_regime or "").upper() or None
    if regime == "VOLATILE" and band in ("excellent", "good") and not reject:
        # Soft: volatile markets never get free pass at excellent without caution nudge
        if confidence < 0.7:
            band = "caution"
            threshold_boost = max(threshold_boost, float(caution_cfg.get("threshold_boost", 0.05)))
            persistence_mult = max(persistence_mult, float(caution_cfg.get("persistence_mult", 1.25)))
            label = f"EQ={quality:.0f}:{band.upper()}:C{confidence:.2f}"

    return {
        "enabled": True,
        "quality": round(quality, 1),
        "confidence": round(confidence, 3),
        "band": band,
        "engines": engines,
        "factors": {k: round(v, 3) for k, v in factors.items()},
        "weights_used": weights,
        "reject": reject,
        "low_confidence": low_confidence,
        "threshold_boost": threshold_boost,
        "persistence_mult": persistence_mult,
        "label": label,
        "confidence_meta": conf_meta,
        "market_regime": regime,
        "soft_quality_adj": round(adj, 2),
    }
