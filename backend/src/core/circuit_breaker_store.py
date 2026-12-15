"""
Persisted circuit breaker settings (app_config.circuit_breaker_settings).
Shared by admin API and GlobalTradingManager.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict

logger = logging.getLogger(__name__)


def circuit_breaker_defaults() -> Dict[str, Any]:
    return {
        'threshold': int(os.getenv('CIRCUIT_BREAKER_LOSSES', '3')),
        'window_seconds': int(os.getenv('CIRCUIT_BREAKER_WINDOW_SECONDS', '300')),
        'cooldown_seconds': int(os.getenv('CIRCUIT_BREAKER_COOLDOWN_SECONDS', '600')),
    }


def load_circuit_breaker_settings() -> Dict[str, Any]:
    """Load circuit_breaker_settings from app_config; fall back to env defaults."""
    defaults = circuit_breaker_defaults()
    try:
        import psycopg2
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", "localhost"),
            port=int(os.getenv("DB_PORT", "5432")),
            user=os.getenv("DB_USER", "postgres"),
            password=os.getenv("DB_PASSWORD", "postgres"),
            dbname=os.getenv("DB_NAME", "quantalgo_db"),
            connect_timeout=3,
        )
        cur = conn.cursor()
        cur.execute("SELECT value FROM app_config WHERE key = 'circuit_breaker_settings'")
        row = cur.fetchone()
        cur.close()
        conn.close()
        if row and row[0]:
            stored = row[0] if isinstance(row[0], dict) else json.loads(row[0])
            for key in ('threshold', 'window_seconds', 'cooldown_seconds'):
                if key in stored and stored[key] is not None:
                    defaults[key] = int(stored[key])
    except Exception as e:
        logger.warning(f"Could not load circuit_breaker_settings from DB: {e}")
    return defaults


def save_circuit_breaker_settings(settings: Dict[str, Any], updated_by: str = 'api') -> None:
    import psycopg2
    from psycopg2.extras import Json
    payload = {
        'threshold': int(settings.get('threshold', 3)),
        'window_seconds': int(settings.get('window_seconds', 300)),
        'cooldown_seconds': int(settings.get('cooldown_seconds', 600)),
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
        (
            'circuit_breaker_settings',
            Json(payload),
            'Circuit breaker thresholds',
            updated_by,
        ),
    )
    conn.commit()
    cur.close()
    conn.close()
