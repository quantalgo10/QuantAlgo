import psycopg2
from datetime import datetime

conn = psycopg2.connect(
    dbname='quantalgo_db', 
    user='postgres', 
    password='postgres', 
    host='localhost', 
    port='5432'
)
cur = conn.cursor()

print("=" * 70)
print(f"📊 INSTRUMENT DATABASE REPORT - {datetime.now().strftime('%Y-%m-%d %H:%M')}")
print("=" * 70)

# Total instruments
cur.execute("SELECT COUNT(*) FROM instruments WHERE updated_date = CURRENT_DATE")
total = cur.fetchone()[0]
print(f"\n📦 Total Instruments Today: {total:,}")

# By Exchange
print("\n" + "-" * 70)
print("📈 BY EXCHANGE")
print("-" * 70)
cur.execute("""
    SELECT exch_seg, COUNT(*) as cnt 
    FROM instruments 
    WHERE updated_date = CURRENT_DATE 
    GROUP BY exch_seg 
    ORDER BY cnt DESC
""")
print(f"{'Exchange':<12} | {'Count':>10}")
print("-" * 25)
for r in cur.fetchall():
    print(f"{r[0]:<12} | {r[1]:>10,}")

# MCX Commodities
print("\n" + "-" * 70)
print("🛢️  MCX COMMODITIES (Options)")
print("-" * 70)
cur.execute("""
    SELECT name, COUNT(*) as cnt, MIN(expiry) as nearest_exp
    FROM instruments 
    WHERE exch_seg = 'MCX' 
    AND instrumenttype = 'OPTFUT'
    AND updated_date = CURRENT_DATE 
    GROUP BY name 
    ORDER BY cnt DESC
    LIMIT 15
""")
print(f"{'Commodity':<20} | {'Options':>8} | {'Nearest Expiry'}")
print("-" * 50)
for r in cur.fetchall():
    print(f"{r[0]:<20} | {r[1]:>8,} | {r[2]}")

# NSE/NFO Indices
print("\n" + "-" * 70)
print("📊 NFO INDEX OPTIONS")
print("-" * 70)
cur.execute("""
    SELECT name, COUNT(*) as cnt, MIN(expiry) as nearest_exp
    FROM instruments 
    WHERE exch_seg = 'NFO' 
    AND instrumenttype = 'OPTIDX'
    AND updated_date = CURRENT_DATE 
    GROUP BY name 
    ORDER BY cnt DESC
    LIMIT 10
""")
print(f"{'Index':<20} | {'Options':>8} | {'Nearest Expiry'}")
print("-" * 50)
for r in cur.fetchall():
    print(f"{r[0]:<20} | {r[1]:>8,} | {r[2]}")

# NFO Stock Options
print("\n" + "-" * 70)
print("📊 NFO STOCK OPTIONS (Top 10)")
print("-" * 70)
cur.execute("""
    SELECT name, COUNT(*) as cnt, MIN(expiry) as nearest_exp
    FROM instruments 
    WHERE exch_seg = 'NFO' 
    AND instrumenttype = 'OPTSTK'
    AND updated_date = CURRENT_DATE 
    GROUP BY name 
    ORDER BY cnt DESC
    LIMIT 10
""")
print(f"{'Stock':<20} | {'Options':>8} | {'Nearest Expiry'}")
print("-" * 50)
for r in cur.fetchall():
    print(f"{r[0]:<20} | {r[1]:>8,} | {r[2]}")

# CRUDEOIL Details
print("\n" + "-" * 70)
print("🛢️  CRUDEOIL DETAILS")
print("-" * 70)
cur.execute("""
    SELECT expiry, COUNT(*) as cnt, 
           MIN(strike) as min_strike, MAX(strike) as max_strike
    FROM instruments 
    WHERE symbol LIKE '%CRUDEOIL%' 
    AND instrumenttype = 'OPTFUT'
    AND updated_date = CURRENT_DATE 
    GROUP BY expiry 
    ORDER BY expiry
    LIMIT 5
""")
print(f"{'Expiry':<12} | {'Options':>8} | {'Strike Range'}")
print("-" * 45)
for r in cur.fetchall():
    print(f"{r[0]} | {r[1]:>8} | {r[2]:.0f} - {r[3]:.0f}")

# NIFTY Details
print("\n" + "-" * 70)
print("📊 NIFTY DETAILS")
print("-" * 70)
cur.execute("""
    SELECT expiry, COUNT(*) as cnt, 
           MIN(strike) as min_strike, MAX(strike) as max_strike
    FROM instruments 
    WHERE name = 'NIFTY' 
    AND instrumenttype = 'OPTIDX'
    AND updated_date = CURRENT_DATE 
    GROUP BY expiry 
    ORDER BY expiry
    LIMIT 5
""")
print(f"{'Expiry':<12} | {'Options':>8} | {'Strike Range'}")
print("-" * 45)
for r in cur.fetchall():
    print(f"{r[0]} | {r[1]:>8} | {r[2]:.0f} - {r[3]:.0f}")

# BANKNIFTY Details
print("\n" + "-" * 70)
print("🏦 BANKNIFTY DETAILS")
print("-" * 70)
cur.execute("""
    SELECT expiry, COUNT(*) as cnt, 
           MIN(strike) as min_strike, MAX(strike) as max_strike
    FROM instruments 
    WHERE name = 'BANKNIFTY' 
    AND instrumenttype = 'OPTIDX'
    AND updated_date = CURRENT_DATE 
    GROUP BY expiry 
    ORDER BY expiry
    LIMIT 5
""")
print(f"{'Expiry':<12} | {'Options':>8} | {'Strike Range'}")
print("-" * 45)
for r in cur.fetchall():
    print(f"{r[0]} | {r[1]:>8} | {r[2]:.0f} - {r[3]:.0f}")

# Instrument Types Summary
print("\n" + "-" * 70)
print("📋 INSTRUMENT TYPES")
print("-" * 70)
cur.execute("""
    SELECT instrumenttype, COUNT(*) as cnt 
    FROM instruments 
    WHERE updated_date = CURRENT_DATE 
    GROUP BY instrumenttype 
    ORDER BY cnt DESC
""")
print(f"{'Type':<15} | {'Count':>10}")
print("-" * 28)
for r in cur.fetchall():
    print(f"{r[0]:<15} | {r[1]:>10,}")

print("\n" + "=" * 70)
print("✅ Report Complete")
print("=" * 70)

cur.close()
conn.close()
