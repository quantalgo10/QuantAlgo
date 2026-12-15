"""Quick diagnostic for Redis tick buffer status.

Usage:
    python -m src.tools.check_redis_status
"""
import json
import os
import sys
from typing import Optional

import redis
from dotenv import load_dotenv

load_dotenv()


def get_redis_client() -> Optional[redis.Redis]:
    """Create Redis client from environment variables."""
    redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    try:
        return redis.from_url(redis_url, decode_responses=True)
    except Exception as e:
        print(f"❌ Failed to connect to Redis: {e}")
        return None


def get_postgres_connection():
    """Create PostgreSQL connection from environment variables."""
    import psycopg2
    
    return psycopg2.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        port=int(os.getenv('DB_PORT', '5432')),
        database=os.getenv('DB_NAME', 'quantalgo_db'),
        user=os.getenv('DB_USER', 'postgres'),
        password=os.getenv('DB_PASSWORD', 'postgres')
    )


def check_redis_status() -> bool:
    """Check Redis tick buffer status. Returns True if healthy."""
    r = get_redis_client()
    if not r:
        return False
    
    try:
        # Ping to verify connection
        r.ping()
    except redis.ConnectionError as e:
        print(f"❌ Redis connection failed: {e}")
        return False
    
    print("=" * 60)
    print("REDIS TICK BUFFER STATUS")
    print("=" * 60)

    # Stream info
    try:
        stream_len = r.xlen('tick_stream')
    except redis.ResponseError:
        stream_len = 0
    print(f"\n📊 Stream Length: {stream_len:,}")

    # Get first and last entry timestamps
    if stream_len > 0:
        first = r.xrange('tick_stream', count=1)
        last = r.xrevrange('tick_stream', count=1)
        
        if first:
            try:
                first_data = json.loads(first[0][1]['data'])
                print(f"   First tick: {first_data.get('timestamp', 'N/A')}")
            except (json.JSONDecodeError, KeyError):
                print("   First tick: (parse error)")
        
        if last:
            try:
                last_data = json.loads(last[0][1]['data'])
                print(f"   Last tick:  {last_data.get('timestamp', 'N/A')}")
            except (json.JSONDecodeError, KeyError):
                print("   Last tick: (parse error)")

    # Total processed
    total = r.get('total_ticks_processed') or 0
    print(f"\n📈 Total Ticks Processed: {total}")

    # Latest ticks
    latest_count = r.hlen('latest_ticks')
    print(f"🎯 Latest Ticks Hash: {latest_count} symbols")
    
    return True


def check_postgres_status() -> bool:
    """Check PostgreSQL tick_history table. Returns True if healthy."""
    print("\n" + "=" * 60)
    print("Checking PostgreSQL...")
    print("=" * 60)

    try:
        conn = get_postgres_connection()
        
        with conn.cursor() as cur:
            # Check if table exists
            cur.execute("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_name = 'tick_history'
                )
            """)
            table_exists = cur.fetchone()[0]
            
            if table_exists:
                cur.execute("SELECT COUNT(*) FROM tick_history")
                count = cur.fetchone()[0]
                print(f"✅ PostgreSQL tick_history table exists")
                print(f"   Rows: {count:,}")
                
                if count > 0:
                    cur.execute("SELECT MIN(timestamp), MAX(timestamp) FROM tick_history")
                    min_ts, max_ts = cur.fetchone()
                    print(f"   Time range: {min_ts} to {max_ts}")
            else:
                print("❌ PostgreSQL tick_history table NOT found")
        
        conn.close()
        return table_exists
        
    except ImportError:
        print("❌ psycopg2 not installed")
        return False
    except Exception as e:
        print(f"❌ PostgreSQL check failed: {e}")
        return False


def main():
    """Run all status checks."""
    redis_ok = check_redis_status()
    postgres_ok = check_postgres_status()
    
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"Redis:      {'✅ OK' if redis_ok else '❌ FAILED'}")
    print(f"PostgreSQL: {'✅ OK' if postgres_ok else '❌ FAILED'}")
    print("=" * 60)
    
    # Exit with error code if any check failed
    sys.exit(0 if (redis_ok and postgres_ok) else 1)


if __name__ == '__main__':
    main()
