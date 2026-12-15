"""Synchronous Postgres helpers for Flask back-test endpoints.
Using psycopg2 connection pool avoids async-event-loop overhead.
"""

from typing import Tuple, Optional
import os
import io 
import pandas as pd
import psycopg2
from psycopg2 import sql
from psycopg2.pool import SimpleConnectionPool
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from datetime import datetime
import pytz

# Load environment variables from .env if not already loaded
load_dotenv()

# Database config
DB_USER = os.getenv("DB_USER", "postgres")
DB_PASSWORD = os.getenv("DB_PASSWORD", "postgres")
DB_HOST = os.getenv("DB_HOST", "localhost")
DB_PORT = int(os.getenv("DB_PORT", 5432))
DB_NAME = os.getenv("DB_NAME", "quantalgo_db")

print("Database config:", {
    "user": DB_USER,
    "password": "*" * len(DB_PASSWORD) if DB_PASSWORD else "",
    "host": DB_HOST,
    "port": DB_PORT,
    "dbname": DB_NAME
})

# SQLAlchemy engine (preferred for pandas)
try:
    ENGINE = create_engine(
        f"postgresql+psycopg2://{DB_USER}:{DB_PASSWORD}@{DB_HOST}:{DB_PORT}/{DB_NAME}",
        pool_size=10,
        max_overflow=0,
        pool_pre_ping=True,
    )
    # Test the connection
    with ENGINE.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar()
        print("✅ SQLAlchemy connection test successful!")
except Exception as e:
    print(f"❌ SQLAlchemy connection test failed: {e}")
    ENGINE = None

# Connection pool (legacy psycopg2, still available if needed elsewhere)
_POOL: Optional[SimpleConnectionPool] = None

def _get_pool() -> SimpleConnectionPool:
    global _POOL
    if _POOL is None:
        try:
            _POOL = SimpleConnectionPool(
                1,
                10,
                user=DB_USER,
                password=DB_PASSWORD,
                host=DB_HOST,
                port=DB_PORT,
                dbname=DB_NAME,
            )
            # Test the connection
            conn = _POOL.getconn()
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                print("✅ Psycopg2 connection pool test successful!")
            _POOL.putconn(conn)
        except Exception as e:
            print(f"❌ Psycopg2 connection pool test failed: {e}")
            raise
    return _POOL

def _copy_leg(conn, option_type: str, start_ts, end_ts) -> pd.DataFrame:
    """Stream CE/PE rows via COPY → pandas."""
    buf = io.StringIO()
    # build the SQL with mogrify so values are still safely quoted
    with conn.cursor() as cur:
        q = sql.SQL(
            "COPY ("
            " SELECT timestamp, strike, expiry, open, high, low, close, volume"
            " FROM ohlcv"
            " WHERE option_type = {opt}"
            "   AND timestamp BETWEEN {start} AND {end}"
            " ORDER BY timestamp"
            ") TO STDOUT WITH CSV HEADER"
        ).format(
            opt=sql.Literal(option_type),
            start=sql.Literal(start_ts),
            end=sql.Literal(end_ts)
        )
        cur.copy_expert(q.as_string(cur), buf)
    buf.seek(0)
    df = pd.read_csv(buf, parse_dates=["timestamp"],
                     dtype={"strike": float, "volume": int})
    
    # Debug timestamp handling
    print(f"🔍 DEBUG: {option_type} data from DB - timestamp sample: {df['timestamp'].head(3).values}")
    print(f"🔍 DEBUG: {option_type} data from DB - timestamp dtype: {df['timestamp'].dtype}")
    print(f"🔍 DEBUG: {option_type} data from DB - min/max: {df['timestamp'].min()} to {df['timestamp'].max()}")
    
    return df

def fetch_ohlcv_range(start_ts: str | datetime, end_ts: str | datetime) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """High-performance fetch of CE & PE data between start_ts and end_ts."""
    try:
        pool = _get_pool()
        conn = pool.getconn()
        try:
            ce_df = _copy_leg(conn, "CE", start_ts, end_ts)
            pe_df = _copy_leg(conn, "PE", start_ts, end_ts)
            print(f"✅ Fetched {len(ce_df)} CE rows and {len(pe_df)} PE rows")
            return ce_df, pe_df
        finally:
            pool.putconn(conn)
    except Exception as e:
        print(f"❌ Error fetching OHLCV data: {e}")
        raise

def get_date_range() -> Tuple[str, str]:
    """Get the earliest and latest dates in the OHLCV table."""
    pool = _get_pool()
    conn = pool.getconn()
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT MIN(timestamp), MAX(timestamp) FROM ohlcv")
        min_ts, max_ts = cursor.fetchone()
        return str(min_ts.date()), str(max_ts.date())
    finally:
        pool.putconn(conn)

def print_data_summary():
    """Print basic stats: timestamp range and row counts for CE and PE."""
    ce, pe = fetch_ohlcv_range("1900-01-01", "2100-01-01")
    print(f"📈 CE: {ce['timestamp'].min()} → {ce['timestamp'].max()} | Rows: {len(ce):,}")
    print(f"📉 PE: {pe['timestamp'].min()} → {pe['timestamp'].max()} | Rows: {len(pe):,}")

# ✅ MAIN TEST BLOCK
if __name__ == "__main__":
    from datetime import datetime
    import pytz

    tz = pytz.timezone("Asia/Kolkata")
    start_ts = tz.localize(datetime(2025, 6, 3, 9, 0))
    end_ts = tz.localize(datetime(2025, 6, 3, 15, 30))

    print("\n🔍 Testing OHLCV fetch for one day...")
    ce, pe = fetch_ohlcv_range(start_ts, end_ts)

    print("\n📈 CE Data (first 5 rows):")
    print(ce.head())

    print("\n📉 PE Data (first 5 rows):")
    print(pe.head())

    print("\n📊 Full data summary...")
    print_data_summary()
    
    print("\n🗓️ Date range in DataBase:")
    start_date, end_date = get_date_range()
    print(f"Start: {start_date} → End: {end_date}")
