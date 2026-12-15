"""
app_config persistence (strategy_settings, etc.).

VPS catch: alembic 004 may not have been applied → Settings UI shows defaults ON
while Signal Analysis reads empty DB and paints filters disabled.
This module ensures the table exists and seeds strategy_settings once.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

_TABLE_READY = False

DEFAULT_STRATEGY_SETTINGS: Dict[str, Any] = {
    "signal_threshold": 0.40,
    "min_persistence": 8,
    "warmup_time": 30,
    "ema5_period": 5,
    "ema21_period": 21,
    "confirmation_required": True,
    "trend_alignment": True,
    "use_greeks": True,
    "profit_bias_enabled": False,
    "min_confirmations": 2,
}


def _db_kwargs() -> Dict[str, Any]:
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
        "connect_timeout": 5,
    }


def ensure_app_config_table(conn=None) -> bool:
    """Create app_config if missing. Safe to call repeatedly."""
    global _TABLE_READY
    if _TABLE_READY and conn is None:
        return True
    own = conn is None
    try:
        import psycopg2
        if own:
            conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS app_config (
                id SERIAL PRIMARY KEY,
                key VARCHAR(100) UNIQUE NOT NULL,
                value JSONB NOT NULL,
                description VARCHAR(255),
                updated_by VARCHAR(100),
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            "CREATE INDEX IF NOT EXISTS idx_app_config_key ON app_config (key)"
        )
        if own:
            conn.commit()
        cur.close()
        if own:
            conn.close()
        _TABLE_READY = True
        return True
    except Exception as e:
        logger.warning(f"ensure_app_config_table failed: {e}")
        if own and conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        return False


def _as_dict(value) -> Dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        return json.loads(value)
    return dict(value)


def load_strategy_settings(seed_if_missing: bool = True) -> Dict[str, Any]:
    """
    Load strategy_settings from app_config.
    Ensures table exists; seeds defaults when row missing (Settings ↔ Signal Analysis parity).
    """
    settings = dict(DEFAULT_STRATEGY_SETTINGS)
    try:
        import psycopg2
        from psycopg2.extras import Json

        if not ensure_app_config_table():
            return settings

        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor()
        cur.execute("SELECT value FROM app_config WHERE key = %s", ("strategy_settings",))
        row = cur.fetchone()
        if row and row[0]:
            stored = _as_dict(row[0])
            settings.update(stored)
        elif seed_if_missing:
            cur.execute(
                """
                INSERT INTO app_config (key, value, description, updated_by)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (key) DO NOTHING
                """,
                (
                    "strategy_settings",
                    Json(settings),
                    "Strategy configuration: thresholds, filters, EMA settings",
                    "bootstrap",
                ),
            )
            conn.commit()
            logger.info("✅ Seeded app_config.strategy_settings defaults")
        # Older rows may lack profit_bias_enabled
        if "profit_bias_enabled" not in settings:
            settings["profit_bias_enabled"] = False
        cur.close()
        conn.close()
    except Exception as e:
        logger.warning(f"load_strategy_settings failed: {e}")
    return settings


def save_strategy_settings(
    updates: Dict[str, Any],
    updated_by: str = "api",
    merge: bool = True,
) -> Dict[str, Any]:
    """Merge/update strategy_settings and persist. Returns full settings dict."""
    import psycopg2
    from psycopg2.extras import Json

    if not ensure_app_config_table():
        raise RuntimeError("app_config table unavailable")

    conn = psycopg2.connect(**_db_kwargs())
    cur = conn.cursor()
    cur.execute("SELECT value FROM app_config WHERE key = %s", ("strategy_settings",))
    row = cur.fetchone()
    if merge and row and row[0]:
        settings = _as_dict(row[0])
    else:
        settings = dict(DEFAULT_STRATEGY_SETTINGS)
    settings.update({k: v for k, v in updates.items() if v is not None})
    cur.execute(
        """
        INSERT INTO app_config (key, value, description, updated_by)
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (key) DO UPDATE
        SET value = EXCLUDED.value,
            updated_at = NOW(),
            updated_by = EXCLUDED.updated_by
        """,
        (
            "strategy_settings",
            Json(settings),
            "Strategy configuration: thresholds, filters, EMA settings",
            updated_by,
        ),
    )
    conn.commit()
    cur.close()
    conn.close()
    return settings


def get_db_connection():
    """Legacy helper — prefer load/save helpers above."""
    import psycopg2
    ensure_app_config_table()
    return psycopg2.connect(**_db_kwargs())
