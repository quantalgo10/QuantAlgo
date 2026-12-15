"""
Persisted risk settings (app_config.risk_settings).
Shared by admin API and LiveTradingEngine to avoid circular imports.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict

logger = logging.getLogger(__name__)


def risk_defaults() -> Dict[str, Any]:
    return {
        'max_trades_per_day': int(os.getenv('MAX_TRADES_PER_DAY', '50')),
        'daily_loss_limit': float(os.getenv('DAILY_LOSS_LIMIT', '25000')),
        'daily_profit_target': float(os.getenv('DAILY_PROFIT_TARGET', '50000')),
        'max_risk_per_trade': float(os.getenv('MAX_RISK_PER_TRADE', '0.02')),
        'min_order_gap_seconds': int(os.getenv('MIN_ORDER_GAP_SECONDS', '5')),
    }


def load_risk_settings() -> Dict[str, Any]:
    """Load risk_settings JSONB from app_config; fall back to env defaults."""
    defaults = risk_defaults()
    try:
        import psycopg2
        from src.core.app_config_store import ensure_app_config_table
        ensure_app_config_table()
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "5432")),
            user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASSWORD", "postgres"),
            dbname=os.getenv("DB_NAME", "quantalgo_db"),
            connect_timeout=3,
        )
        cur = conn.cursor()
        cur.execute("SELECT value FROM app_config WHERE key = 'risk_settings'")
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row and row[0]:
            stored = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            int_keys = ('max_trades_per_day', 'min_order_gap_seconds')
            float_keys = ('daily_loss_limit', 'daily_profit_target', 'max_risk_per_trade')
            for key in int_keys:
                if key in stored and stored[key] is not None:
                    defaults[key] = int(stored[key])
            for key in float_keys:
                if key in stored and stored[key] is not None:
                    defaults[key] = float(stored[key])
    except Exception as e:
        logger.warning(f"Could not load risk_settings from DB: {e}")
    return defaults


def save_risk_settings(settings: Dict[str, Any], updated_by: str = 'api') -> None:
    import psycopg2
    from psycopg2.extras import Json
    from src.core.app_config_store import ensure_app_config_table
    ensure_app_config_table()
    payload = {
        'max_trades_per_day': int(settings.get('max_trades_per_day', 50)),
        'daily_loss_limit': float(settings.get('daily_loss_limit', 25000)),
        'daily_profit_target': float(settings.get('daily_profit_target', 50000)),
        'max_risk_per_trade': float(settings.get('max_risk_per_trade', 0.02)),
        'min_order_gap_seconds': int(settings.get('min_order_gap_seconds', 5)),
    }
    conn = psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", "postgres"),
        dbname=os.getenv("DB_NAME", "quantalgo_db"),
    )
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO app_config (key, value, description, updated_by)
           VALUES (%s, %s, %s, %s)
           ON CONFLICT (key) DO UPDATE
           SET value = EXCLUDED.value, updated_at = NOW(), updated_by = EXCLUDED.updated_by""",
        ('risk_settings', Json(payload), 'Risk management limits', updated_by),
    )
    conn.commit()
    cur.close()
    conn.close()
