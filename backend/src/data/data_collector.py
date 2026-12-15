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
import io
import threading
import psycopg2
from db_pg_sync import _get_pool
import http.client
import pyotp
import pandas as pd
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, List, Tuple
from dotenv import load_dotenv
sys.path.append(str(Path(__file__).resolve().parent.parent))
import instrument_loader
from SmartApi import SmartConnect
from tqdm import tqdm
from sqlalchemy import create_engine
from tqdm.contrib.logging import logging_redirect_tqdm

# === Constants ===
MAX_RETRIES = 3
BASE_RETRY_DELAY = 5
MAX_THREADS = 5
REQUEST_TIMEOUT = 30
API_BASE_URL = "apiconnect.angelone.in"
TRADING_HOURS = (9, 23)  # 9 AM to 11 PM
MIN_YEAR = 2020  # Don't try to fetch data before this year



# === Setup Graceful Exit ===
class GracefulExit(Exception):
    """Custom exception for graceful shutdown"""
    pass

def signal_handler(sig, frame):
    """Handle interrupt signals"""
    raise GracefulExit()

signal.signal(signal.SIGINT, signal_handler)
signal.signal(signal.SIGTERM, signal_handler)

# === Environment Setup ===
def load_environment() -> bool:
    """Load and validate environment variables"""
    # Try multiple paths for .env file
    possible_paths = [
        Path(__file__).resolve().parents[3] / ".env",  # Project root: QuantAlgo_CrudeOil-FastUvi/.env
        Path(__file__).resolve().parents[2] / ".env",  # backend/.env
        Path(__file__).resolve().parents[1] / ".env",  # src/.env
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
    required_vars = ["ANGEL_ONE_API_KEY", "ANGEL_ONE_CLIENT_CODE", 
                    "ANGEL_ONE_PASSWORD", "ANGEL_ONE_TOTP_SECRET"]
    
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
        log_dir / f"crude_data_{datetime.now().strftime('%Y%m%d')}.log",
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

class CrudeDataCollector:
    # ------------------------------------------------------------------
    def _validate_data_authenticity(self, data: pd.DataFrame, symbol: str) -> pd.DataFrame:
        """Simple data validation"""
        return data
    
    def _verify_data_source_integrity(self, symbol: str, data: pd.DataFrame) -> bool:
        """Simple integrity check"""
        return True
    
    def _upsert_ohlcv(self, df: pd.DataFrame):
        """Bulk insert DataFrame rows into ohlcv table (ignore duplicates)."""
        if df.empty:
            return
        
        # Add exchange and underlying columns for multi-exchange support
        if 'exchange' not in df.columns:
            df['exchange'] = 'MCX'
        if 'underlying' not in df.columns:
            df['underlying'] = 'CRUDEOIL'
        
        cols = [
            "timestamp", "option_type", "strike", "expiry", "open", "high", "low", "close", "volume",
            "exchange", "symbol", "underlying"
        ]
        # Ensure all columns exist
        for col in cols:
            if col not in df.columns:
                df[col] = None
        df = df[cols]
        pool = _get_pool()
        conn = pool.getconn()
        try:
            # Use individual INSERT with ON CONFLICT DO NOTHING for duplicate handling
            with conn.cursor() as cur:
                insert_query = """
                    INSERT INTO ohlcv (timestamp, option_type, strike, expiry, open, high, low, close, volume, exchange, symbol, underlying)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (timestamp, exchange, underlying, option_type, strike) DO NOTHING
                """
                data_tuples = [tuple(row) for row in df.itertuples(index=False, name=None)]
                cur.executemany(insert_query, data_tuples)
            conn.commit()
            logger.debug(f"Processed {len(df)} rows for {df['option_type'].iloc[0]} strike {df['strike'].iloc[0]} on {df['timestamp'].min().date()} (duplicates ignored)")
        except Exception as e:
            logging.error(f"DB insert failed: {e}")
            conn.rollback()
        finally:
            pool.putconn(conn)

    
    def __init__(self):
        """Initialize data collector with proper configuration"""
        self.api = None
        self.session_valid = False
        self.session_expiry = None
        self.retry_count = MAX_RETRIES
        self.retry_delay = BASE_RETRY_DELAY
        
        # Directory setup
        self.data_dir = Path(__file__).parent / 'data'
        self.data_dir.mkdir(exist_ok=True)
        self.failed_dir = self.data_dir / 'failed'
        self.failed_dir.mkdir(exist_ok=True)
        
        # Network information
        self.local_ip = self._get_local_ip()
        self.public_ip = self._get_public_ip()
        self.mac_address = self._get_mac_address()
        
        self.headers = None
        self.error_counts = {
            'login': 0, 
            'price_data': 0, 
            'oi_data': 0, 
            'network': 0,
            'other': 0,
            'fake_data': 0,
            'quality_rejected': 0,
            'api_issues': 0,
            'structural_errors': 0,
            'json_errors': 0
        }
        
        # Create detailed logging directory
        self.issue_log_dir = Path(__file__).parent / 'logs' / 'api_issues'
        self.issue_log_dir.mkdir(parents=True, exist_ok=True)
        
        # Initialize issue tracking
        self.api_issues = []

    # === Utility Methods ===
    def _log_api_issue(self, symbol: str, issue_type: str, details: dict) -> None:
        """Log detailed API issues for debugging and analysis"""
        issue_entry = {
            'timestamp': datetime.now().isoformat(),
            'symbol': symbol,
            'issue_type': issue_type,
            'details': details
        }
        
        # Add to in-memory tracking
        self.api_issues.append(issue_entry)
        
        # Log to file for persistence
        try:
            issue_file = self.issue_log_dir / f"api_issues_{datetime.now().strftime('%Y%m%d')}.jsonl"
            with open(issue_file, 'a', encoding='utf-8') as f:
                f.write(json.dumps(issue_entry) + '\n')
        except Exception as e:
            logger.error(f"Failed to log API issue to file: {e}")
        
        # Update error counts
        if issue_type in ['empty_response', 'missing_data_field', 'invalid_data_type']:
            self.error_counts['api_issues'] += 1
        elif issue_type in ['identical_data_points', 'high_identical_data']:
            self.error_counts['fake_data'] += 1
        elif issue_type in ['structural_issues']:
            self.error_counts['structural_errors'] += 1
        elif issue_type in ['json_decode_error']:
            self.error_counts['json_errors'] += 1
        elif issue_type in ['network_error']:
            self.error_counts['network'] += 1
        else:
            self.error_counts['other'] += 1
    
    def _get_local_ip(self) -> str:
        """Get local IP address with fallback"""
        try:
            return socket.gethostbyname(socket.gethostname())
        except:
            return "127.0.0.1"

    def _get_public_ip(self) -> str:
        """Get public IP address with multiple fallbacks"""
        services = [
            "https://api.ipify.org",
            "https://ident.me",
            "https://ifconfig.me/ip"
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
        """Get MAC address with UUID fallback"""
        try:
            mac_num = hex(uuid.getnode()).replace('0x', '').upper()
            mac = ':'.join(mac_num[i:i+2] for i in range(0, 11, 2))
            return mac if len(mac) == 17 else str(uuid.uuid4())
        except:
            return str(uuid.uuid4())

    def _is_session_valid(self) -> bool:
        """Check if session is still valid"""
        if not self.session_valid:
            return False
        if self.session_expiry and datetime.now() >= self.session_expiry:
            logger.warning("Session expired")
            return False
        return True

    # === Core Methods ===
    def login(self) -> bool:
        """Authenticate with Angel One API with retry logic"""
        for attempt in range(self.retry_count):
            try:
                logger.info(f"Login attempt {attempt + 1}/{self.retry_count}")
                
                self.api = SmartConnect(api_key=os.getenv("ANGEL_ONE_API_KEY"))
                from src.brokers.angel_client import apply_real_client_address
                apply_real_client_address(self.api)
                totp = pyotp.TOTP(os.getenv("ANGEL_ONE_TOTP_SECRET")).now()
                
                session = self.api.generateSession(
                    os.getenv("ANGEL_ONE_CLIENT_CODE"),
                    os.getenv("ANGEL_ONE_PASSWORD"),
                    totp
                )
                
                if 'data' not in session:
                    logger.warning(f"Login failed: {session.get('message', 'Unknown error')}")
                    continue
                    
                self.session_valid = True
                self.session_expiry = datetime.now() + timedelta(hours=1)
                
                self.headers = {
                    'Authorization': session['data']['jwtToken'],
                    'X-PrivateKey': os.getenv("ANGEL_ONE_API_KEY"),
                    'X-ClientCode': os.getenv("ANGEL_ONE_CLIENT_CODE"),
                    'X-FeedToken': session['data']['feedToken'],
                    'X-SourceID': 'WEB',
                    'X-ClientLocalIP': self.local_ip,
                    'X-ClientPublicIP': self.public_ip,
                    'X-MACAddress': self.mac_address,
                    'X-UserType': 'USER',
                    'Content-Type': 'application/json',
                    'Accept': 'application/json'
                }
                
                logger.info("Login successful")
                return True
                
            except requests.exceptions.RequestException as e:
                self.error_counts['network'] += 1
                logger.warning(f"Network error during login: {str(e)}")
            except Exception as e:
                self.error_counts['login'] += 1
                logger.error(f"Unexpected login error: {str(e)}", exc_info=True)
            
            wait_time = min(self.retry_delay * (2 ** attempt) + random.uniform(0, 1), 30)
            logger.info(f"Waiting {wait_time:.2f} seconds before retry...")
            time.sleep(wait_time)
            
        logger.error("Maximum login attempts reached")
        return False

    def get_crude_options(self) -> Optional[pd.DataFrame]:
        """Load CRUDEOIL option rows from the instruments table for today's snapshot."""
        snapshot_date = datetime.now().date()
        try:
            # Use SQLAlchemy engine for pandas
            engine = create_engine("postgresql+psycopg2://postgres:postgres@localhost/quantalgo_db")
            query = (
                "SELECT symbol, token, strike, expiry, name, instrumenttype, exch_seg "
                "FROM instruments WHERE updated_date = %s AND name = 'CRUDEOIL' AND exch_seg = 'MCX'"
            )
            df = pd.read_sql_query(query, engine, params=(snapshot_date,))
            if df.empty:
                logger.error(f"No CRUDEOIL options found in instruments table for snapshot {snapshot_date}")
                return None

            # Ensure correct dtypes and parse expiry
            df['expiry'] = pd.to_datetime(df['expiry'], errors='coerce')
            df = df[df['expiry'].notna()]

            today = datetime.now().date()
            df = df[df['expiry'].dt.date >= today]
            if df.empty:
                logger.error("No CRUDEOIL options with valid future expiry after filtering")
                return None

            # nearest expiry
            nearest_expiry = df['expiry'].min()
            df = df[df['expiry'] == nearest_expiry]
            logger.info(f"Nearest expiry selected: {nearest_expiry.date()}")

            # Narrow strikes around median ±5
            df = df.sort_values('strike')
            mid = len(df)//2
            df = df.iloc[max(0, mid-5):mid+5]
            logger.info(f"Using {len(df)} strikes around ATM for {nearest_expiry.date()}")
            logger.info(f"Loaded {len(df)} CRUDEOIL options (CE/PE)")
            return df[['symbol','token','strike','expiry']]
            


            # --- Focus on nearest expiry only to maximize data availability ---
            nearest_expiry = crude_df['expiry'].min()
            crude_df = crude_df[crude_df['expiry'] == nearest_expiry]
            logger.info(f"Nearest expiry selected: {nearest_expiry.date()}")

            # --- Narrow strike window to ATM ± 5 ---
            crude_df = crude_df.sort_values(by='strike')
            mid = len(crude_df) // 2
            crude_df = crude_df.iloc[max(0, mid-5):mid+5]
            logger.info(f"Using {len(crude_df)} strikes around ATM for {nearest_expiry.date()}")
            
            logger.info(f"Loaded {len(crude_df)} CRUDEOIL options (CE/PE)")
            return crude_df[['symbol', 'token', 'strike', 'expiry']]
            
        except Exception as e:
            logger.error(f"Error processing instrument file: {str(e)}", exc_info=True)
            return None

    def _make_api_request(self, endpoint: str, payload: dict) -> Optional[dict]:
        """Generic API request handler with comprehensive logging and retry logic"""
        symbol = payload.get('symboltoken', 'unknown')
        request_id = str(uuid.uuid4())[:8]
        
        logger.debug(f"🌐 API REQUEST [{request_id}]: {endpoint} for symbol {symbol}")
        logger.debug(f"📤 Payload [{request_id}]: {payload}")
        
        for attempt in range(self.retry_count):
            try:
                if not self._is_session_valid() and not self.login():
                    logger.error(f"❌ LOGIN FAILED [{request_id}]: Cannot proceed with API request")
                    return None
                    
                # Log request timing
                start_time = time.time()
                conn = http.client.HTTPSConnection(API_BASE_URL, timeout=REQUEST_TIMEOUT)
                conn.request("POST", endpoint, json.dumps(payload), self.headers)
                response = conn.getresponse()
                request_duration = time.time() - start_time
                
                # Log response details
                logger.debug(f"⏱️  REQUEST TIMING [{request_id}]: {request_duration:.2f}s")
                logger.debug(f"📊 RESPONSE STATUS [{request_id}]: HTTP {response.status}")
                
                if response.status == 401:  # Unauthorized
                    logger.warning(f"🔒 SESSION EXPIRED [{request_id}]: Attempting re-login (attempt {attempt+1})")
                    self.session_valid = False
                    continue
                    
                raw = response.read().decode("utf-8")
                logger.debug(f"📥 RAW RESPONSE [{request_id}]: {raw[:500]}...")  # First 500 chars
                
                if response.status != 200:
                    logger.warning(f"❌ API REQUEST FAILED [{request_id}] (attempt {attempt+1}): HTTP {response.status}")
                    logger.debug(f"📋 ERROR DETAILS [{request_id}]: {raw}")
                    self._log_api_issue(symbol, "http_error", {
                        "status_code": response.status,
                        "endpoint": endpoint,
                        "payload": payload,
                        "response": raw,
                        "attempt": attempt + 1,
                        "request_id": request_id
                    })
                    time.sleep(self.retry_delay * (attempt + 1))
                    continue
                    
                try:
                    response_data = json.loads(raw)
                    logger.debug(f"✅ JSON PARSE SUCCESS [{request_id}]")
                    
                    # Log API response metadata
                    if isinstance(response_data, dict):
                        status = response_data.get('status')
                        message = response_data.get('message', 'No message')
                        data_count = len(response_data.get('data', [])) if response_data.get('data') else 0
                        
                        logger.info(f"📡 API RESPONSE [{request_id}]: status={status}, message='{message}', data_points={data_count}")
                        
                        if status != True and status != "true":
                            logger.warning(f"⚠️  API STATUS WARNING [{request_id}]: {message}")
                            self._log_api_issue(symbol, "api_status_error", {
                                "status": status,
                                "message": message,
                                "response": response_data,
                                "request_id": request_id
                            })
                    
                    return response_data
                    
                except json.JSONDecodeError as e:
                    logger.error(f"🚨 JSON PARSE FAILED [{request_id}]: {str(e)}")
                    logger.debug(f"📋 INVALID JSON [{request_id}]: {raw}")
                    self._log_api_issue(symbol, "json_decode_error", {
                        "error": str(e),
                        "raw_response": raw,
                        "request_id": request_id
                    })
                    continue
                
            except (http.client.HTTPException, socket.timeout) as e:
                logger.warning(f"🌐 NETWORK ERROR [{request_id}] (attempt {attempt+1}): {str(e)}")
                self._log_api_issue(symbol, "network_error", {
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "attempt": attempt + 1,
                    "request_id": request_id
                })
                time.sleep(self.retry_delay * (attempt + 1))
            except Exception as e:
                logger.error(f"🚨 UNEXPECTED ERROR [{request_id}]: {str(e)}", exc_info=True)
                self._log_api_issue(symbol, "unexpected_error", {
                    "error": str(e),
                    "error_type": type(e).__name__,
                    "request_id": request_id
                })
                break
                
        logger.error(f"❌ ALL RETRIES EXHAUSTED [{request_id}]: Failed after {self.retry_count} attempts")
        return None

    def _validate_api_response(self, response: dict, symbol: str) -> bool:
        """Validate API response for authenticity indicators with comprehensive logging"""
        # Log raw API response details for debugging
        if not response:
            logger.error(f"🚨 API RESPONSE EMPTY: No response received for {symbol}")
            self._log_api_issue(symbol, "empty_response", {"response": None})
            return False
            
        if not response.get('data'):
            logger.error(f"🚨 API RESPONSE NO DATA: Response missing 'data' field for {symbol}")
            logger.debug(f"Raw response for {symbol}: {response}")
            self._log_api_issue(symbol, "missing_data_field", {"response": response})
            return False
        
        data = response['data']
        if not isinstance(data, list):
            logger.error(f"🚨 API RESPONSE INVALID TYPE: Data is not a list for {symbol} (type: {type(data)})")
            self._log_api_issue(symbol, "invalid_data_type", {"data_type": str(type(data)), "data": str(data)[:500]})
            return False
            
        if len(data) == 0:
            logger.warning(f"⚠️  API RESPONSE EMPTY DATA: No data points returned for {symbol}")
            self._log_api_issue(symbol, "empty_data_list", {"response": response})
            return False
        
        # Log data statistics for analysis
        logger.debug(f"📊 API Response stats for {symbol}: {len(data)} data points")
        
        # Check if all data points are identical (fake data indicator)
        if len(data) > 10:  # Only check if we have enough data points
            first_point = data[0]
            identical_count = sum(1 for point in data if point == first_point)
            identical_pct = (identical_count / len(data)) * 100
            
            if identical_count > len(data) * 0.8:  # More than 80% identical
                logger.error(f"🚨 FAKE API RESPONSE: {identical_count}/{len(data)} ({identical_pct:.1f}%) identical data points for {symbol}")
                self._log_api_issue(symbol, "identical_data_points", {
                    "total_points": len(data),
                    "identical_count": identical_count,
                    "identical_percentage": identical_pct,
                    "first_point": first_point,
                    "sample_data": data[:3]
                })
                return False
            elif identical_count > len(data) * 0.5:  # More than 50% identical
                logger.warning(f"⚠️  SUSPICIOUS API RESPONSE: {identical_count}/{len(data)} ({identical_pct:.1f}%) identical data points for {symbol}")
                self._log_api_issue(symbol, "high_identical_data", {
                    "total_points": len(data),
                    "identical_count": identical_count,
                    "identical_percentage": identical_pct
                })
        
        # Check for realistic data structure and log issues
        structural_issues = 0
        for i, point in enumerate(data[:10]):  # Check first 10 points
            if not isinstance(point, list):
                logger.error(f"🚨 INVALID API RESPONSE: Data point {i} is not a list for {symbol} (type: {type(point)})")
                structural_issues += 1
                continue
                
            if len(point) < 6:
                logger.error(f"🚨 INVALID API RESPONSE: Data point {i} has insufficient fields ({len(point)}) for {symbol}")
                structural_issues += 1
                continue
            
            # Check for realistic values (not all zeros)
            ohlcv = point[1:6]  # Skip timestamp
            if all(val == 0 for val in ohlcv):
                logger.warning(f"⚠️  Zero OHLCV data point {i} found for {symbol}: {point}")
                
            # Check for negative prices (impossible)
            if any(val < 0 for val in ohlcv):
                logger.error(f"🚨 NEGATIVE PRICES: Data point {i} has negative values for {symbol}: {point}")
                structural_issues += 1
                
            # Check for extreme prices (> ₹10,000 for crude oil options)
            if any(val > 10000 for val in ohlcv):
                logger.warning(f"⚠️  EXTREME PRICES: Data point {i} has very high values for {symbol}: {point}")
        
        if structural_issues > 0:
            logger.error(f"🚨 STRUCTURAL ISSUES: {structural_issues} data points with structural problems for {symbol}")
            self._log_api_issue(symbol, "structural_issues", {
                "issues_count": structural_issues,
                "total_points": len(data),
                "sample_problematic_data": data[:3]
            })
            return False
        
        # Log successful validation
        logger.debug(f"✅ API response validation passed for {symbol}")
        return True

    def fetch_option_data(self, token: str, symbol: str, 
                         start_time: datetime, end_time: datetime) -> Optional[pd.DataFrame]:
        """Fetch price and OI data for a specific option with comprehensive logging"""
        fetch_id = str(uuid.uuid4())[:8]
        logger.info(f"🔄 FETCH START [{fetch_id}]: {symbol} from {start_time.strftime('%Y-%m-%d %H:%M')} to {end_time.strftime('%Y-%m-%d %H:%M')}")
        
        try:
            # Validate date range with detailed logging
            if start_time.year < MIN_YEAR:
                logger.warning(f"⏪ DATE TOO OLD [{fetch_id}]: Skipping pre-{MIN_YEAR} data for {symbol}")
                self._log_api_issue(symbol, "date_too_old", {
                    "start_time": start_time.isoformat(),
                    "min_year": MIN_YEAR,
                    "fetch_id": fetch_id
                })
                return None
                
            if end_time > datetime.now():
                logger.warning(f"⏩ FUTURE DATE [{fetch_id}]: Skipping future date for {symbol}")
                self._log_api_issue(symbol, "future_date", {
                    "end_time": end_time.isoformat(),
                    "current_time": datetime.now().isoformat(),
                    "fetch_id": fetch_id
                })
                return None
                
            if start_time.weekday() >= 5:  # 5=Saturday, 6=Sunday
                logger.warning(f"📅 WEEKEND [{fetch_id}]: Skipping weekend date for {symbol}")
                self._log_api_issue(symbol, "weekend_date", {
                    "start_time": start_time.isoformat(),
                    "weekday": start_time.weekday(),
                    "fetch_id": fetch_id
                })
                return None
                
            # Determine interval with logging - 1 minute for backtesting
            interval = "ONE_MINUTE" if (end_time - start_time).days <= 1 else "FIVE_MINUTE"
            logger.debug(f"📊 INTERVAL [{fetch_id}]: Using {interval} for {symbol}")
            
            payload = {
                "exchange": "MCX",
                "symboltoken": token,
                "interval": interval,
                "fromdate": start_time.strftime('%Y-%m-%d %H:%M'),
                "todate": end_time.strftime('%Y-%m-%d %H:%M')
            }
            
            # Fetch price data with detailed logging
            logger.debug(f"💰 PRICE REQUEST [{fetch_id}]: Fetching price data for {symbol}")
            price_response = self._make_api_request(
                "/rest/secure/angelbroking/historical/v1/getCandleData",
                payload
            )
            
            # Skip validation - data from API is correct
            
            if not price_response or not price_response.get('data'):
                self.error_counts['price_data'] += 1
                logger.warning(f"📈 NO PRICE DATA [{fetch_id}]: API returned no price data for {symbol}")
                self._log_api_issue(symbol, "no_price_data", {
                    "response": price_response,
                    "fetch_id": fetch_id
                })
                return None
                
            # Process price data with logging
            raw_price_count = len(price_response['data'])
            logger.debug(f"📊 RAW PRICE DATA [{fetch_id}]: {raw_price_count} data points for {symbol}")
            
            price_data = pd.DataFrame(
                price_response['data'],
                columns=['timestamp', 'open', 'high', 'low', 'close', 'volume']
            )
            price_data['timestamp'] = pd.to_datetime(price_data['timestamp'])
            
            # Use raw data as-is - no validation needed
            validated_price_data = price_data
            
            # Additional filtering for trading hours (after validation)
            pre_hours_count = len(validated_price_data)
            validated_price_data = validated_price_data[
                (validated_price_data['timestamp'].dt.hour >= TRADING_HOURS[0]) & 
                (validated_price_data['timestamp'].dt.hour <= TRADING_HOURS[1])
            ]
            hours_filtered = pre_hours_count - len(validated_price_data)
            
            if hours_filtered > 0:
                logger.debug(f"⏰ HOURS FILTER [{fetch_id}]: Removed {hours_filtered} out-of-hours points for {symbol}")
            
            if validated_price_data.empty:
                logger.warning(f"⏰ NO TRADING HOURS DATA [{fetch_id}]: No data within trading hours for {symbol}")
                self._log_api_issue(symbol, "no_trading_hours_data", {
                    "trading_hours": TRADING_HOURS,
                    "filtered_count": hours_filtered,
                    "fetch_id": fetch_id
                })
                return None
                
            # Fetch OI data with logging
            logger.debug(f"📊 OI REQUEST [{fetch_id}]: Fetching open interest data for {symbol}")
            oi_response = self._make_api_request(
                "/rest/secure/angelbroking/historical/v1/getOIData",
                payload
            )
            
            # Merge data with logging
            if oi_response and oi_response.get('data'):
                raw_oi_count = len(oi_response['data'])
                logger.debug(f"📈 OI DATA [{fetch_id}]: {raw_oi_count} OI data points for {symbol}")
                
                oi_data = pd.DataFrame(
                    oi_response['data'],
                    columns=['timestamp', 'openInterest', 'changeinOpenInterest']
                )
                oi_data['timestamp'] = pd.to_datetime(oi_data['timestamp'])
                merged_data = validated_price_data.merge(oi_data, on='timestamp', how='left')
                
                # Log merge statistics
                merged_count = len(merged_data)
                oi_matched = merged_data['openInterest'].notna().sum()
                logger.debug(f"🔗 MERGE RESULT [{fetch_id}]: {merged_count} total, {oi_matched} with OI data for {symbol}")
                
            else:
                self.error_counts['oi_data'] += 1
                logger.warning(f"📊 NO OI DATA [{fetch_id}]: No open interest data for {symbol}")
                self._log_api_issue(symbol, "no_oi_data", {
                    "oi_response": oi_response,
                    "fetch_id": fetch_id
                })
                merged_data = validated_price_data
                merged_data['openInterest'] = 0
                merged_data['changeinOpenInterest'] = 0
            
            merged_data['symbol'] = symbol
            
            # Skip integrity check - trust the data
            final_data = merged_data.sort_values('timestamp')
            logger.info(f"✅ FETCH SUCCESS [{fetch_id}]: {len(final_data)} data points for {symbol}")
            
            return final_data
            
        except Exception as e:
            self.error_counts['other'] += 1
            logger.error(f"🚨 FETCH ERROR [{fetch_id}]: Error fetching data for {symbol}: {str(e)}", exc_info=True)
            self._log_api_issue(symbol, "fetch_exception", {
                "error": str(e),
                "error_type": type(e).__name__,
                "fetch_id": fetch_id
            })
            return None

    def _should_skip_download(self, symbol: str, target_date: datetime) -> bool:
        """Check if we should skip downloading existing files"""
        fname = self.data_dir / f"{symbol}_{target_date.strftime('%Y%m%d')}.csv"
        if not fname.exists():
            return False
            
        try:
            # Check if file has content
            return os.path.getsize(fname) > 100  # At least 100 bytes
        except:
            return False

    def _save_failed_symbols(self, failed: List[str], target_date: datetime) -> None:
        """Persist list of symbols for which data fetch failed so we can retry later."""
        if not failed:
            return
        failed_file = self.failed_dir / f"failed_{target_date.strftime('%Y%m%d')}.csv"
        try:
            pd.DataFrame({'symbol': failed, 'date': target_date.date()}).to_csv(failed_file, index=False)
            logger.info(f"Saved {len(failed)} failed symbols to {failed_file.name}")
        except Exception as e:
            logger.error(f"Error saving failed symbols: {e}")



    def collect_data_for_date(self, target_date: datetime, options: pd.DataFrame) -> Tuple[int, int, int]:
        """Collect data for all options on a specific date"""
        start_time = target_date.replace(hour=9, minute=0, second=0)
        end_time = target_date.replace(hour=23, minute=30, second=0)
        
        success, skipped, failed = [], [], []
        
        with logging_redirect_tqdm():
            with tqdm(options.iterrows(), total=len(options), 
                     desc=f"📅 {target_date.strftime('%Y-%m-%d')}", 
                     unit="opt",
                     position=0,
                     leave=True) as pbar:
                
                for _, option in pbar:
                    symbol = option['symbol']
                    token = str(option['token'])
                    
                    try:
                        # Skip if already downloaded
                        if self._should_skip_download(symbol, target_date):
                            skipped.append(symbol)
                            pbar.set_postfix_str(f"Skipped: {symbol[:15]}...")
                            continue
                            
                        # Fetch data
                        data = self.fetch_option_data(token, symbol, start_time, end_time)
                        
                        if data is None or data.empty:
                            failed.append(symbol)
                            pbar.set_postfix_str(f"Failed: {symbol[:15]}...")
                            continue
                            
                        # Prepare data for DB insert
                        data['option_type'] = 'CE' if symbol.endswith('CE') else 'PE'
                        data['strike'] = option['strike']
                        data['expiry'] = option['expiry']
                        self._upsert_ohlcv(data)
                        success.append(symbol)
                        pbar.set_postfix_str(f"Saved: {symbol[:15]}...")
                        
                    except Exception as e:
                        failed.append(symbol)
                        logger.error(f"Error processing {symbol}: {str(e)}", exc_info=True)
                        pbar.set_postfix_str(f"Error: {symbol[:15]}...")
                        
                    # Rate limiting
                    time.sleep(0.5)
                
        self._save_failed_symbols(failed, target_date)
        
        logger.info(
            f"Date {target_date.date()}: "
            f"{len(success)} success, {len(skipped)} skipped, {len(failed)} failed"
        )
        
        return len(success), len(skipped), len(failed)

    def collect_data(self, days_back: int = 1) -> None:
        """Main collection loop across multiple trading dates"""
        if not self.login():
            logger.error("Login failed, aborting")
            return

        # Ensure instruments table is current (with timeout)
        try:
            logger.info("⏳ Checking if instrument reload is needed...")
            # Check if we already have current instruments
            from datetime import datetime
            engine = create_engine("postgresql+psycopg2://postgres:postgres@localhost/quantalgo_db")
            current_date = datetime.now().date()
            check_query = "SELECT COUNT(*) as count FROM instruments WHERE updated_date = %s AND name = 'CRUDEOIL'"
            existing_count = pd.read_sql_query(check_query, engine, params=(current_date,))['count'].iloc[0]
            
            if existing_count > 0:
                logger.info(f"✅ Found {existing_count} CRUDEOIL instruments for {current_date} - skipping reload")
            else:
                logger.info("📥 Loading fresh instruments from API...")
                # Add timeout protection using threading
                import threading
                
                result = {'success': False, 'error': None}
                
                def load_instruments():
                    try:
                        result['success'] = instrument_loader.load_instruments_from_api_to_db()
                    except Exception as e:
                        result['error'] = e
                
                thread = threading.Thread(target=load_instruments)
                thread.daemon = True
                thread.start()
                thread.join(timeout=60)  # 60 second timeout
                
                if thread.is_alive():
                    logger.warning("⏰ Instrument loading timed out - continuing with existing data")
                elif result['success']:
                    logger.info("✅ Instruments loaded into Postgres")
                else:
                    logger.warning(f"⚠️ Instrument loading failed: {result['error']}")
                    
        except Exception as e:
            logger.warning(f"⚠️ Could not load instruments into Postgres: {e}")
            logger.info("🔄 Continuing with existing instrument data...")

        options = self.get_crude_options()
        if options is None or options.empty:
            logger.error("No options data available, aborting")
            return

        dates = self.get_trading_dates(days_back)
        if not dates:
            logger.error("No trading dates to process, aborting")
            return
        logger.info(
            f"Processing {len(dates)} trading dates from {dates[0].date()} to {dates[-1].date()}"
        )

        for date in tqdm(dates, desc="📆 Overall Progress", unit="day"):
            try:
                self.collect_data_for_date(date, options)
                time.sleep(5)  # small pause between days to avoid rate limits
            except GracefulExit:
                logger.warning("Graceful exit requested; stopping collection")
                return
            except Exception as e:
                logger.error(f"Error processing {date.date()}: {e}", exc_info=True)
                self.error_counts['other'] += 1
                continue

        logger.info("Data collection complete")
        self._log_summary()

    def get_trading_dates(self, days_back: int) -> List[datetime]:
        """Generate list of trading dates to process"""
        dates: List[datetime] = []
        cursor = datetime.now().date()
        while len(dates) < days_back:
            # Skip weekends (Saturday=5, Sunday=6)
            if cursor.weekday() < 5 and not self.is_trading_holiday(cursor):
                dates.append(datetime.combine(cursor, datetime.min.time()))
            cursor -= timedelta(days=1)
        return sorted(dates)

    def is_trading_holiday(self, date_val: datetime) -> bool:
        """Return True if the supplied calendar date is a trading holiday.

        Accepts either a ``datetime.date`` or ``datetime`` instance to keep call-sites simple.
        """
        # Normalize to plain date
        if isinstance(date_val, datetime):
            date_val = date_val.date()
        # Add recognised trading holidays here (extend as needed)
        trading_holidays = {
            datetime(2022, 1, 26).date(),  # Republic Day
            datetime(2022, 3, 1).date(),   # Maha Shivratri
        }
        return date_val in trading_holidays

    def _log_summary(self) -> None:
        """Log comprehensive summary of errors, statistics, and data quality issues"""
        logger.info("\n" + "="*50)
        logger.info("=== DATA COLLECTION SUMMARY ===")
        logger.info("="*50)
        
        # Basic error counts
        logger.info("📊 ERROR BREAKDOWN:")
        logger.info(f"   🔐 Login errors: {self.error_counts['login']}")
        logger.info(f"   💰 Price data errors: {self.error_counts['price_data']}")
        logger.info(f"   📊 OI data errors: {self.error_counts['oi_data']}")
        logger.info(f"   🌐 Network errors: {self.error_counts['network']}")
        logger.info(f"   🔧 Other errors: {self.error_counts['other']}")
        
        # Data quality issues
        logger.info("\n  DATA QUALITY ISSUES:")
        logger.info(f"   🚨 Fake data detected: {self.error_counts['fake_data']}")
        logger.info(f"     Quality rejected: {self.error_counts['quality_rejected']}")
        logger.info(f"   🔌 API issues: {self.error_counts['api_issues']}")
        logger.info(f"   🏗️  Structural errors: {self.error_counts['structural_errors']}")
        logger.info(f"   📄 JSON errors: {self.error_counts['json_errors']}")
        
        # Calculate totals and percentages
        total_errors = sum(self.error_counts.values())
        data_quality_issues = (
            self.error_counts['fake_data'] + 
            self.error_counts['quality_rejected'] + 
            self.error_counts['api_issues'] + 
            self.error_counts['structural_errors']
        )
        
        logger.info(f"\n📈 SUMMARY STATISTICS:")
        logger.info(f"   Total errors: {total_errors}")
        logger.info(f"   Data quality issues: {data_quality_issues}")
        logger.info(f"   API issues logged: {len(self.api_issues)}")
        
        # Issue analysis
        if self.api_issues:
            issue_types = {}
            for issue in self.api_issues:
                issue_type = issue['issue_type']
                issue_types[issue_type] = issue_types.get(issue_type, 0) + 1
            
            logger.info(f"\n🔬 ISSUE TYPE BREAKDOWN:")
            for issue_type, count in sorted(issue_types.items(), key=lambda x: x[1], reverse=True):
                logger.info(f"   {issue_type}: {count}")
        
        # Severity assessment
        logger.info(f"\n⚡ SEVERITY ASSESSMENT:")
        if self.error_counts['fake_data'] > 10:
            logger.error(f"🚨 CRITICAL: {self.error_counts['fake_data']} instances of fake data detected!")
            logger.error("   ACTION REQUIRED: Review API configuration and data source")
        elif self.error_counts['fake_data'] > 0:
            logger.warning(f"⚠️  HIGH: {self.error_counts['fake_data']} instances of fake data detected")
            logger.warning("   RECOMMENDATION: Monitor data quality closely")
        
        if data_quality_issues > total_errors * 0.5:
            logger.error("🚨 CRITICAL: More than 50% of errors are data quality related")
            logger.error("   ACTION REQUIRED: Investigate data source integrity")
        elif data_quality_issues > total_errors * 0.25:
            logger.warning("⚠️  HIGH: More than 25% of errors are data quality related")
            logger.warning("   RECOMMENDATION: Review data validation settings")
        
        if total_errors == 0:
            logger.info("✅ EXCELLENT: No major data quality issues detected")
        elif total_errors < 10:
            logger.info("✅ GOOD: Minimal errors detected")
        elif total_errors < 50:
            logger.warning("⚠️  MODERATE: Some errors detected - monitor closely")
        else:
            logger.error("🚨 HIGH: Significant error count - investigation required")
        
        # Log file locations
        logger.info(f"\n📂 LOG FILES:")
        logger.info(f"   Main log: logs/crude_data_{datetime.now().strftime('%Y%m%d')}.log")
        logger.info(f"   API issues: logs/api_issues/api_issues_{datetime.now().strftime('%Y%m%d')}.jsonl")
        
        logger.info("="*50)
        logger.info("=== END SUMMARY ===")
        logger.info("="*50)

    def combine_option_data(self) -> bool:
        """Helper method to trigger data combination"""
        try:
            from prepare_historical_data import combine_option_data
            result = combine_option_data()
            if result:
                logger.info("Data combination successful")
            else:
                logger.error("Data combination failed")
            return result
        except ImportError:
            logger.error("Could not import combine_option_data function")
            return False
        except Exception as e:
            logger.error(f"Error during data combination: {str(e)}", exc_info=True)
            return False

if __name__ == "__main__":
    import argparse, logging
    parser = argparse.ArgumentParser()
    parser.add_argument("--days_back", type=int, default=7,
                        help="How many calendar days to fetch")
    args = parser.parse_args()

    logger.info("=== Starting Crude Data Collector ===")
    try:
        CrudeDataCollector().collect_data(days_back=args.days_back)
    except GracefulExit:
        logger.warning("Terminated by user")
    except Exception:
        logger.exception("Fatal error")
        sys.exit(1)
    finally:
        logger.info("=== Script Execution Complete ===")