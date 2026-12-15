"""
Caution adapts from closed outcomes (clamped) — North Star dynamic automation.

Never widens size or disables SL. Thin samples → no change (Principle Zero).
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, Tuple

logger = logging.getLogger(__name__)

_CACHE: Dict[str, Any] = {}
_CACHE_TS = 0.0
_LOCK = threading.Lock()
_TTL = 180

DEFAULT_CAUTION = {
    "threshold_boost": 0.05,
    "persistence_mult": 1.25,
}

CLAMPS = {
    "threshold_boost_min": 0.02,
    "threshold_boost_max": 0.10,
    "persistence_mult_min": 1.0,
    "persistence_mult_max": 1.6,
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


def adapt_caution(
    base: Dict[str, Any] | None = None,
    *,
    days: int = 14,
    min_samples: int = 25,
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """
    If recent win-rate of caution-band entries is poor → raise boost/persistence (clamped).
    """
    global _CACHE, _CACHE_TS
    caution = dict(DEFAULT_CAUTION)
    if base:
        caution.update({k: float(v) for k, v in base.items() if k in DEFAULT_CAUTION})

    with _LOCK:
        if _CACHE and (time.time() - _CACHE_TS) < _TTL:
            return dict(_CACHE.get("caution") or caution), dict(_CACHE.get("meta") or {})

    meta: Dict[str, Any] = {"adapted": False, "reason": "default"}
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor

        cutoff = datetime.utcnow() - timedelta(days=max(1, days))
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            """
            SELECT exit_reason, pnl, entry_quality_band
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
        meta["reason"] = f"query_failed:{e}"
        return caution, meta

    # Prefer caution-band outcomes; else all
    caution_rows = [r for r in rows if str(r.get("entry_quality_band") or "").lower() == "caution"]
    use = caution_rows if len(caution_rows) >= min_samples else rows
    if len(use) < min_samples:
        meta.update({"reason": "insufficient_samples", "n": len(use), "min": min_samples})
        with _LOCK:
            _CACHE = {"caution": caution, "meta": meta}
            _CACHE_TS = time.time()
        return caution, meta

    wins = sum(1 for r in use if float(r.get("pnl") or 0) > 0)
    wr = wins / len(use)
    meta.update({"n": len(use), "win_rate": round(wr, 3), "wins": wins})

    boost = float(caution["threshold_boost"])
    pmult = float(caution["persistence_mult"])
    if wr < 0.25:
        boost = min(CLAMPS["threshold_boost_max"], boost + 0.03)
        pmult = min(CLAMPS["persistence_mult_max"], pmult + 0.15)
        meta["adapted"] = True
        meta["reason"] = "low_win_rate_tighten"
    elif wr > 0.45:
        boost = max(CLAMPS["threshold_boost_min"], boost - 0.01)
        pmult = max(CLAMPS["persistence_mult_min"], pmult - 0.05)
        meta["adapted"] = True
        meta["reason"] = "healthy_win_rate_ease"
    else:
        meta["reason"] = "win_rate_in_band_no_change"

    caution["threshold_boost"] = round(
        max(CLAMPS["threshold_boost_min"], min(CLAMPS["threshold_boost_max"], boost)), 4
    )
    caution["persistence_mult"] = round(
        max(CLAMPS["persistence_mult_min"], min(CLAMPS["persistence_mult_max"], pmult)), 4
    )
    with _LOCK:
        _CACHE = {"caution": caution, "meta": meta}
        _CACHE_TS = time.time()
    return caution, meta
