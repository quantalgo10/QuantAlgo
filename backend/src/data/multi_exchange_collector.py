"""
Multi-Exchange Options Data Collector
=====================================
Supports collecting options data from multiple exchanges:
- MCX: CRUDEOIL, NATURALGAS, GOLD, SILVER
- NSE (NFO): NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY
- BSE (BFO): SENSEX, BANKEX

Usage:
    python multi_exchange_collector.py --exchange MCX --underlying CRUDEOIL --days 7
    python multi_exchange_collector.py --exchange NFO --underlying NIFTY --days 7
    python multi_exchange_collector.py --exchange BFO --underlying SENSEX --days 7
    python multi_exchange_collector.py --all --days 7  # Collect all configured underlyings
"""

import signal
import sys
import os
import json
import time
import logging
import random
import requests
import uuid
import socket
import http.client
import pyotp
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Tuple
from dataclasses import dataclass
from dotenv import load_dotenv

sys.path.append(str(Path(__file__).resolve().parent.parent))

from SmartApi import SmartConnect
from tqdm import tqdm
from sqlalchemy import create_engine
from tqdm.contrib.logging import logging_redirect_tqdm
from db_pg_sync import _get_pool

# === Constants ===
MAX_RETRIES = 3
BASE_RETRY_DELAY = 5
REQUEST_TIMEOUT = 30
API_BASE_URL = "apiconnect.angelone.in"
MIN_YEAR = 2020


@dataclass
class ExchangeConfig:
    """Configuration for each exchange/underlying combination"""
    exchange: str
    underlying: str
    lot_size: int
    strike_interval: int
    trading_hours: Tuple[int, int]
    num_strikes: int = 10  # Number of strikes around ATM


# Exchange configurations
EXCHANGE_CONFIGS: Dict[str, Dict[str, ExchangeConfig]] = {
    "MCX": {
        "CRUDEOIL": ExchangeConfig("MCX", "CRUDEOIL", 100, 50, (9, 23)),
        "NATURALGAS": ExchangeConfig("MCX", "NATURALGAS", 1250, 5, (9, 23)),
        "GOLD": ExchangeConfig("MCX", "GOLD", 100, 100, (9, 23)),
        "GOLDM": ExchangeConfig("MCX", "GOLDM", 10, 50, (9, 23)),
        "SILVER": ExchangeConfig("MCX", "SILVER", 30, 500, (9, 23)),
        "SILVERM": ExchangeConfig("MCX", "SILVERM", 5, 250, (9, 23)),
    },
    "NFO": {
        "NIFTY": ExchangeConfig("NFO", "NIFTY", 75, 50, (9, 15)),
        "BANKNIFTY": ExchangeConfig("NFO", "BANKNIFTY", 30, 100, (9, 15)),
        "FINNIFTY": ExchangeConfig("NFO", "FINNIFTY", 40, 50, (9, 15)),
        "MIDCPNIFTY": ExchangeConfig("NFO", "MIDCPNIFTY", 75, 25, (9, 15)),
    },
    "BFO": {
        "SENSEX": ExchangeConfig("BFO", "SENSEX", 20, 100, (9, 15)),
        "BANKEX": ExchangeConfig("BFO", "BANKEX", 30, 100, (9, 15)),
    },
}


# === Setup Graceful Exit ===
class GracefulExit(Exception):
    """Custom exception for graceful shutdown"""
    pass


def signal_handler(sig, frame):
    raise GracefulExit()


signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)


