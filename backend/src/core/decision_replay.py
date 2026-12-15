"""
Decision replay from trade lineage (North Star long-term).

Rebuilds a readable decision packet from Postgres `trade` row stamps.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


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


def replay_trade(order_id: Optional[str] = None, trade_id: Optional[int] = None) -> Dict[str, Any]:
    """Return lineage packet for one closed trade."""
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
    except Exception as e:
        return {"success": False, "error": str(e)}

    if not order_id and not trade_id:
        return {"success": False, "error": "order_id or trade_id required"}

    try:
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor(cursor_factory=RealDictCursor)
        if trade_id:
            cur.execute("SELECT * FROM trade WHERE id = %s", (int(trade_id),))
        else:
            cur.execute("SELECT * FROM trade WHERE order_id = %s", (str(order_id),))
        row = cur.fetchone()
        cur.close()
        conn.close()
    except Exception as e:
        return {"success": False, "error": str(e)}

    if not row:
        return {"success": False, "error": "trade not found"}

    snap = row.get("signal_snapshot") or {}
    return {
        "success": True,
        "trade_id": row.get("id"),
        "order_id": row.get("order_id"),
        "symbol": row.get("symbol"),
        "pnl": float(row.get("pnl") or 0),
        "exit_reason": row.get("exit_reason"),
        "lineage": {
            "config_version": row.get("config_version"),
            "entry_quality_score": row.get("entry_quality_score"),
            "entry_quality_band": row.get("entry_quality_band"),
            "entry_quality_confidence": row.get("entry_quality_confidence"),
            "market_regime": row.get("market_regime"),
            "quality_components": row.get("quality_components"),
            "decision_versions": row.get("decision_versions"),
        },
        "timeline": {
            "entry_time": str(row.get("entry_time") or ""),
            "exit_time": str(row.get("timestamp") or ""),
            "entry_price": float(row.get("entry_price") or 0),
            "exit_price": float(row.get("exit_price") or 0),
        },
        "snapshot_keys": list(snap.keys()) if isinstance(snap, dict) else [],
        "replay": {
            "signal": (snap.get("signal") if isinstance(snap, dict) else None),
            "scores": (snap.get("scores") if isinstance(snap, dict) else None),
            "adaptive": (snap.get("adaptive") if isinstance(snap, dict) else None),
            "market": (snap.get("market") if isinstance(snap, dict) else None),
            "reason": (snap.get("reason") if isinstance(snap, dict) else None),
        },
    }


def list_recent_for_replay(limit: int = 20) -> List[Dict[str, Any]]:
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor

        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor(cursor_factory=RealDictCursor)
        cur.execute(
            """
            SELECT id, order_id, symbol, pnl, exit_reason, entry_quality_band,
                   market_regime, config_version, entry_time, timestamp
            FROM trade
            WHERE exit_reason IS NOT NULL
            ORDER BY COALESCE(entry_time, timestamp) DESC
            LIMIT %s
            """,
            (max(1, min(100, int(limit))),),
        )
        rows = [dict(r) for r in cur.fetchall()]
        cur.close()
        conn.close()
        for r in rows:
            for k in ("entry_time", "timestamp"):
                if r.get(k) is not None:
                    r[k] = str(r[k])
            if r.get("pnl") is not None:
                r["pnl"] = float(r["pnl"])
        return rows
    except Exception as e:
        logger.warning(f"list_recent_for_replay failed: {e}")
        return []
