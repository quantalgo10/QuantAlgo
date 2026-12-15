import os
import requests
import pandas as pd

from datetime import datetime, date
from dotenv import load_dotenv

# Loads the repo .env when this script is run from anywhere (no secrets are printed).
load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".env"))

# ==========================================
# CONFIGURATION
# ==========================================

# Our .env names the trading key ANGEL_ONE_API_KEY; use it when ANGEL_API_KEY is not set.
API_KEY = os.getenv("ANGEL_API_KEY") or os.getenv("ANGEL_ONE_API_KEY")
JWT_TOKEN = os.getenv("ANGEL_JWT_TOKEN")

LOCAL_IP = os.getenv("CLIENT_LOCAL_IP")
PUBLIC_IP = os.getenv("CLIENT_PUBLIC_IP")
MAC_ADDRESS = os.getenv("MAC_ADDRESS")

BASE_URL = "https://apiconnect.angelone.in/rest/secure/angelbroking/historical/v1"

CANDLE_URL = f"{BASE_URL}/getCandleData"
OI_URL = f"{BASE_URL}/getOIData"

# ==========================================
# INSTRUMENT CONFIGURATION
# ==========================================

EXCHANGE = "MCX"

# Angel One ScripMaster token (set by the runner from our instruments table)
SYMBOL_TOKEN = os.getenv("SYMBOL_TOKEN", "YOUR_SYMBOL_TOKEN")

SYMBOL_NAME = "CRUDEOIL"

INTERVAL = "ONE_MINUTE"

# Historical trading date
TRADE_DATE = os.getenv("TRADE_DATE", "2026-11-30")

# Configure according to exchange trading session
FROM_TIME = "09:00"
TO_TIME = "23:30"

OUTPUT_DIR = "historical_data"


# ==========================================
# HEADERS
# ==========================================

HEADERS = {
    "X-PrivateKey": API_KEY,
    "Accept": "application/json",
    "X-SourceID": "WEB",
    "X-ClientLocalIP": LOCAL_IP,
    "X-ClientPublicIP": PUBLIC_IP,
    "X-MACAddress": MAC_ADDRESS,
    "X-UserType": "USER",
    "Authorization": f"Bearer {JWT_TOKEN}",
    "Content-Type": "application/json"
}


# ==========================================
# VALIDATION
# ==========================================

def validate_config():

    required = {
        "ANGEL_API_KEY": API_KEY,
        "ANGEL_JWT_TOKEN": JWT_TOKEN,
        "CLIENT_LOCAL_IP": LOCAL_IP,
        "CLIENT_PUBLIC_IP": PUBLIC_IP,
        "MAC_ADDRESS": MAC_ADDRESS,
    }

    missing = [key for key, value in required.items() if not value]

    if missing:
        raise ValueError(f"Missing environment variables: {missing}")

    if SYMBOL_TOKEN == "YOUR_SYMBOL_TOKEN":
        raise ValueError("Please configure SYMBOL_TOKEN")


# ==========================================
# REQUEST FUNCTION
# ==========================================

def api_request(url, payload):

    response = requests.post(
        url,
        headers=HEADERS,
        json=payload,
        timeout=30
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("status"):
        raise RuntimeError(
            f"Angel One API Error: {result.get('message')} "
            f"| Code: {result.get('errorcode')}"
        )

    return result.get("data", [])


# ==========================================
# HISTORICAL CANDLE DATA
# ==========================================

def collect_candles():

    print("\nDownloading Historical Candle Data...")

    payload = {
        "exchange": EXCHANGE,
        "symboltoken": SYMBOL_TOKEN,
        "interval": INTERVAL,
        "fromdate": f"{TRADE_DATE} {FROM_TIME}",
        "todate": f"{TRADE_DATE} {TO_TIME}"
    }

    data = api_request(CANDLE_URL, payload)

    if not data:
        print("No candle data received.")
        return None

    df = pd.DataFrame(
        data,
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume"
        ]
    )

    df["timestamp"] = pd.to_datetime(df["timestamp"])

    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df.insert(0, "symbol", SYMBOL_NAME)
    df.insert(1, "exchange", EXCHANGE)
    df.insert(2, "interval", INTERVAL)

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    filename = (
        f"{OUTPUT_DIR}/"
        f"{SYMBOL_NAME}_{TRADE_DATE}_{INTERVAL}_candles.csv"
    )

    df.to_csv(filename, index=False)

    print(f"Saved {len(df)} candles: {filename}")

    return df


# ==========================================
# HISTORICAL OPEN INTEREST
# ==========================================

def collect_oi():

    print("\nDownloading Historical OI Data...")

    payload = {
        "exchange": EXCHANGE,
        "symboltoken": SYMBOL_TOKEN,
        "interval": INTERVAL,
        "fromdate": f"{TRADE_DATE} {FROM_TIME}",
        "todate": f"{TRADE_DATE} {TO_TIME}"
    }

    data = api_request(OI_URL, payload)

    if not data:
        print("No OI data received.")
        return None

    df = pd.DataFrame(data)

    if "time" in df.columns:
        df["time"] = pd.to_datetime(df["time"])

    if "oi" in df.columns:
        df["oi"] = pd.to_numeric(df["oi"], errors="coerce")

    df.insert(0, "symbol", SYMBOL_NAME)
    df.insert(1, "exchange", EXCHANGE)

    filename = (
        f"{OUTPUT_DIR}/"
        f"{SYMBOL_NAME}_{TRADE_DATE}_{INTERVAL}_oi.csv"
    )

    df.to_csv(filename, index=False)

    print(f"Saved {len(df)} OI records: {filename}")

    return df


# ==========================================
# MAIN
# ==========================================

def main():

    validate_config()

    print("=" * 55)
    print("ANGEL ONE HISTORICAL DATA COLLECTOR")
    print("=" * 55)

    print("Symbol:", SYMBOL_NAME)
    print("Exchange:", EXCHANGE)
    print("Token:", SYMBOL_TOKEN)
    print("Date:", TRADE_DATE)
    print("Interval:", INTERVAL)

    candles = collect_candles()

    # OI is intended for supported live F&O contracts.
    # Disable if the selected instrument is not eligible.
    try:
        oi = collect_oi()
    except Exception as e:
        print("OI collection failed:", str(e))
        oi = None

    print("\n========== COLLECTION SUMMARY ==========")

    print("Candles:", len(candles) if candles is not None else 0)
    print("OI Records:", len(oi) if oi is not None else 0)

    print("\nHistorical collection completed.")


if __name__ == "__main__":
    main()
