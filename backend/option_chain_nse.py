#!/usr/bin/env python3
"""
NSE/BSE Option Chain Server
============================

Standalone option chain server for NSE and BSE instruments.
Keeps MCX separate - this handles NIFTY, BANKNIFTY, SENSEX, BANKEX only.

Architecture:
- PostgreSQL: Token source (daily updated instruments table)
- Redis: Live tick storage + option chain cache
- QuestDB: OHLC historical data
- Angel WebSocket: Live market data
- SocketIO: Real-time updates to React frontend

Run: python option_chain_nse.py
Port: 8081 (separate from mcx.py on 8000, Caddy uses 8080)
"""

import asyncio
import json
import logging
import os
import sys
import threading
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

import pandas as pd
import pyotp
import redis
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
import socketio
import uvicorn

# Add backend to path for imports
BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BACKEND_DIR)
sys.path.insert(0, BACKEND_DIR)

from SmartApi import SmartConnect
from SmartApi.smartWebSocketV2 import SmartWebSocketV2
from src.utils.smartapi_ws_compat import apply_smartapi_ws_compat

apply_smartapi_ws_compat(SmartWebSocketV2)

from src.data.instrument_db_helper_final import (
    get_db_connection,
    get_latest_snapshot_date,
    get_sqlalchemy_engine
)

# Load environment variables from root .env file
load_dotenv(os.path.join(ROOT_DIR, '.env'))

# ============================================================================
# LOGGING SETUP
# ============================================================================
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# ============================================================================
# CONFIGURATION FROM .env
# ============================================================================
# NSE/BSE Option Chain can use separate credentials (ANGEL_NSE_*) or fallback to main (ANGEL_ONE_*)
API_KEY = os.getenv('ANGEL_NSE_API_KEY') or os.getenv('ANGEL_ONE_API_KEY')
CLIENT_CODE = os.getenv('ANGEL_NSE_CLIENT_CODE') or os.getenv('ANGEL_ONE_CLIENT_CODE')
PASSWORD = os.getenv('ANGEL_NSE_PASSWORD') or os.getenv('ANGEL_ONE_PASSWORD')
TOTP_SECRET = os.getenv('ANGEL_NSE_TOTP_SECRET') or os.getenv('ANGEL_ONE_TOTP_SECRET')

REDIS_URL = os.getenv('REDIS_URL', 'redis://localhost:6379/0')

# Log which credentials are being used
if os.getenv('ANGEL_NSE_API_KEY'):
    logger.info("🔑 Using separate NSE credentials (ANGEL_NSE_*)")
else:
    logger.info("🔑 Using main credentials (ANGEL_ONE_*)")

# Validate credentials
if not all([API_KEY, CLIENT_CODE, PASSWORD, TOTP_SECRET]):
    logger.error("❌ Missing Angel One credentials in .env file!")
    logger.error("   Required: ANGEL_NSE_* or ANGEL_ONE_* credentials")
    logger.error("   Add to .env:")
    logger.error("     ANGEL_NSE_API_KEY=your_api_key")
    logger.error("     ANGEL_NSE_CLIENT_CODE=your_client_code")
    logger.error("     ANGEL_NSE_PASSWORD=your_password")
    logger.error("     ANGEL_NSE_TOTP_SECRET=your_totp_secret")
    sys.exit(1)

# ============================================================================
# INSTRUMENT CONFIGURATION
# ============================================================================
INSTRUMENTS = {
    'NIFTY': {
        'exchange': 'NFO',
        'spot_exchange': 'NSE',
        'spot_token': '99926000',
        'atm_interval': 50,
        'name': 'NIFTY',
        'instrumenttype': 'OPTIDX',
        'strikes_around_atm': 40,
        'price_divisor': 100,
    },
    'BANKNIFTY': {
        'exchange': 'NFO',
        'spot_exchange': 'NSE',
        'spot_token': '99926009',
        'atm_interval': 100,
        'name': 'BANKNIFTY',
        'instrumenttype': 'OPTIDX',
        'strikes_around_atm': 30,
        'price_divisor': 100,
    },
    'FINNIFTY': {
        'exchange': 'NFO',
        'spot_exchange': 'NSE',
        'spot_token': '99926037',
        'atm_interval': 50,
        'name': 'FINNIFTY',
        'instrumenttype': 'OPTIDX',
        'strikes_around_atm': 30,
        'price_divisor': 100,
    },
    'SENSEX': {
        'exchange': 'BFO',
        'spot_exchange': 'BSE',
        'spot_token': '99919000',
        'atm_interval': 100,
        'name': 'SENSEX',
        'instrumenttype': 'OPTIDX',
        'strikes_around_atm': 40,
        'price_divisor': 100,
    },
    'BANKEX': {
        'exchange': 'BFO',
        'spot_exchange': 'BSE',
        'spot_token': '99919012',
        'atm_interval': 100,
        'name': 'BANKEX',
        'instrumenttype': 'OPTIDX',
        'strikes_around_atm': 30,
        'price_divisor': 100,
    },
}

# Exchange type mapping for WebSocket
EXCHANGE_TYPE_MAP = {
    'NSE': 1,
    'NFO': 2,
    'BSE': 3,
    'BFO': 4,
}

# ============================================================================
# FASTAPI + SOCKETIO SETUP
# ============================================================================
app = FastAPI(title="NSE/BSE Option Chain Server")

