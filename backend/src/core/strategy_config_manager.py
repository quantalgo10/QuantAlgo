"""
Strategy Config Manager - PostgreSQL as Single Source of Truth

Handles:
- Loading config from PostgreSQL (with JSON fallback for fresh install)
- Saving config changes with history tracking
- Rollback to previous versions
- Telegram notifications on changes
- Cache for performance

Usage:
    from src.core.strategy_config_manager import config_manager
    
    # Get entire config (like old JSON)
    config = config_manager.get_full_config()
    
    # Get specific category
    thresholds = config_manager.get_category('signal_thresholds')
    
    # Update a field
    config_manager.update_field('signal_thresholds', 'base_threshold', 0.60, updated_by='admin')
    
    # Rollback
    config_manager.rollback('signal_thresholds', version=5)
"""
import os
import json
import logging
import threading
import time
from datetime import datetime
from typing import Dict, Any, Optional, List
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor, Json
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

_TABLES_READY = False

# Mirror alembic 010 — self-heal when migration was never applied (VPS catch).
ENSURE_STRATEGY_CONFIG_SQL = """
CREATE TABLE IF NOT EXISTS strategy_config (
    id SERIAL PRIMARY KEY,
    category VARCHAR(50) UNIQUE NOT NULL,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    description TEXT,
    is_locked BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by VARCHAR(100),
    version INTEGER DEFAULT 1
);
CREATE TABLE IF NOT EXISTS strategy_config_history (
    id SERIAL PRIMARY KEY,
    category VARCHAR(50) NOT NULL,
    old_config JSONB,
    new_config JSONB,
    changed_fields TEXT[],
    change_summary TEXT,
    changed_by VARCHAR(100),
    changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    version INTEGER,
    rollback_of INTEGER
);
CREATE INDEX IF NOT EXISTS idx_strategy_config_category ON strategy_config (category);
CREATE INDEX IF NOT EXISTS idx_strategy_config_history_category ON strategy_config_history (category);
CREATE INDEX IF NOT EXISTS idx_strategy_config_history_changed_at ON strategy_config_history (changed_at);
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


def ensure_strategy_config_tables() -> bool:
    """Create strategy_config (+ history) if missing. Safe to call repeatedly."""
    global _TABLES_READY
    if _TABLES_READY:
        return True
    try:
        conn = psycopg2.connect(**_db_kwargs())
        cur = conn.cursor()
        cur.execute(ENSURE_STRATEGY_CONFIG_SQL)
        conn.commit()
        cur.close()
        conn.close()
        _TABLES_READY = True
        logger.info("✅ strategy_config tables verified/created")
        return True
    except Exception as e:
        logger.warning(f"ensure_strategy_config_tables failed: {e}")
        return False


class StrategyConfigManager:
    """
    Centralized strategy configuration manager.
    PostgreSQL is the source of truth, JSON is fallback for fresh install.
    """
    
    _instance = None
    _lock = threading.Lock()
    
    # Categories that map to JSON structure
    CATEGORIES = [
        'timeframe',
        'technical_indicators', 
        'signal_thresholds',
        'adaptive_threshold',
        'adaptive_persistence',
        'greeks_filters',
        'risk_management',
        'position_sizing',
        'trading_session',
        'option_validation',
        'signal_weights',
        'entry_quality',
        'market_context',
        'direction_gate',
        'data_requirements',
        'instrument_overrides',
    ]
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._db_config = _db_kwargs()
        
        # Cache
        self._cache: Dict[str, Any] = {}
        self._cache_time: float = 0
        self._cache_ttl: int = 10  # 10 seconds cache (reduced from 30s to minimize staleness)
        self._cache_lock = threading.Lock()
        # Long-term: Redis hot cache (Postgres remains SSOT)
        self._redis_key = os.getenv("STRATEGY_CONFIG_REDIS_KEY", "strategy_config:full")
        self._redis_ttl = int(os.getenv("STRATEGY_CONFIG_REDIS_TTL", "30"))
        self._redis = None
        
        # JSON fallback path
        self._json_path = Path(__file__).parent.parent / 'config' / 'strategy_params.json'
        
        # Telegram notifier (lazy load)
        self._notifier = None
        
        self._initialized = True
        logger.info("✅ StrategyConfigManager initialized")
    
    def _get_connection(self):
        """Get database connection."""
        return psycopg2.connect(**self._db_config)
    
    def _get_notifier(self):
        """Lazy load Telegram notifier."""
        if self._notifier is None:
            try:
                from src.utils.notifier import get_notifier
                self._notifier = get_notifier()
            except Exception as e:
                logger.warning(f"Could not load notifier: {e}")
        return self._notifier
    
    # ═══════════════════════════════════════════════════════════════════════
    # READ OPERATIONS
    # ═══════════════════════════════════════════════════════════════════════
    
    def ensure_ready(self, seed: bool = True) -> bool:
        """Ensure tables exist and categories (incl. entry_quality) are seeded/backfilled."""
        if not ensure_strategy_config_tables():
            return False
        if seed:
            try:
                self.seed_from_json(force=False)
            except Exception as e:
                logger.warning(f"strategy_config seed/backfill failed: {e}")
                return False
        return True

    def _get_redis(self):
        if self._redis is not None:
            return self._redis if self._redis is not False else None
        try:
            import redis
            url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
            client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=1)
            client.ping()
            self._redis = client
            return client
        except Exception:
            self._redis = False
            return None

    def _redis_get_config(self) -> Optional[Dict[str, Any]]:
        r = self._get_redis()
        if not r:
            return None
        try:
            raw = r.get(self._redis_key)
            return json.loads(raw) if raw else None
        except Exception as e:
            logger.debug(f"Redis config get failed: {e}")
            return None

    def _redis_set_config(self, config: Dict[str, Any]) -> None:
        r = self._get_redis()
        if not r:
            return
        try:
            r.setex(self._redis_key, self._redis_ttl, json.dumps(config))
        except Exception as e:
            logger.debug(f"Redis config set failed: {e}")

    def get_full_config(self, use_cache: bool = True) -> Dict[str, Any]:
        """
        Get full config as dict (same structure as old JSON).
        In-process TTL + Redis hot cache; PostgreSQL remains SSOT.
        """
        # Check cache
        if use_cache:
            with self._cache_lock:
                if self._cache and (time.time() - self._cache_time) < self._cache_ttl:
                    return self._cache.copy()
            redis_cfg = self._redis_get_config()
            if redis_cfg:
                with self._cache_lock:
                    self._cache = redis_cfg.copy()
                    self._cache_time = time.time()
                return redis_cfg.copy()
        
        config = {}

        # Self-heal missing migration before read
        ensure_strategy_config_tables()
        
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            cur.execute("SELECT category, config FROM strategy_config WHERE is_locked = false OR is_locked IS NULL")
            rows = cur.fetchall()
            
            cur.close()
            conn.close()
            
            if rows:
                for row in rows:
                    config[row['category']] = row['config']

                # Backfill new categories (e.g. entry_quality) from JSON when DB was seeded earlier
                try:
                    json_cfg = self._load_json_file() or {}
                    missing = [c for c in self.CATEGORIES if c not in config and c in json_cfg]
                    if missing:
                        self._upsert_categories_from_json(missing, json_cfg)
                        for c in missing:
                            raw = json_cfg.get(c) or {}
                            if isinstance(raw, dict):
                                config[c] = {k: v for k, v in raw.items() if not str(k).startswith('_')}
                            else:
                                config[c] = raw
                            logger.info(f"✅ Backfilled strategy_config category from JSON: {c}")
                except Exception as bf_err:
                    logger.warning(f"Config category backfill skipped: {bf_err}")
                
                # Update cache
                with self._cache_lock:
                    self._cache = config.copy()
                    self._cache_time = time.time()
                self._redis_set_config(config)
                
                return config
            else:
                # No data in DB - seed from JSON
                logger.warning("⚠️ No config in PostgreSQL - seeding from JSON")
                self.seed_from_json()
                return self.get_full_config(use_cache=False)
                
        except Exception as e:
            logger.error(f"❌ Failed to load config from PostgreSQL: {e}")
            # Fallback to JSON
            return self._load_json_fallback()
    
    def get_category(self, category: str, use_cache: bool = True) -> Dict[str, Any]:
        """Get config for a specific category."""
        full_config = self.get_full_config(use_cache)
        return full_config.get(category, {})
    
    def get_field(self, category: str, field: str, default: Any = None) -> Any:
        """Get a specific field value."""
        cat_config = self.get_category(category)
        return cat_config.get(field, default)
    
    def get_instrument_override(self, instrument_key: str) -> Dict[str, Any]:
        """Get instrument-specific overrides (e.g., NFO_NIFTY, MCX_CRUDEOIL)."""
        if not instrument_key:
            return {}
        overrides = self.get_category('instrument_overrides') or {}
        ov = overrides.get(instrument_key)
        return ov if isinstance(ov, dict) else {}

    def merge_instrument_risk(
        self,
        risk_cfg: Optional[Dict[str, Any]],
        instrument_key: Optional[str],
        overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Apply venue SL/TP overrides onto a risk_management dict copy.

        Maps instrument_overrides.stop_loss_pct → stop_loss_percentage
             instrument_overrides.target_pct    → target_percentage

        Used by live/paper exits so JSON overrides actually bind (not UI-only).
        Does not add time cooldowns — market/EQ still decide entries.
        """
        out = dict(risk_cfg or {})
        ov = overrides if isinstance(overrides, dict) else self.get_instrument_override(instrument_key or "")
        if not ov:
            return out
        if ov.get("stop_loss_pct") is not None:
            try:
                out["stop_loss_percentage"] = float(ov["stop_loss_pct"])
            except (TypeError, ValueError):
                pass
        if ov.get("target_pct") is not None:
            try:
                out["target_percentage"] = float(ov["target_pct"])
            except (TypeError, ValueError):
                pass
        return out

    def merge_instrument_signal_weights(
        self,
        base_weights: Optional[Dict[str, Any]],
        instrument_key: Optional[str],
        overrides: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Overlay instrument_overrides.signal_weights onto global signal_weights."""
        out = dict(base_weights or {})
        ov = overrides if isinstance(overrides, dict) else self.get_instrument_override(instrument_key or "")
        sw = ov.get("signal_weights") if isinstance(ov, dict) else None
        if isinstance(sw, dict):
            for k, v in sw.items():
                if k.startswith("_"):
                    continue
                if isinstance(v, (int, float)):
                    out[k] = float(v)
        return out
    
    # ═══════════════════════════════════════════════════════════════════════
    # WRITE OPERATIONS
    # ═══════════════════════════════════════════════════════════════════════
    
    def update_field(self, category: str, field: str, value: Any, 
                     updated_by: str = 'system') -> bool:
        """
        Update a single field within a category.
        Records history and sends Telegram notification.
        """
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            # Get current config
            cur.execute("SELECT config, version FROM strategy_config WHERE category = %s", (category,))
            row = cur.fetchone()
            
            if not row:
                logger.error(f"Category not found: {category}")
                cur.close()
                conn.close()
                return False
            
            old_config = row['config']
            old_value = old_config.get(field)
            current_version = row['version'] or 1
            
            # Skip if no change
            if old_value == value:
                logger.debug(f"No change for {category}.{field}")
                cur.close()
                conn.close()
                return True
            
            # Create new config
            new_config = old_config.copy()
            new_config[field] = value
            new_version = current_version + 1
            
            # Record history
            change_summary = f"{field}: {old_value} → {value}"
            cur.execute("""
                INSERT INTO strategy_config_history 
                (category, old_config, new_config, changed_fields, change_summary, changed_by, version)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (category, Json(old_config), Json(new_config), [field], change_summary, updated_by, new_version))
            
            # Update main table
            cur.execute("""
                UPDATE strategy_config 
                SET config = %s, updated_at = NOW(), updated_by = %s, version = %s
                WHERE category = %s
            """, (Json(new_config), updated_by, new_version, category))
            
            conn.commit()
            cur.close()
            conn.close()
            
            # Invalidate cache
            self._invalidate_cache()
            
            # Send Telegram notification
            self._notify_change(category, field, old_value, value, updated_by)
            
            logger.info(f"✅ Updated {category}.{field}: {old_value} → {value}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to update {category}.{field}: {e}")
            return False
    
    def update_category(self, category: str, new_config: Dict[str, Any],
                        updated_by: str = 'system') -> bool:
        """
        Update entire category config.
        Records history with all changed fields.
        """
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            # Get current config
            cur.execute("SELECT config, version FROM strategy_config WHERE category = %s", (category,))
            row = cur.fetchone()
            
            if not row:
                # Insert new category
                cur.execute("""
                    INSERT INTO strategy_config (category, config, updated_by, version)
                    VALUES (%s, %s, %s, 1)
                """, (category, Json(new_config), updated_by))
                conn.commit()
                cur.close()
                conn.close()
                self._invalidate_cache()
                return True
            
            old_config = row['config']
            current_version = row['version'] or 1
            new_version = current_version + 1
            
            # Find changed fields
            changed_fields = []
            changes = []
            for key in set(list(old_config.keys()) + list(new_config.keys())):
                old_val = old_config.get(key)
                new_val = new_config.get(key)
                if old_val != new_val:
                    changed_fields.append(key)
                    changes.append(f"{key}: {old_val} → {new_val}")
            
            if not changed_fields:
                cur.close()
                conn.close()
                return True
            
            change_summary = "; ".join(changes[:5])  # Limit summary length
            if len(changes) > 5:
                change_summary += f" (+{len(changes)-5} more)"
            
            # Record history
            cur.execute("""
                INSERT INTO strategy_config_history 
                (category, old_config, new_config, changed_fields, change_summary, changed_by, version)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
            """, (category, Json(old_config), Json(new_config), changed_fields, change_summary, updated_by, new_version))
            
            # Update main table
            cur.execute("""
                UPDATE strategy_config 
                SET config = %s, updated_at = NOW(), updated_by = %s, version = %s
                WHERE category = %s
            """, (Json(new_config), updated_by, new_version, category))
            
            conn.commit()
            cur.close()
            conn.close()
            
            self._invalidate_cache()
            
            # Notify
            self._notify_category_change(category, changed_fields, updated_by)
            
            logger.info(f"✅ Updated category {category}: {len(changed_fields)} fields changed")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to update category {category}: {e}")
            return False
    
    # ═══════════════════════════════════════════════════════════════════════
    # HISTORY & ROLLBACK
    # ═══════════════════════════════════════════════════════════════════════
    
    def get_history(self, category: str = None, limit: int = 50) -> List[Dict]:
        """Get change history, optionally filtered by category."""
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            if category:
                cur.execute("""
                    SELECT * FROM strategy_config_history 
                    WHERE category = %s 
                    ORDER BY changed_at DESC LIMIT %s
                """, (category, limit))
            else:
                cur.execute("""
                    SELECT * FROM strategy_config_history 
                    ORDER BY changed_at DESC LIMIT %s
                """, (limit,))
            
            rows = cur.fetchall()
            cur.close()
            conn.close()
            
            return [dict(row) for row in rows]
            
        except Exception as e:
            logger.error(f"❌ Failed to get history: {e}")
            return []
    
    def rollback(self, category: str, version: int = None, history_id: int = None,
                 rolled_back_by: str = 'system') -> bool:
        """
        Rollback category to a previous version.
        Either specify version number or history_id.
        """
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            # Find the history record to rollback to
            if history_id:
                cur.execute("SELECT * FROM strategy_config_history WHERE id = %s", (history_id,))
            elif version:
                cur.execute("""
                    SELECT * FROM strategy_config_history 
                    WHERE category = %s AND version = %s
                """, (category, version))
            else:
                # Rollback to previous version
                cur.execute("""
                    SELECT * FROM strategy_config_history 
                    WHERE category = %s 
                    ORDER BY changed_at DESC LIMIT 1
                """, (category,))
            
            history_row = cur.fetchone()
            
            if not history_row:
                logger.error(f"No history found for rollback")
                cur.close()
                conn.close()
                return False
            
            # Get current config for history
            cur.execute("SELECT config, version FROM strategy_config WHERE category = %s", (category,))
            current = cur.fetchone()
            
            if not current:
                cur.close()
                conn.close()
                return False
            
            # The old_config from history is what we want to restore
            restore_config = history_row['old_config']
            new_version = (current['version'] or 1) + 1
            
            # Record this rollback in history
            cur.execute("""
                INSERT INTO strategy_config_history 
                (category, old_config, new_config, changed_fields, change_summary, changed_by, version, rollback_of)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                category, 
                Json(current['config']), 
                Json(restore_config),
                ['ROLLBACK'],
                f"Rollback to version {history_row['version']}",
                rolled_back_by,
                new_version,
                history_row['id']
            ))
            
            # Apply rollback
            cur.execute("""
                UPDATE strategy_config 
                SET config = %s, updated_at = NOW(), updated_by = %s, version = %s
                WHERE category = %s
            """, (Json(restore_config), rolled_back_by, new_version, category))
            
            conn.commit()
            cur.close()
            conn.close()
            
            self._invalidate_cache()
            
            # Notify
            notifier = self._get_notifier()
            if notifier:
                notifier.send_telegram(
                    f"🔄 *Config Rollback*\n"
                    f"Category: `{category}`\n"
                    f"Rolled back to version {history_row['version']}\n"
                    f"By: {rolled_back_by}"
                )
            
            logger.info(f"✅ Rolled back {category} to version {history_row['version']}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Rollback failed: {e}")
            return False
    
    # ═══════════════════════════════════════════════════════════════════════
    # SEEDING & SYNC
    # ═══════════════════════════════════════════════════════════════════════
    
    def _upsert_categories_from_json(self, categories, json_config: Dict[str, Any]) -> int:
        """Insert/update listed categories from a JSON config dict. Returns count written."""
        conn = self._get_connection()
        cur = conn.cursor()
        seeded = 0
        try:
            for category in categories:
                if category not in json_config:
                    continue
                config_data = json_config[category]
                if isinstance(config_data, dict):
                    config_data = {k: v for k, v in config_data.items() if not str(k).startswith('_')}
                cur.execute(
                    """
                    INSERT INTO strategy_config (category, config, description, version)
                    VALUES (%s, %s, %s, 1)
                    ON CONFLICT (category) DO UPDATE
                      SET config = EXCLUDED.config, updated_at = NOW()
                    """,
                    (category, Json(config_data), f"Backfilled/seeded from JSON on {datetime.now().isoformat()}"),
                )
                seeded += 1
            conn.commit()
        finally:
            cur.close()
            conn.close()
        if seeded:
            self._invalidate_cache()
        return seeded

    def seed_from_json(self, force: bool = False) -> bool:
        """
        Seed PostgreSQL from JSON file.
        Only runs if tables are empty (or force=True).
        Also backfills any CATEGORIES missing from an already-seeded DB.
        """
        try:
            # Load JSON
            if not self._json_path.exists():
                logger.error(f"JSON file not found: {self._json_path}")
                return False
            
            with open(self._json_path, 'r') as f:
                json_config = json.load(f)
            
            conn = self._get_connection()
            cur = conn.cursor()
            
            # Check if already seeded
            if not force:
                cur.execute("SELECT COUNT(*) FROM strategy_config")
                count = cur.fetchone()[0]
                if count > 0:
                    cur.execute("SELECT category FROM strategy_config")
                    existing = {r[0] for r in cur.fetchall()}
                    cur.close()
                    conn.close()
                    missing = [c for c in self.CATEGORIES if c not in existing and c in json_config]
                    if missing:
                        n = self._upsert_categories_from_json(missing, json_config)
                        logger.info(f"✅ Backfilled {n} missing categories into PostgreSQL: {missing}")
                    else:
                        logger.info(f"✅ PostgreSQL already has {count} config categories - skipping seed")
                    return True
            cur.close()
            conn.close()
            
            seeded = self._upsert_categories_from_json(self.CATEGORIES, json_config)
            logger.info(f"✅ Seeded {seeded} categories from JSON to PostgreSQL")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to seed from JSON: {e}")
            return False
    
    def export_to_json(self, path: str = None) -> bool:
        """Export current PostgreSQL config to JSON file (backup)."""
        try:
            config = self.get_full_config(use_cache=False)
            
            export_path = path or str(self._json_path).replace('.json', '_backup.json')
            
            with open(export_path, 'w') as f:
                json.dump(config, f, indent=2, default=str)
            
            logger.info(f"✅ Exported config to {export_path}")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to export config: {e}")
            return False
    
    # ═══════════════════════════════════════════════════════════════════════
    # INTERNAL HELPERS
    # ═══════════════════════════════════════════════════════════════════════
    
    def _invalidate_cache(self):
        """Clear the config cache (memory + Redis hot key)."""
        with self._cache_lock:
            self._cache = {}
            self._cache_time = 0
        r = self._get_redis()
        if r:
            try:
                r.delete(self._redis_key)
            except Exception:
                pass
    
    def _load_json_file(self) -> Dict[str, Any]:
        """Load strategy_params.json (no alarm — used for seed/backfill too)."""
        try:
            if self._json_path.exists():
                with open(self._json_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception as e:
            logger.error(f"❌ Failed to read strategy_params.json: {e}")
        return {}

    def _load_json_fallback(self) -> Dict[str, Any]:
        """Load config from JSON when PostgreSQL is unavailable."""
        config = self._load_json_file()
        if config:
            logger.warning("⚠️ Using JSON fallback for config (PostgreSQL unavailable or empty)")
        return config
    
    def _notify_change(self, category: str, field: str, old_value: Any, new_value: Any, changed_by: str):
        """Send Telegram notification for field change."""
        try:
            notifier = self._get_notifier()
            if notifier:
                notifier.send_telegram(
                    f"⚙️ *Strategy Config Changed*\n"
                    f"Category: `{category}`\n"
                    f"Field: `{field}`\n"
                    f"Change: `{old_value}` → `{new_value}`\n"
                    f"By: {changed_by}"
                )
        except Exception as e:
            logger.debug(f"Notification failed: {e}")
    
    def _notify_category_change(self, category: str, changed_fields: List[str], changed_by: str):
        """Send Telegram notification for category change."""
        try:
            notifier = self._get_notifier()
            if notifier:
                fields_str = ", ".join(changed_fields[:5])
                if len(changed_fields) > 5:
                    fields_str += f" (+{len(changed_fields)-5} more)"
                
                notifier.send_telegram(
                    f"⚙️ *Strategy Config Updated*\n"
                    f"Category: `{category}`\n"
                    f"Fields: {fields_str}\n"
                    f"By: {changed_by}"
                )
        except Exception as e:
            logger.debug(f"Notification failed: {e}")
    
    def get_stats(self) -> Dict[str, Any]:
        """Get config manager statistics."""
        try:
            conn = self._get_connection()
            cur = conn.cursor(cursor_factory=RealDictCursor)
            
            cur.execute("SELECT COUNT(*) as categories FROM strategy_config")
            cat_count = cur.fetchone()['categories']
            
            cur.execute("SELECT COUNT(*) as history_count FROM strategy_config_history")
            history_count = cur.fetchone()['history_count']
            
            cur.execute("""
                SELECT category, version, updated_at, updated_by 
                FROM strategy_config 
                ORDER BY updated_at DESC LIMIT 5
            """)
            recent = cur.fetchall()

            cur.execute("SELECT COALESCE(MAX(version), 0) AS v FROM strategy_config")
            latest_version = int(cur.fetchone()['v'] or 0)
            
            cur.close()
            conn.close()

            return {
                'categories': cat_count,
                'history_records': history_count,
                'version': latest_version,
                'latest_version': latest_version,
                'cache_valid': bool(self._cache and (time.time() - self._cache_time) < self._cache_ttl),
                'redis_hot_cache': bool(self._get_redis()),
                'recent_updates': [dict(r) for r in recent]
            }
            
        except Exception as e:
            logger.error(f"Failed to get stats: {e}")
            return {}


# Global instance
config_manager = StrategyConfigManager()


# Convenience functions
def get_config() -> Dict[str, Any]:
    """Get full strategy config."""
    return config_manager.get_full_config()


def get_category(category: str) -> Dict[str, Any]:
    """Get config for a category."""
    return config_manager.get_category(category)


def get_field(category: str, field: str, default: Any = None) -> Any:
    """Get a specific config field."""
    return config_manager.get_field(category, field, default)


def update_field(category: str, field: str, value: Any, updated_by: str = 'system') -> bool:
    """Update a config field."""
    return config_manager.update_field(category, field, value, updated_by)
