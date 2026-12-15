"""
Manual check: can Angel One's historical API give us enough 1-minute candles
to warm up the strategy indicators (RSI/VWAP gate = 20 candles, MACD = 26)?

Usage (from backend/):
    python scripts/check_historical_candles.py                  # trading credentials (ANGEL_ONE_*)
    python scripts/check_historical_candles.py --set historical # ANGEL_HISTORICAL_* credentials
    python scripts/check_historical_candles.py --token 576264 --exchange MCX

Notes:
  * Logs in once (generateSession). Angel allows ONE active session per API key + client
    code, so do not run this while the backend (or the VPS) is using the same key.
  * Read-only: no orders, no position calls.
  * Never prints the API key, password, TOTP secret, or tokens.
Exit code 0 = at least 26 candles received, 1 = fewer / failed.
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

GATE_CANDLES = 20   # strategy_params.json -> graceful_startup_periods (vwap)
MACD_CANDLES = 26   # slow EMA span for MACD

ROOT = Path(__file__).resolve().parents[2]
BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
load_dotenv(ROOT / ".env")

CREDENTIAL_SETS = {
    "trading": ("ANGEL_ONE_API_KEY", "ANGEL_ONE_CLIENT_CODE", "ANGEL_ONE_PASSWORD", "ANGEL_ONE_TOTP_SECRET"),
    "historical": (
        "ANGEL_HISTORICAL_API_KEY",
        "ANGEL_HISTORICAL_CLIENT_CODE",
        "ANGEL_HISTORICAL_PASSWORD",
        "ANGEL_HISTORICAL_TOTP_SECRET",
    ),
}


def load_credentials(which: str):
    names = CREDENTIAL_SETS[which]
    values = [os.getenv(n, "").strip() for n in names]
    missing = [n for n, v in zip(names, values) if not v]
    if missing:
        print(f"FAIL: missing in .env: {', '.join(missing)}")
        sys.exit(1)
    return values


def find_crude_future(exchange: str):
    """Nearest-expiry CRUDEOIL future from the local instruments table (DATABASE_URL from .env)."""
    import psycopg2

    dsn = os.getenv("DATABASE_URL", "")
    dsn = re.sub(r"^postgresql\+\w+://", "postgresql://", dsn)
    if not dsn:
        print("FAIL: DATABASE_URL not set; pass --token instead")
        sys.exit(1)
    conn = psycopg2.connect(dsn)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT token, symbol FROM instruments
            WHERE exch_seg = %s AND name = 'CRUDEOIL' AND instrumenttype = 'FUTCOM'
              AND expiry >= CURRENT_DATE
            ORDER BY expiry ASC LIMIT 1
            """,
            (exchange,),
        )
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        print("FAIL: no CRUDEOIL future found in instruments table; pass --token instead")
        sys.exit(1)
    return str(row[0]), row[1]


def candidate_windows(window_hours: int):
    """Latest 'window_hours' of the evening session, today first, then back up to 4 days (weekends)."""
    now = datetime.now()
    for days_back in range(0, 5):
        day = (now - timedelta(days=days_back)).replace(hour=23, minute=30, second=0, microsecond=0)
        end = min(now, day) if days_back == 0 else day
        yield end - timedelta(hours=window_hours), end


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", choices=sorted(CREDENTIAL_SETS), default="trading")
    parser.add_argument("--exchange", default="MCX")
    parser.add_argument("--token", help="symbol token; default = nearest CRUDEOIL future from DB")
    parser.add_argument("--hours", type=int, default=3, help="window length in hours (default 3)")
    parser.add_argument("--real-ip", action="store_true",
                        help="send the real public/local IP in headers instead of the SDK's hard-coded values")
    args = parser.parse_args()

    import pyotp
    from SmartApi import SmartConnect

    api_key, client_code, password, totp_secret = load_credentials(args.set)

    if args.token:
        token, symbol = args.token, f"token {args.token}"
    else:
        token, symbol = find_crude_future(args.exchange)
    print(f"Credential set : {args.set}")
    print(f"Instrument     : {symbol} ({args.exchange})")

    api = SmartConnect(api_key=api_key)
    from src.brokers.angel_client import apply_real_client_address
    apply_real_client_address(api)
    print(f"Headers        : X-ClientPublicIP={api.clientPublicIp} X-ClientLocalIP={api.clientLocalIp}")
    session = api.generateSession(client_code, password, pyotp.TOTP(totp_secret).now())
    if not (session and session.get("status") and session.get("data")):
        print(f"FAIL: login rejected -> {session.get('errorcode') or ''} {session.get('message') or ''}".strip())
        return 1
    print("Login          : OK")

    best = 0
    for start, end in candidate_windows(args.hours):
        params = {
            "exchange": args.exchange,
            "symboltoken": token,
            "interval": "ONE_MINUTE",
            "fromdate": start.strftime("%Y-%m-%d %H:%M"),
            "todate": end.strftime("%Y-%m-%d %H:%M"),
        }
        result = api.getCandleData(params)
        time.sleep(0.4)  # stay under 3 getCandleData calls/sec
        if not isinstance(result, dict) or not result.get("status"):
            msg = (result or {}).get("message") if isinstance(result, dict) else str(result)
            code = (result or {}).get("errorcode") if isinstance(result, dict) else ""
            print(f"Window {params['fromdate']} -> {params['todate']}: ERROR {code} {msg}")
            continue
        data = result.get("data") or []
        print(f"Window {params['fromdate']} -> {params['todate']}: {len(data)} candles")
        if data:
            best = len(data)
            print(f"First candle   : {data[0][0]}")
            print(f"Last candle    : {data[-1][0]}")
            break

    print("-" * 50)
    print(f"Candles        : {best}")
    print(f"Gate (>= {GATE_CANDLES})   : {'PASS' if best >= GATE_CANDLES else 'FAIL'}")
    print(f"MACD (>= {MACD_CANDLES})   : {'PASS' if best >= MACD_CANDLES else 'FAIL'}")
    return 0 if best >= MACD_CANDLES else 1


if __name__ == "__main__":
    sys.exit(main())