# === Environment Setup ===
def load_environment() -> bool:
    """Load and validate environment variables"""
    possible_paths = [
        Path(__file__).resolve().parents[3] / ".env",
        Path(__file__).resolve().parents[2] / ".env",
        Path(__file__).resolve().parents[1] / ".env",
    ]
    
    env_path = None
    for path in possible_paths:
        if path.exists():
            env_path = path
            break
    
    if not env_path:
        logging.error(f"Environment file not found. Searched: {[str(p) for p in possible_paths]}")
        return False
    
    logging.info(f"Loading environment from: {env_path}")
    load_dotenv(env_path)
    
    # Check for Historical API credentials first, fallback to Trading API
    api_key = os.getenv("ANGEL_HISTORICAL_API_KEY") or os.getenv("ANGEL_ONE_API_KEY")
    client_code = os.getenv("ANGEL_HISTORICAL_CLIENT_CODE") or os.getenv("ANGEL_ONE_CLIENT_CODE")
    password = os.getenv("ANGEL_HISTORICAL_PASSWORD") or os.getenv("ANGEL_ONE_PASSWORD")
    totp_secret = os.getenv("ANGEL_HISTORICAL_TOTP_SECRET") or os.getenv("ANGEL_ONE_TOTP_SECRET")
    
    if api_key:
        os.environ["ANGEL_API_KEY"] = api_key
        os.environ["ANGEL_CLIENT_CODE"] = client_code or ""
        os.environ["ANGEL_PASSWORD"] = password or ""
        os.environ["ANGEL_TOTP_SECRET"] = totp_secret or ""
        
        if os.getenv("ANGEL_HISTORICAL_API_KEY"):
            logging.info("✅ Using Historical API credentials (ANGEL_HISTORICAL_*)")
        else:
            logging.info("📌 Using Trading API credentials (ANGEL_ONE_*)")
    
    required_vars = ["ANGEL_API_KEY", "ANGEL_CLIENT_CODE", "ANGEL_PASSWORD", "ANGEL_TOTP_SECRET"]
    
    missing = [var for var in required_vars if not os.getenv(var)]
    if missing:
        logging.error(f"Missing required environment variables: {missing}")
        return False
    return True


if not load_environment():
    sys.exit(1)


# === Logging Setup ===
def setup_logging() -> None:
    """Configure logging with file and console handlers"""
    log_dir = Path(__file__).parent / "logs"
    log_dir.mkdir(exist_ok=True)
    
    formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')
    
    file_handler = logging.FileHandler(
        log_dir / f"multi_exchange_{datetime.now().strftime('%Y%m%d')}.log",
        encoding='utf-8'
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)
    
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)
    
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)
    logger.handlers.clear()
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)


setup_logging()
logger = logging.getLogger(__name__)


