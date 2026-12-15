"""
Test Historical API using SmartAPI SDK methods
"""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
import pyotp

# Load environment
env_path = Path(__file__).parent.parent / ".env"
load_dotenv(env_path)

print("=" * 60)
print("🔐 TESTING HISTORICAL API (SDK Method)")
print("=" * 60)

try:
    from SmartApi import SmartConnect
    from datetime import datetime, timedelta
    
    api_key = os.getenv("ANGEL_HISTORICAL_API_KEY")
    client_code = os.getenv("ANGEL_HISTORICAL_CLIENT_CODE")
    password = os.getenv("ANGEL_HISTORICAL_PASSWORD")
    totp_secret = os.getenv("ANGEL_HISTORICAL_TOTP_SECRET")
    
    print(f"📋 API Key: {api_key}")
    print(f"📋 Client: {client_code}")
    
    # Login
    api = SmartConnect(api_key=api_key)
    totp = pyotp.TOTP(totp_secret).now()
    session = api.generateSession(client_code, password, totp)
    
    if not session.get('data'):
        print(f"❌ Login failed: {session}")
        sys.exit(1)
    
    print("✅ Login successful!")
    
    # Use SDK's getCandleData method
    now = datetime.now()
    yesterday = now - timedelta(days=1)
    
    # Test 1: MCX CRUDEOIL (Today's token - need to fetch from instruments)
    print("\n🔄 Test 1: Fetching NIFTY INDEX candles...")
    
    historicParam = {
        "exchange": "NSE",
        "symboltoken": "99926000",  # NIFTY INDEX
        "interval": "ONE_MINUTE",
        "fromdate": yesterday.strftime('%Y-%m-%d 09:15'),
        "todate": now.strftime('%Y-%m-%d 15:30')
    }
    
    result = api.getCandleData(historicParam)
    print(f"   Response status: {result.get('status')}")
    print(f"   Message: {result.get('message')}")
    
    if result.get('data'):
        print(f"   ✅ Got {len(result['data'])} candles!")
        if len(result['data']) > 0:
            print(f"   First: {result['data'][0]}")
            print(f"   Last:  {result['data'][-1]}")
    else:
        print(f"   ⚠️ No data returned")
    
    # Test 2: Try a stock
    print("\n🔄 Test 2: Fetching RELIANCE candles...")
    
    historicParam2 = {
        "exchange": "NSE",
        "symboltoken": "2885",  # RELIANCE
        "interval": "ONE_MINUTE", 
        "fromdate": yesterday.strftime('%Y-%m-%d 09:15'),
        "todate": now.strftime('%Y-%m-%d 15:30')
    }
    
    result2 = api.getCandleData(historicParam2)
    print(f"   Response status: {result2.get('status')}")
    print(f"   Message: {result2.get('message')}")
    
    if result2.get('data'):
        print(f"   ✅ Got {len(result2['data'])} candles!")
    else:
        print(f"   ⚠️ No data returned")
        
    # Test 3: MCX
    print("\n🔄 Test 3: Fetching MCX CRUDEOIL FUT candles...")
    
    # Get current month contract token from DB
    import psycopg2
    conn = psycopg2.connect(
        host="localhost", database="quantalgo_db", 
        user="postgres", password="postgres"
    )
    cur = conn.cursor()
    cur.execute("""
        SELECT token, symbol FROM instruments 
        WHERE exch_seg='MCX' AND name='CRUDEOIL' AND instrumenttype='FUTCOM'
        AND expiry >= CURRENT_DATE
        ORDER BY expiry ASC LIMIT 1
    """)
    row = cur.fetchone()
    conn.close()
    
    if row:
        mcx_token, mcx_symbol = row
        print(f"   Using: {mcx_symbol} (token: {mcx_token})")
        
        historicParam3 = {
            "exchange": "MCX",
            "symboltoken": str(mcx_token),
            "interval": "ONE_MINUTE",
            "fromdate": yesterday.strftime('%Y-%m-%d 09:00'),
            "todate": now.strftime('%Y-%m-%d 23:30')
        }
        
        result3 = api.getCandleData(historicParam3)
        print(f"   Response status: {result3.get('status')}")
        print(f"   Message: {result3.get('message')}")
        
        if result3.get('data'):
            print(f"   ✅ Got {len(result3['data'])} candles!")
            if len(result3['data']) > 0:
                print(f"   Last: {result3['data'][-1]}")
        else:
            print(f"   ⚠️ No data returned")
    else:
        print("   ⚠️ No MCX CRUDEOIL contract found in DB")

except Exception as e:
    print(f"❌ ERROR: {str(e)}")
    import traceback
    traceback.print_exc()

print("\n" + "=" * 60)
