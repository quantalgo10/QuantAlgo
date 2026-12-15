"""
Redis Tick Buffer for High-Performance MCX Options Trading
Provides microsecond-latency tick processing with QuestDB persistence
"""
import redis
import json
import time
import logging
import threading
import os
import psycopg2
from psycopg2.extras import execute_batch
from datetime import datetime, timedelta
import pandas as pd
import pytz
from typing import Dict, List, Optional, Callable
import traceback

logger = logging.getLogger(__name__)

class RedisTickBuffer:
    """High-performance Redis-based tick buffer with streams and pub/sub"""
    
    def __init__(self, redis_config: Dict):
        """
        Initialize Redis tick buffer
        
        Args:
            redis_config: Dict with 'host', 'port', 'db', 'password' keys
        """
        self.redis_config = redis_config
        self.redis_client = None
        self.pubsub = None
        
        # Stream and key configurations
        self.tick_stream = "tick_stream"
        self.tick_buffer_key = "tick_buffer"
        self.latest_ticks_key = "latest_ticks"
        
        # Performance settings
        self.max_stream_length = 10000  # Keep last 10K ticks in stream (reduced for faster rotation)
        self.buffer_ttl = 3600  # 1 hour TTL for cached data
        self.batch_size = 1000  # Batch size for QuestDB writes
        self.auto_flush_threshold = 8000  # Auto-flush when stream reaches 8K (80% of max)
        self.backup_to_postgres = True  # Enable PostgreSQL backup before flush
        
        # Threading
        self.running = False
        self.cleanup_thread = None
        self.batch_thread = None
        
        # Callbacks
        self.strategy_callback = None
        self.questdb_manager = None
        self.postgres_backup = None  # PostgreSQL connection for backtesting data
        
        # Performance metrics
        self.metrics = {
            'ticks_processed': 0,
            'ticks_per_second': 0,
            'last_tick_time': None,
            'redis_errors': 0,
            'questdb_writes': 0,
            'postgres_backups': 0,
            'auto_flushes': 0
        }
        
        # Thread safety (v9.3)
        self._metrics_lock = threading.Lock()
        self._flush_lock = threading.Lock()  # serialize backup+flush (avoids PG deadlocks)
        self._strategy_callback_errors = 0
        
        self._connect()
        self._init_postgres()  # Auto-initialize PostgreSQL for backtesting
    
    def _connect(self):
        """Connect to Redis with retry logic"""
        try:
            self.redis_client = redis.Redis(
                host=self.redis_config['host'],
                port=self.redis_config['port'],
                db=self.redis_config['db'],
                password=self.redis_config.get('password'),
                decode_responses=True,
                socket_connect_timeout=5,
                socket_timeout=5,
                retry_on_timeout=True,
                health_check_interval=30
            )
            
            # Test connection
            self.redis_client.ping()
            logger.info(f"✅ Redis connected: {self.redis_config['host']}:{self.redis_config['port']}")
            
            # Initialize pub/sub
            self.pubsub = self.redis_client.pubsub()
            
        except Exception as e:
            logger.error(f"❌ Redis connection failed: {e}")
            raise
    
    def _init_postgres(self, max_retries: int = 3):
        """Auto-initialize PostgreSQL connection from environment variables with retry logic (v9.3)"""
        # Get PostgreSQL credentials from environment
        db_host = os.getenv('DB_HOST', 'localhost')
        db_port = os.getenv('DB_PORT', '5432')
        db_name = os.getenv('DB_NAME', 'quantalgo_db')
        db_user = os.getenv('DB_USER', 'postgres')
        db_password = os.getenv('DB_PASSWORD', 'postgres')
        
        for attempt in range(max_retries):
            try:
                logger.info(f"🔌 Connecting to PostgreSQL: {db_user}@{db_host}:{db_port}/{db_name} (attempt {attempt + 1}/{max_retries})")
                
                # Establish connection
                self.postgres_backup = psycopg2.connect(
                    host=db_host,
                    port=int(db_port),
                    database=db_name,
                    user=db_user,
                    password=db_password,
                    connect_timeout=10
                )
                self.postgres_backup.autocommit = False
                
                # Create tick_history table if not exists
                with self.postgres_backup.cursor() as cur:
                    cur.execute("""
                        CREATE TABLE IF NOT EXISTS tick_history (
                            id SERIAL PRIMARY KEY,
                            token VARCHAR(50),
                            symbol VARCHAR(100),
                            exchange VARCHAR(20),
                            ltp DECIMAL(10, 2),
                            volume BIGINT,
                            oi BIGINT,
                            timestamp TIMESTAMP WITH TIME ZONE,
                            raw_data JSONB,
                            archived_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
                        )
                    """)
                    
                    # Add missing columns if table was created with old schema
                    for col_def in [
                        ("exchange", "VARCHAR(20)"),
                        ("oi", "BIGINT"),
                        ("raw_data", "JSONB"),
                        ("archived_at", "TIMESTAMP WITH TIME ZONE DEFAULT NOW()")
                    ]:
                        try:
                            cur.execute(f"ALTER TABLE tick_history ADD COLUMN IF NOT EXISTS {col_def[0]} {col_def[1]}")
                        except Exception:
                            pass  # Column already exists
                    
                    # Create indexes for fast backtesting queries
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_tick_token ON tick_history(token)")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_tick_symbol ON tick_history(symbol)")
                    cur.execute("CREATE INDEX IF NOT EXISTS idx_tick_composite ON tick_history(token, symbol, timestamp DESC)")
                    
                    self.postgres_backup.commit()
                
                logger.info("✅ PostgreSQL backup initialized successfully")
                return  # Success, exit the retry loop
                
            except Exception as e:
                logger.warning(f"⚠️ PostgreSQL connection attempt {attempt + 1} failed: {e}")
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # Exponential backoff: 1s, 2s, 4s
                    logger.info(f"⏳ Retrying in {wait_time}s...")
                    time.sleep(wait_time)
                else:
                    logger.warning(f"⚠️ PostgreSQL backup disabled after {max_retries} attempts: {e}")
                    logger.warning("📊 Tick history will NOT be saved (Redis-only mode)")
                    self.postgres_backup = None
                    self.backup_to_postgres = False
    
    def start(self):
        """Start Redis tick buffer processing"""
        if self.running:
            return
            
        self.running = True
        
        # Start cleanup thread for stream management
        self.cleanup_thread = threading.Thread(target=self._cleanup_worker, daemon=True)
        self.cleanup_thread.start()
        
        # Start batch processing thread for QuestDB writes
        self.batch_thread = threading.Thread(target=self._batch_worker, daemon=True)
        self.batch_thread.start()
        
        logger.info("🚀 Redis tick buffer started")
    
    def stop(self):
        """Stop Redis tick buffer processing"""
        self.running = False
        
        if self.cleanup_thread:
            self.cleanup_thread.join(timeout=5)
        if self.batch_thread:
            self.batch_thread.join(timeout=5)
            
        if self.pubsub:
            self.pubsub.close()
            
        logger.info("🛑 Redis tick buffer stopped")
    
    def add_tick(self, tick_data: Dict) -> bool:
        """
        Add tick to Redis buffer with ultra-fast processing
        
        Args:
            tick_data: Tick data dictionary
            
        Returns:
            bool: Success status
        """
        try:
            start_time = time.time()
            
            # Enhanced timestamp handling - Handle both epoch ms and ISO string timestamps
            if 'exchange_timestamp' in tick_data:
                exch_ts = tick_data['exchange_timestamp']
                IST = pytz.timezone('Asia/Kolkata')
                
                if isinstance(exch_ts, (int, float)):
                    utc_timestamp = datetime.fromtimestamp(float(exch_ts) / 1000, tz=pytz.UTC)
                elif isinstance(exch_ts, str):
                    try:
                        # Try parsing as integer string (epoch ms)
                        utc_timestamp = datetime.fromtimestamp(float(exch_ts) / 1000, tz=pytz.UTC)
                    except ValueError:
                        # Parse as ISO string
                        utc_timestamp = pd.to_datetime(exch_ts).tz_convert('UTC') if pd.to_datetime(exch_ts).tzinfo else pd.to_datetime(exch_ts).tz_localize('UTC')
                else:
                    # Fallback: use current time
                    utc_timestamp = datetime.now(pytz.UTC)
                
                ist_timestamp = utc_timestamp.astimezone(IST)
                tick_data['timestamp'] = ist_timestamp.isoformat()
            elif 'timestamp' not in tick_data:
                # Add timestamp if not present
                tick_data['timestamp'] = datetime.now(pytz.UTC).isoformat()
            
            # Serialize tick data
            tick_json = json.dumps(tick_data, default=str)
            
            # 🚀 PERFORMANCE FIX: Use Redis Pipeline to reduce network round-trips
            # Combine 9 separate commands into 1 atomic batch
            pipe = self.redis_client.pipeline()
            
            # 1. Add to Stream
            pipe.xadd(
                self.tick_stream,
                {'data': tick_json},
                maxlen=self.max_stream_length,
                approximate=True
            )
            
            # 2. Increment total ticks
            total_ticks_key = 'total_ticks_processed'
            pipe.incr(total_ticks_key)
            pipe.expire(total_ticks_key, 86400)
            
            # 3. Update TPS window
            tps_window_key = 'tps_window'
            current_time = time.time()
            pipe.lpush(tps_window_key, current_time)
            pipe.ltrim(tps_window_key, 0, 9)
            pipe.expire(tps_window_key, 60)
            
            # 4. Update latest tick cache
            token = tick_data.get('token', 'unknown')
            pipe.hset(
                self.latest_ticks_key,
                token,
                tick_json
            )
            pipe.expire(self.latest_ticks_key, self.buffer_ttl)
            
            # 5. Publish to subscribers
            pipe.publish(f"tick:{token}", tick_json)
            
            # Execute all commands in one go
            pipe.execute()
            
            # Update metrics (thread-safe, v9.3)
            with self._metrics_lock:
                self.metrics['ticks_processed'] += 1
                self.metrics['last_tick_time'] = time.time()
                
                # Calculate TPS
                processing_time = time.time() - start_time
                if processing_time > 0:
                    self.metrics['ticks_per_second'] = 1.0 / processing_time
            
            # Trigger strategy callback for real-time processing
            if self.strategy_callback:
                try:
                    self.strategy_callback(tick_data)
                    # Reset error counter on success (thread-safe)
                    with self._metrics_lock:
                        self._strategy_callback_errors = 0
                except Exception as e:
                    # Track consecutive errors (thread-safe)
                    with self._metrics_lock:
                        self._strategy_callback_errors += 1
                        error_count = self._strategy_callback_errors
                    
                    logger.error(f"❌ Strategy callback error ({error_count}x): {e}")
                    
                    # 🚨 ALERT after 5 consecutive failures
                    if error_count >= 5:
                        logger.critical(f"🚨 CRITICAL: Strategy callback failing repeatedly! Signals may have stopped. Error: {e}")
                        # Reset counter to avoid spam, but this is a critical alert
                        with self._metrics_lock:
                            self._strategy_callback_errors = 0
            
            return True
            
        except Exception as e:
            with self._metrics_lock:
                self.metrics['redis_errors'] += 1
            logger.error(f"❌ Redis tick add failed: {e}")
            return False
    
    def get_latest_tick(self, token: str) -> Optional[Dict]:
        """Get latest tick for a specific token"""
        try:
            tick_json = self.redis_client.hget(self.latest_ticks_key, token)
            if tick_json:
                return json.loads(tick_json)
            return None
        except Exception as e:
            logger.error(f"❌ Redis get latest tick failed: {e}")
            return None
    
    def get_recent_ticks(self, token: str = None, count: int = 100) -> List[Dict]:
        """Get recent ticks from stream - using token to avoid duplicates"""
        try:
            # Get from stream
            stream_data = self.redis_client.xrevrange(
                self.tick_stream,
                count=count
            )
            
            ticks = []
            for stream_id, fields in stream_data:
                try:
                    tick_data = json.loads(fields['data'])
                    if token is None:
                        ticks.append(tick_data)
                    elif tick_data.get('token') == token:
                        # Filter by token only to avoid duplicates
                        ticks.append(tick_data)
                except json.JSONDecodeError:
                    continue
            
            return ticks
            
        except Exception as e:
            logger.error(f"❌ Redis get recent ticks failed: {e}")
            return []
    
    def get_tick_stream_length(self) -> int:
        """Get current stream length"""
        try:
            return self.redis_client.xlen(self.tick_stream)
        except Exception as e:
            logger.error(f"❌ Redis stream length check failed: {e}")
            return 0
    
    def register_strategy_callback(self, callback: Callable):
        """Register callback for real-time strategy processing"""
        self.strategy_callback = callback
        logger.info("📈 Strategy callback registered for real-time processing")
    
    def set_questdb_manager(self, questdb_manager):
        """Set QuestDB manager for persistent storage"""
        self.questdb_manager = questdb_manager
        logger.info("💾 QuestDB manager set for persistent storage")
    
    def set_postgres_backup(self, postgres_connection):
        """Set PostgreSQL connection for backtesting data backup"""
        self.postgres_backup = postgres_connection
        logger.info("💾 PostgreSQL backup enabled for backtesting data")
    
    def _ensure_postgres_conn(self) -> bool:
        """Reconnect PostgreSQL backup connection if closed."""
        if not self.backup_to_postgres:
            return False
        try:
            if self.postgres_backup is not None and self.postgres_backup.closed == 0:
                self.postgres_backup.rollback()  # clear aborted txn state
                return True
        except Exception:
            self.postgres_backup = None
        # Re-init (schema already exists)
        try:
            db_host = os.getenv('DB_HOST', 'localhost')
            db_port = os.getenv('DB_PORT', '5432')
            db_name = os.getenv('DB_NAME', 'quantalgo_db')
            db_user = os.getenv('DB_USER', 'postgres')
            db_password = os.getenv('DB_PASSWORD', 'postgres')
            self.postgres_backup = psycopg2.connect(
                host=db_host,
                port=int(db_port),
                database=db_name,
                user=db_user,
                password=db_password,
                connect_timeout=10,
            )
            self.postgres_backup.autocommit = False
            return True
        except Exception as e:
            logger.error(f"❌ PostgreSQL reconnect failed: {e}")
            self.postgres_backup = None
            return False

    def _backup_to_postgres(self, ticks: List[Dict]) -> bool:
        """Backup ticks to PostgreSQL for backtesting (INSERT only — no DDL).

        Schema/indexes are created once in _init_postgres. Running CREATE INDEX
        alongside concurrent INSERTs caused RowExclusiveLock deadlocks.
        """
        if not ticks:
            return False
        if not self._ensure_postgres_conn():
            return False

        insert_query = """
            INSERT INTO tick_history (token, symbol, exchange, ltp, volume, oi, timestamp, raw_data)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        values = [
            (
                tick.get('token'),
                tick.get('symbol'),
                tick.get('exchange'),
                tick.get('ltp'),
                tick.get('volume'),
                tick.get('oi'),
                tick.get('timestamp'),
                json.dumps(tick),
            )
            for tick in ticks
        ]

        max_attempts = 4
        for attempt in range(1, max_attempts + 1):
            try:
                with self.postgres_backup.cursor() as cur:
                    # Smaller pages reduce lock hold time under contention
                    execute_batch(cur, insert_query, values, page_size=500)
                self.postgres_backup.commit()
                self.metrics['postgres_backups'] += len(ticks)
                logger.info(f"💾 Backed up {len(ticks)} ticks to PostgreSQL for backtesting")
                return True
            except Exception as e:
                err = str(e).lower()
                try:
                    self.postgres_backup.rollback()
                except Exception:
                    self.postgres_backup = None
                is_deadlock = 'deadlock' in err
                if is_deadlock and attempt < max_attempts:
                    wait = 0.25 * (2 ** (attempt - 1))
                    logger.warning(
                        f"⚠️ tick_history deadlock (attempt {attempt}/{max_attempts}) — retry in {wait:.2f}s"
                    )
                    time.sleep(wait)
                    if not self._ensure_postgres_conn():
                        return False
                    continue
                logger.error(f"❌ PostgreSQL backup failed: {e}")
                return False
        return False
    
    def flush_old_ticks(self, force: bool = False) -> int:
        """
        Flush old ticks from Redis stream (with PostgreSQL backup)
        
        Args:
            force: Force flush regardless of threshold
            
        Returns:
            int: Number of ticks flushed
        """
        # Serialize flushes — concurrent backups deadlocked on tick_history
        if not self._flush_lock.acquire(blocking=False):
            logger.info("⏭️ Flush already in progress — skipping overlapping flush")
            return 0
        try:
            stream_length = self.get_tick_stream_length()
            logger.info(f"🔍 Flush check: stream_length={stream_length}, threshold={self.auto_flush_threshold}, force={force}")
            
            # Check if flush is needed
            if not force and stream_length < self.auto_flush_threshold:
                logger.debug(f"⏭️ Skipping flush: {stream_length} < {self.auto_flush_threshold}")
                return 0
            
            logger.warning(f"🧹 AUTO-FLUSH TRIGGERED: {stream_length} ticks in stream (threshold: {self.auto_flush_threshold})")
            
            # Backup to PostgreSQL before flushing
            backup_success = False
            backup_required = self.backup_to_postgres and (
                self.postgres_backup is not None or self._ensure_postgres_conn()
            )
            
            if backup_required:
                logger.info(f"💾 Backing up {stream_length} ticks to PostgreSQL...")
                all_ticks = self.get_recent_ticks(count=stream_length)
                backup_success = self._backup_to_postgres(all_ticks)
                if backup_success:
                    logger.info(f"✅ PostgreSQL backup successful: {len(all_ticks)} ticks archived")
                else:
                    # 🚨 CRITICAL FIX (v9.3): Don't delete data if backup fails!
                    logger.error(f"❌ PostgreSQL backup FAILED - ABORTING FLUSH to prevent data loss!")
                    logger.error(f"⚠️ {stream_length} ticks retained in Redis until backup succeeds")
                    return 0  # Don't flush if backup failed
            else:
                # No backup configured - check if this is intentional
                if force:
                    logger.warning(f"⚠️ PostgreSQL backup disabled - force flushing {stream_length} ticks (data will be lost)")
                else:
                    # For auto-flush without backup, use XTRIM to keep some data instead of deleting all
                    logger.warning(f"⚠️ No PostgreSQL backup configured - using XTRIM to keep latest {self.max_stream_length // 2} ticks")
                    trim_count = self.redis_client.xtrim(self.tick_stream, maxlen=self.max_stream_length // 2, approximate=True)
                    self.metrics['auto_flushes'] += 1
                    logger.info(f"✅ Trimmed ~{trim_count} old ticks from Redis (retained latest)")
                    return trim_count
            
            # Only delete if backup succeeded
            if backup_success:
                self.redis_client.delete(self.tick_stream)
                self.metrics['auto_flushes'] += 1
                logger.info(f"✅ Flushed {stream_length} old ticks from Redis (backed up to PostgreSQL)")
                return stream_length
            
            return 0
            
        except Exception as e:
            logger.error(f"❌ Redis flush failed: {e}", exc_info=True)
            return 0
        finally:
            self._flush_lock.release()
    
    def query_historical_ticks(self, token: str = None, symbol: str = None, 
                              start_time: str = None, end_time: str = None, 
                              limit: int = 1000) -> List[Dict]:
        """
        Query historical ticks from PostgreSQL for backtesting
        
        Args:
            token: Filter by token (e.g., '467020')
            symbol: Filter by symbol (e.g., 'CRUDEOIL17NOV255300CE')
            start_time: Start timestamp (ISO format or 'YYYY-MM-DD HH:MM:SS')
            end_time: End timestamp (ISO format or 'YYYY-MM-DD HH:MM:SS')
            limit: Max number of records (default 1000)
            
        Returns:
            List of tick dictionaries
            
        Example:
            # By token
            ticks = query_historical_ticks(token='467020', start_time='2025-11-01', end_time='2025-11-14')
            
            # By symbol
            ticks = query_historical_ticks(symbol='CRUDEOIL17NOV255300CE', start_time='2025-11-14 09:00:00')
            
            # By both
            ticks = query_historical_ticks(token='467020', symbol='CRUDEOIL17NOV255300CE', limit=5000)
        """
        if not self.postgres_backup:
            logger.warning("PostgreSQL backup not configured - cannot query historical ticks")
            return []
        
        try:
            with self.postgres_backup.cursor() as cur:
                # Build dynamic query
                query = "SELECT * FROM tick_history WHERE 1=1"
                params = []
                
                if token:
                    query += " AND token = %s"
                    params.append(token)
                
                if symbol:
                    query += " AND symbol = %s"
                    params.append(symbol)
                
                if start_time:
                    query += " AND timestamp >= %s"
                    params.append(start_time)
                
                if end_time:
                    query += " AND timestamp <= %s"
                    params.append(end_time)
                
                query += " ORDER BY timestamp DESC LIMIT %s"
                params.append(limit)
                
                cur.execute(query, params)
                rows = cur.fetchall()
                
                # Convert to list of dicts
                if rows:
                    columns = [desc[0] for desc in cur.description]
                    ticks = [dict(zip(columns, row)) for row in rows]
                    logger.info(f"📊 Retrieved {len(ticks)} historical ticks from PostgreSQL")
                    return ticks
                
                return []
                
        except Exception as e:
            logger.error(f"❌ PostgreSQL query failed: {e}")
            return []
    
    def _cleanup_worker(self):
        """Background worker for Redis cleanup with auto-flush"""
        logger.info("🧹 Cleanup worker started - checking every 60 seconds")
        
        while self.running:
            try:
                # Check stream length
                stream_length = self.get_tick_stream_length()
                logger.info(f"🔍 Cleanup check: stream={stream_length}/{self.max_stream_length}, threshold={self.auto_flush_threshold}")
                
                # Auto-flush if threshold reached
                if stream_length >= self.auto_flush_threshold:
                    logger.warning(f"⚠️ THRESHOLD REACHED! Stream at {stream_length}/{self.max_stream_length} - triggering auto-flush")
                    flushed = self.flush_old_ticks(force=False)
                    logger.info(f"✅ Auto-flush completed: {flushed} ticks removed")
                else:
                    logger.debug(f"✓ Stream healthy: {stream_length} < {self.auto_flush_threshold} (no flush needed)")
                
                # Trim stream to max length (fallback safety)
                self.redis_client.xtrim(
                    self.tick_stream,
                    maxlen=self.max_stream_length,
                    approximate=True
                )
                
                # Clean up expired keys
                current_time = time.time()
                if self.metrics['last_tick_time'] and (current_time - self.metrics['last_tick_time']) > self.buffer_ttl:
                    # Reset TPS if no recent activity
                    self.metrics['ticks_per_second'] = 0
                
                time.sleep(60)  # Clean up every minute
                
            except Exception as e:
                logger.error(f"❌ Redis cleanup error: {e}")
                time.sleep(10)
    
    def _batch_worker(self):
        """Background worker for batching ticks to QuestDB"""
        batch_buffer = []
        last_write = time.time()
        
        while self.running:
            try:
                # Get recent ticks that haven't been written to QuestDB
                recent_ticks = self.get_recent_ticks(count=self.batch_size)
                
                if recent_ticks and self.questdb_manager:
                    # Filter new ticks (basic approach - could be improved with tracking)
                    new_ticks = recent_ticks[:min(len(recent_ticks), self.batch_size)]
                    
                    if new_ticks:
                        # Batch write to QuestDB
                        for tick in new_ticks:
                            try:
                                self.questdb_manager.process_tick(tick)
                            except Exception as e:
                                logger.warning(f"QuestDB write error: {e}")
                        
                        self.metrics['questdb_writes'] += len(new_ticks)
                        logger.debug(f"📊 Batched {len(new_ticks)} ticks to QuestDB")
                
                time.sleep(1)  # Batch every second
                
            except Exception as e:
                logger.error(f"❌ Redis batch worker error: {e}")
                time.sleep(5)
    
    def get_metrics(self) -> Dict:
        """Get performance metrics"""
        try:
            memory_usage = self.redis_client.memory_usage(self.tick_stream) or 0
            stream_length = self.get_tick_stream_length()
            
            return {
                **self.metrics,
                'stream_length': stream_length,
                'memory_usage_bytes': memory_usage,
                'memory_usage_mb': round(memory_usage / 1024 / 1024, 2),
                'redis_connected': self.redis_client.ping() if self.redis_client else False
            }
        except Exception as e:
            logger.error(f"❌ Redis metrics error: {e}")
            return self.metrics


class HybridTickManager:
    """Hybrid Redis + QuestDB tick management system with PostgreSQL backup"""
    
    def __init__(self, redis_config: Dict, questdb_manager=None, postgres_conn=None):
        """
        Initialize hybrid tick manager
        
        Args:
            redis_config: Redis connection configuration
            questdb_manager: Optional QuestDB manager instance
            postgres_conn: Optional PostgreSQL connection for backtesting backup (DEPRECATED - auto-inits now)
        """
        self.redis_buffer = RedisTickBuffer(redis_config)
        self.questdb_manager = questdb_manager
        
        # Connect Redis and QuestDB
        if self.questdb_manager:
            self.redis_buffer.questdb_manager = self.questdb_manager
        
        # PostgreSQL auto-initializes in RedisTickBuffer.__init__ via _init_postgres()
        # No need to pass postgres_conn anymore - reads from environment variables
        
        logger.info("🔥 Hybrid Redis + QuestDB + PostgreSQL tick manager initialized")
    
    def start(self):
        """Start hybrid tick management"""
        self.redis_buffer.start()
        logger.info("🚀 Hybrid tick manager started")
    
    def stop(self):
        """Stop hybrid tick management"""
        self.redis_buffer.stop()
        logger.info("🛑 Hybrid tick manager stopped")
    
    def process_tick(self, tick_data: Dict):
        """Process tick through hybrid system"""
        # Add to Redis for ultra-fast access
        self.redis_buffer.add_tick(tick_data)
        
        # Always add to QuestDB (no fallback logic)
        if self.questdb_manager:
            self.questdb_manager.add_tick(tick_data)
    
    def get_latest_tick(self, token: str) -> Optional[Dict]:
        """Get latest tick from Redis only - using token to avoid duplicates"""
        return self.redis_buffer.get_latest_tick(token)
    
    def get_recent_ticks(self, token: str = None, count: int = 100, limit: int = None) -> List[Dict]:
        """Get recent ticks from Redis only - using token to avoid duplicates"""
        # Support both 'count' and 'limit' parameters for compatibility
        actual_count = limit if limit is not None else count
        return self.redis_buffer.get_recent_ticks(token, actual_count)
    
    def register_strategy_callback(self, callback: Callable):
        """Register strategy callback for real-time processing"""
        self.redis_buffer.register_strategy_callback(callback)
    
    def flush_old_ticks(self, force: bool = False) -> int:
        """Manually trigger flush of old ticks"""
        return self.redis_buffer.flush_old_ticks(force=force)
    
    def query_historical_ticks(self, token: str = None, symbol: str = None,
                              start_time: str = None, end_time: str = None,
                              limit: int = 1000) -> List[Dict]:
        """
        Query historical ticks from PostgreSQL for backtesting
        
        Args:
            token: Filter by token (e.g., '467020')
            symbol: Filter by symbol (e.g., 'CRUDEOIL17NOV255300CE')
            start_time: Start timestamp (ISO format or 'YYYY-MM-DD HH:MM:SS')
            end_time: End timestamp (ISO format or 'YYYY-MM-DD HH:MM:SS')
            limit: Max number of records (default 1000)
            
        Returns:
            List of tick dictionaries
            
        Example:
            # By token
            manager.query_historical_ticks(token='467020', start_time='2025-11-01', end_time='2025-11-14')
            
            # By symbol
            manager.query_historical_ticks(symbol='CRUDEOIL17NOV255300CE', start_time='2025-11-14 09:00:00')
            
            # By both for precision
            manager.query_historical_ticks(token='467020', symbol='CRUDEOIL17NOV255300CE', limit=5000)
        """
        return self.redis_buffer.query_historical_ticks(token, symbol, start_time, end_time, limit)
    
    def get_status(self) -> Dict:
        """Get comprehensive system status"""
        redis_metrics = self.redis_buffer.get_metrics()
        
        status = {
            'redis': redis_metrics,
            'questdb': {
                'connected': self.questdb_manager is not None,
                'manager_type': type(self.questdb_manager).__name__ if self.questdb_manager else None
            },
            'hybrid': {
                'active': True,
                'mode': 'redis_primary_questdb_persistent'
            }
        }
        
        return status