class MultiExchangeCollector:
    """Data collector supporting multiple exchanges and underlyings"""
    
    def __init__(self, config: ExchangeConfig):
        """Initialize collector for specific exchange/underlying"""
        self.config = config
        self.api = None
        self.session_valid = False
        self.session_expiry = None
        self.retry_count = MAX_RETRIES
        self.retry_delay = BASE_RETRY_DELAY
        
        # Network information
        self.local_ip = self._get_local_ip()
        self.public_ip = self._get_public_ip()
        self.mac_address = self._get_mac_address()
        
        self.headers = None
        self.error_counts = {
            'login': 0, 'price_data': 0, 'oi_data': 0, 
            'network': 0, 'other': 0
        }
        
        # SQLAlchemy engine
        self.engine = create_engine("postgresql+psycopg2://postgres:postgres@localhost/quantalgo_db")
    
    def _get_local_ip(self) -> str:
        try:
            return socket.gethostbyname(socket.gethostname())
        except:
            return "127.0.0.1"
    
    def _get_public_ip(self) -> str:
        services = [
            "https://api.ipify.org",
            "https://ident.me",
        ]
        for service in services:
            try:
                response = requests.get(service, timeout=5)
                if response.status_code == 200:
                    return response.text.strip()
            except:
                continue
        return self.local_ip
    
    def _get_mac_address(self) -> str:
        try:
            mac_num = hex(uuid.getnode()).replace('0x', '').upper()
            return ':'.join(mac_num[i:i+2] for i in range(0, 11, 2))
        except:
            return str(uuid.uuid4())
    
    def _is_session_valid(self) -> bool:
        if not self.session_valid:
            return False
        if self.session_expiry and datetime.now() >= self.session_expiry:
            logger.warning("Session expired")
            return False
        return True
    
    def login(self) -> bool:
        """Authenticate with Angel One API"""
        for attempt in range(self.retry_count):
            try:
                logger.info(f"Login attempt {attempt + 1}/{self.retry_count}")
                
                self.api = SmartConnect(api_key=os.getenv("ANGEL_API_KEY"))
                from src.brokers.angel_client import apply_real_client_address
                apply_real_client_address(self.api)
                totp = pyotp.TOTP(os.getenv("ANGEL_TOTP_SECRET")).now()
                
                session = self.api.generateSession(
                    os.getenv("ANGEL_CLIENT_CODE"),
                    os.getenv("ANGEL_PASSWORD"),
                    totp
                )
                
                if 'data' not in session:
                    logger.warning(f"Login failed: {session.get('message', 'Unknown error')}")
                    continue
                
                self.session_valid = True
                self.session_expiry = datetime.now() + timedelta(hours=1)
                
                self.headers = {
                    'Authorization': session['data']['jwtToken'],
                    'X-PrivateKey': os.getenv("ANGEL_API_KEY"),
                    'X-ClientCode': os.getenv("ANGEL_CLIENT_CODE"),
                    'X-FeedToken': session['data']['feedToken'],
                    'X-SourceID': 'WEB',
                    'X-ClientLocalIP': self.local_ip,
                    'X-ClientPublicIP': self.public_ip,
                    'X-MACAddress': self.mac_address,
                    'X-UserType': 'USER',
                    'Content-Type': 'application/json',
                    'Accept': 'application/json'
                }
                
                logger.info("✅ Login successful")
                return True
                
            except Exception as e:
                self.error_counts['login'] += 1
                logger.error(f"Login error: {str(e)}")
            
            time.sleep(min(self.retry_delay * (2 ** attempt), 30))
        
        logger.error("Maximum login attempts reached")
        return False
    
    def get_options(self) -> Optional[pd.DataFrame]:
        """Load options from instruments table for the configured underlying"""
        snapshot_date = datetime.now().date()
        exchange = self.config.exchange
        underlying = self.config.underlying
        
        try:
            query = """
                SELECT symbol, token, strike, expiry, name, instrumenttype, exch_seg
                FROM instruments 
                WHERE updated_date = %s 
                  AND name = %s 
                  AND exch_seg = %s
                  AND instrumenttype IN ('OPTIDX', 'OPTSTK', 'OPTFUT')
            """
            df = pd.read_sql_query(query, self.engine, params=(snapshot_date, underlying, exchange))
            
            if df.empty:
                logger.warning(f"No {underlying} options found for {snapshot_date}")
                # Try loading instruments
                self._load_instruments()
                df = pd.read_sql_query(query, self.engine, params=(snapshot_date, underlying, exchange))
            
            if df.empty:
                logger.error(f"No {underlying} options available")
                return None
            
            # Parse expiry and filter to future expiries
            df['expiry'] = pd.to_datetime(df['expiry'], errors='coerce')
            df = df[df['expiry'].notna()]
            df = df[df['expiry'].dt.date >= datetime.now().date()]
            
            if df.empty:
                logger.error(f"No {underlying} options with valid future expiry")
                return None
            
            # Get nearest expiry
            nearest_expiry = df['expiry'].min()
            df = df[df['expiry'] == nearest_expiry]
            logger.info(f"📅 Nearest expiry: {nearest_expiry.date()}")
            
            # Select strikes around ATM
            df = df.sort_values('strike')
            mid = len(df) // 2
            num_strikes = self.config.num_strikes
            df = df.iloc[max(0, mid - num_strikes//2):mid + num_strikes//2]
            
            logger.info(f"✅ Loaded {len(df)} {underlying} options for {nearest_expiry.date()}")
            return df[['symbol', 'token', 'strike', 'expiry']]
            
        except Exception as e:
            logger.error(f"Error loading options: {str(e)}")
            return None
    
    def _load_instruments(self):
        """Load instruments from API to database"""
        try:
            import instrument_loader
            logger.info("📥 Loading fresh instruments from API...")
            instrument_loader.load_instruments_from_api_to_db()
        except Exception as e:
            logger.warning(f"Could not load instruments: {e}")
    
    def _make_api_request(self, endpoint: str, payload: dict) -> Optional[dict]:
        """Generic API request handler"""
        request_id = str(uuid.uuid4())[:8]
        
        for attempt in range(self.retry_count):
            try:
                if not self._is_session_valid() and not self.login():
                    return None
                
                conn = http.client.HTTPSConnection(API_BASE_URL, timeout=REQUEST_TIMEOUT)
                conn.request("POST", endpoint, json.dumps(payload), self.headers)
                response = conn.getresponse()
                
                if response.status == 401:
                    self.session_valid = False
                    continue
                
                raw = response.read().decode("utf-8")
                
                if response.status != 200:
                    logger.warning(f"API request failed [{request_id}]: HTTP {response.status}")
                    time.sleep(self.retry_delay * (attempt + 1))
                    continue
                
                return json.loads(raw)
                
            except Exception as e:
                logger.warning(f"Request error [{request_id}]: {str(e)}")
                time.sleep(self.retry_delay * (attempt + 1))
        
        return None
    
    def fetch_option_data(self, token: str, symbol: str,
                         start_time: datetime, end_time: datetime) -> Optional[pd.DataFrame]:
        """Fetch OHLCV data for an option"""
        fetch_id = str(uuid.uuid4())[:8]
        logger.debug(f"🔄 FETCH [{fetch_id}]: {symbol}")
        
        try:
            # Validate dates
            if start_time.year < MIN_YEAR or end_time > datetime.now():
                return None
            if start_time.weekday() >= 5:  # Weekend
                return None
            
            interval = "ONE_MINUTE" if (end_time - start_time).days <= 1 else "FIVE_MINUTE"
            
            payload = {
                "exchange": self.config.exchange,
                "symboltoken": token,
                "interval": interval,
                "fromdate": start_time.strftime('%Y-%m-%d %H:%M'),
                "todate": end_time.strftime('%Y-%m-%d %H:%M')
            }
            
            # Fetch price data
            price_response = self._make_api_request(
                "/rest/secure/angelbroking/historical/v1/getCandleData",
                payload
            )
            
            if not price_response or not price_response.get('data'):
                self.error_counts['price_data'] += 1
                return None
            
            # Process data
            price_data = pd.DataFrame(
                price_response['data'],
                columns=['timestamp', 'open', 'high', 'low', 'close', 'volume']
            )
            # Convert to datetime and normalize to timezone-naive (remove tz info for merge compatibility)
            price_data['timestamp'] = pd.to_datetime(price_data['timestamp']).dt.tz_localize(None)
            
            # Filter trading hours
            trading_start, trading_end = self.config.trading_hours
            price_data = price_data[
                (price_data['timestamp'].dt.hour >= trading_start) &
                (price_data['timestamp'].dt.hour <= trading_end)
            ]
            
            if price_data.empty:
                return None
            
            # Try to fetch OI data (may not be available)
            oi_response = self._make_api_request(
                "/rest/secure/angelbroking/historical/v1/getOIData",
                payload
            )
            
            if oi_response and oi_response.get('data'):
                oi_data = pd.DataFrame(
                    oi_response['data'],
                    columns=['timestamp', 'openInterest', 'changeinOpenInterest']
                )
                # Normalize OI timestamps to timezone-naive for merge compatibility
                oi_data['timestamp'] = pd.to_datetime(oi_data['timestamp']).dt.tz_localize(None)
                price_data = price_data.merge(oi_data, on='timestamp', how='left')
            else:
                price_data['openInterest'] = 0
                price_data['changeinOpenInterest'] = 0
            
            price_data['symbol'] = symbol
            
            logger.info(f"✅ FETCH [{fetch_id}]: {len(price_data)} points for {symbol}")
            return price_data.sort_values('timestamp')
            
        except Exception as e:
            self.error_counts['other'] += 1
            logger.error(f"🚨 FETCH ERROR [{fetch_id}]: {str(e)}")
            return None
    
    def _upsert_ohlcv(self, df: pd.DataFrame) -> int:
        """Bulk insert DataFrame rows into ohlcv table. Returns rows inserted."""
        if df.empty:
            return 0
        
        pool = _get_pool()
        conn = pool.getconn()
        rows_inserted = 0
        try:
            with conn.cursor() as cur:
                insert_query = """
                    INSERT INTO ohlcv (
                        timestamp, option_type, strike, expiry, 
                        open, high, low, close, volume,
                        exchange, symbol, underlying
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (timestamp, exchange, underlying, option_type, strike) 
                    DO NOTHING
                """
                
                for _, row in df.iterrows():
                    cur.execute(insert_query, (
                        row['timestamp'], row['option_type'], row['strike'],
                        row['expiry'], row['open'], row['high'], row['low'],
                        row['close'], row['volume'], row['exchange'],
                        row['symbol'], row['underlying']
                    ))
                    rows_inserted += cur.rowcount
                
            conn.commit()
            logger.debug(f"Processed {len(df)} rows, inserted {rows_inserted} for {self.config.underlying}")
            return rows_inserted
        except Exception as e:
            logger.error(f"DB insert failed: {e}")
            conn.rollback()
            return 0
        finally:
            pool.putconn(conn)
    
    def collect_data_for_date(self, target_date: datetime, options: pd.DataFrame) -> Tuple[int, int, int, int]:
        """Collect data for all options on a specific date. Returns (success, skipped, failed, rows_inserted)"""
        trading_start, trading_end = self.config.trading_hours
        start_time = target_date.replace(hour=trading_start, minute=0, second=0)
        end_time = target_date.replace(hour=trading_end, minute=30, second=0)
        
        success, skipped, failed = [], [], []
        total_rows = 0
        ce_rows, pe_rows = 0, 0
        
        with logging_redirect_tqdm():
            with tqdm(options.iterrows(), total=len(options),
                     desc=f"📅 {target_date.strftime('%Y-%m-%d')} [{self.config.underlying}]",
                     unit="opt") as pbar:
                
                for _, option in pbar:
                    symbol = option['symbol']
                    token = str(option['token'])
                    
                    try:
                        data = self.fetch_option_data(token, symbol, start_time, end_time)
                        
                        if data is None or data.empty:
                            failed.append(symbol)
                            continue
                        
                        # Add metadata
                        opt_type = 'CE' if 'CE' in symbol else 'PE'
                        data['option_type'] = opt_type
                        data['strike'] = option['strike']
                        data['expiry'] = option['expiry']
                        data['exchange'] = self.config.exchange
                        data['underlying'] = self.config.underlying
                        
                        rows = self._upsert_ohlcv(data)
                        total_rows += rows
                        if opt_type == 'CE':
                            ce_rows += rows
                        else:
                            pe_rows += rows
                        success.append(symbol)
                        
                    except Exception as e:
                        failed.append(symbol)
                        logger.error(f"Error processing {symbol}: {str(e)}")
                    
                    time.sleep(0.5)  # Rate limiting
        
        logger.info(
            f"📊 {target_date.date()} [{self.config.underlying}]: "
            f"{len(success)} success, {len(failed)} failed | "
            f"Inserted: {total_rows} rows (CE: {ce_rows}, PE: {pe_rows})"
        )
        
        return len(success), len(skipped), len(failed), total_rows
    
    def get_trading_dates(self, days_back: int) -> List[datetime]:
        """Generate list of trading dates"""
        dates = []
        cursor = datetime.now().date()
        
        while len(dates) < days_back:
            if cursor.weekday() < 5:  # Skip weekends
                dates.append(datetime.combine(cursor, datetime.min.time()))
            cursor -= timedelta(days=1)
        
        return sorted(dates)
    
    def collect_data(self, days_back: int = 7) -> None:
        """Main collection loop"""
        logger.info(f"=== Starting {self.config.exchange}/{self.config.underlying} Data Collector ===")
        
        if not self.login():
            logger.error("Login failed, aborting")
            return
        
        options = self.get_options()
        if options is None or options.empty:
            logger.error("No options data available, aborting")
            return
        
        dates = self.get_trading_dates(days_back)
        logger.info(f"Processing {len(dates)} trading dates")
        
        total_success, total_failed, total_rows = 0, 0, 0
        
        for date in tqdm(dates, desc=f"📆 {self.config.underlying}", unit="day"):
            try:
                success, _, failed, rows = self.collect_data_for_date(date, options)
                total_success += success
                total_failed += failed
                total_rows += rows
                time.sleep(3)
            except GracefulExit:
                logger.warning("Graceful exit requested")
                return
            except Exception as e:
                logger.error(f"Error processing {date.date()}: {e}")
                continue
        
        logger.info(f"=== {self.config.underlying} Collection Complete ===")
        self._log_summary(total_success, total_failed, total_rows, dates)
    
    def _log_summary(self, total_success: int = 0, total_failed: int = 0, 
                     total_rows: int = 0, dates: List[datetime] = None):
        """Log detailed collection summary with database stats"""
        print("\n" + "═" * 60)
        print(f"  📊 {self.config.underlying} COLLECTION SUMMARY")
        print("═" * 60)
        
        # Session stats
        print(f"\n  🔄 Session Statistics:")
        print(f"     Options processed: {total_success + total_failed}")
        print(f"     ✅ Successful: {total_success}")
        print(f"     ❌ Failed: {total_failed}")
        print(f"     📝 Rows inserted this session: {total_rows}")
        
        # Error breakdown
        print(f"\n  ⚠️  Error Breakdown:")
        print(f"     Login errors: {self.error_counts['login']}")
        print(f"     Price data errors: {self.error_counts['price_data']}")
        print(f"     OI data errors: {self.error_counts['oi_data']}")
        print(f"     Network errors: {self.error_counts['network']}")
        
        # Database stats
        try:
            pool = _get_pool()
            conn = pool.getconn()
            with conn.cursor() as cur:
                # Total rows for this underlying
                cur.execute("""
                    SELECT COUNT(*), 
                           MIN(timestamp)::date, 
                           MAX(timestamp)::date
                    FROM ohlcv 
                    WHERE exchange = %s AND underlying = %s
                """, (self.config.exchange, self.config.underlying))
                total, min_date, max_date = cur.fetchone()
                
                # By option type
                cur.execute("""
                    SELECT option_type, COUNT(*) 
                    FROM ohlcv 
                    WHERE exchange = %s AND underlying = %s 
                    GROUP BY option_type
                """, (self.config.exchange, self.config.underlying))
                by_type = dict(cur.fetchall())
                
                # By date (last 5 dates)
                cur.execute("""
                    SELECT timestamp::date as date, COUNT(*) 
                    FROM ohlcv 
                    WHERE exchange = %s AND underlying = %s 
                    GROUP BY date 
                    ORDER BY date DESC 
                    LIMIT 5
                """, (self.config.exchange, self.config.underlying))
                by_date = cur.fetchall()
                
                # Distinct strikes
                cur.execute("""
                    SELECT COUNT(DISTINCT strike) 
                    FROM ohlcv 
                    WHERE exchange = %s AND underlying = %s
                """, (self.config.exchange, self.config.underlying))
                distinct_strikes = cur.fetchone()[0]
                
            pool.putconn(conn)
            
            print(f"\n  🗄️  Database Statistics ({self.config.exchange}/{self.config.underlying}):")
            print(f"     Total rows: {total:,}")
            print(f"     Date range: {min_date} → {max_date}")
            print(f"     Distinct strikes: {distinct_strikes}")
            print(f"     CE rows: {by_type.get('CE', 0):,}")
            print(f"     PE rows: {by_type.get('PE', 0):,}")
            
            print(f"\n  📅 Recent Data (rows per date):")
            for date, count in by_date:
                print(f"     {date}: {count:,} rows")
                
        except Exception as e:
            logger.error(f"Failed to fetch DB stats: {e}")
        
        print("\n" + "═" * 60 + "\n")


def collect_all(days_back: int = 7):
    """Collect data for all configured exchanges/underlyings"""
    for exchange, underlyings in EXCHANGE_CONFIGS.items():
        for underlying, config in underlyings.items():
            try:
                logger.info(f"\n{'='*50}")
                logger.info(f"Starting {exchange}/{underlying}")
                logger.info(f"{'='*50}")
                
                collector = MultiExchangeCollector(config)
                collector.collect_data(days_back)
                
            except GracefulExit:
                logger.warning("Collection interrupted by user")
                return
            except Exception as e:
                logger.error(f"Error collecting {exchange}/{underlying}: {e}")
                continue


def main():
    import argparse
    
    parser = argparse.ArgumentParser(description="Multi-Exchange Options Data Collector")
    parser.add_argument("--exchange", type=str, choices=["MCX", "NFO", "BFO"],
                       help="Exchange to collect from")
    parser.add_argument("--underlying", type=str,
                       help="Underlying symbol (e.g., NIFTY, CRUDEOIL)")
    parser.add_argument("--days", type=int, default=7,
                       help="Number of days to collect")
    parser.add_argument("--all", action="store_true",
                       help="Collect all configured underlyings")
    parser.add_argument("--list", action="store_true",
                       help="List available exchanges and underlyings")
    
    args = parser.parse_args()
    
    if args.list:
        print("\n📋 Available Exchanges and Underlyings:")
        print("="*50)
        for exchange, underlyings in EXCHANGE_CONFIGS.items():
            print(f"\n{exchange}:")
            for underlying, config in underlyings.items():
                print(f"   {underlying} (Lot: {config.lot_size}, Strike Interval: {config.strike_interval})")
        return
    
    if args.all:
        collect_all(args.days)
        return
    
    if not args.exchange or not args.underlying:
        parser.print_help()
        print("\n❌ Error: Please specify --exchange and --underlying, or use --all")
        print("\nExamples:")
        print("  python multi_exchange_collector.py --exchange MCX --underlying CRUDEOIL --days 7")
        print("  python multi_exchange_collector.py --exchange NFO --underlying NIFTY --days 7")
        print("  python multi_exchange_collector.py --all --days 7")
        return
    
    # Validate exchange/underlying
    if args.exchange not in EXCHANGE_CONFIGS:
        print(f"❌ Unknown exchange: {args.exchange}")
        return
    
    if args.underlying not in EXCHANGE_CONFIGS[args.exchange]:
        print(f"❌ Unknown underlying {args.underlying} for exchange {args.exchange}")
        print(f"   Available: {list(EXCHANGE_CONFIGS[args.exchange].keys())}")
        return
    
    config = EXCHANGE_CONFIGS[args.exchange][args.underlying]
    collector = MultiExchangeCollector(config)
    
    try:
        collector.collect_data(args.days)
    except GracefulExit:
        logger.warning("Terminated by user")
    except Exception:
        logger.exception("Fatal error")
        sys.exit(1)


if __name__ == "__main__":
    main()
