"""
Ensure Postgres `trade` table exists and support sync inserts.

VPS catch: Trade Analytics queries `trade`, but table was never created
(async PG pool init often fails / lags; inserts then no-op). Paper fills
show on Paper Trade UI from memory while Analytics stays empty.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_TABLE_READY = False

CREATE_TRADE_SQL = """
CREATE TABLE IF NOT EXISTS trade (
    id SERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    symbol VARCHAR(100) NOT NULL,
    contract_type VARCHAR(10),
    action VARCHAR(10) NOT NULL,
    quantity INTEGER NOT NULL,
    price NUMERIC(12, 4) NOT NULL,
    order_id VARCHAR(100) UNIQUE,
    strategy_id VARCHAR(50),
    pnl NUMERIC(12, 2) DEFAULT 0,
    signal_snapshot JSONB,
    entry_price NUMERIC(12, 4),
    exit_price NUMERIC(12, 4),
    exit_reason VARCHAR(50),
    entry_time TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_trade_ts ON trade(timestamp);
CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade(symbol);
"""

ALTER_TRADE_SQL = """
ALTER TABLE trade ADD COLUMN IF NOT EXISTS contract_type VARCHAR(10);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS strategy_id VARCHAR(50);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS pnl NUMERIC(12, 2) DEFAULT 0;
ALTER TABLE trade ADD COLUMN IF NOT EXISTS signal_snapshot JSONB;
ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_price NUMERIC(12, 4);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS exit_price NUMERIC(12, 4);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(50);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_time TIMESTAMPTZ;
ALTER TABLE trade ADD COLUMN IF NOT EXISTS config_version INTEGER;
ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_quality_score NUMERIC(8, 2);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_quality_band VARCHAR(20);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_quality_confidence NUMERIC(6, 3);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS market_regime VARCHAR(32);
ALTER TABLE trade ADD COLUMN IF NOT EXISTS quality_components JSONB;
ALTER TABLE trade ADD COLUMN IF NOT EXISTS decision_versions JSONB;
"""


def _db_kwargs() -> Dict[str, Any]:
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
        "connect_timeout": 5,
    }


def ensure_trade_table() -> bool:
    global _TABLE_READY
    if _TABLE_READY:
        return True
    try:
        import psycopg2
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor()
        cur.execute(CREATE_TRADE_SQL)
        cur.execute(ALTER_TRADE_SQL)
        conn.commit()
        cur.close()
        conn.close()
        _TABLE_READY = True
        logger.info("✅ trade table verified/created")
        return True
    except Exception as e:
        logger.warning(f"ensure_trade_table failed: {e}")
        return False


def insert_trade_sync(trade_data: Dict[str, Any]) -> bool:
    """Insert a completed trade row via psycopg2 (works without async pool)."""
    if not ensure_trade_table():
        return False
    try:
        import psycopg2
        from psycopg2.extras import Json

        data = dict(trade_data)
        ts = data.get("timestamp") or datetime.utcnow()
        if isinstance(ts, str):
            try:
                ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except Exception:
                ts = datetime.utcnow()

        snapshot = data.get("signal_snapshot")
        if snapshot is not None and not isinstance(snapshot, (dict, list)):
            try:
                snapshot = json.loads(snapshot)
            except Exception:
                snapshot = None

        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor()
        entry_ts = data.get("entry_time")
        if isinstance(entry_ts, str):
            try:
                entry_ts = datetime.fromisoformat(entry_ts.replace("Z", "+00:00"))
            except Exception:
                entry_ts = None

        # Lineage stamps (EQ / config / regime) — extract from snapshot when not explicit
        eq_score = data.get("entry_quality_score")
        eq_band = data.get("entry_quality_band")
        eq_conf = data.get("entry_quality_confidence")
        regime = data.get("market_regime")
        q_comps = data.get("quality_components")
        versions = data.get("decision_versions")
        config_version = data.get("config_version")
        if isinstance(snapshot, dict):
            scores = snapshot.get("scores") or {}
            adaptive = snapshot.get("adaptive") or {}
            eq_obj = adaptive.get("entry_quality") if isinstance(adaptive.get("entry_quality"), dict) else None
            if eq_score is None:
                eq_score = scores.get("entry_quality") or (eq_obj or {}).get("quality")
            if eq_band is None:
                eq_band = scores.get("entry_quality_band") or (eq_obj or {}).get("band")
            if eq_conf is None:
                eq_conf = scores.get("entry_quality_confidence") or (eq_obj or {}).get("confidence")
            if q_comps is None and eq_obj:
                q_comps = {
                    "factors": eq_obj.get("factors"),
                    "engines": eq_obj.get("engines"),
                    "confidence_meta": eq_obj.get("confidence_meta"),
                }
            if regime is None:
                regime = (
                    snapshot.get("market_regime")
                    or (snapshot.get("market") or {}).get("regime")
                    or scores.get("regime")
                )
            if versions is None:
                versions = snapshot.get("decision_versions") or {
                    "strategy": snapshot.get("strategy_version") or "HighWinRate",
                    "quality": "entry_quality_v1",
                    "execution": "signal_executor_v1",
                }

        cur.execute(
            """
            INSERT INTO trade (
                timestamp, symbol, contract_type, action, quantity, price,
                order_id, strategy_id, pnl, signal_snapshot, entry_price,
                exit_price, exit_reason, entry_time,
                config_version, entry_quality_score, entry_quality_band,
                entry_quality_confidence, market_regime, quality_components,
                decision_versions
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (order_id) DO NOTHING
            """,
            (
                ts,
                data.get("symbol"),
                data.get("contract_type"),
                data.get("action") or "SELL",
                int(data.get("quantity") or 0),
                float(data.get("price") or data.get("exit_price") or 0),
                data.get("order_id"),
                data.get("strategy_id") or "paper_trade",
                float(data.get("pnl") or 0),
                Json(snapshot) if snapshot is not None else None,
                data.get("entry_price"),
                data.get("exit_price"),
                data.get("exit_reason"),
                entry_ts,
                config_version,
                eq_score,
                eq_band,
                eq_conf,
                regime,
                Json(q_comps) if q_comps is not None else None,
                Json(versions) if versions is not None else None,
            ),
        )
        conn.commit()
        cur.close()
        conn.close()
        return True
    except Exception as e:
        logger.error(f"insert_trade_sync failed: {e}")
        return False


def fetch_trades_since(cutoff: datetime) -> List[Dict[str, Any]]:
    """Rows for Trade Analytics (completed trades with pnl)."""
    if not ensure_trade_table():
        return []
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor

        conn = psycopg2.connect(**_db_kwargs())
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT
                    id,
                    symbol,
                    -- Round-trip rows are logged on exit (action=SELL). Analytics Side =
                    -- position direction (BUY-only CE/PE), not the closing fill.
                    'BUY' AS side,
                    quantity,
                    entry_price,
                    exit_price,
                    COALESCE(pnl, 0) AS pnl,
                    COALESCE(entry_time, timestamp) AS entry_time,
                    timestamp AS exit_time,
                    exit_reason,
                    strategy_id AS strategy,
                    'NFO' AS exchange,
                    config_version,
                    entry_quality_score,
                    entry_quality_band,
                    entry_quality_confidence,
                    market_regime
                FROM trade
                WHERE timestamp >= %s
                  AND pnl IS NOT NULL
                  AND pnl != 0
                ORDER BY timestamp DESC
                """,
                (cutoff,),
            )
            rows = [dict(r) for r in cur.fetchall()]
        conn.close()
        return rows
    except Exception as e:
        logger.error(f"fetch_trades_since failed: {e}")
        return []
