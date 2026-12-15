#!/usr/bin/env python3
"""
🔗 PostgreSQL Connection Pool Singleton (v9.0 - Production Safety)

Provides a thread-safe connection pool for PostgreSQL.
Use this instead of creating individual psycopg2.connect() calls.

Benefits:
- Connection reuse (no overhead per query)
- Automatic connection recovery
- Thread-safe access
- Connection limit enforcement
- Health monitoring

Usage:
    from src.core.db_pool import get_connection, release_connection, get_pool
    
    # Option 1: Context manager (recommended)
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM instruments")
        results = cursor.fetchall()
    
    # Option 2: Manual management
    conn = get_connection()
    try:
        # use connection
    finally:
        release_connection(conn)
    
    # Get pool stats
    stats = get_pool().get_stats()
"""

import os
import logging
import threading
import time
from typing import Optional
from contextlib import contextmanager

import psycopg2
from psycopg2 import pool
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class DatabasePool:
    """
    Thread-safe PostgreSQL connection pool singleton.
    
    Configuration via environment variables:
    - DB_HOST: PostgreSQL host (default: localhost)
    - DB_PORT: PostgreSQL port (default: 5432)
    - DB_NAME: Database name (default: quantalgo_db)
    - DB_USER: Database user (default: postgres)
    - DB_PASSWORD: Database password (default: postgres)
    - DB_POOL_MIN: Minimum connections (default: 2)
    - DB_POOL_MAX: Maximum connections (default: 10)
    """
    
    _instance: Optional['DatabasePool'] = None
    _lock = threading.Lock()
    
    def __new__(cls):
        """Singleton pattern - only one pool instance."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        """Initialize the connection pool."""
        if self._initialized:
            return
        
        self._pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None
        # 🔒 SECURITY: No hardcoded password defaults - must be set via environment
        db_password = os.getenv('DB_PASSWORD')
        if not db_password:
            logger.warning("⚠️ DB_PASSWORD not set - using empty password (development only)")
            db_password = ''
        
        self._config = {
            'host': os.getenv('DB_HOST', 'localhost'),
            'port': int(os.getenv('DB_PORT', 5432)),
            'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
            'user': os.getenv('DB_USER', 'postgres'),
            'password': db_password,
            'connect_timeout': 3,  # 🔒 Fail fast (v9.0)
        }
        self._min_conn = int(os.getenv('DB_POOL_MIN', 2))
        self._max_conn = int(os.getenv('DB_POOL_MAX', 10))
        
        # Stats
        self._stats = {
            'connections_created': 0,
            'connections_used': 0,
            'connection_errors': 0,
            'last_health_check': None,
            'pool_status': 'uninitialized'
        }
        
        self._initialize_pool()
        self._initialized = True
    
    def _initialize_pool(self):
        """Create the connection pool."""
        try:
            self._pool = pool.ThreadedConnectionPool(
                minconn=self._min_conn,
                maxconn=self._max_conn,
                **self._config
            )
            self._stats['pool_status'] = 'active'
            self._stats['connections_created'] = self._min_conn
            
            logger.info(
                f"🔗 PostgreSQL connection pool initialized: "
                f"min={self._min_conn}, max={self._max_conn}, "
                f"host={self._config['host']}:{self._config['port']}/{self._config['dbname']}"
            )
            
        except Exception as e:
            self._stats['pool_status'] = 'failed'
            self._stats['connection_errors'] += 1
            logger.error(f"❌ Failed to initialize connection pool: {e}")
            raise
    
    def get_connection(self) -> psycopg2.extensions.connection:
        """
        Get a connection from the pool.
        
        Returns:
            A PostgreSQL connection object
            
        Raises:
            psycopg2.PoolError: If pool is exhausted
            psycopg2.OperationalError: If connection fails
        """
        if not self._pool:
            raise RuntimeError("Connection pool not initialized")
        
        try:
            conn = self._pool.getconn()
            self._stats['connections_used'] += 1
            
            # Test connection health
            try:
                conn.cursor().execute("SELECT 1")
            except (psycopg2.OperationalError, psycopg2.InterfaceError):
                # Connection is dead, get a new one
                logger.warning("🔄 Stale connection detected, reconnecting...")
                self._pool.putconn(conn, close=True)
                conn = self._pool.getconn()
            
            return conn
            
        except pool.PoolError as e:
            self._stats['connection_errors'] += 1
            logger.error(f"❌ Pool exhausted: {e}")
            raise
        except Exception as e:
            self._stats['connection_errors'] += 1
            logger.error(f"❌ Connection error: {e}")
            raise
    
    def release_connection(self, conn: psycopg2.extensions.connection, close: bool = False):
        """
        Return a connection to the pool.
        
        Args:
            conn: The connection to release
            close: If True, close the connection instead of returning to pool
        """
        if self._pool and conn:
            try:
                # Rollback any uncommitted transaction
                if not conn.closed:
                    conn.rollback()
                self._pool.putconn(conn, close=close)
            except Exception as e:
                logger.warning(f"Error releasing connection: {e}")
    
    @contextmanager
    def connection(self):
        """
        Context manager for database connections.
        
        Usage:
            with pool.connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT ...")
        """
        conn = None
        try:
            conn = self.get_connection()
            yield conn
        except Exception:
            if conn and not conn.closed:
                conn.rollback()
            raise
        finally:
            if conn:
                self.release_connection(conn)
    
    def health_check(self) -> bool:
        """
        Check if the pool is healthy.
        
        Returns:
            True if pool is healthy, False otherwise
        """
        try:
            with self.connection() as conn:
                cursor = conn.cursor()
                cursor.execute("SELECT 1")
                cursor.fetchone()
            
            self._stats['last_health_check'] = time.time()
            return True
            
        except Exception as e:
            logger.error(f"❌ Health check failed: {e}")
            self._stats['connection_errors'] += 1
            return False
    
    def get_stats(self) -> dict:
        """Get pool statistics."""
        return {
            **self._stats,
            'config': {
                'host': self._config['host'],
                'port': self._config['port'],
                'database': self._config['dbname'],
                'min_connections': self._min_conn,
                'max_connections': self._max_conn
            }
        }
    
    def close(self):
        """Close all connections in the pool."""
        if self._pool:
            try:
                self._pool.closeall()
                self._stats['pool_status'] = 'closed'
                logger.info("🔒 Connection pool closed")
            except Exception as e:
                logger.error(f"Error closing pool: {e}")


# Module-level convenience functions
_pool: Optional[DatabasePool] = None


def get_pool() -> DatabasePool:
    """Get the singleton pool instance."""
    global _pool
    if _pool is None:
        _pool = DatabasePool()
    return _pool


def get_connection() -> psycopg2.extensions.connection:
    """Get a connection from the pool."""
    return get_pool().get_connection()


def release_connection(conn: psycopg2.extensions.connection, close: bool = False):
    """Release a connection back to the pool."""
    get_pool().release_connection(conn, close)


@contextmanager
def db_connection():
    """
    Context manager for database connections.
    
    Usage:
        from src.core.db_pool import db_connection
        
        with db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM instruments")
    """
    with get_pool().connection() as conn:
        yield conn


def db_health_check() -> bool:
    """Check database pool health."""
    return get_pool().health_check()


# Test the pool on import (optional - can be disabled)
if __name__ == "__main__":
    print("Testing PostgreSQL Connection Pool...")
    
    try:
        pool = get_pool()
        print(f"✅ Pool initialized: {pool.get_stats()}")
        
        # Test connection
        with db_connection() as conn:
            cursor = conn.cursor(cursor_factory=RealDictCursor)
            cursor.execute("SELECT COUNT(*) as count FROM instruments WHERE symbol LIKE '%CRUDEOIL%'")
            result = cursor.fetchone()
            print(f"✅ Query successful: {result['count']} CRUDEOIL instruments")
        
        # Health check
        healthy = db_health_check()
        print(f"✅ Health check: {'PASSED' if healthy else 'FAILED'}")
        
        # Stats
        print(f"📊 Pool stats: {pool.get_stats()}")
        
    except Exception as e:
        print(f"❌ Pool test failed: {e}")
        raise
