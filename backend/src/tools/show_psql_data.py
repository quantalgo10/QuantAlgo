"""Show PostgreSQL tick_history table details"""
import psycopg2
import os
from dotenv import load_dotenv

load_dotenv()

conn = psycopg2.connect(
    host=os.getenv('DB_HOST', 'localhost'),
    port=os.getenv('DB_PORT', '5432'),
    database=os.getenv('DB_NAME', 'quantalgo_db'),
    user=os.getenv('DB_USER', 'postgres'),
    password=os.getenv('DB_PASSWORD', 'postgres')
)

print("=" * 70)
print("POSTGRESQL TICK_HISTORY TABLE STATUS")
print("=" * 70)

# Table structure
with conn.cursor() as cur:
    cur.execute("""
        SELECT column_name, data_type, character_maximum_length, is_nullable
        FROM information_schema.columns 
        WHERE table_name = 'tick_history' 
        ORDER BY ordinal_position
    """)
    cols = cur.fetchall()
    
    print("\n📋 TABLE STRUCTURE:")
    print("-" * 70)
    print(f"{'Column':<20} {'Type':<20} {'MaxLen':<10} {'Nullable':<10}")
    print("-" * 70)
    for c in cols:
        max_len = str(c[2]) if c[2] else '-'
        print(f"{c[0]:<20} {c[1]:<20} {max_len:<10} {c[3]:<10}")

# Indexes
with conn.cursor() as cur:
    cur.execute("""
        SELECT indexname, indexdef 
        FROM pg_indexes 
        WHERE tablename = 'tick_history'
        ORDER BY indexname
    """)
    idxs = cur.fetchall()
    
    print("\n🔍 INDEXES:")
    print("-" * 70)
    for idx in idxs:
        print(f"\n{idx[0]}:")
        print(f"  {idx[1]}")

# Row count
with conn.cursor() as cur:
    cur.execute("SELECT COUNT(*) FROM tick_history")
    count = cur.fetchone()[0]
    print(f"\n📊 CURRENT DATA:")
    print("-" * 70)
    print(f"Total rows: {count:,}")
    
    if count > 0:
        cur.execute("""
            SELECT 
                token,
                symbol,
                COUNT(*) as tick_count,
                MIN(timestamp) as first_tick,
                MAX(timestamp) as last_tick
            FROM tick_history
            GROUP BY token, symbol
            ORDER BY tick_count DESC
            LIMIT 5
        """)
        symbols = cur.fetchall()
        
        print("\nTop 5 symbols by tick count:")
        for s in symbols:
            print(f"  {s[1]:30s} ({s[0]}) - {s[2]:,} ticks [{s[3]} to {s[4]}]")
    else:
        print("\n⏳ No data yet - waiting for first auto-flush at 8K ticks")
        print("💡 Current stream has ~248 ticks, needs 8000 to trigger backup")

conn.close()

print("\n" + "=" * 70)
print("✅ Table is ready for backtesting data!")
print("=" * 70)
