"""
Runs scripts/angel_historical_collector.py using our .env credentials.

Steps (all in-process; nothing secret is written to disk or printed):
  1. Log in once with the trading credentials to get a JWT (generateSession).
  2. Look up the nearest CRUDEOIL future token from the instruments table.
  3. Fill the env vars the collector expects (ANGEL_API_KEY, ANGEL_JWT_TOKEN,
     CLIENT_PUBLIC_IP, CLIENT_LOCAL_IP, MAC_ADDRESS, SYMBOL_TOKEN) and run it.

Usage (from backend/):
    python scripts/run_angel_historical_collector.py [--date 2026-11-30]

Note: one login per API key at a time. Stop the local backend / VPS using the
same key before running this, or the other session will be invalidated.
"""
import argparse
import importlib.util
import os
import socket
import sys
import uuid
from pathlib import Path

import pyotp
import requests
from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(HERE))
load_dotenv(ROOT / ".env")


def login_jwt() -> str:
    from SmartApi import SmartConnect

    api_key = os.getenv("ANGEL_ONE_API_KEY", "").strip()
    client = os.getenv("ANGEL_ONE_CLIENT_CODE", "").strip()
    password = os.getenv("ANGEL_ONE_PASSWORD", "").strip()
    totp_secret = os.getenv("ANGEL_ONE_TOTP_SECRET", "").strip()
    if not all([api_key, client, password, totp_secret]):
        raise SystemExit("FAIL: trading credentials missing in .env")

    api = SmartConnect(api_key=api_key)
    from src.brokers.angel_client import apply_real_client_address
    apply_real_client_address(api)
    session = api.generateSession(client, password, pyotp.TOTP(totp_secret).now())
    data = (session or {}).get("data") or {}
    jwt = data.get("jwtToken")
    if not jwt:
        raise SystemExit(f"FAIL: login rejected -> {(session or {}).get('errorcode', '')} {(session or {}).get('message', '')}")
    # The SDK returns the raw token; the collector adds the "Bearer " prefix itself.
    return jwt.replace("Bearer ", "").strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--date", default="2026-11-30", help="trade date YYYY-MM-DD")
    args = parser.parse_args()

    from check_historical_candles import find_crude_future

    jwt = login_jwt()
    print("Login          : OK")

    token, symbol = find_crude_future("MCX")
    print(f"Instrument     : {symbol} token={token}")

    public_ip = requests.get("https://api.ipify.org", timeout=8).text.strip()
    local_ip = socket.gethostbyname(socket.gethostname())
    mac = ":".join(f"{uuid.getnode():012x}"[i:i + 2] for i in range(0, 12, 2))
    print(f"Headers        : X-ClientPublicIP={public_ip} X-ClientLocalIP={local_ip} X-MACAddress=<set>")

    os.environ["ANGEL_API_KEY"] = os.getenv("ANGEL_ONE_API_KEY", "")
    os.environ["ANGEL_JWT_TOKEN"] = jwt
    os.environ["CLIENT_PUBLIC_IP"] = public_ip
    os.environ["CLIENT_LOCAL_IP"] = local_ip
    os.environ["MAC_ADDRESS"] = mac
    os.environ["SYMBOL_TOKEN"] = token
    os.environ["TRADE_DATE"] = args.date

    spec = importlib.util.spec_from_file_location("angel_historical_collector", HERE / "angel_historical_collector.py")
    collector = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(collector)  # reads the env vars set above

    os.chdir(ROOT / "backend")  # OUTPUT_DIR is relative
    collector.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
