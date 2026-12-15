"""
High-Performance Database Manager for MCX Trading
- QuestDB: High-frequency tick data
- PostgreSQL: Trade logs and metadata
"""
import asyncio
import asyncpg
import pandas as pd
import logging
import os
from datetime import datetime, timedelta
import psycopg2
from psycopg2.extras import RealDictCursor
import threading
import queue
from queue import Queue
import time
from typing import Dict, List, Optional

# Try to import QuestDB
try:
    from questdb.ingress import Sender, Protocol, IngressError
    QUESTDB_AVAILABLE = True
except ImportError:
    QUESTDB_AVAILABLE = False

logger = logging.getLogger(__name__)

class QuestDBManager:
    """High-performance time-series database for tick data"""
    
    def __init__(self, host='localhost', port=9009, use_cloud=False):
        self.host = os.getenv('QUESTDB_ILP_HOST') or os.getenv('QUESTDB_HTTP_HOST') or host
        # Legacy TCP ILP port (9009). Modern questdb-python client writes via HTTP ILP on 9000.
        self.port = int(os.getenv('QUESTDB_ILP_PORT', str(port)))
        self.http_port = int(os.getenv('QUESTDB_HTTP_PORT', '9000'))
        self.use_cloud = use_cloud
        self.sender = None
        self.pg_connection = None
        self.tick_queue = Queue(maxsize=10000)
        self.batch_size = 100
        self.batch_timeout = 1.0  # seconds
        self.worker_thread = None
        self.running = False
        
        # PostgreSQL wire protocol connection for queries (v9.3 - env var support)
        self.pg_host = os.getenv('QUESTDB_PG_HOST', 'localhost')
        self.pg_port = int(os.getenv('QUESTDB_PG_PORT', '8812'))
        self.pg_user = os.getenv('QUESTDB_PG_USER', 'admin')
        self.pg_password = os.getenv('QUESTDB_PG_PASSWORD', 'quest')
        self.pg_database = os.getenv('QUESTDB_PG_DATABASE', 'qdb')
        
    def start(self):
        """Start the QuestDB connection and batch writer"""
        if not QUESTDB_AVAILABLE:
            raise Exception(
                "QuestDB client library not found (pip install questdb). "
                "QuestDB is REQUIRED — no in-memory fallback."
            )

        try:
            # 1. Connect to PostgreSQL wire protocol for queries and table management
            self._setup_pg_connection()
            if not self.pg_connection:
                raise Exception("Failed to connect to QuestDB via PostgreSQL wire protocol.")

            # 2. Setup tables
            self._setup_questdb_tables()

            # 3. Connect to ILP for high-speed ingestion (HTTP ILP on :9000)
            # NOTE: questdb.ingress.Sender is always falsy in bool(sender) — never use `if not self.sender`.
            conf = f"http::addr={self.host}:{self.http_port};"
            self.sender = Sender.from_conf(conf)
            self.sender.establish()
            
            # 4. Start the background batch writer thread
            self.running = True
            self.worker_thread = threading.Thread(target=self._batch_writer, daemon=True)
            self.worker_thread.start()
            logger.info(
                f"✅ QuestDB Manager started (ILP HTTP {self.host}:{self.http_port})"
            )

        except Exception as e:
            logger.error(f"❌ Failed to start QuestDB Manager: {e}")
            raise Exception(f"QuestDB is REQUIRED - cannot start without it: {e}")
            
    def stop(self):
        """Stop the QuestDB connection"""
        self.running = False
        if self.worker_thread:
            self.worker_thread.join(2.0)
        if self.sender is not None:
            try:
                self.sender.close()
            except Exception:
                pass
            self.sender = None
        if self.pg_connection:
            self.pg_connection.close()
            
    def queue_tick(self, tick_data: Dict):
        """Queue tick data for batch insertion to QuestDB"""
        # Sender.__bool__ is always False — compare to None explicitly
        if (not self.running) or (self.sender is None):
            raise Exception("QuestDB not available - cannot queue tick")
            
        # Queue for QuestDB
        try:
            self.tick_queue.put_nowait(tick_data)
        except queue.Full:
            # Queue is full, drop oldest tick and add new one
            try:
                self.tick_queue.get_nowait()
                self.tick_queue.put_nowait(tick_data)
            except (queue.Empty, queue.Full) as q_err:
                logger.warning(f"Cannot queue tick - QuestDB queue issue: {q_err}")
                raise Exception("Cannot queue tick - QuestDB queue full")
                 
    def _batch_writer(self):
        """Background worker to batch write ticks to QuestDB"""
        batch = []
        last_flush = time.time()
        
        while self.running:
            try:
                # Wait for tick or timeout
                try:
                    tick = self.tick_queue.get(timeout=0.1)
                    batch.append(tick)
                except queue.Empty:
                    pass  # No tick available, this is expected
                
                # Flush conditions
                should_flush = (
                    len(batch) >= self.batch_size or
                    (batch and time.time() - last_flush > self.batch_timeout)
                )
                
                if should_flush and batch:
                    logging.debug(f"Writer triggered flush for {len(batch)} ticks.")
                    self._flush_batch(batch)
                    batch.clear()
                    last_flush = time.time()
                    
            except Exception as e:
                logger.error(f"Batch writer error: {e}", exc_info=True)
                time.sleep(0.1)
                
    def _flush_batch(self, batch: List[Dict]):
        """Flush batch of ticks to QuestDB using modern client syntax"""
        if self.sender is None or not batch:
            return
            
        try:
            # Use a DataFrame for efficient insertion
            df = pd.DataFrame(batch)
            
            # Ensure correct types before sending
            df['timestamp'] = pd.to_datetime(df['timestamp'], utc=True)
            df['ltp'] = df['ltp'].astype(float)
            df['volume'] = df['volume'].astype(int)
            df['oi'] = df['oi'].astype(int)

            # Correctly handle optional columns that might not be in every tick dict
            for col in ['open', 'high', 'low']:
                if col not in df.columns:
                    df[col] = 0.0  # Assign a default float value
                else:
                    # Fill any potential NaNs from dicts that had the key but with a None value
                    df[col] = df[col].fillna(0.0)
            
            # Now, safely cast to the correct type
            df['open'] = df['open'].astype(float)
            df['high'] = df['high'].astype(float)
            df['low'] = df['low'].astype(float)

            # Persist token so chart hydrate can filter ATM CE/PE (avoid strike-mix spikes)
            if 'token' not in df.columns:
                df['token'] = ''
            else:
                df['token'] = df['token'].fillna('').astype(str)

            self.sender.dataframe(
                df,
                table_name='mcx_ticks',
                symbols=['symbol', 'type'],
                at='timestamp')
                    
            self.sender.flush()
            logger.info(f"✅ Flushed {len(batch)} ticks to QuestDB")
            
        except IngressError as e:
            logger.error(f"❌ QuestDB Ingress Error: {e}")
        except Exception as e:
            logger.error(f"❌ Failed to flush batch: {e}")
            logger.error(f"Data sample that failed: {batch[0] if batch else 'N/A'}")
            
    def get_ohlc_data(self, symbol: str, contract_type: str, 
                      interval: str = '1s', limit: int = 1000,
                      start_time: Optional[datetime] = None,
                      end_time: Optional[datetime] = None,
                      hours_back: Optional[int] = None) -> pd.DataFrame:
        """Get OHLC data for charting - optimized query.

        When start_time/end_time are provided, restricts the time range.
        If hours_back is provided, uses a relative window from now().
        Otherwise, no time filter is applied and LIMIT controls the result size.
        Intervals are mapped to QuestDB syntax (e.g., '1min' -> '1m').
        
        🔒 v9.3: Input validation added to prevent SQL injection.
        """
        try:
            # 🔒 v9.3: Validate inputs to prevent SQL injection
            # Only allow alphanumeric + underscore for symbol
            import re
            if not re.match(r'^[A-Za-z0-9_-]+$', symbol):
                logger.warning(f"⚠️ Invalid symbol format rejected: {symbol}")
                return pd.DataFrame()
            if contract_type not in ('CE', 'PE', 'FUT', 'SPOT', 'EQ'):
                logger.warning(f"⚠️ Invalid contract_type rejected: {contract_type}")
                return pd.DataFrame()
            # Bound limit to prevent abuse
            limit = min(max(1, int(limit)), 10000)
            
            # Map common interval strings to QuestDB SAMPLE BY syntax
            interval_map = {
                '1s': '1s', '5s': '5s', '10s': '10s', '30s': '30s',
                '1min': '1m', '5min': '5m', '15min': '15m', '1h': '1h'
            }
            q_interval = interval_map.get(interval, interval)

            # Build optional time filter
            time_filter = ""
            if start_time and end_time:
                # Format as ISO 8601; QuestDB accepts 'YYYY-MM-DDTHH:MM:SS'
                start_iso = pd.to_datetime(start_time).strftime('%Y-%m-%dT%H:%M:%S')
                end_iso = pd.to_datetime(end_time).strftime('%Y-%m-%dT%H:%M:%S')
                time_filter = f"AND timestamp BETWEEN '{start_iso}' AND '{end_iso}'"
            elif hours_back is not None:
                time_filter = f"AND timestamp > dateadd('h', -{int(hours_back)}, now())"

            query = f"""
            SELECT 
                timestamp,
                first(ltp) as open,
                max(ltp) as high,
                min(ltp) as low,
                last(ltp) as close,
                last(volume) as volume,
                last(oi) as oi
            FROM mcx_ticks 
            WHERE symbol = '{symbol}' AND type = '{contract_type}'
            {time_filter}
            SAMPLE BY {q_interval}
            ORDER BY timestamp DESC
            LIMIT {limit}
            """
            
            # Use QuestDB REST API for fast queries
            import requests
            response = requests.get(f'http://{self.host}:9000/exec', 
                                  params={'query': query})
            
            if response.status_code == 200:
                data = response.json()
                df = pd.DataFrame(data['dataset'])
                if not df.empty:
                    df.columns = data['columns']
                    df['timestamp'] = pd.to_datetime(df['timestamp'])
                    df = df.set_index('timestamp')
                    # QuestDB returns rows in descending order; normalize to ascending so
                    # downstream callers can safely take tail() for the most recent bars.
                    df = df.sort_index()
                return df
            else:
                logger.error(f"QuestDB query failed: {response.text}")
                return pd.DataFrame()
                
        except Exception as e:
            logger.error(f"Failed to get OHLC data: {e}")
            return pd.DataFrame()
        
    def get_recent_data(self, symbol: str = None, contract_type: str = None, 
                        limit: int = 1000) -> List[Dict]:
        """Get recent tick data from local storage"""
        if not self.local_storage:
            return []
            
        # Filter data if criteria provided
        filtered_data = self.local_storage
        
        if symbol:
            filtered_data = [tick for tick in filtered_data if tick.get('symbol') == symbol]
        if contract_type:
            filtered_data = [tick for tick in filtered_data if tick.get('type') == contract_type]
            
        # Return most recent data
        return filtered_data[-limit:] if limit else filtered_data
    
    def get_ohlc_from_memory(self, symbol: str, contract_type: str, 
                           interval_seconds: int = 5, limit: int = 100) -> pd.DataFrame:
        """Generate OHLC data from in-memory tick storage"""
        recent_data = self.get_recent_data(symbol, contract_type, limit=10000)
        
        if not recent_data:
            return pd.DataFrame()
            
        # Convert to DataFrame
        df = pd.DataFrame(recent_data)
        
        # Ensure timestamp is datetime
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df = df.set_index('timestamp').sort_index()
        
        # Resample to create OHLC
        interval_str = f'{interval_seconds}s'
        ohlc = df.resample(interval_str).agg({
            'ltp': ['first', 'max', 'min', 'last'],
            'volume': 'last',
            'oi': 'last'
        })
        
        # Flatten column names
        ohlc.columns = ['open', 'high', 'low', 'close', 'volume', 'oi']
        
        # Forward fill missing values
        ohlc = ohlc.ffill().tail(limit)
        
        return ohlc.reset_index()

    def _setup_pg_connection(self):
        """Setup PostgreSQL wire protocol connection for queries"""
        try:
            self.pg_connection = psycopg2.connect(
                host=self.pg_host,
                port=self.pg_port,
                user=self.pg_user,
                password=self.pg_password,
                database=self.pg_database,
                connect_timeout=3  # 🔒 Fail fast (v9.0)
            )
            logger.info("✅ PostgreSQL wire protocol connection established")
        except Exception as e:
            logger.warning(f"PostgreSQL connection failed: {e}")
            self.pg_connection = None
            
    def _setup_questdb_tables(self):
        """Create QuestDB tables for MCX data with corrected schema"""
        if not self.pg_connection:
            logger.warning("Cannot setup QuestDB tables without a PostgreSQL wire connection.")
            return
            
        try:
            with self.pg_connection.cursor() as cursor:
                # Create tick data table - CORRECTED SCHEMA
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS mcx_ticks (
                        symbol SYMBOL,
                        type SYMBOL,
                        ltp DOUBLE,
                        volume LONG,
                        oi LONG,
                        open DOUBLE,
                        high DOUBLE,
                        low DOUBLE,
                        timestamp TIMESTAMP
                    ) timestamp(timestamp) PARTITION BY DAY WAL;
                """)

                # Create OHLC data table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS mcx_ohlc (
                        symbol SYMBOL,
                        type SYMBOL,
                        timestamp TIMESTAMP,
                        open DOUBLE,
                        high DOUBLE,
                        low DOUBLE,
                        close DOUBLE,
                        volume LONG,
                        oi LONG
                    ) timestamp(timestamp) PARTITION BY DAY WAL;
                """)
                
                # Create trades table
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS mcx_trades (
                        trade_id STRING,
                        symbol SYMBOL,
                        timestamp TIMESTAMP,
                        side STRING,
                        quantity LONG,
                        price DOUBLE,
                        status STRING,
                        strategy STRING
                    ) timestamp(timestamp) PARTITION BY DAY WAL;
                """)
                
                self.pg_connection.commit()
                logger.info("✅ QuestDB tables created/verified successfully.")
            
        except Exception as e:
            logger.error(f"❌ Table setup failed: {e}")
            # If table setup fails, we probably can't proceed with DB operations
            raise e

    
    def get_latest_ticks(self, symbol=None, limit=100):
        """Get latest tick data using PostgreSQL connection"""
        if not self.pg_connection:
            # Fallback to local storage
            if symbol:
                filtered_data = [tick for tick in self.local_storage if tick.get('symbol') == symbol]
                return filtered_data[-limit:] if filtered_data else []
            return self.local_storage[-limit:] if self.local_storage else []
            
        try:
            cursor = self.pg_connection.cursor(cursor_factory=RealDictCursor)
            if symbol:
                cursor.execute("""
                    SELECT * FROM mcx_ticks 
                    WHERE symbol = %s 
                    ORDER BY timestamp DESC 
                    LIMIT %s
                """, (symbol, limit))
            else:
                cursor.execute("""
                    SELECT * FROM mcx_ticks 
                    ORDER BY timestamp DESC 
                    LIMIT %s
                """, (limit,))
            
            result = cursor.fetchall()
            cursor.close()
            return [dict(row) for row in result]
            
        except Exception as e:
            logger.error(f"Failed to get latest ticks: {e}")
            return []

class PostgreSQLManager:
    """PostgreSQL for trade logs and metadata - using existing quantalgo_db"""
    
    def __init__(self, connection_string: str = None):
        # Use environment variables if connection string not provided
        if not connection_string:
            db_user = os.getenv('DB_USER', 'postgres')
            db_password = os.getenv('DB_PASSWORD', 'postgres') 
            db_host = os.getenv('DB_HOST', 'localhost')
            db_port = os.getenv('DB_PORT', '5432')
            db_name = os.getenv('DB_NAME', 'quantalgo_db')
            connection_string = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
            
        self.connection_string = connection_string
        self.pool = None
        
    async def start(self):
        """Start PostgreSQL connection pool"""
        try:
            self.pool = await asyncpg.create_pool(self.connection_string)
            await self._create_tables()
            logger.info("PostgreSQL Manager started")
        except Exception as e:
            logger.error(f"Failed to start PostgreSQL: {e}")
            
    async def _create_tables(self):
        """Create additional tables if needed - work with existing schema"""
        # Add tick_data table for high-frequency data if QuestDB is not available
        create_tick_data_table = """
        CREATE TABLE IF NOT EXISTS tick_data (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMPTZ NOT NULL,
            symbol VARCHAR(50) NOT NULL,
            contract_type VARCHAR(10) NOT NULL,
            token VARCHAR(20) NOT NULL,
            ltp DECIMAL(10, 4) NOT NULL,
            volume BIGINT DEFAULT 0,
            oi BIGINT DEFAULT 0,
            open_price DECIMAL(10, 4) DEFAULT 0,
            high_price DECIMAL(10, 4) DEFAULT 0,
            low_price DECIMAL(10, 4) DEFAULT 0,
            created_at TIMESTAMPTZ DEFAULT NOW()
        );
        
        CREATE INDEX IF NOT EXISTS idx_tick_data_timestamp ON tick_data(timestamp);
        CREATE INDEX IF NOT EXISTS idx_tick_data_symbol_type ON tick_data(symbol, contract_type);
        CREATE INDEX IF NOT EXISTS idx_tick_data_token ON tick_data(token);
        """
        
        # Ensure core trade table exists before altering
        create_trade_table = """
        CREATE TABLE IF NOT EXISTS trade (
            id SERIAL PRIMARY KEY,
            timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            symbol VARCHAR(100) NOT NULL,
            contract_type VARCHAR(10),
            action VARCHAR(10) NOT NULL,           -- BUY/SELL
            quantity INTEGER NOT NULL,
            price NUMERIC(12, 4) NOT NULL,
            order_id VARCHAR(100) UNIQUE,
            strategy_id VARCHAR(50),
            pnl NUMERIC(12, 2) DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_trade_ts ON trade(timestamp);
        CREATE INDEX IF NOT EXISTS idx_trade_symbol ON trade(symbol);
        """
        
        # Modify existing trades table if needed (add columns that might be missing)
        alter_trades_table = """
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS contract_type VARCHAR(10);
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS strategy_id VARCHAR(50);
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS pnl DECIMAL(10, 2) DEFAULT 0;
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS signal_snapshot JSONB;
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS entry_price NUMERIC(12, 4);
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS exit_price NUMERIC(12, 4);
        ALTER TABLE trade ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(50);
        """
        
        async with self.pool.acquire() as conn:
            # Create base tables first
            await conn.execute(create_trade_table)
            await conn.execute(create_tick_data_table)
            await conn.execute(alter_trades_table)
            logger.info("Database tables verified/created")
            
    async def log_trade(self, trade_data: Dict):
        """Log a trade to PostgreSQL using existing trade table"""
        try:
            if self.pool is None:
                # Fall back to sync insert (Docker / pool not ready)
                from src.core.trade_store import insert_trade_sync
                insert_trade_sync(dict(trade_data))
                return

            # Check if signal_snapshot is included
            signal_snapshot = trade_data.pop('signal_snapshot', None)
            entry_price = trade_data.pop('entry_price', None)
            exit_price = trade_data.pop('exit_price', None)
            exit_reason = trade_data.pop('exit_reason', None)
            
            if signal_snapshot:
                import json
                query = """
                INSERT INTO trade (timestamp, symbol, contract_type, action, 
                                  quantity, price, order_id, strategy_id, pnl,
                                  signal_snapshot, entry_price, exit_price, exit_reason)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
                ON CONFLICT DO NOTHING
                """
                snapshot_json = json.dumps(signal_snapshot) if isinstance(signal_snapshot, dict) else signal_snapshot
                async with self.pool.acquire() as conn:
                    await conn.execute(query, 
                        trade_data.get('timestamp'),
                        trade_data.get('symbol'),
                        trade_data.get('contract_type'),
                        trade_data.get('action'),
                        trade_data.get('quantity'),
                        trade_data.get('price'),
                        trade_data.get('order_id'),
                        trade_data.get('strategy_id'),
                        trade_data.get('pnl', 0),
                        snapshot_json,
                        entry_price,
                        exit_price,
                        exit_reason
                    )
            else:
                query = """
                INSERT INTO trade (timestamp, symbol, contract_type, action, 
                                  quantity, price, order_id, strategy_id, pnl)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                ON CONFLICT DO NOTHING
                """
                async with self.pool.acquire() as conn:
                    await conn.execute(query, *trade_data.values())
        except Exception as e:
            logger.error(f"Failed to log trade: {e}")
            
    async def log_tick_data(self, tick_data: Dict):
        """Log tick data to PostgreSQL if QuestDB is not available"""
        try:
            query = """
            INSERT INTO tick_data (timestamp, symbol, contract_type, token, ltp, 
                                 volume, oi, open_price, high_price, low_price)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            """
            async with self.pool.acquire() as conn:
                await conn.execute(query, 
                    tick_data['timestamp'],
                    tick_data['symbol'],
                    tick_data['type'],
                    tick_data['token'],
                    tick_data['ltp'],
                    tick_data['volume'],
                    tick_data['oi'],
                    tick_data.get('open', 0),
                    tick_data.get('high', 0),
                    tick_data.get('low', 0)
                )
        except Exception as e:
            logger.error(f"Failed to log tick data: {e}")


class OptimizedDataManager:
    """Combined manager for optimal performance"""
    
    def __init__(self, questdb_host='localhost', postgres_conn_str=None, use_native_questdb=True):
        self.questdb = QuestDBManager(questdb_host)
        self.use_native_questdb = use_native_questdb
        
        # Enable PostgreSQL — always prefer DB_* env (Docker host is `postgres`, not localhost)
        if not postgres_conn_str:
            db_user = os.getenv('DB_USER', 'postgres')
            db_password = os.getenv('DB_PASSWORD', 'postgres')
            db_host = os.getenv('DB_HOST', 'localhost')
            db_port = os.getenv('DB_PORT', '5432')
            db_name = os.getenv('DB_NAME', 'quantalgo_db')
            postgres_conn_str = f"postgresql://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
        self.postgres = PostgreSQLManager(postgres_conn_str)
        
        # Fast in-memory OHLC cache for 1-second charts
        self.ohlc_cache = {}
        self.cache_lock = threading.RLock()
        self.cache_size = 21600  # Keep ~6 hours of 1-second bars for better 1-min resampling fallback
        
    def start(self):
        """Start databases with preference for native QuestDB"""
        if self.use_native_questdb:
            logger.info("Starting with native QuestDB preference...")
        
        self.questdb.start()

        # Sync ensure: Trade Analytics + paper fills need `trade` even if async pool lags
        try:
            from src.core.trade_store import ensure_trade_table
            ensure_trade_table()
        except Exception as e:
            logger.warning(f"trade table ensure on start failed: {e}")
        
        # Start PostgreSQL in a separate thread to avoid blocking
        if self.postgres:
            def start_postgres():
                try:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    self.postgres_loop = loop
                    loop.run_until_complete(self.postgres.start())
                    logger.info("PostgreSQL Manager started successfully")
                    loop.run_forever()
                except Exception as e:
                    logger.error(f"Failed to start PostgreSQL: {e}")
                    
            postgres_thread = threading.Thread(target=start_postgres, daemon=True)
            postgres_thread.start()
            
        logger.info("✅ OptimizedDataManager started (PostgreSQL initializing in background)")
            
    def stop(self):
        """Stop both databases"""
        self.questdb.stop()
        if hasattr(self, 'postgres_loop') and self.postgres_loop.is_running():
            self.postgres_loop.call_soon_threadsafe(self.postgres_loop.stop)
        
    def process_tick(self, tick_data: Dict):
        """Process incoming tick - optimized for speed.

        QuestDB write is REQUIRED (red-hand: no silent cache-only fallback).
        In-memory OHLC cache still updates for live UI after a successful queue.
        """
        self.questdb.queue_tick(tick_data)
        self._update_ohlc_cache(tick_data)
        
    def _update_ohlc_cache(self, tick: Dict):
        """Update in-memory OHLC cache for 1-second intervals"""
        with self.cache_lock:
            key = f"{tick['symbol']}_{tick['type']}"
            
            # Round to second — always UTC so cache keys never mix tz-aware/naive
            ts = pd.Timestamp(tick['timestamp'])
            if ts.tzinfo is None:
                ts = ts.tz_localize('UTC')
            else:
                ts = ts.tz_convert('UTC')
            ts = ts.floor('s')
            
            if key not in self.ohlc_cache:
                self.ohlc_cache[key] = {}
                
            cache = self.ohlc_cache[key]
            
            is_new = ts not in cache
            if is_new:
                # New second bar
                cache[ts] = {
                    'open': tick['ltp'],
                    'high': tick['ltp'],
                    'low': tick['ltp'],
                    'close': tick['ltp'],
                    'volume': tick['volume'],
                    'oi': tick['oi']
                }
                # Log every 60th bar to monitor cache freshness
                if len(cache) % 60 == 0:
                    logger.info(f"📊 Cache updated: {key} now has {len(cache)} bars, latest: {ts.isoformat()}")
            else:
                # Update existing bar
                bar = cache[ts]
                bar['high'] = max(bar['high'], tick['ltp'])
                bar['low'] = min(bar['low'], tick['ltp'])
                bar['close'] = tick['ltp']
                bar['volume'] = tick['volume']
                bar['oi'] = tick['oi']
            
            # Cleanup old data
            if len(cache) > self.cache_size:
                old_keys = sorted(cache.keys())[:-self.cache_size]
                for old_key in old_keys:
                    del cache[old_key]
                    
    def get_fast_ohlc(self, symbol: str, contract_type: str, limit: int = 100, interval: str = '1s') -> pd.DataFrame:
        """Get fast OHLC data from cache, resampled to the desired interval."""
        with self.cache_lock:
            key = f"{symbol}_{contract_type}"
            
            if key not in self.ohlc_cache or not self.ohlc_cache[key]:
                return pd.DataFrame()
                
            cache = self.ohlc_cache[key]
            
            # Convert cache to DataFrame (utc=True required — keys are tz-aware Timestamps)
            df = pd.DataFrame.from_dict(cache, orient='index')
            df.index = pd.to_datetime(df.index, utc=True)
            df = df.sort_index()

            if df.empty:
                return pd.DataFrame()

            # Resample if interval is not the base interval (1s)
            if interval != '1s':
                try:
                    # Resample to the target interval
                    resampled_df = df.resample(interval).agg({
                        'open': 'first',
                        'high': 'max',
                        'low': 'min',
                        'close': 'last',
                        'volume': 'last',
                        'oi': 'last'
                    })
                    
                    # Drop rows with no data and forward fill to get continuous chart
                    resampled_df = resampled_df.dropna(subset=['open']).ffill()
                    
                    df = resampled_df

                except Exception as e:
                    logger.error(f"Failed to resample data for interval {interval}: {e}")
                    # Fallback to 1s data if resampling fails
                    pass

            # Apply limit and return
            return df.tail(limit)

    def get_ohlc_data(self, symbol: str, contract_type: str,
                       interval: str = '1min', limit: int = 1000,
                       start_time: Optional[datetime] = None,
                       end_time: Optional[datetime] = None,
                       hours_back: Optional[int] = None) -> pd.DataFrame:
        """Wrapper to fetch OHLC from QuestDB via the internal QuestDB manager.

        Falls back to empty DataFrame if QuestDB query fails; callers should
        then try get_fast_ohlc().
        """
        try:
            if not hasattr(self, 'questdb') or self.questdb is None:
                return pd.DataFrame()
            return self.questdb.get_ohlc_data(
                symbol=symbol,
                contract_type=contract_type,
                interval=interval,
                limit=limit,
                start_time=start_time,
                end_time=end_time,
                hours_back=hours_back
            ) or pd.DataFrame()
        except Exception as e:
            logger.warning(f"OptimizedDataManager.get_ohlc_data failed: {e}")
            return pd.DataFrame()
    
    def log_trade(self, trade_data: Dict):
        """Log trade to PostgreSQL (non-blocking with retry + sync fallback)."""
        def log_trade_async():
            # Fast path: sync insert (DB_* env) — reliable on Docker when async pool is down
            try:
                from src.core.trade_store import insert_trade_sync
                if insert_trade_sync(dict(trade_data)):
                    logger.info(f"✅ Trade logged to PostgreSQL (sync): {trade_data.get('symbol')}")
                    return
            except Exception as sync_err:
                logger.warning(f"Sync trade insert failed, trying async pool: {sync_err}")

            max_retries = 5
            for attempt in range(max_retries):
                pool_ready = (
                    self.postgres
                    and getattr(self.postgres, 'pool', None) is not None
                    and hasattr(self, 'postgres_loop')
                    and self.postgres_loop.is_running()
                )
                if pool_ready:
                    try:
                        asyncio.run_coroutine_threadsafe(self.postgres.log_trade(trade_data), self.postgres_loop)
                        logger.info(f"✅ Trade logged to PostgreSQL (async): {trade_data.get('symbol')}")
                        return
                    except Exception as e:
                        logger.error(f"❌ Failed to queue trade log (attempt {attempt+1}): {e}")
                else:
                    if attempt < max_retries - 1:
                        logger.debug(f"⏳ PostgreSQL pool not ready, waiting... (attempt {attempt+1}/{max_retries})")
                        time.sleep(1)
            
            logger.warning(f"⚠️ PostgreSQL unavailable after {max_retries} attempts, trade NOT saved: {trade_data.get('symbol')}")
            self._log_trade_to_file_fallback(trade_data)
                
        trade_thread = threading.Thread(target=log_trade_async, daemon=True)
        trade_thread.start()
    
    def _log_trade_to_file_fallback(self, trade_data: Dict):
        """Fallback: Log trade to JSON file if PostgreSQL is unavailable"""
        try:
            import json
            from pathlib import Path
            fallback_dir = Path('logs/ml_trades_fallback')
            fallback_dir.mkdir(parents=True, exist_ok=True)
            
            today = datetime.now().strftime('%Y%m%d')
            fallback_file = fallback_dir / f'trades_{today}.jsonl'
            
            # Convert datetime to string for JSON serialization
            serializable_data = {}
            for k, v in trade_data.items():
                if isinstance(v, datetime):
                    serializable_data[k] = v.isoformat()
                else:
                    serializable_data[k] = v
            
            with open(fallback_file, 'a') as f:
                f.write(json.dumps(serializable_data) + '\n')
            
            logger.info(f"📁 Trade saved to fallback file: {fallback_file}")
        except Exception as e:
            logger.error(f"❌ Fallback file logging also failed: {e}")
    
    def log_position_update(self, position_data: Dict):
        """Log position update to PostgreSQL"""
        if self.postgres and self.postgres.pool:
            def log_position_async():
                try:
                    loop = asyncio.new_event_loop()
                    asyncio.set_event_loop(loop)
                    # Add position logging logic here
                    logger.debug(f"Position update logged: {position_data}")
                except Exception as e:
                    logger.error(f"Failed to log position: {e}")
                    
            position_thread = threading.Thread(target=log_position_async, daemon=True)
            position_thread.start()
    
    def get_database_status(self) -> Dict:
        """Get status of all database connections"""
        return {
            'questdb_running': self.questdb.running,
            'questdb_connected': self.questdb.sender is not None,
            'postgres_available': self.postgres is not None,
            'postgres_connected': self.postgres.pool is not None if self.postgres else False,
            'in_memory_cache_size': sum(len(cache) for cache in self.ohlc_cache.values()),
            'local_storage_size': len(self.questdb.local_storage)
        }
