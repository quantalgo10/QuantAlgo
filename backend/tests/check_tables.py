import psycopg2

conn = psycopg2.connect(
    host='localhost', 
    port=5432, 
    dbname='quantalgo_db', 
    user='postgres', 
    password='postgres'
)
cur = conn.cursor()

# List all tables
cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' ORDER BY table_name")
print("📊 Tables in PostgreSQL (quantalgo_db):")
print("=" * 40)
for row in cur.fetchall():
    table = row[0]
    cur.execute(f"SELECT COUNT(*) FROM {table}")
    count = cur.fetchone()[0]
    print(f"  {table}: {count:,} rows")

# Check for trade-related tables
print("\n🔍 Looking for trade/order tables...")
cur.execute("""
    SELECT table_name, column_name 
    FROM information_schema.columns 
    WHERE table_schema = 'public' 
    AND (table_name LIKE '%trade%' OR table_name LIKE '%order%' OR column_name LIKE '%pnl%')
    ORDER BY table_name, ordinal_position
""")
results = cur.fetchall()
if results:
    print("Found trade-related columns:")
    for table, col in results:
        print(f"  {table}.{col}")
else:
    print("No trade tables found yet!")

conn.close()
