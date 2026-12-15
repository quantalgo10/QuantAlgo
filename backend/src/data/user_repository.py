"""Persistence helpers for auth users stored in PostgreSQL."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import psycopg2
from psycopg2 import errors
from psycopg2.extras import RealDictCursor

logger = logging.getLogger(__name__)


def _db_config() -> Dict[str, Any]:
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
    }


@dataclass
class UserRecord:
    id: int
    full_name: str
    username: str
    created_at: datetime


class UserRepository:
    """Lightweight repository to manage auth_users and auth_events tables."""

    def __init__(self) -> None:
        self.db_config = _db_config()
        self._ensure_database()
        self._ensure_tables()

    @contextmanager
    def _get_connection(self):
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                conn = psycopg2.connect(**self.db_config)
                break
            except Exception as exc:
                last_error = exc
                time.sleep(0.4)
        else:
            raise last_error or RuntimeError("Database connection failed")
        try:
            yield conn
        finally:
            conn.close()

    def _ensure_database(self) -> None:
        """Create target database if it does not exist."""
        try:
            with psycopg2.connect(**self.db_config):
                return
        except errors.InvalidCatalogName:
            pass
        except psycopg2.OperationalError as exc:
            # Handle missing database (sqlstate 3D000) across psycopg2 variants
            sqlstate = getattr(exc, "pgcode", None)
            message = str(exc)
            if sqlstate != "3D000" and "does not exist" not in message:
                raise
        except Exception as exc:
            logger.warning("Database preflight failed: %s", exc)
            raise

        admin_config = dict(self.db_config)
        admin_config["dbname"] = "postgres"
        target_db = self.db_config["dbname"]

        # Must set autocommit BEFORE entering any transaction context
        conn = psycopg2.connect(**admin_config)
        try:
            conn.autocommit = True  # Required: CREATE DATABASE cannot run inside a transaction
            with conn.cursor() as cur:
                cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (target_db,))
                exists = cur.fetchone()
                if not exists:
                    cur.execute(f'CREATE DATABASE "{target_db}"')
                    logger.info("Created missing database %s", target_db)
        finally:
            conn.close()

    def _ensure_tables(self) -> None:
        table_sql = """
        CREATE TABLE IF NOT EXISTS auth_users (
          id BIGSERIAL PRIMARY KEY,
          full_name TEXT NOT NULL,
          username VARCHAR(120) NOT NULL UNIQUE,
          password_hash TEXT NOT NULL,
          extra_metadata JSONB DEFAULT '{}'::jsonb,
          created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
        );
        """
        index_sql = """
        CREATE UNIQUE INDEX IF NOT EXISTS auth_users_username_lower
        ON auth_users (LOWER(username));
        """
        events_sql = """
                CREATE TABLE IF NOT EXISTS auth_events (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(120) NOT NULL,
                    event_type VARCHAR(32) NOT NULL,
                    success BOOLEAN NOT NULL,
                    ip_address VARCHAR(64),
                    user_agent TEXT,
                    note TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
                );
                """
        reset_sql = """
                CREATE TABLE IF NOT EXISTS auth_reset_tokens (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(120) NOT NULL,
                    token_hash TEXT NOT NULL,
                    expires_at TIMESTAMPTZ NOT NULL,
                    used_at TIMESTAMPTZ,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now())
                );
                CREATE INDEX IF NOT EXISTS auth_reset_tokens_username_idx
                    ON auth_reset_tokens (LOWER(username));
                """
        broker_sql = """
                CREATE TABLE IF NOT EXISTS broker_credentials (
                    id BIGSERIAL PRIMARY KEY,
                    username VARCHAR(120) NOT NULL,
                    broker VARCHAR(32) NOT NULL,
                    state_token VARCHAR(200),
                    request_token TEXT,
                    access_token TEXT,
                    refresh_token TEXT,
                    feed_token TEXT,
                    linked_at TIMESTAMPTZ,
                    expires_at TIMESTAMPTZ,
                    metadata JSONB DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
                    UNIQUE (username, broker)
                );
                """
        # Active sessions table for admin dashboard
        sessions_table_sql = """
                CREATE TABLE IF NOT EXISTS auth_sessions (
                    id BIGSERIAL PRIMARY KEY,
                    session_id VARCHAR(64) NOT NULL UNIQUE,
                    user_id BIGINT,
                    username VARCHAR(120) NOT NULL,
                    ip_address VARCHAR(64),
                    user_agent TEXT,
                    device_info JSONB DEFAULT '{}'::jsonb,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
                    last_activity TIMESTAMPTZ NOT NULL DEFAULT timezone('utc', now()),
                    expires_at TIMESTAMPTZ,
                    is_active BOOLEAN DEFAULT true
                );
                """
        sessions_index_sql = """
                CREATE INDEX IF NOT EXISTS auth_sessions_username_idx
                    ON auth_sessions (LOWER(username));
                CREATE INDEX IF NOT EXISTS auth_sessions_active_idx
                    ON auth_sessions (is_active) WHERE is_active = true;
                """
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(table_sql)
                cur.execute(index_sql)
                cur.execute(events_sql)
                cur.execute(reset_sql)
                cur.execute(broker_sql)
                # Handle auth_sessions table separately to avoid sequence conflicts
                try:
                    cur.execute(sessions_table_sql)
                except errors.DuplicateTable:
                    pass  # Table already exists, ignore
                except Exception as e:
                    if "already exists" in str(e):
                        pass  # Sequence or constraint already exists, table is fine
                    else:
                        raise
                # Create indexes (these use IF NOT EXISTS so should be safe)
                try:
                    cur.execute(sessions_index_sql)
                except Exception:
                    pass  # Indexes may already exist
                cur.execute(
                    "ALTER TABLE auth_sessions ADD COLUMN IF NOT EXISTS remember BOOLEAN DEFAULT false;"
                )
            conn.commit()
        logger.info("✅ auth_users/auth_events/auth_sessions tables verified or created")

    # -----------------------------------------------------------------------
    # Password helpers
    # -----------------------------------------------------------------------
    @staticmethod
    def _hash_password(password: str) -> str:
        salt = secrets.token_bytes(16)
        iterations = 390_000
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        encoded_salt = base64.b64encode(salt).decode("utf-8")
        encoded_hash = base64.b64encode(dk).decode("utf-8")
        return f"pbkdf2_sha256${iterations}${encoded_salt}${encoded_hash}"

    @staticmethod
    def _hash_reset_token(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    @staticmethod
    def verify_password(password: str, encoded: str) -> bool:
        try:
            algorithm, iter_str, salt_b64, hash_b64 = encoded.split("$", 3)
            if algorithm != "pbkdf2_sha256":
                return False
            iterations = int(iter_str)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(hash_b64)
            computed = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
            return secrets.compare_digest(expected, computed)
        except Exception:
            return False

    # -----------------------------------------------------------------------
    # CRUD helpers
    # -----------------------------------------------------------------------
    def create_user(
        self,
        full_name: str,
        username: str,
        password: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> UserRecord:
        username_clean = username.strip()
        if not username_clean:
            raise ValueError("Username is required")

        hashed = self._hash_password(password)
        metadata_json = json.dumps(metadata or {})

        with self._get_connection() as conn:
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(
                        """
                        INSERT INTO auth_users (full_name, username, password_hash, extra_metadata)
                        VALUES (%s, %s, %s, %s)
                        RETURNING id, full_name, username, created_at;
                        """,
                        (full_name.strip(), username_clean, hashed, metadata_json),
                    )
                    row = cur.fetchone()
                conn.commit()
                return UserRecord(**row)
            except errors.UniqueViolation as exc:
                conn.rollback()
                logger.warning("Attempted signup with duplicate username '%s'", username_clean)
                raise ValueError("Username already exists") from exc

    def get_user_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, full_name, username, password_hash, created_at
                    FROM auth_users
                    WHERE LOWER(username) = LOWER(%s)
                    LIMIT 1;
                    """,
                    (username.strip(),),
                )
                return cur.fetchone()

    def get_user_by_id(self, user_id: int) -> Optional[Dict[str, Any]]:
        """Get user by ID."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, full_name, username, created_at
                    FROM auth_users
                    WHERE id = %s
                    LIMIT 1;
                    """,
                    (user_id,),
                )
                return cur.fetchone()

    def update_user(
        self,
        user_id: int,
        full_name: Optional[str] = None,
        username: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Update user information."""
        updates = []
        params = []
        
        if full_name is not None:
            updates.append("full_name = %s")
            params.append(full_name.strip())
        
        if username is not None:
            username_clean = username.strip()
            if not username_clean:
                raise ValueError("Username cannot be empty")
            updates.append("username = %s")
            params.append(username_clean)
        
        if not updates:
            # Nothing to update, just return current user
            return self.get_user_by_id(user_id)
        
        params.append(user_id)
        
        with self._get_connection() as conn:
            try:
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(
                        f"""
                        UPDATE auth_users
                        SET {', '.join(updates)}
                        WHERE id = %s
                        RETURNING id, full_name, username, created_at;
                        """,
                        params,
                    )
                    row = cur.fetchone()
                conn.commit()
                if row:
                    logger.info(f"📝 User {user_id} updated")
                return row
            except errors.UniqueViolation as exc:
                conn.rollback()
                raise ValueError("Username already exists") from exc

    def delete_user(self, user_id: int) -> bool:
        """Delete a user by ID."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    DELETE FROM auth_users
                    WHERE id = %s
                    RETURNING id;
                    """,
                    (user_id,),
                )
                result = cur.fetchone()
            conn.commit()
        if result:
            logger.info(f"🗑️ User {user_id} deleted")
        return result is not None

    def record_auth_event(
        self,
        username: str,
        event_type: str,
        success: bool,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        note: Optional[str] = None,
    ) -> None:
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO auth_events (username, event_type, success, ip_address, user_agent, note)
                    VALUES (%s, %s, %s, %s, %s, %s);
                    """,
                    (username.strip(), event_type, success, ip_address, user_agent, note),
                )
            conn.commit()

    def create_reset_token(self, username: str, ttl_minutes: int = 30) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = self._hash_reset_token(token)
        expires_at = datetime.utcnow() + timedelta(minutes=ttl_minutes)
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO auth_reset_tokens (username, token_hash, expires_at)
                    VALUES (%s, %s, %s)
                    RETURNING id;
                    """,
                    (username.strip(), token_hash, expires_at),
                )
            conn.commit()
        return token

    def consume_reset_token(self, token: str) -> Optional[str]:
        token_hash = self._hash_reset_token(token)
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    UPDATE auth_reset_tokens
                    SET used_at = timezone('utc', now())
                    WHERE token_hash = %s
                      AND used_at IS NULL
                      AND expires_at > timezone('utc', now())
                    RETURNING username;
                    """,
                    (token_hash,),
                )
                row = cur.fetchone()
            conn.commit()
        return row["username"] if row else None

    def update_password(self, username: str, new_password: str) -> None:
        hashed = self._hash_password(new_password)
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_users
                    SET password_hash = %s
                    WHERE LOWER(username) = LOWER(%s)
                    RETURNING id;
                    """,
                    (hashed, username.strip()),
                )
            conn.commit()

    # -------------------------------------------------------------------
    # Broker integrations
    # -------------------------------------------------------------------
    def _normalize_username(self, username: str) -> str:
        return username.strip().lower()

    def upsert_broker_state(self, username: str, broker: str, state_token: str) -> None:
        username_key = self._normalize_username(username)
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO broker_credentials (username, broker, state_token)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (username, broker)
                    DO UPDATE SET
                        state_token = EXCLUDED.state_token,
                        updated_at = timezone('utc', now());
                    """,
                    (username_key, broker, state_token),
                )
            conn.commit()

    def get_broker_record_by_state(self, state_token: str) -> Optional[Dict[str, Any]]:
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT * FROM broker_credentials
                    WHERE state_token = %s
                    LIMIT 1;
                    """,
                    (state_token,),
                )
                return cur.fetchone()

    def save_broker_tokens(
        self,
        username: str,
        broker: str,
        request_token: str,
        access_token: Optional[str],
        refresh_token: Optional[str],
        feed_token: Optional[str],
        expires_at: Optional[datetime],
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        username_key = self._normalize_username(username)
        metadata_json = json.dumps(metadata or {})
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO broker_credentials (
                        username, broker, state_token, request_token, access_token,
                        refresh_token, feed_token, linked_at, expires_at, metadata, updated_at
                    )
                    VALUES (%s, %s, NULL, %s, %s, %s, %s, timezone('utc', now()), %s, %s, timezone('utc', now()))
                    ON CONFLICT (username, broker)
                    DO UPDATE SET
                        request_token = EXCLUDED.request_token,
                        access_token = EXCLUDED.access_token,
                        refresh_token = EXCLUDED.refresh_token,
                        feed_token = EXCLUDED.feed_token,
                        linked_at = EXCLUDED.linked_at,
                        expires_at = EXCLUDED.expires_at,
                        metadata = EXCLUDED.metadata,
                        updated_at = timezone('utc', now());
                    """,
                    (
                        username_key,
                        broker,
                        request_token,
                        access_token,
                        refresh_token,
                        feed_token,
                        expires_at,
                        metadata_json,
                    ),
                )
            conn.commit()

    def get_broker_status(self, username: str, broker: str) -> Optional[Dict[str, Any]]:
        username_key = self._normalize_username(username)
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT username, broker, linked_at, expires_at, metadata,
                           access_token IS NOT NULL AS has_access_token
                    FROM broker_credentials
                    WHERE username = %s AND broker = %s
                    LIMIT 1;
                    """,
                    (username_key, broker),
                )
                return cur.fetchone()

    def clear_broker_credentials(self, username: str, broker: str) -> None:
        username_key = self._normalize_username(username)
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE broker_credentials
                    SET request_token = NULL,
                        access_token = NULL,
                        refresh_token = NULL,
                        feed_token = NULL,
                        state_token = NULL,
                        linked_at = NULL,
                        expires_at = NULL,
                        metadata = '{}'::jsonb,
                        updated_at = timezone('utc', now())
                    WHERE username = %s AND broker = %s;
                    """,
                    (username_key, broker),
                )
            conn.commit()

    # -------------------------------------------------------------------
    # Session Management (for Admin Dashboard)
    # -------------------------------------------------------------------
    def create_session(
        self,
        username: str,
        user_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        expires_hours: int = 24,
        remember: bool = False,
    ) -> str:
        """Create a new session and return the session_id."""
        session_id = secrets.token_urlsafe(32)
        expires_at = datetime.utcnow() + timedelta(hours=expires_hours)
        
        # Parse user agent for device info
        device_info = self._parse_user_agent(user_agent) if user_agent else {}
        
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO auth_sessions (session_id, user_id, username, ip_address, user_agent, device_info, expires_at, remember)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING session_id;
                    """,
                    (session_id, user_id, username.strip(), ip_address, user_agent, json.dumps(device_info), expires_at, bool(remember)),
                )
            conn.commit()
        logger.info(f"📝 Session created for user: {username}")
        return session_id

    def _parse_user_agent(self, user_agent: str) -> Dict[str, Any]:
        """Extract device info from user agent string."""
        ua_lower = user_agent.lower() if user_agent else ""
        device_type = "desktop"
        if "mobile" in ua_lower or "android" in ua_lower or "iphone" in ua_lower:
            device_type = "mobile"
        elif "tablet" in ua_lower or "ipad" in ua_lower:
            device_type = "tablet"
        
        browser = "unknown"
        if "chrome" in ua_lower and "edg" not in ua_lower:
            browser = "Chrome"
        elif "firefox" in ua_lower:
            browser = "Firefox"
        elif "safari" in ua_lower and "chrome" not in ua_lower:
            browser = "Safari"
        elif "edg" in ua_lower:
            browser = "Edge"
        
        os_name = "unknown"
        if "windows" in ua_lower:
            os_name = "Windows"
        elif "mac" in ua_lower:
            os_name = "macOS"
        elif "linux" in ua_lower:
            os_name = "Linux"
        elif "android" in ua_lower:
            os_name = "Android"
        elif "iphone" in ua_lower or "ipad" in ua_lower:
            os_name = "iOS"
        
        return {"device_type": device_type, "browser": browser, "os": os_name}

    def get_active_sessions(self, limit: int = 100) -> list:
        """Get all active sessions for admin dashboard."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT s.id, s.session_id, s.user_id, s.username, s.ip_address, 
                           s.user_agent, s.device_info, s.created_at, s.last_activity,
                           s.expires_at, s.is_active,
                           u.full_name
                    FROM auth_sessions s
                    LEFT JOIN auth_users u ON LOWER(s.username) = LOWER(u.username)
                    WHERE s.is_active = true
                    ORDER BY s.last_activity DESC
                    LIMIT %s;
                    """,
                    (limit,),
                )
                return cur.fetchall()

    def get_user_sessions(self, username: str) -> list:
        """Get all active sessions for a specific user."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT id, session_id, ip_address, user_agent, device_info,
                           created_at, last_activity, expires_at
                    FROM auth_sessions
                    WHERE LOWER(username) = LOWER(%s) AND is_active = true
                    ORDER BY last_activity DESC;
                    """,
                    (username.strip(),),
                )
                return cur.fetchall()

    def delete_session(self, session_id: str) -> bool:
        """Deactivate a session (force logout)."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET is_active = false
                    WHERE session_id = %s
                    RETURNING id;
                    """,
                    (session_id,),
                )
                result = cur.fetchone()
            conn.commit()
        if result:
            logger.info(f"🚫 Session terminated: {session_id[:16]}...")
        return result is not None

    def end_session(self, session_id: str) -> Optional[str]:
        """End an active session. Returns its username, or None if unknown or already ended."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET is_active = false
                    WHERE session_id = %s AND is_active = true
                    RETURNING username;
                    """,
                    (session_id,),
                )
                row = cur.fetchone()
            conn.commit()
        return row[0] if row else None

    def delete_user_sessions(self, username: str) -> int:
        """Deactivate all sessions for a user (force logout all devices)."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET is_active = false
                    WHERE LOWER(username) = LOWER(%s) AND is_active = true
                    RETURNING id;
                    """,
                    (username.strip(),),
                )
                count = cur.rowcount
            conn.commit()
        logger.info(f"🚫 Terminated {count} sessions for user: {username}")
        return count

    def update_session_activity(self, session_id: str) -> None:
        """Update last activity timestamp for a session."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET last_activity = timezone('utc', now())
                    WHERE session_id = %s AND is_active = true;
                    """,
                    (session_id,),
                )
            conn.commit()

    def touch_session(self, session_id: str) -> bool:
        """Record activity on a live session. Returns False if it is ended, expired or unknown."""
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET last_activity = timezone('utc', now())
                    WHERE session_id = %s
                      AND is_active = true
                      AND (expires_at IS NULL OR expires_at > timezone('utc', now()))
                    RETURNING id;
                    """,
                    (session_id,),
                )
                result = cur.fetchone()
            conn.commit()
        return result is not None

    def cleanup_expired_sessions(self, idle_minutes: Optional[int] = None) -> int:
        """Mark expired sessions inactive, plus non-'remember me' sessions idle longer than idle_minutes.

        The browser heartbeat keeps last_activity fresh, so an idle session is one whose
        tab was closed without logging out.
        """
        if idle_minutes is None:
            try:
                idle_minutes = int(os.getenv('AUTH_SESSION_IDLE_MINUTES', '30'))
            except ValueError:
                idle_minutes = 30
        with self._get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE auth_sessions
                    SET is_active = false
                    WHERE is_active = true
                      AND (
                        expires_at < timezone('utc', now())
                        OR (
                          %s > 0
                          AND COALESCE(remember, false) = false
                          AND last_activity < timezone('utc', now()) - make_interval(mins => %s)
                        )
                      )
                    RETURNING id;
                    """,
                    (idle_minutes, idle_minutes),
                )
                count = cur.rowcount
            conn.commit()
        if count > 0:
            logger.info(f"🧹 Cleaned up {count} expired sessions")
        return count

    def get_session_stats(self) -> Dict[str, Any]:
        """Get session statistics for admin dashboard."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                # Total registered users
                cur.execute("SELECT COUNT(*) as count FROM auth_users;")
                total_users = cur.fetchone()["count"]
                
                # Active sessions
                cur.execute("SELECT COUNT(*) as count FROM auth_sessions WHERE is_active = true;")
                active_sessions = cur.fetchone()["count"]
                
                # Unique users with active sessions
                cur.execute("""
                    SELECT COUNT(DISTINCT LOWER(username)) as count 
                    FROM auth_sessions WHERE is_active = true;
                """)
                active_users = cur.fetchone()["count"]
                
                # Logins today
                cur.execute("""
                    SELECT COUNT(*) as count FROM auth_events 
                    WHERE event_type = 'login' AND success = true
                    AND created_at >= CURRENT_DATE;
                """)
                logins_today = cur.fetchone()["count"]
                
                # Signups today
                cur.execute("""
                    SELECT COUNT(*) as count FROM auth_events 
                    WHERE event_type = 'signup' AND success = true
                    AND created_at >= CURRENT_DATE;
                """)
                signups_today = cur.fetchone()["count"]
                
                # Failed logins today
                cur.execute("""
                    SELECT COUNT(*) as count FROM auth_events 
                    WHERE event_type = 'login' AND success = false
                    AND created_at >= CURRENT_DATE;
                """)
                failed_logins_today = cur.fetchone()["count"]
                
                return {
                    "total_users": total_users,
                    "active_sessions": active_sessions,
                    "active_users": active_users,
                    "logins_today": logins_today,
                    "signups_today": signups_today,
                    "failed_logins_today": failed_logins_today,
                }

    def get_all_users(self, limit: int = 100, offset: int = 0) -> list:
        """Get all registered users for admin dashboard."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(
                    """
                    SELECT u.id, u.full_name, u.username, u.created_at, u.extra_metadata,
                           (SELECT COUNT(*) FROM auth_sessions s 
                            WHERE LOWER(s.username) = LOWER(u.username) AND s.is_active = true) as active_sessions,
                           (SELECT MAX(created_at) FROM auth_events e 
                            WHERE LOWER(e.username) = LOWER(u.username) AND e.event_type = 'login' AND e.success = true) as last_login
                    FROM auth_users u
                    ORDER BY u.created_at DESC
                    LIMIT %s OFFSET %s;
                    """,
                    (limit, offset),
                )
                return cur.fetchall()

    def get_auth_events(self, limit: int = 50, event_type: Optional[str] = None) -> list:
        """Get recent auth events for admin dashboard."""
        with self._get_connection() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if event_type:
                    cur.execute(
                        """
                        SELECT id, username, event_type, success, ip_address, user_agent, note, created_at
                        FROM auth_events
                        WHERE event_type = %s
                        ORDER BY created_at DESC
                        LIMIT %s;
                        """,
                        (event_type, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, username, event_type, success, ip_address, user_agent, note, created_at
                        FROM auth_events
                        ORDER BY created_at DESC
                        LIMIT %s;
                        """,
                        (limit,),
                    )
                return cur.fetchall()


# Lazily instantiate a singleton repository for consumers that don't need custom wiring
_repository_instance: UserRepository | None = None


def get_repository() -> UserRepository:
    global _repository_instance
    if _repository_instance is None:
        _repository_instance = UserRepository()
    return _repository_instance