# CORS for React frontend - use environment variable for security
_cors_origins_str = os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:5173,http://localhost:3000')
CORS_ALLOWED_ORIGINS = [origin.strip() for origin in _cors_origins_str.split(',') if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Socket.IO for real-time updates - use same CORS origins
sio = socketio.AsyncServer(async_mode='asgi', cors_allowed_origins=CORS_ALLOWED_ORIGINS)
socket_app = socketio.ASGIApp(sio, app)

# ============================================================================
# GLOBAL STATE
# ============================================================================
class AppState:
    def __init__(self):
        self.smartapi: Optional[SmartConnect] = None
        self.auth_token: Optional[str] = None
        self.feed_token: Optional[str] = None
        self.redis_client: Optional[redis.Redis] = None
        self.current_instrument: str = 'NIFTY'
        self.websocket_worker: Optional['WebSocketWorker'] = None
        self.greeks_worker: Optional['GreeksFetcher'] = None
        self.local_greeks_engine = None  # Fallback when Angel optionGreek is AG8004
        self.token_meta: Dict = {}
        self.atm_strike: int = 0
        self.spot_price: float = 0.0
        self.expiry_date: Optional[datetime] = None
        self.is_running: bool = False

state = AppState()


def _get_local_greeks_engine():
    """Lazy-load Black-Scholes engine used when Angel Greeks API is unavailable."""
    if state.local_greeks_engine is not None:
        return state.local_greeks_engine
    try:
        from src.utils.option_chain_greeks import GreeksEngine
        state.local_greeks_engine = GreeksEngine()
        logger.info("✅ Local GreeksEngine ready (fallback for Angel AG8004)")
    except Exception as e:
        logger.warning(f"⚠️ Local GreeksEngine unavailable: {e}")
        state.local_greeks_engine = False
    return state.local_greeks_engine or None


def _time_to_expiry_years() -> float:
    if not state.expiry_date:
        return 0.02
    now = datetime.now()
    exp = state.expiry_date
    if hasattr(exp, 'to_pydatetime'):
        exp = exp.to_pydatetime()
    if isinstance(exp, datetime):
        delta = exp - now
    else:
        delta = datetime.combine(exp, datetime.max.time()) - now
    return max(delta.total_seconds() / (365.25 * 24 * 3600), 1.0 / (365.25 * 24))


def _local_greeks_from_price(strike: int, opt_type: str, ltp: float, exchange: str) -> Dict:
    """Black-Scholes greeks from LTP; if LTP < intrinsic (common on expiry), borrow IV."""
    engine = _get_local_greeks_engine()
    if not engine or not state.spot_price or state.spot_price <= 0:
        return {}

    spot = float(state.spot_price)
    strike_f = float(strike)
    t = _time_to_expiry_years()
    opt = (opt_type or '').upper()
    price = float(ltp or 0)

    intrinsic = max(0.0, spot - strike_f) if opt == 'CE' else max(0.0, strike_f - spot)
    # Stale/wide quotes often print below intrinsic — use a tiny extrinsic so IV solves
    if price > 0 and intrinsic > 0 and price < intrinsic:
        price = intrinsic + max(0.05, intrinsic * 0.001)

    try:
        result = None
        if price > 0:
            result = engine.calculate(
                state.current_instrument, exchange, spot, strike_f, t, price, opt
            )
        # Still failed: price Greeks with opposite-side IV at same strike if available
        if not result and state.greeks_worker:
            opp = 'PE' if opt == 'CE' else 'CE'
            opp_g = state.greeks_worker.get_greeks(strike, opp) or {}
            iv_pct = opp_g.get('iv')
            if iv_pct:
                from src.utils.option_chain_greeks import BlackScholesModel
                sigma = float(iv_pct) / 100.0
                g = BlackScholesModel.greeks(spot, strike_f, t, engine.risk_free_rate, sigma, opt)
                if g:
                    return {
                        'delta': round(float(g.get('delta', 0)), 3),
                        'gamma': round(float(g.get('gamma', 0)), 4),
                        'theta': round(float(g.get('theta', 0)), 2),
                        'vega': round(float(g.get('vega', 0)), 2),
                        'iv': round(float(iv_pct), 1),
                        'source': 'local_borrowed_iv',
                    }
        if not result:
            return {}
        return {
            'delta': round(float(result.get('delta', 0)), 3),
            'gamma': round(float(result.get('gamma', 0)), 4),
            'theta': round(float(result.get('theta', 0)), 2),
            'vega': round(float(result.get('vega', 0)), 2),
            'iv': round(float(result.get('iv', 0)), 1),
            'source': 'local',
        }
    except Exception as e:
        logger.debug(f"Local greeks failed {strike}{opt_type}: {e}")
        return {}


def _resolve_greeks(strike: int, opt_type: str, ltp: float, exchange: str) -> Dict:
    """Prefer Angel cache; fall back to local IV/Greeks from LTP."""
    greeks: Dict = {}
    if state.greeks_worker:
        greeks = state.greeks_worker.get_greeks(strike, opt_type) or {}

    if greeks.get('iv') is not None:
        return greeks

    local = _local_greeks_from_price(strike, opt_type, ltp, exchange)
    return local or greeks

# ============================================================================
# REDIS CONNECTION
# ============================================================================
def init_redis() -> Optional[redis.Redis]:
    """Initialize Redis connection"""
    try:
        client = redis.Redis.from_url(REDIS_URL, decode_responses=True)
        client.ping()
        logger.info(f"✅ Redis connected: {REDIS_URL}")
        return client
    except Exception as e:
        logger.error(f"❌ Redis connection failed: {e}")
        return None

# ============================================================================
# ANGEL ONE AUTHENTICATION
# ============================================================================
def authenticate() -> Tuple[SmartConnect, str, str]:
    """Authenticate with Angel One SmartAPI"""
    try:
        sc = SmartConnect(api_key=API_KEY)
        from src.brokers.angel_client import apply_real_client_address
        apply_real_client_address(sc)
        totp = pyotp.TOTP(TOTP_SECRET).now()
        
        login = sc.generateSession(CLIENT_CODE, PASSWORD, totp)
        
        if not login.get("status"):
            raise Exception(f"Login failed: {login.get('message', 'Unknown error')}")
        
        auth_token = login["data"]["jwtToken"]
        # SmartConnect prepends "Bearer " itself — strip if Angel already included it
        if isinstance(auth_token, str) and auth_token.lower().startswith("bearer "):
            auth_token = auth_token[7:].strip()
            sc.setAccessToken(auth_token)
        feed_token = sc.getfeedToken()
        
        logger.info(f"✅ Authenticated with Angel One (Client: {CLIENT_CODE})")
        return sc, auth_token, feed_token
        
    except Exception as e:
        logger.error(f"❌ Authentication failed: {e}")
        raise

# ============================================================================
# TOKEN LOADING FROM POSTGRESQL
# ============================================================================
def load_option_tokens(instrument: str) -> Tuple[List[str], Dict, Optional[datetime]]:
    """
    Load option tokens from PostgreSQL for the specified instrument.
    
    Returns:
        tokens: List of token strings to subscribe
        token_meta: Dict mapping token -> {strike, symbol, opt_type, ...}
        expiry: Nearest expiry datetime
    """
    config = INSTRUMENTS.get(instrument)
    if not config:
        logger.error(f"❌ Unknown instrument: {instrument}")
        return [], {}, None
    
    try:
        snapshot_date = get_latest_snapshot_date()
        engine = get_sqlalchemy_engine()
        
        # Query options from PostgreSQL
        query = """
            SELECT token, symbol, name, strike, expiry, lotsize, instrumenttype
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
              AND exch_seg = %(exchange)s
              AND instrumenttype = %(instrumenttype)s
              AND name = %(name)s
              AND expiry >= CURRENT_DATE
            ORDER BY expiry, strike
        """
        
        params = {
            'snapshot_date': snapshot_date,
            'exchange': config['exchange'],
            'instrumenttype': config['instrumenttype'],
            'name': config['name']
        }
        
        df = pd.read_sql_query(query, engine, params=params)
        
        if df.empty:
            logger.warning(f"⚠️ No options found for {instrument} in PostgreSQL")
            return [], {}, None
        
        # Parse expiry and get nearest
        df['expiry'] = pd.to_datetime(df['expiry'], errors='coerce')
        nearest_expiry = df['expiry'].dropna().min()
        df = df[df['expiry'] == nearest_expiry]
        
        # Parse strikes
        df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
        
        # Handle paise representation
        if df['strike'].max() > 100000:
            df['strike'] = df['strike'] / 100
        
        logger.info(f"📊 Loaded {len(df)} options for {instrument}, expiry: {nearest_expiry.date()}")
        
        # Spot must be the live index. The middle of the listed strikes is not the market.
        spot_price = get_spot_price(
            config['spot_token'],
            config['spot_exchange'],
            instrument,
        )
        if not spot_price:
            logger.error(
                f"❌ No live spot for {instrument}. Refusing to build a chain around a guessed strike."
            )
            return [], {}, None
        
        # Calculate ATM
        atm_interval = config['atm_interval']
        atm_strike = round(spot_price / atm_interval) * atm_interval
        
        # Filter strikes around ATM
        strikes_around = config['strikes_around_atm']
        unique_strikes = sorted(df['strike'].dropna().unique())
        
        try:
            atm_idx = min(range(len(unique_strikes)), key=lambda i: abs(unique_strikes[i] - atm_strike))
        except ValueError:
            atm_idx = len(unique_strikes) // 2
        
        start_idx = max(0, atm_idx - strikes_around)
        end_idx = min(len(unique_strikes), atm_idx + strikes_around + 1)
        selected_strikes = unique_strikes[start_idx:end_idx]
        
        # Filter to selected strikes
        df = df[df['strike'].isin(selected_strikes)]
        
        # Build token list and metadata
        tokens = df['token'].astype(str).unique().tolist()
        
        token_meta = {}
        for _, row in df.iterrows():
            token = str(row['token'])
            symbol = row.get('symbol', '')
            opt_type = 'CE' if 'CE' in symbol else ('PE' if 'PE' in symbol else None)
            
            token_meta[token] = {
                'strike': int(row['strike']) if pd.notna(row['strike']) else None,
                'symbol': symbol,
                'expiry': str(row['expiry'].date()) if pd.notna(row['expiry']) else None,
                'opt_type': opt_type,
                'instrumenttype': row.get('instrumenttype')
            }
        
        # Store ATM info
        token_meta['_atm_strike'] = int(atm_strike)
        token_meta['_spot_price'] = spot_price
        
        logger.info(f"📊 {instrument}: Spot={spot_price:.2f}, ATM={atm_strike}, Tokens={len(tokens)}")
        
        return tokens, token_meta, nearest_expiry
        
    except Exception as e:
        logger.error(f"❌ Error loading tokens for {instrument}: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return [], {}, None

# REST quote tokens (99926000) and the websocket tokens the main engine stores.
_SPOT_TOKEN_ALIASES = {
    '99926000': ('26000',),
    '99926009': ('26009',),
    '99926037': ('26037',),
    '26000': ('99926000',),
    '26009': ('99926009',),
    '26037': ('99926037',),
}
_INDEX_TRADING_SYMBOL = {
    '99926000': 'Nifty 50',
    '26000': 'Nifty 50',
    '99926009': 'Nifty Bank',
    '26009': 'Nifty Bank',
    '99926037': 'Nifty Fin Service',
    '26037': 'Nifty Fin Service',
    '99919000': 'SENSEX',
    '999001': 'SENSEX',  # legacy alias
    '99919012': 'BANKEX',
    '999003': 'BANKEX',  # legacy alias
}


def _price_from_stored_tick(raw) -> Optional[float]:
    """Accept a rupee quote, a paise quote, a JSON tick, or a bare number."""
    if raw is None:
        return None
    text = raw.decode() if isinstance(raw, bytes) else str(raw).strip()
    if not text:
        return None
    ltp = None
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError, json.JSONDecodeError):
        parsed = None
    if isinstance(parsed, dict):
        # Main trading WS often stores rupee `price` plus paise `last_traded_price`.
        # Prefer sane rupee `price` so we don't depend on divisor heuristics alone.
        try:
            price_field = parsed.get('price')
            if price_field is not None:
                pf = float(price_field)
                if 1000.0 < pf < 100000.0:
                    return pf
        except (TypeError, ValueError):
            pass
        ltp = parsed.get('last_traded_price') or parsed.get('ltp') or parsed.get('price')
    elif isinstance(parsed, (int, float)):
        ltp = parsed
    else:
        try:
            ltp = float(text)
        except (TypeError, ValueError):
            return None
    try:
        ltp = float(ltp)
    except (TypeError, ValueError):
        return None
    if ltp <= 0:
        return None
    # Websocket last_traded_price is paise. A rupee index quote stays below this.
    if ltp > 100000:
        ltp = ltp / 100.0
    return ltp


def _tick_freshness(parsed: dict) -> float:
    """Higher = newer. Used to prefer main-app spot over stale NSE bootstrap ticks."""
    if not isinstance(parsed, dict):
        return 0.0
    for key in ('received_at', 'exchange_timestamp', 'last_traded_timestamp', 'ts'):
        val = parsed.get(key)
        try:
            n = float(val)
            # ms → seconds
            if n > 1e12:
                n = n / 1000.0
            return n
        except (TypeError, ValueError):
            continue
    ts = parsed.get('timestamp')
    if isinstance(ts, str) and ts:
        try:
            return datetime.fromisoformat(ts.replace('Z', '+00:00')).timestamp()
        except Exception:
            return 0.0
    return 0.0


def _read_spot_from_redis(spot_token: str, instrument: str = '') -> Optional[float]:
    """Read index spot from Redis hashes populated by Angel websocket ticks."""
    if not state.redis_client:
        return None

    tokens = [str(spot_token)]
    tokens.extend(_SPOT_TOKEN_ALIASES.get(str(spot_token), ()))

    best_price = None
    best_fresh = -1.0
    best_src = ""
    for keyspace in ('latest_ticks', 'nse:latest_ticks'):
        for token in tokens:
            tick_data = state.redis_client.hget(keyspace, token)
            if not tick_data:
                continue
            try:
                raw = tick_data.decode() if isinstance(tick_data, (bytes, bytearray)) else tick_data
                parsed = json.loads(raw) if isinstance(raw, str) and raw[:1] in '{[' else raw
            except Exception:
                parsed = tick_data
            price = _price_from_stored_tick(tick_data)
            if not price:
                continue
            fresh = _tick_freshness(parsed if isinstance(parsed, dict) else {})
            # Prefer main trading feed shape (has instrument_name / price in rupees)
            bonus = 0.0
            if isinstance(parsed, dict) and (
                parsed.get('instrument_name') or parsed.get('symbol') == 'NIFTY_SPOT'
            ):
                bonus = 1e12
            score = fresh + bonus
            if score >= best_fresh:
                best_fresh = score
                best_price = price
                best_src = f"{keyspace}/{token}"

    if best_price:
        logger.debug(
            f"📊 Spot for {instrument or spot_token} from Redis WS ({best_src}): ₹{best_price:.2f}"
        )
        return best_price

    if instrument:
        for tick_type in ('SPOT', 'FUT'):
            tick_hash = state.redis_client.hgetall(f"tick:{instrument}:{tick_type}") or {}
            price = _price_from_stored_tick(tick_hash.get('ltp'))
            if price:
                logger.debug(
                    f"📊 Spot for {instrument} from tick:{instrument}:{tick_type}: ₹{price:.2f}"
                )
                return price
    return None


def _refresh_spot_and_atm(instrument: str) -> None:
    """
    Keep ATM gold-row / stats moving with live spot.
    Previously spot/ATM were frozen at start_instrument() — UI looked 'stuck'.
    """
    config = INSTRUMENTS.get(instrument) or {}
    spot_token = str(config.get('spot_token') or '')
    if not spot_token:
        return
    try:
        atm_interval = int(config.get('atm_interval') or 50)
    except (TypeError, ValueError):
        atm_interval = 50
    atm_interval = max(1, atm_interval)

    price = _read_spot_from_redis(spot_token, instrument)
    if not price or price <= 0:
        return

    prev_atm = int(state.atm_strike or 0)
    prev_spot = float(state.spot_price or 0)
    state.spot_price = float(price)
    new_atm = int(round(float(price) / atm_interval) * atm_interval)
    state.atm_strike = new_atm

    if prev_atm and new_atm != prev_atm:
        logger.info(
            f"🎯 ATM shift {instrument}: {prev_atm} → {new_atm} "
            f"(spot {prev_spot:.2f} → {price:.2f})"
        )
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                asyncio.ensure_future(sio.emit("atm", new_atm))
            else:
                loop.run_until_complete(sio.emit("atm", new_atm))
        except Exception:
            try:
                asyncio.run(sio.emit("atm", new_atm))
            except Exception:
                pass
    elif (not prev_spot) or abs(price - prev_spot) >= 1:
        logger.info(f"📈 Spot update {instrument}: {prev_spot:.2f} → {price:.2f} (ATM {new_atm})")


def _fetch_spot_via_angel_websocket(instrument: str, timeout: float = 20.0) -> Optional[float]:
    """
    One-shot Angel *WebSocket* subscribe to the index SPOT token.
    Used when Redis has no tick yet (no main trading session). No REST quotes.
    """
    config = INSTRUMENTS.get(instrument)
    if not config or not state.auth_token or not state.feed_token:
        return None

    spot_token = str(config['spot_token'])
    wanted = {spot_token, *(_SPOT_TOKEN_ALIASES.get(spot_token, ()))}
    exchange_type = EXCHANGE_TYPE_MAP.get(config['spot_exchange'], 1)
    got = threading.Event()
    box: Dict[str, Optional[float]] = {'price': None}
    sws_holder: Dict[str, object] = {'sws': None}

    def _persist(token: str, message: dict, price: float) -> None:
        if not state.redis_client:
            return
        try:
            state.redis_client.hset('latest_ticks', token, json.dumps(message))
            state.redis_client.hset('nse:latest_ticks', token, json.dumps(message))
            state.redis_client.hset(
                f'tick:{instrument}:SPOT',
                mapping={'ltp': str(price), 'token': token, 'ts': str(time.time())},
            )
        except Exception as e:
            logger.debug(f"Redis spot persist skipped: {e}")

    try:
        sws = SmartWebSocketV2(
            state.auth_token,
            API_KEY,
            CLIENT_CODE,
            state.feed_token,
            max_retry_attempt=2,
            retry_delay=3,
        )
        sws_holder['sws'] = sws

        def on_open(_ws):
            try:
                token_list = [{"exchangeType": exchange_type, "tokens": list(wanted)}]
                sws.subscribe(f"{instrument}_spot_bootstrap", 3, token_list)
                logger.info(
                    f"⏳ WS spot bootstrap subscribed {instrument} "
                    f"tokens={sorted(wanted)} exchType={exchange_type}"
                )
            except Exception as e:
                logger.error(f"❌ WS spot subscribe failed: {e}")
                got.set()

        def on_data(_ws, message):
            try:
                token = str(message.get('token', ''))
                if token not in wanted:
                    return
                raw = float(message.get('last_traded_price', 0) or 0)
                price = raw / 100.0 if raw > 0 else 0.0
                if price <= 0:
                    return
                box['price'] = price
                _persist(token, message, price)
                logger.info(f"📊 Spot for {instrument} from Angel WS tick: ₹{price:.2f}")
                got.set()
                try:
                    sws.close_connection()
                except Exception:
                    pass
            except Exception as e:
                logger.debug(f"WS spot tick parse error: {e}")

        def on_error(_ws, error=None, *args, **kwargs):
            logger.warning(f"⚠️ WS spot bootstrap error: {error}")

        def on_close(_ws=None, *args, **kwargs):
            got.set()

        sws.on_open = on_open
        sws.on_data = on_data
        sws.on_error = on_error
        sws.on_close = on_close

        threading.Thread(
            target=sws.connect,
            daemon=True,
            name=f"SpotWS-{instrument}",
        ).start()

        got.wait(timeout=timeout)
        return box['price']
    except Exception as e:
        logger.warning(f"⚠️ WS spot bootstrap failed for {instrument}: {e}")
        return None
    finally:
        sws = sws_holder.get('sws')
        if sws:
            try:
                sws.close_connection()
            except Exception:
                pass


def get_spot_price(spot_token: str, exchange: str, instrument: str = '') -> Optional[float]:
    """Live index spot from Angel WebSocket ticks only (Redis cache, else one-shot WS)."""
    try:
        price = _read_spot_from_redis(spot_token, instrument)
        if price:
            return price
        if instrument:
            return _fetch_spot_via_angel_websocket(instrument)
    except Exception as e:
        logger.warning(f"⚠️ Could not get WS spot price: {e}")
    return None

# ============================================================================
# GREEKS FETCHER (Angel API)
# ============================================================================
class GreeksFetcher(threading.Thread):
    """Background thread to fetch Greeks from Angel One API"""
    
    def __init__(self, smartapi: SmartConnect, instrument: str, expiry_str: str):
        super().__init__(daemon=True)
        self.smartapi = smartapi
        self.instrument = instrument
        self.expiry_str = expiry_str  # "2025-12-09"
        self.running = False
        self.greeks_cache: Dict[str, Dict] = {}
    
    def run(self):
        self.running = True
        logger.info(f"🚀 Greeks Fetcher started for {self.instrument}")
        
        # Format expiry for API: "09DEC2025"
        try:
            d = datetime.strptime(self.expiry_str, "%Y-%m-%d")
            fmt_expiry = d.strftime("%d%b%Y").upper()
        except ValueError as e:
            logger.error(f"⚠️ Invalid expiry format: {self.expiry_str} - {e}")
            return
        
        # Exponential backoff for rate limits
        base_delay = 5  # Normal delay between fetches
        backoff_delay = base_delay
        max_backoff = 120  # Max 2 minutes between retries
        consecutive_errors = 0
        
        while self.running:
            try:
                params = {
                    "name": self.instrument,
                    "expirydate": fmt_expiry
                }
                
                response = self.smartapi.optionGreek(params)
                
                if response and response.get("status") and response.get("data"):
                    all_greeks = response["data"]
                    count = 0
                    
                    for item in all_greeks:
                        strike = int(float(item.get("strikePrice", 0)))
                        opt_type_raw = item.get("optionType", "")
                        
                        # Normalize option type: Angel API may return CE/PE or Call/Put
                        opt_type = opt_type_raw.upper()
                        if opt_type in ("CALL", "C"):
                            opt_type = "CE"
                        elif opt_type in ("PUT", "P"):
                            opt_type = "PE"
                        
                        key = f"{strike}{opt_type}"
                        
                        self.greeks_cache[key] = {
                            "delta": round(float(item.get("delta", 0)), 3),
                            "gamma": round(float(item.get("gamma", 0)), 4),
                            "theta": round(float(item.get("theta", 0)), 2),
                            "vega": round(float(item.get("vega", 0)), 2),
                            "iv": round(float(item.get("impliedVolatility", 0)), 1)
                        }
                        count += 1
                    
                    if count > 0:
                        logger.info(f"⚡ Greeks updated: {count} contracts for {self.instrument}")
                    else:
                        logger.warning(f"⚠️ Greeks API returned empty data for {self.instrument}")
                    # Success - reset backoff
                    consecutive_errors = 0
                    backoff_delay = base_delay
                else:
                    msg = response.get("message", "Unknown") if response else "No response"
                    logger.warning(f"⚠️ Greeks API: {msg}")
                    if msg and ("invalid api key" in msg.lower() or "ag8004" in msg.lower()):
                        logger.error(
                            "❌ Greeks stopped. Angel rejected the NSE API key on this machine. "
                            "The chain will keep streaming prices without Greeks."
                        )
                        self.running = False
                        return
                    
                    # Check for rate limit indicators
                    if msg and ("rate" in msg.lower() or "limit" in msg.lower() or "too many" in msg.lower()):
                        consecutive_errors += 1
                        backoff_delay = min(base_delay * (2 ** consecutive_errors), max_backoff)
                        logger.warning(f"🚨 Rate limit detected, backing off to {backoff_delay}s")
                
                time.sleep(backoff_delay)
                
            except Exception as e:
                consecutive_errors += 1
                backoff_delay = min(base_delay * (2 ** consecutive_errors), max_backoff)
                logger.warning(f"⚠️ Greeks fetch error: {e}, backing off to {backoff_delay}s")
                time.sleep(backoff_delay)
    
    def stop(self):
        self.running = False
    
    def get_greeks(self, strike: int, opt_type: str) -> Dict:
        """Get cached Greeks for a strike"""
        key = f"{strike}{opt_type}"
        return self.greeks_cache.get(key, {})

# ============================================================================
# WEBSOCKET WORKER
# ============================================================================
class WebSocketWorker(threading.Thread):
    """WebSocket connection for live market data"""
    
    def __init__(self, auth_token: str, feed_token: str, tokens: List[str], 
                 token_meta: Dict, instrument: str, exchange_type: int):
        super().__init__(daemon=True)
        self.auth_token = auth_token
        self.feed_token = feed_token
        self.tokens = tokens
        self.token_meta = token_meta
        self.instrument = instrument
        self.exchange_type = exchange_type
        self.sws = None
        self.running = False
    
    def run(self):
        try:
            self.sws = SmartWebSocketV2(
                self.auth_token,
                API_KEY,
                CLIENT_CODE,
                self.feed_token,
                max_retry_attempt=3,
                retry_delay=5
            )
            
            def on_open(ws):
                logger.info(f"✅ WebSocket opened for {self.instrument}")
                
                # Emit ATM strike to frontend
                atm = self.token_meta.get("_atm_strike", 0)
                asyncio.run(sio.emit("atm", atm))
                
                # Subscribe in batches (Angel WS soft-limits large single payloads)
                try:
                    batch_size = 50
                    total = len(self.tokens)
                    for i in range(0, total, batch_size):
                        batch = self.tokens[i:i + batch_size]
                        token_list = [{"exchangeType": self.exchange_type, "tokens": batch}]
                        corr = f"{self.instrument}_chain_{i // batch_size}"
                        self.sws.subscribe(corr, 3, token_list)  # Mode 3 = SnapQuote
                    logger.info(f"✅ Subscribed to {total} tokens for {self.instrument} (batches of {batch_size})")
                    asyncio.run(sio.emit("status", f"✅ Live: {total} {self.instrument} options"))
                except Exception as e:
                    logger.error(f"❌ Subscribe error: {e}")
            
            def on_data(ws, message):
                try:
                    token = str(message.get("token", ""))
                    ltp = message.get("last_traded_price", 0) / 100
                    
                    meta = self.token_meta.get(token, {})
                    symbol = meta.get("symbol", "")
                    opt_type = meta.get("opt_type", "-")
                    strike = meta.get("strike", 0)
                    
                    # Get Greeks from cache
                    greeks = {}
                    if state.greeks_worker:
                        greeks = state.greeks_worker.get_greeks(strike, opt_type)
                    
                    tick_data = {
                        "token": token,
                        "symbol": symbol,
                        "strike": strike,
                        "opt_type": opt_type,
                        "ltp": ltp,
                        "volume": message.get("volume_trade_for_the_day", 0),
                        "oi": message.get("open_interest", 0),
                        "open": message.get("open_price_of_the_day", 0) / 100,
                        "high": message.get("high_price_of_the_day", 0) / 100,
                        "low": message.get("low_price_of_the_day", 0) / 100,
                        "close": message.get("closed_price", 0) / 100,
                        "delta": greeks.get("delta"),
                        "gamma": greeks.get("gamma"),
                        "theta": greeks.get("theta"),
                        "vega": greeks.get("vega"),
                        "iv": greeks.get("iv")
                    }
                    
                    # Store in Redis with NSE namespace to avoid conflicts with MCX
                    if state.redis_client:
                        # Use nse: prefix for all NSE/BSE data
                        redis_key = f"nse:{self.instrument.lower()}:ticks"
                        state.redis_client.hset(redis_key, token, json.dumps(tick_data))
                        # Namespaced + shared latest_ticks so spot readers see WS prices
                        state.redis_client.hset('nse:latest_ticks', token, json.dumps(message))
                        state.redis_client.hset('latest_ticks', token, json.dumps(message))
                        if meta.get('opt_type') in (None, '', '-', 'SPOT', 'FUT', 'INDEX'):
                            state.redis_client.hset(
                                f'tick:{self.instrument}:SPOT',
                                mapping={'ltp': str(ltp), 'token': token, 'ts': str(time.time())},
                            )
                    
                    # Emit to frontend
                    asyncio.run(sio.emit("tick", json.dumps(tick_data)))
                    
                except Exception as e:
                    logger.error(f"❌ Tick processing error: {e}")
            
            def on_error(ws, error=None, *args, **kwargs):
                logger.error(f"❌ WebSocket error: {error}")
                asyncio.run(sio.emit("status", f"Error: {error}"))
            
            def on_close(ws=None, *args, **kwargs):
                logger.info(f"WebSocket closed for {self.instrument}")
                asyncio.run(sio.emit("status", "Connection closed"))
            
            self.sws.on_open = on_open
            self.sws.on_data = on_data
            self.sws.on_error = on_error
            self.sws.on_close = on_close
            
            self.running = True
            logger.info(f"🔌 Connecting WebSocket for {self.instrument}...")
            self.sws.connect()
            
        except Exception as e:
            logger.error(f"❌ WebSocket worker error: {e}")
    
    def stop(self):
        self.running = False
        if self.sws:
            try:
                self.sws.close_connection()
            except Exception as e:
                logger.warning(f"Error closing WebSocket connection: {e}")

# ============================================================================
# OPTION CHAIN BUILDER
# ============================================================================
def _decode_redis_val(raw):
    if raw is None:
        return None
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode()
    return raw


def _parse_tick_payload(raw) -> Optional[dict]:
    raw = _decode_redis_val(raw)
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _normalize_option_tick(parsed: dict, token: str, meta: dict) -> Optional[dict]:
    """Normalize NSE-worker ticks and main-app latest_ticks into one OC shape."""
    if not isinstance(parsed, dict):
        return None
    strike = meta.get('strike')
    opt_type = meta.get('opt_type')
    if strike is None or opt_type not in ('CE', 'PE'):
        return None

    ltp = None
    try:
        # Normalized NSE-worker tick already stores rupee `ltp`.
        if parsed.get('ltp') is not None and (
            parsed.get('opt_type') in ('CE', 'PE') or 'volume' in parsed
        ):
            ltp = float(parsed.get('ltp'))
        # Main trading WS stores rupee `price` + paise `last_traded_price`.
        elif parsed.get('price') is not None:
            ltp = float(parsed.get('price'))
        elif parsed.get('last_traded_price') is not None:
            # Raw Angel SNAP_QUOTE is always paise (even for cheap 9.50 → 950).
            ltp = float(parsed.get('last_traded_price')) / 100.0
    except (TypeError, ValueError):
        ltp = None
    if ltp is None or ltp < 0:
        ltp = 0.0

    def _num(*keys, default=0):
        for key in keys:
            if parsed.get(key) is None:
                continue
            try:
                return float(parsed.get(key))
            except (TypeError, ValueError):
                continue
        return default

    volume = int(_num('volume', 'volume_trade_for_the_day', default=0))
    oi = int(_num('oi', 'open_interest', default=0))
    return {
        'token': str(token),
        'symbol': meta.get('symbol') or parsed.get('symbol') or '',
        'strike': int(strike),
        'opt_type': opt_type,
        'ltp': ltp,
        'volume': volume,
        'oi': oi,
        'received_at': _tick_freshness(parsed),
        'source': parsed.get('source') or 'redis',
    }


def _live_option_tick(token: str, meta: dict, instrument: str) -> Optional[dict]:
    """
    Prefer main trading WS `latest_ticks` (live), then namespaced hashes.
    NEVER accept another token's strike overwrite — token must match meta.
    """
    if not state.redis_client:
        return None
    token = str(token)
    keyspaces = (
        'latest_ticks',
        'nse:latest_ticks',
        f"nse:{instrument.lower()}:ticks",
    )
    best = None
    best_score = -1.0
    for ks in keyspaces:
        parsed = _parse_tick_payload(state.redis_client.hget(ks, token))
        if not parsed:
            continue
        # Reject cross-expiry pollution: namespaced OC ticks must be this token
        tick_token = str(parsed.get('token') or token)
        if tick_token not in ('', token) and ks.endswith(':ticks'):
            continue
        norm = _normalize_option_tick(parsed, token, meta)
        if not norm:
            continue
        # Prefer main feed (has instrument_name / price) and fresher received_at
        score = float(norm.get('received_at') or 0.0)
        if ks == 'latest_ticks':
            score += 1e12
        elif ks == 'nse:latest_ticks':
            score += 1e11
        if norm.get('ltp', 0) > 0:
            score += 1e6
        if score >= best_score:
            best_score = score
            best = norm
            best['source'] = ks
    return best


def build_option_chain(instrument: str) -> Dict:
    """Build option chain data from Redis ticks + live Greeks from cache"""
    config = INSTRUMENTS.get(instrument)
    if not config:
        return {"error": f"Unknown instrument: {instrument}"}
    
    try:
        if not state.redis_client:
            return {"error": "Redis not connected"}

        # Unstick ATM/spot: refresh from live Redis every build (~1s cache loop)
        _refresh_spot_and_atm(instrument)

        # Build ONLY from current token_meta tokens. Do not merge raw hash-by-strike
        # (stale previous-expiry ticks like NIFTY08DEC* were overwriting live 15DEC*).
        chain_data = {}  # strike -> {CE: {...}, PE: {...}}
        for token, meta in (state.token_meta or {}).items():
            if not isinstance(meta, dict) or str(token).startswith('_'):
                continue
            strike = meta.get('strike')
            opt_type = meta.get('opt_type')
            if strike is None or opt_type not in ('CE', 'PE'):
                continue
            strike = int(strike)
            if strike not in chain_data:
                chain_data[strike] = {'CE': None, 'PE': None}
            live = _live_option_tick(str(token), meta, instrument)
            chain_data[strike][opt_type] = live or {
                'token': str(token),
                'symbol': meta.get('symbol', ''),
                'strike': strike,
                'opt_type': opt_type,
                'ltp': 0,
                'volume': 0,
                'oi': 0,
            }

        if not chain_data:
            return {"error": "No tick data available", "rows": [], "stats": {}}
        
        # Build rows for frontend
        rows = []
        total_ce_oi = 0
        total_pe_oi = 0
        
        for strike in sorted(chain_data.keys(), reverse=True):
            ce = chain_data[strike].get('CE', {}) or {}
            pe = chain_data[strike].get('PE', {}) or {}
            
            ce_oi = ce.get('oi', 0) or 0
            pe_oi = pe.get('oi', 0) or 0
            total_ce_oi += ce_oi
            total_pe_oi += pe_oi
            
            # Angel Greeks cache first; local Black-Scholes when AG8004 kills Angel API
            config = INSTRUMENTS.get(instrument, {})
            exchange = config.get('exchange', 'NFO')
            ce_ltp = float(ce.get('ltp', 0) or 0)
            pe_ltp = float(pe.get('ltp', 0) or 0)
            # Compute PE first so CE can borrow IV when LTP < intrinsic
            pe_greeks = _resolve_greeks(strike, 'PE', pe_ltp, exchange)
            ce_greeks = _resolve_greeks(strike, 'CE', ce_ltp, exchange)
            if ce_ltp > 0 and ce_greeks.get('iv') is None and pe_greeks.get('iv') is not None:
                try:
                    from src.utils.option_chain_greeks import BlackScholesModel
                    engine = _get_local_greeks_engine()
                    sigma = float(pe_greeks['iv']) / 100.0
                    g = BlackScholesModel.greeks(
                        float(state.spot_price), float(strike), _time_to_expiry_years(),
                        engine.risk_free_rate if engine else 0.065, sigma, 'CE'
                    )
                    if g:
                        ce_greeks = {
                            'delta': round(float(g.get('delta', 0)), 3),
                            'gamma': round(float(g.get('gamma', 0)), 4),
                            'theta': round(float(g.get('theta', 0)), 2),
                            'vega': round(float(g.get('vega', 0)), 2),
                            'iv': pe_greeks['iv'],
                            'source': 'borrowed_pe_iv',
                        }
                except Exception:
                    pass
            
            row = {
                'Strike': strike,
                'CE OI': ce_oi,
                'CE Vol': ce.get('volume', 0),
                'CE LTP': ce.get('ltp', 0),
                'CE IV%': ce_greeks.get('iv') if ce_greeks.get('iv') is not None else 'N/A',
                'CE Δ': ce_greeks.get('delta') if ce_greeks.get('delta') is not None else 'N/A',
                'CE Γ': ce_greeks.get('gamma') if ce_greeks.get('gamma') is not None else 'N/A',
                'CE Vega': ce_greeks.get('vega') if ce_greeks.get('vega') is not None else 'N/A',
                'CE Θ': ce_greeks.get('theta') if ce_greeks.get('theta') is not None else 'N/A',
                'PE Δ': pe_greeks.get('delta') if pe_greeks.get('delta') is not None else 'N/A',
                'PE Γ': pe_greeks.get('gamma') if pe_greeks.get('gamma') is not None else 'N/A',
                'PE Vega': pe_greeks.get('vega') if pe_greeks.get('vega') is not None else 'N/A',
                'PE Θ': pe_greeks.get('theta') if pe_greeks.get('theta') is not None else 'N/A',
                'PE IV%': pe_greeks.get('iv') if pe_greeks.get('iv') is not None else 'N/A',
                'PE LTP': pe.get('ltp', 0),
                'PE Vol': pe.get('volume', 0),
                'PE OI': pe_oi,
                '_ce_token': ce.get('token'),
                '_pe_token': pe.get('token'),
            }
            rows.append(row)
        
        # Calculate stats
        pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi > 0 else 0
        
        # Calculate Support (max PE OI strike) and Resistance (max CE OI strike)
        support_strike = None
        resistance_strike = None
        max_pe_oi = 0
        max_ce_oi = 0
        atm_pcr = None
        
        for strike in chain_data.keys():
            ce = chain_data[strike].get('CE', {}) or {}
            pe = chain_data[strike].get('PE', {}) or {}
            
            ce_oi_val = ce.get('oi', 0) or 0
            pe_oi_val = pe.get('oi', 0) or 0
            
            if ce_oi_val > max_ce_oi:
                max_ce_oi = ce_oi_val
                resistance_strike = strike
            
            if pe_oi_val > max_pe_oi:
                max_pe_oi = pe_oi_val
                support_strike = strike
            
            # Calculate ATM PCR
            if strike == state.atm_strike and ce_oi_val > 0:
                atm_pcr = round(pe_oi_val / ce_oi_val, 2)
        
        stats = {
            'atm_strike': state.atm_strike,
            'atm': state.atm_strike,  # Alias for frontend
            'underlying_price': state.spot_price,
            'total_ce_oi': total_ce_oi,
            'total_pe_oi': total_pe_oi,
            'pcr': pcr,
            'atm_pcr': atm_pcr,
            'support': support_strike,
            'resistance': resistance_strike,
            'trend': 'Bullish' if pcr > 1.0 else ('Bearish' if pcr < 0.8 else 'Neutral'),
            'expiry': str(state.expiry_date.date()) if state.expiry_date else None,
            'instrument': instrument,
        }
        
        # Format expiry for display (e.g., "09DEC2025")
        expiry_display = None
        if state.expiry_date:
            expiry_display = state.expiry_date.strftime('%d%b%Y').upper()
        
        result = {
            'rows': rows,
            'stats': stats,
            'timestamp': datetime.now().isoformat(),
            'ts': int(time.time()),  # Unix timestamp for staleness check
            'fut_ltp': state.spot_price,
            'expiry': expiry_display,  # Top-level for frontend compatibility
            'underlying_price': state.spot_price,
            'instrument': instrument,  # Include instrument for verification
        }
        
        # 🔥 Write to Redis for Performance page compatibility
        # Uses same key format as MCX worker: {instrument}:option_chain
        try:
            if state.redis_client:
                cache_key = f"{instrument.lower()}:option_chain"
                result_json = json.dumps(result)
                state.redis_client.setex(cache_key, 30, result_json)  # 30 second TTL
                
                # 🚀 RELAY: Publish to pub/sub channel for main backend to relay to frontend
                # Main backend (port 8000) subscribes to this channel and emits to its clients
                state.redis_client.publish('option_chain_updates', result_json)
                
                logger.debug(f"📦 Cached option chain to Redis: {cache_key}")
        except Exception as cache_err:
            logger.warning(f"Failed to cache option chain: {cache_err}")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ Error building option chain: {e}")
        return {"error": str(e)}

# ============================================================================
# API ENDPOINTS
# ============================================================================
@app.get("/")
async def root():
    return {"status": "ok", "service": "NSE/BSE Option Chain Server", "port": 8081}

@app.get("/api/debug/greeks")
async def debug_greeks():
    """Debug endpoint to check Greeks cache status"""
    if not state.greeks_worker:
        return {"error": "Greeks worker not running", "cache_size": 0}
    
    cache = state.greeks_worker.greeks_cache
    sample_keys = list(cache.keys())[:10]  # First 10 keys
    sample_data = {k: cache[k] for k in sample_keys}
    
    return {
        "running": state.greeks_worker.running,
        "instrument": state.greeks_worker.instrument,
        "expiry": state.greeks_worker.expiry_str,
        "cache_size": len(cache),
        "sample_keys": sample_keys,
        "sample_data": sample_data,
    }

@app.get("/api/instruments")
async def get_instruments():
    """Get list of supported instruments"""
    return {
        "instruments": list(INSTRUMENTS.keys()),
        "current": state.current_instrument,
        "is_running": state.is_running
    }

@app.post("/api/switch/{instrument}")
async def switch_instrument(instrument: str):
    """Switch to a different instrument"""
    instrument = instrument.upper()
    
    if instrument not in INSTRUMENTS:
        raise HTTPException(status_code=400, detail=f"Unknown instrument: {instrument}")
    
    if instrument == state.current_instrument and state.is_running:
        return {"status": "already_active", "instrument": instrument}
    
    # Clear Redis ticks for old instrument
    if state.redis_client and state.current_instrument:
        old_key = f"{state.current_instrument.lower()}:ticks"
        try:
            state.redis_client.delete(old_key)
        except Exception:
            pass

    if not state.auth_token or not state.feed_token:
        raise HTTPException(status_code=503, detail="Angel session not ready — restart option_chain_nse")

    if not _start_instrument_chain(instrument):
        raise HTTPException(
            status_code=503,
            detail=(
                f"Failed to load tokens for {instrument}: no WebSocket spot in Redis yet. "
                "Start the trading session from Welcome first, then retry."
            ),
        )

    if state.is_running:
        # Ensure cache loop is alive after a late start
        alive = any(t.name == "OptionChainCache" and t.is_alive() for t in threading.enumerate())
        if not alive:
            threading.Thread(
                target=_option_chain_cache_loop, daemon=True, name="OptionChainCache"
            ).start()

    return {
        "status": "ok",
        "instrument": instrument,
        "atm_strike": state.atm_strike,
        "spot_price": state.spot_price,
        "expiry": str(state.expiry_date.date()) if state.expiry_date else None,
        "tokens_count": len([t for t in (state.token_meta or {}) if not str(t).startswith('_')]),
    }

@app.get("/api/option_chain")
async def get_option_chain():
    """Get current option chain data"""
    if not state.is_running:
        return JSONResponse(
            content={"error": "Not running", "message": "Call /api/switch/{instrument} first"},
            status_code=503
        )
    
    chain = build_option_chain(state.current_instrument)
    return chain

@app.get("/api/status")
async def get_status():
    """Get server status"""
    return {
        "status": "running" if state.is_running else "stopped",
        "instrument": state.current_instrument,
        "atm_strike": state.atm_strike,
        "spot_price": state.spot_price,
        "expiry": str(state.expiry_date.date()) if state.expiry_date else None,
        "redis_connected": state.redis_client is not None,
        "websocket_connected": state.websocket_worker.running if state.websocket_worker else False,
        "greeks_running": state.greeks_worker.running if state.greeks_worker else False,
    }

# ============================================================================
# SOCKETIO EVENTS
# ============================================================================
@sio.event
async def connect(sid, environ):
    logger.info(f"🔌 Client connected: {sid}")
    await sio.emit("status", f"Connected to {state.current_instrument} option chain", to=sid)
    if state.atm_strike:
        await sio.emit("atm", state.atm_strike, to=sid)

@sio.event
async def disconnect(sid):
    logger.info(f"🔌 Client disconnected: {sid}")

# ============================================================================
# STARTUP
# ============================================================================
def _start_instrument_chain(instrument: str) -> bool:
    """Load tokens + start WS/Greeks for one index. Returns True on success."""
    config = INSTRUMENTS.get(instrument)
    if not config:
        return False

    tokens, token_meta, expiry = load_option_tokens(instrument)
    if not tokens:
        return False

    # Stop previous workers if any
    if state.websocket_worker:
        try:
            state.websocket_worker.stop()
        except Exception:
            pass
        state.websocket_worker = None
    if state.greeks_worker:
        try:
            state.greeks_worker.stop()
        except Exception:
            try:
                state.greeks_worker.running = False
            except Exception:
                pass
        state.greeks_worker = None

    state.current_instrument = instrument
    state.token_meta = token_meta
    state.atm_strike = token_meta.get('_atm_strike', 0)
    state.spot_price = token_meta.get('_spot_price', 0)
    state.expiry_date = expiry

    # Drop previous-expiry / wrong-token ticks so they cannot overwrite live strikes
    try:
        if state.redis_client:
            stale_key = f"nse:{instrument.lower()}:ticks"
            state.redis_client.delete(stale_key)
            logger.info(f"🧹 Cleared stale Redis hash {stale_key}")
    except Exception as e:
        logger.warning(f"⚠️ Could not clear stale ticks: {e}")

    exchange_type = EXCHANGE_TYPE_MAP.get(config['exchange'], 2)
    # Default OFF: a second Angel smart-stream fights the main trading WS (429
    # Connection Limit Exceeded). Main session owns ticks → Redis; this worker
    # can still serve REST/cache with local Greeks. Set ENABLE_ANGEL_WS=true
    # only when no main session is running.
    enable_angel_ws = os.getenv('ENABLE_ANGEL_WS', 'false').strip().lower() in (
        '1', 'true', 'yes', 'on'
    )
    if enable_angel_ws:
        state.websocket_worker = WebSocketWorker(
            state.auth_token, state.feed_token, tokens,
            token_meta, instrument, exchange_type
        )
        state.websocket_worker.start()
        if expiry and state.smartapi:
            state.greeks_worker = GreeksFetcher(state.smartapi, instrument, str(expiry.date()))
            state.greeks_worker.start()
        logger.info(
            f"✅ {instrument} option chain started WITH Angel WS "
            f"(ATM: {state.atm_strike}, spot: {state.spot_price})"
        )
    else:
        state.websocket_worker = None
        state.greeks_worker = None
        logger.info(
            f"✅ {instrument} option chain started WITHOUT Angel WS "
            f"(Redis/local Greeks only; ATM: {state.atm_strike}, spot: {state.spot_price})"
        )

    state.is_running = True
    return True


def _auto_start_with_retry(instrument: str = 'NIFTY', attempts: int = 12, delay_sec: float = 5.0) -> None:
    """Wait for Redis WS spot ticks from the main trading session, then start the chain."""
    for i in range(1, attempts + 1):
        logger.info(
            f"📊 Auto-start {instrument} attempt {i}/{attempts} "
            f"(waiting for Redis WS spot ticks)..."
        )
        try:
            if _start_instrument_chain(instrument):
                cache_thread = threading.Thread(
                    target=_option_chain_cache_loop, daemon=True, name="OptionChainCache"
                )
                cache_thread.start()
                return
        except Exception as e:
            logger.warning(f"⚠️ Auto-start attempt {i} failed: {e}")
        time.sleep(delay_sec)
    logger.warning(
        f"⚠️ Could not auto-start {instrument} — no WS spot in Redis yet. "
        f"Start a trading session from Welcome (Angel websocket), then "
        f"POST /api/switch/{instrument}."
    )


@app.on_event("startup")
async def startup():
    """Initialize on server start"""
    logger.info("🚀 Starting NSE/BSE Option Chain Server...")
    
    # Initialize Redis
    state.redis_client = init_redis()
    
    # Authenticate with Angel One (JWT/feed for websocket — REST LTP may still AG8004 off-VPS)
    try:
        state.smartapi, state.auth_token, state.feed_token = authenticate()
    except Exception as e:
        logger.error(f"❌ Failed to authenticate: {e}")
        return
    
    # Don't block FastAPI startup — retry spot resolution in background
    threading.Thread(
        target=_auto_start_with_retry,
        kwargs={'instrument': 'NIFTY', 'attempts': 6, 'delay_sec': 3.0},
        daemon=True,
        name="OptionChainAutoStart",
    ).start()

def _option_chain_cache_loop():
    """Background thread to periodically build and cache option chain to Redis + emit via SocketIO"""
    logger.info("📦 Starting option chain cache loop for Performance page + SocketIO push...")
    
    while state.is_running:
        try:
            if state.current_instrument:
                # Build option chain
                chain = build_option_chain(state.current_instrument)
                
                # 🚀 Emit to all connected clients via SocketIO
                if chain and 'rows' in chain and len(chain.get('rows', [])) > 0:
                    try:
                        asyncio.run(sio.emit('option_chain_update', chain))
                        logger.debug(f"📡 Emitted option chain update: {len(chain.get('rows', []))} rows")
                    except Exception as emit_err:
                        logger.debug(f"SocketIO emit error: {emit_err}")
                
                logger.debug(f"📦 Cached {state.current_instrument} option chain to Redis")
        except Exception as e:
            logger.warning(f"Option chain cache error: {e}")
        
        time.sleep(1)  # 🚀 Update every 1 second for real-time feel
    
    logger.info("📦 Option chain cache loop stopped")

@app.on_event("shutdown")
async def shutdown():
    """Cleanup on server stop"""
    logger.info("🛑 Shutting down...")
    
    if state.websocket_worker:
        state.websocket_worker.stop()
    if state.greeks_worker:
        state.greeks_worker.stop()

# ============================================================================
# MAIN
# ============================================================================
if __name__ == "__main__":
    uvicorn.run(
        "option_chain_nse:socket_app",
        host="0.0.0.0",
        port=8081,
        reload=True,
        log_level="info"
    )
