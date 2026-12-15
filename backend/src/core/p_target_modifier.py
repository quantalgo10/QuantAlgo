"""
Live P(target before SL) soft modifier (North Star pillar C).

Principle Zero: thin samples → NO CHANGE (boost=0).
Never disables SL; only soft-raises entry threshold when empirical hit-rate is weak.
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
_TTL = 120  # seconds

TARGET_REASONS = {
    "TARGET",
    "TARGET_HIT",
    "target_hit",
    "PARTIAL_TARGET",
    "TAKE_PROFIT",
}
SL_REASONS = {
    "STOP_LOSS",
    "TRAILING_SL",
    "stop_loss",
    "trailing_sl",
    "SL",
}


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


def compute_p_target(days: int = 14, instrument: str = "") -> Dict[str, Any]:
    """Empirical P(target|decided) from closed trades."""
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except Exception as e:
        return {"ok": False, "error": str(e), "p": None, "n": 0}

    cutoff = datetime.utcnow() - timedelta(days=max(1, days))
    try:
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            """
            SELECT symbol, exit_reason, entry_quality_band
            FROM trade
            WHERE COALESCE(entry_time, timestamp) >= %s
              AND exit_reason IS NOT NULL
            """,
            (cutoff,),
        )
        rows = cur.fetchall()
        cur.close()
        conn.close()
    except Exception as e:
        logger.debug(f"p_target query failed: {e}")
        return {"ok": False, "error": str(e), "p": None, "n": 0}

    inst = (instrument or "").upper().strip()
    if inst:
        rows = [r for r in rows if inst in str(r.get("symbol") or "").upper()]

    target = sl = 0
    for r in rows:
        reason = str(r.get("exit_reason") or "")
        if reason in TARGET_REASONS:
            target += 1
        elif reason in SL_REASONS:
            sl += 1
    decided = target + sl
    p = (target / decided) if decided else None
    return {
        "ok": True,
        "p": p,
        "n": decided,
        "target": target,
        "sl": sl,
        "total_rows": len(rows),
        "days": days,
        "instrument": inst or "ALL",
    }


def soft_threshold_boost(
    *,
    days: int = 14,
    instrument: str = "",
    min_samples: int = 30,
    weak_below: float = 0.25,
    max_boost: float = 0.05,
) -> Tuple[float, Dict[str, Any]]:
    """
    If P(target) is weak and samples enough → soft raise threshold (clamped).
    Thin evidence → 0.0 boost.
    """
    global _CACHE, _CACHE_TS
    key = f"{days}:{instrument}:{min_samples}"
    with _LOCK:
        if _CACHE.get("key") == key and (time.time() - _CACHE_TS) < _TTL:
            meta = _CACHE.get("meta") or {}
            return float(_CACHE.get("boost") or 0.0), meta

    stats = compute_p_target(days=days, instrument=instrument)
    boost = 0.0
    meta = dict(stats)
    meta["min_samples"] = min_samples
    meta["weak_below"] = weak_below
    if not stats.get("ok"):
        meta["reason"] = "query_failed"
    elif int(stats.get("n") or 0) < min_samples:
        meta["reason"] = "insufficient_samples"
    elif stats.get("p") is None:
        meta["reason"] = "no_decided_exits"
    elif float(stats["p"]) >= weak_below:
        meta["reason"] = "p_ok_no_boost"
    else:
        # Scale boost: lower P → higher boost, capped
        deficit = max(0.0, weak_below - float(stats["p"]))
        boost = min(max_boost, round(deficit * 0.2, 4))
        meta["reason"] = "weak_p_soft_boost"

    meta["boost"] = boost
    with _LOCK:
        _CACHE = {"key": key, "boost": boost, "meta": meta}
        _CACHE_TS = time.time()
    return boost, meta
