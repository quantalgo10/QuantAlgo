"""
Probability Intelligence → Quality (North Star pillar C).

Expected reward/risk and P(premium expansion) — soft modifiers only.
Principle Zero: thin samples → neutral (no change).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

_CACHE: Dict[str, Any] = {}
_CACHE_TS = 0.0
_LOCK = threading.Lock()
_TTL = 120


def _db_kwargs():
    import os

    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
        "connect_timeout": 5,
    }


def expected_reward_risk(
    *,
    days: int = 14,
    instrument: str = "",
    min_samples: int = 20,
) -> Dict[str, Any]:
    """Empirical E[R]/E[|loss|] from closed trades. Thin → neutral 1.0 ratio."""
    global _CACHE, _CACHE_TS
    key = f"rr:{days}:{instrument}"
    with _LOCK:
        if _CACHE.get("key") == key and (time.time() - _CACHE_TS) < _TTL:
            return dict(_CACHE.get("rr") or {})

    out: Dict[str, Any] = {
        "ok": False,
        "ratio": 1.0,
        "avg_win": 0.0,
        "avg_loss": 0.0,
        "n": 0,
        "reason": "default",
    }
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor

        cutoff = datetime.utcnow() - timedelta(days=max(1, days))
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            """
            SELECT symbol, pnl FROM trade
            WHERE COALESCE(entry_time, timestamp) >= %s AND pnl IS NOT NULL
            """,
            (cutoff,),
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception as e:
        out["reason"] = f"query_failed:{e}"
        return out

    inst = (instrument or "").upper().strip()
    if inst:
        rows = [r for r in rows if inst in str(r.get("symbol") or "").upper()]
    wins = [float(r["pnl"]) for r in rows if float(r.get("pnl") or 0) > 0]
    losses = [abs(float(r["pnl"])) for r in rows if float(r.get("pnl") or 0) < 0]
    n = len(wins) + len(losses)
    out["n"] = n
    if n < min_samples:
        out["reason"] = "insufficient_samples"
        with _LOCK:
            _CACHE = {"key": key, "rr": out}
            _CACHE_TS = time.time()
        return out

    avg_w = sum(wins) / len(wins) if wins else 0.0
    avg_l = sum(losses) / len(losses) if losses else 1.0
    ratio = (avg_w / avg_l) if avg_l > 0 else (2.0 if avg_w > 0 else 1.0)
    out.update(
        {
            "ok": True,
            "ratio": round(ratio, 3),
            "avg_win": round(avg_w, 2),
            "avg_loss": round(avg_l, 2),
            "reason": "ok",
        }
    )
    with _LOCK:
        _CACHE = {"key": key, "rr": out}
        _CACHE_TS = time.time()
    return out


def premium_expansion_probability(
    *,
    score_details: Optional[list] = None,
    component_scores: Optional[Dict[str, float]] = None,
    iv: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Soft P(premium expansion) from IV/vol/OI/MACD tags + components.
    """
    details = " ".join(score_details or [])
    comps = component_scores or {}
    p = 0.45
    tags = []
    if "MACD+" in details:
        p += 0.12
        tags.append("MACD+")
    if "VWAP+" in details:
        p += 0.08
        tags.append("VWAP+")
    if "VOL+" in details or "VOL_" in details or "VOL~" in details:
        p += 0.10
        tags.append("VOL")
    if "OI+" in details:
        p += 0.08
        tags.append("OI+")
    if "IV=" in details or "IV~" in details:
        p += 0.05
        tags.append("IV_OK")
    if "IV_HI" in details:
        p -= 0.12
        tags.append("IV_HI")
    vol_edge = float(comps.get("volatility_edge") or 0)
    macd = float(comps.get("macd_confirmation") or 0)
    p += 0.10 * vol_edge + 0.08 * macd
    if iv is not None:
        try:
            ivf = float(iv)
            # Prefer mid IV for premium room
            if 0.12 <= ivf <= 0.45:
                p += 0.06
            elif ivf > 0.60:
                p -= 0.10
        except Exception:
            pass
    p = max(0.05, min(0.95, p))
    return {
        "probability": round(p, 3),
        "label": f"P_EXP={p:.0%}",
        "tags": tags,
    }


def soft_quality_modifiers(
    *,
    instrument: str = "",
    score_details: Optional[list] = None,
    component_scores: Optional[Dict[str, float]] = None,
    iv: Optional[float] = None,
) -> Tuple[float, float, Dict[str, Any]]:
    """
    Returns (threshold_boost, eq_quality_adj, meta).
    Poor R:R → raise threshold; strong P(expansion) → small quality nudge.
    """
    rr = expected_reward_risk(instrument=instrument)
    exp = premium_expansion_probability(
        score_details=score_details,
        component_scores=component_scores,
        iv=iv,
    )
    boost = 0.0
    q_adj = 0.0
    if rr.get("ok") and rr.get("ratio", 1) < 0.8:
        boost = min(0.04, round((0.8 - float(rr["ratio"])) * 0.05, 4))
    if exp["probability"] >= 0.65:
        q_adj = 3.0
    elif exp["probability"] <= 0.35:
        q_adj = -4.0
        boost = max(boost, 0.02)
    meta = {"reward_risk": rr, "premium_expansion": exp, "threshold_boost": boost, "quality_adj": q_adj}
    return boost, q_adj, meta
