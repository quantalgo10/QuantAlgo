import psycopg2
from pathlib import Path

# Check PostgreSQL
conn = psycopg2.connect(host='localhost', port=5432, dbname='quantalgo_db', user='postgres', password='postgres')
cur = conn.cursor()
cur.execute('SELECT COUNT(*), MIN(timestamp)::date, MAX(timestamp)::date FROM trade')
count, min_date, max_date = cur.fetchone()
cur.execute('SELECT action, COUNT(*) FROM trade GROUP BY action')
by_action = dict(cur.fetchall())
conn.close()

# Check JSONL files
logs_dir = Path('logs')
jsonl_files = list(logs_dir.glob('paper-orders-*.jsonl'))
total_lines = sum(sum(1 for _ in open(f)) for f in jsonl_files)

print('=' * 50)
print('  TRADE DATA VERIFICATION')
print('=' * 50)
print()
print('📁 JSONL Files (backend/logs/):')
print(f'   Files: {len(jsonl_files)}')
print(f'   Total orders: {total_lines:,}')
print()
print('🗄️  PostgreSQL (trade table):')
print(f'   Total rows: {count:,}')
print(f'   BUY: {by_action.get("BUY", 0):,}')
print(f'   SELL: {by_action.get("SELL", 0):,}')
print(f'   Date range: {min_date} → {max_date}')
print()
if count > 0 and total_lines > 0:
    print('✅ BOTH STORAGES HAVE DATA!')
else:
    print('❌ Missing data!')
print('=' * 50)
