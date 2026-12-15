"""
IV / GEX surface soft signals (North Star pillar B).

Soft only — never hard-blocks. Thin/missing data → neutral.
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Tuple


def iv_surface_soft(
    *,
    iv: Optional[float] = None,
    atm_iv: Optional[float] = None,
    skew: Optional[float] = None,
    gamma_exposure: Optional[float] = None,
    caution_mode: bool = False,
) -> Dict[str, Any]:
    """
    Soft IV surface: relative IV, mild skew, gamma context.
    Returns score in [-1, 1], tags, and optional EQ quality nudge.
    """
    tags = []
    score = 0.0
    q_adj = 0.0

    iv_use = iv if iv is not None else atm_iv
    if iv_use is not None:
        try:
            ivf = float(iv_use)
            if ivf < 0.10:
                score -= 0.3
                tags.append("IV_LO")
                q_adj -= 2.0
            elif ivf > 0.55:
                score -= 0.4
                tags.append("IV_HI")
                q_adj -= 5.0
            elif 0.15 <= ivf <= 0.40:
                score += 0.25
                tags.append("IV_MID")
                q_adj += 2.0
            else:
                tags.append(f"IV={ivf:.0%}")
        except Exception:
            tags.append("IV?")

    if skew is not None:
        try:
            sk = float(skew)
            # Mild put skew can support CE fades / PE bids — soft only
            if sk > 0.08:
                score += 0.15
                tags.append("SKEW+")
            elif sk < -0.08:
                score -= 0.1
                tags.append("SKEW-")
        except Exception:
            pass

    if gamma_exposure is not None:
        try:
            gex = float(gamma_exposure)
            # Positive GEX → mean-revert soft caution; negative → trend-friendlier
            if gex > 0:
                score -= 0.1
                tags.append("GEX+")
                if caution_mode:
                    q_adj -= 2.0
            elif gex < 0:
                score += 0.15
                tags.append("GEX-")
                q_adj += 1.5
        except Exception:
            pass

    score = max(-1.0, min(1.0, score))
    return {
        "score": round(score, 3),
        "quality_adj": round(q_adj, 1),
        "tags": tags,
        "label": (" ".join(tags) if tags else "IV_SURFACE~"),
    }


def fuse_iv_into_reasons(
    reason: str,
    surface: Optional[Dict[str, Any]],
) -> str:
    if not surface or not surface.get("tags"):
        return reason or ""
    label = surface.get("label") or ""
    if not label or label in (reason or ""):
        return reason or ""
    base = (reason or "").strip()
    return f"{base} | {label}".strip(" |") if base else label


def soft_threshold_from_surface(surface: Optional[Dict[str, Any]]) -> float:
    """Small threshold raise when IV hostile."""
    if not surface:
        return 0.0
    tags = set(surface.get("tags") or [])
    if "IV_HI" in tags:
        return 0.03
    if "IV_LO" in tags:
        return 0.015
    return 0.0
