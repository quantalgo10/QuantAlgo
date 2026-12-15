import os
import json
import psycopg2
import redis
from datetime import date, datetime

# DB config (match .env / solid_mcx_manager defaults)
DB_CONFIG = {
    'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'postgres'),
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432')
}

def find_futures_token():
    conn = psycopg2.connect(**DB_CONFIG)
    cur = conn.cursor()
    today = date.today()
    # Prefer FUTCOM entries with name like CRUDE%
    cur.execute(
        """
        SELECT token, symbol, strike
        FROM instruments
        WHERE exch_seg = 'MCX'
          AND instrumenttype = 'FUTCOM'
          AND name ILIKE %s
          AND expiry >= %s
        ORDER BY expiry ASC
        LIMIT 1
        """,
        ('%CRUDE%', today)
    )
    row = cur.fetchone()
    cur.close()
    conn.close()
    return row

def seed_redis(token, symbol, price_rupee=5150.0):
    r = redis.StrictRedis(host=os.getenv('REDIS_HOST','localhost'), port=int(os.getenv('REDIS_PORT','6379')), decode_responses=True)
    ltp_paise = int(price_rupee * 100)
    tick_hash = {
        'last_traded_price': ltp_paise,
        'price': price_rupee,
        'symbol': symbol,
        'token': str(token),
        'timestamp': datetime.utcnow().isoformat()
    }
    # write to latest_ticks hash
    r.hset('latest_ticks', str(token), json.dumps(tick_hash))

    # write a sample entry into tick_stream (best-effort)
    try:
        r.xadd('tick_stream', {'data': json.dumps(tick_hash)})
    except Exception:
        pass

    print(f"Seeded Redis: token={token}, symbol={symbol}, price={price_rupee}")

if __name__ == '__main__':
    row = find_futures_token()
    if not row:
        print('No FUTCOM CRUDE token found in DB to seed Redis')
    else:
        token, symbol, strike = row
        price = float(strike) if strike and float(strike) > 0 else 5000.0
        seed_redis(token, symbol, price)
