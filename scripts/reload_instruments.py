import psycopg2
import pandas as pd
import requests
from datetime import datetime

DB_CONFIG = {
    'dbname': 'quantalgo_db',
    'user': 'postgres',
    'password': 'postgres',
    'host': 'localhost',
    'port': '5432'
}

def reload_instruments():
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    snapshot_date = datetime.now().date()

    # Step 1: Delete ALL today's data
    print("🗑️  Deleting today's instrument data...")
    cur.execute("DELETE FROM instruments WHERE updated_date = %s", (snapshot_date,))
    deleted = cur.rowcount
    conn.commit()
    print(f"✅ Deleted {deleted} rows")

    # Step 2: Download fresh from API
    print("\n📥 Downloading fresh instruments from AngelOne API...")
    url = "https://margincalculator.angelbroking.com/OpenAPI_File/files/OpenAPIScripMaster.json"
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    data = resp.json()
    df = pd.DataFrame.from_dict(data)
    print(f"📦 Downloaded {len(df)} instruments")

    # Step 3: Prepare all records first (faster)
    print("\n⚙️  Preparing records...")
    records = []
    for _, row in df.iterrows():
        expiry_val = None
        if pd.notna(row.get('expiry')):
            try:
                expiry_val = pd.to_datetime(row['expiry'], format='%d%b%Y', errors='coerce')
                if pd.isna(expiry_val):
                    expiry_val = pd.to_datetime(row['expiry'], errors='coerce')
            except:
                pass

        strike_val = None
        try:
            if pd.notna(row.get('strike')) and str(row.get('strike')).strip():
                sval = float(row.get('strike'))
                strike_val = sval / 100.0 if sval > 10000 else sval
        except:
            pass

        records.append((
            str(row.get('token', ''))[:20],
            str(row.get('symbol', ''))[:100],
            str(row.get('name', ''))[:50],
            expiry_val.date() if expiry_val and not pd.isna(expiry_val) else None,
            strike_val,
            int(row['lotsize']) if pd.notna(row.get('lotsize')) else None,
            str(row.get('instrumenttype', ''))[:20],
            str(row.get('exch_seg', ''))[:10],
            float(row['tick_size']) if pd.notna(row.get('tick_size')) else None,
            str(row.get('isin', ''))[:20],
            snapshot_date,
        ))

    # Step 4: Insert in larger batches
    print(f"\n📤 Inserting {len(records)} records...")
    batch_size = 10000
    inserted = 0
    
    for i in range(0, len(records), batch_size):
        batch = records[i:i+batch_size]
        cur.executemany("""
            INSERT INTO instruments (token,symbol,name,expiry,strike,lotsize,instrumenttype,exch_seg,tick_size,isin,updated_date)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (token) DO UPDATE SET 
                symbol=EXCLUDED.symbol, name=EXCLUDED.name, expiry=EXCLUDED.expiry,
                strike=EXCLUDED.strike, lotsize=EXCLUDED.lotsize,
                instrumenttype=EXCLUDED.instrumenttype, exch_seg=EXCLUDED.exch_seg,
                tick_size=EXCLUDED.tick_size, isin=EXCLUDED.isin,
                updated_date=EXCLUDED.updated_date
        """, batch)
        conn.commit()
        inserted += len(batch)
        print(f"  {inserted:,} / {len(records):,}")

    print(f"\n✅ Total inserted: {inserted:,}")

    # Verify
    cur.execute("SELECT exch_seg, COUNT(*) FROM instruments WHERE updated_date = %s GROUP BY exch_seg ORDER BY COUNT(*) DESC", (snapshot_date,))
    print("\n📊 By Exchange:")
    for r in cur.fetchall():
        print(f"  {r[0]:10} | {r[1]:,}")
    
    cur.execute("SELECT COUNT(*) FROM instruments WHERE symbol LIKE '%%CRUDEOIL%%' AND updated_date = %s", (snapshot_date,))
    print(f"\n🛢️  CRUDEOIL: {cur.fetchone()[0]:,}")

    cur.close()
    conn.close()
    print("\n✅ Done!")

if __name__ == "__main__":
    reload_instruments()
