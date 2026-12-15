#!/usr/bin/env python3
"""
SOLID SYMBOL MANAGER - Dynamic Instrument Support
Generalized version that works with ANY exchange and instrument.

Replaces SolidMCXSymbolManager with dynamic instrument selection.
"""

import json
import logging
import os
import redis
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, Tuple

from dotenv import load_dotenv

from src.data.instrument_db_helper_final import (
    get_options_from_db,
    get_futures_from_db,
    get_nearest_expiry_futures,
    get_atm_options,
    get_db_connection
)

load_dotenv()

logger = logging.getLogger(__name__)


class InstrumentConfig:
    """Configuration loader for instruments.json"""
    
    _instance = None
    _config = None
    
    # Exchange alias mapping (frontend name -> config name)
    EXCHANGE_ALIASES = {
        'NSE': 'NFO',   # NSE options are in NFO segment
        'BSE': 'BFO',   # BSE options are in BFO segment
    }
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance
    
    def __init__(self):
        if self._config is None:
            self._load_config()
    
    def _resolve_exchange(self, exchange: str) -> str:
        """Resolve exchange alias to actual config key"""
        return self.EXCHANGE_ALIASES.get(exchange.upper(), exchange.upper())
    
    def _load_config(self):
        """Load instruments.json config file"""
        try:
            config_path = Path(__file__).parent.parent / 'config' / 'instruments.json'
            
            if not config_path.exists():
                logger.error(f"instruments.json not found at {config_path}")
                self._config = {}
                return
            
            with open(config_path, 'r') as f:
                self._config = json.load(f)
            
            logger.info(f"✅ Loaded instruments config: {list(self._config.get('exchanges', {}).keys())}")
            
        except Exception as e:
            logger.error(f"Failed to load instruments.json: {e}")
            self._config = {}
    
    def get_instrument_config(self, exchange: str, instrument: str) -> Optional[Dict]:
        """Get configuration for a specific instrument"""
        try:
            resolved_exchange = self._resolve_exchange(exchange)
            exchanges = self._config.get('exchanges', {})
            exchange_config = exchanges.get(resolved_exchange, {})
            instruments = exchange_config.get('instruments', {})
            return instruments.get(instrument.upper())
        except Exception as e:
            logger.error(f"Error getting instrument config: {e}")
            return None
    
    def get_exchange_segment(self, exchange: str) -> str:
        """Get the segment code for an exchange"""
        try:
            resolved_exchange = self._resolve_exchange(exchange)
            return self._config.get('exchanges', {}).get(resolved_exchange, {}).get('segment', resolved_exchange)
        except Exception:
            return exchange
    
    def get_default_instrument(self) -> Tuple[str, str]:
        """Get default exchange and instrument"""
        defaults = self._config.get('defaults', {})
        return defaults.get('exchange', 'MCX'), defaults.get('instrument', 'CRUDEOIL')
    
    def get_enabled_instruments(self) -> Dict[str, list]:
        """Get all enabled instruments by exchange"""
        enabled = {}
        for exchange, data in self._config.get('exchanges', {}).items():
            instruments = data.get('instruments', {})
            enabled[exchange] = [
                name for name, config in instruments.items()
                if config.get('enabled', False)
            ]
        return enabled
    
    def is_instrument_enabled(self, exchange: str, instrument: str) -> bool:
        """Check if an instrument is enabled"""
        config = self.get_instrument_config(exchange, instrument)
        return config.get('enabled', False) if config else False


class SolidSymbolManager:
    """
    Dynamic Symbol Manager - Works with ANY exchange and instrument.
    
    Usage:
        manager = SolidSymbolManager('NATURALGAS', 'MCX')
        manager = SolidSymbolManager('NIFTY', 'NFO')
    """
    
    def __init__(self, instrument_name: str = None, exchange: str = None):
        """
        Initialize with dynamic instrument selection.
        
        Args:
            instrument_name: Name of the instrument (e.g., 'CRUDEOIL', 'NATURALGAS', 'NIFTY')
            exchange: Exchange code (e.g., 'MCX', 'NFO', 'NSE', 'BSE')
        """
        self.config_loader = InstrumentConfig()
        
        # Use defaults if not specified
        if instrument_name is None or exchange is None:
            default_exchange, default_instrument = self.config_loader.get_default_instrument()
            self.exchange = exchange or default_exchange
            self.instrument_name = instrument_name or default_instrument
        else:
            # Resolve exchange alias (NSE -> NFO, BSE -> BFO)
            self.exchange = self.config_loader._resolve_exchange(exchange)
            self.instrument_name = instrument_name.upper()
        
        # Load instrument config
        self.instrument_config = self.config_loader.get_instrument_config(
            self.exchange, self.instrument_name
        )
        
        if not self.instrument_config:
            raise ValueError(
                f"Unknown instrument: {self.instrument_name} on {self.exchange}. "
                f"Check instruments.json configuration."
            )
        
        # Extract config values
        self.db_name = self.instrument_config.get('db_name', self.instrument_name)
        self.tick_size = self.instrument_config.get('tick_size', 1)
        self.lot_size = self.instrument_config.get('lot_size', 100)
        self.atm_interval = self.instrument_config.get('atm_interval', 50)
        self.futures_type = self.instrument_config.get('futures_type', 'FUTCOM')
        self.options_type = self.instrument_config.get('options_type', 'OPTFUT')
        self.price_divisor = self.instrument_config.get('price_divisor', 100)
        # MCX often needs 100; index OPTIDX strikes in DB are already rupees → default 1
        if 'strike_divisor' in self.instrument_config:
            self.strike_divisor = self.instrument_config.get('strike_divisor', 100)
        elif self.instrument_config.get('options_type') == 'OPTIDX':
            self.strike_divisor = 1
        else:
            self.strike_divisor = 100
        
        # NSE/BSE Index specific - spot comes from index, not futures
        self.use_index_spot = self.instrument_config.get('use_index_spot', False)
        self.spot_token = self.instrument_config.get('spot_token', None)  # e.g., "26000" for NIFTY
        self.spot_exchange = self.instrument_config.get('spot_exchange', self.exchange)  # NSE for indices
        self.options_exchange = self.instrument_config.get('options_exchange', self.exchange)  # NFO for index options
        
        # 🎯 CONFIG-DRIVEN: Underlying source (FUT or SPOT)
        self.underlying_source = self.instrument_config.get('underlying_source', None)
        
        # Symbol data (populated on load)
        self.futures_info = None
        self.spot_info = None  # For index instruments
        self.ce_info = None
        self.pe_info = None
        self.atm_strike = None
        self.expiry = None
        
        # Redis for live price
        self.redis_client = None
        self._init_redis()
        
        logger.info(f"🏗️ SolidSymbolManager initialized for {self.instrument_name} on {self.exchange}")
        if self.use_index_spot:
            logger.info(f"📊 Using index spot token: {self.spot_token} on {self.spot_exchange}")
        
        # Load symbols
        self._load_symbols()
    
    def _init_redis(self):
        """Initialize Redis connection for live price"""
        try:
            redis_host = os.getenv('REDIS_HOST', 'localhost')
            redis_port = int(os.getenv('REDIS_PORT', '6379'))
            self.redis_client = redis.StrictRedis(
                host=redis_host, 
                port=redis_port, 
                decode_responses=True
            )
            self.redis_client.ping()
            logger.info(f"✅ Redis connected for {self.instrument_name}")
        except Exception as e:
            logger.warning(f"⚠️ Redis not available: {e}")
            self.redis_client = None
    
    def _get_spot_price(self) -> Optional[float]:
        """Get spot/underlying price - from index for NSE, from futures for MCX"""
        try:
            # For index instruments (NIFTY, BANKNIFTY), get price from index token
            if self.use_index_spot and self.spot_token:
                return self._get_index_price()
            else:
                # For commodity instruments, get price from futures
                return self._get_live_futures_price()
        except Exception as e:
            logger.error(f"Error getting spot price: {e}")
            return None
    
    @staticmethod
    def _rupees_from_redis_tick(data: dict, price_divisor: int = 100) -> float:
        """
        Normalize Redis `latest_ticks` LTP to rupees.

        Writers (crude_atm_websocket) always store `last_traded_price` as
        int(rupees * 100). Prefer already-scaled `price` when present and sane.
        Never skip the ÷100 path when config mistakenly sets price_divisor=1 (NFO).
        """
        if not isinstance(data, dict):
            return 0.0
        try:
            priced = data.get('price')
            if priced is not None:
                p = float(priced)
                # Index/spot levels are typically well under 5L; paise slips look huge.
                if 0 < p < 500_000:
                    return p
        except (TypeError, ValueError):
            pass
        try:
            raw = float(data.get('last_traded_price') or 0)
        except (TypeError, ValueError):
            return 0.0
        if raw <= 0:
            return 0.0
        # Redis storage unit is always Angel paise (×100), regardless of instruments.json.
        scale = int(price_divisor) if price_divisor and int(price_divisor) > 1 else 100
        return raw / float(scale)

    def _get_index_price(self) -> Optional[float]:
        """
        Get index price from Redis.
        
        NOTE: For NSE/BSE indices, we use TWO-PHASE approach:
        - Phase 1: Subscribe to spot token, wait for live tick
        - Phase 2: Use finalize_with_live_price() with the tick value
        
        This method is only for checking if Redis already has a cached price.
        """
        try:
            if self.redis_client and self.spot_token:
                tick_data = self.redis_client.hget('latest_ticks', str(self.spot_token))
                if tick_data:
                    import json
                    data = json.loads(tick_data)
                    price = self._rupees_from_redis_tick(data, self.price_divisor)
                    if price > 0:
                        logger.info(f"📊 Index price for {self.instrument_name} from Redis: ₹{price:.2f}")
                        return price
            
            # NO FALLBACK for indices - must wait for live tick
            logger.info(f"⏳ No cached price for {self.instrument_name} - waiting for live tick")
            return None
            
        except Exception as e:
            logger.warning(f"Error getting index price: {e}")
            return None
    
    # NOTE: _estimate_atm_from_options() REMOVED - No fallbacks for indices!
    # For NSE/BSE, we MUST use live tick price via finalize_with_live_price()
    
    def _get_live_futures_price(self) -> Optional[float]:
        """Get live futures price from Redis (for MCX commodities)"""
        try:
            # Try Redis first
            if self.redis_client and self.futures_info:
                token = self.futures_info.get('token')
                if token:
                    tick_data = self.redis_client.hget('latest_ticks', token)
                    if tick_data:
                        import json
                        data = json.loads(tick_data)
                        price = self._rupees_from_redis_tick(data, self.price_divisor)
                        if price > 0:
                            logger.info(f"📊 Redis live price for {self.instrument_name}: ₹{price:.2f}")
                            return price
            
            # No live tick in Redis. Both MCX commodities and indices wait for the
            # first live tick (two-phase init) - we never estimate ATM from stale DB
            # strikes. This is expected outside market hours, so it is not an error.
            self._log_no_live_tick()
            return None
            
        except Exception as e:
            logger.warning(f"Error getting live price: {e}")
            return None
    
    # Minimum seconds between repeated "no live tick" log lines (the spot price is
    # read on every access, so an unthrottled log would flood the error tracker).
    NO_TICK_LOG_INTERVAL_SECONDS = 300

    def _market_is_open_for_exchange(self) -> Optional[bool]:
        """True/False if the exchange session can be determined, else None."""
        try:
            from src.config.exchanges import Exchange, is_market_open_now
            return is_market_open_now(Exchange(str(self.exchange).upper()))
        except Exception:
            return None

    def _log_no_live_tick(self) -> None:
        """Log that no live tick is available - at most once per interval, at the right level."""
        import time as _time
        now = _time.monotonic()
        last = getattr(self, '_no_tick_logged_at', None)
        if last is not None and (now - last) < self.NO_TICK_LOG_INTERVAL_SECONDS:
            return
        self._no_tick_logged_at = now

        if self._market_is_open_for_exchange() is False:
            # Expected: the exchange session is closed, so no ticks are streaming.
            logger.info(
                f"⏸️ {self.instrument_name}: exchange session closed - no live price yet "
                f"(waiting for first tick when the market opens)"
            )
        else:
            # Market is open (or unknown) but no tick: this is a real problem worth attention.
            logger.warning(
                f"⚠️ {self.instrument_name}: no live tick in Redis. Check: WebSocket connected? "
                f"Redis running? {self.instrument_name} futures streaming?"
            )
    
    def _load_symbols(self):
        """Load futures/spot and options symbols from DB"""
        try:
            logger.info(f"🔍 Loading symbols for {self.instrument_name} on {self.exchange}...")
            
            # For index instruments (NIFTY, BANKNIFTY), we use index spot instead of futures
            if self.use_index_spot:
                self._load_index_symbols()
            else:
                self._load_commodity_symbols()
                
        except Exception as e:
            logger.error(f"💥 Failed to load symbols for {self.instrument_name}: {e}")
            raise
    
    def _load_index_symbols(self):
        """
        Load symbols for index instruments (NIFTY, BANKNIFTY, etc.)
        
        TWO-PHASE APPROACH for NSE/BSE:
        Phase 1: Set up spot token only (ATM not calculated yet)
        Phase 2: Call finalize_with_live_price() after receiving live tick
        """
        logger.info(f"📈 Loading INDEX symbols for {self.instrument_name} (Phase 1)")
        
        # 1. Set up spot info (index token is static, from config)
        self.spot_info = {
            'token': self.spot_token,
            'symbol': f'{self.instrument_name}',
            'exchange': self.spot_exchange
        }
        logger.info(f"✅ Index Spot: Token {self.spot_token} on {self.spot_exchange}")
        
        # 2. Mark as pending live price - NO FALLBACK for indices!
        self._awaiting_live_price = True
        self._atm_source = "PENDING_LIVE_TICK"
        
        # 3. ATM and options will be set in finalize_with_live_price()
        self.atm_strike = None
        self.ce_info = None
        self.pe_info = None
        
        logger.info(f"⏳ Waiting for live tick on token {self.spot_token} to calculate ATM...")
        logger.info(f"📋 Call finalize_with_live_price(price) after receiving first tick")
    
    @staticmethod
    def _normalize_live_price_rupees(live_price: float) -> float:
        """
        Angel WS LTP is paise (×100). Callers should already divide, but if an
        undivided value slips through, ATM snaps to the top of the strike board
        (e.g. SENSEX ~84L → ATM 92000). Detect and correct that here.
        """
        price = float(live_price)
        # Index/spot levels are typically < ~2L; undivided paise is millions.
        if price >= 500_000:
            corrected = price / 100.0
            logger.warning(
                f"⚠️ live_price {price:.2f} looks like undivided paise — "
                f"normalizing to ₹{corrected:.2f}"
            )
            return corrected
        return price

    def finalize_with_live_price(self, live_price: float) -> bool:
        """
        Phase 2: Finalize ATM and options after receiving live tick.
        
        For NSE/BSE indices: Call this after receiving first tick on spot token.
        
        Args:
            live_price: The live price received from WebSocket tick
            
        Returns:
            True if successfully finalized, False otherwise
        """
        if not live_price or live_price <= 0:
            raise ValueError(f"Invalid live price: {live_price}")

        live_price = self._normalize_live_price_rupees(live_price)
        
        if not self.is_awaiting_live_price():
            logger.warning(f"finalize_with_live_price() called but not awaiting price. Already initialized?")
            return True  # Already initialized
        
        logger.info(f"🎯 Finalizing {self.instrument_name} with live price: ₹{live_price:.2f}")
        
        # 1. Calculate ATM from LIVE price - NO FALLBACK!
        self.atm_strike = round(live_price / self.atm_interval) * self.atm_interval
        self._atm_source = "LIVE_TICK"
        self._live_spot_price = live_price
        
        logger.info(f"🎯 ATM Strike: {self.atm_strike} (from live price ₹{live_price:.2f})")
        
        # 2. Get ATM CE and PE options (use appropriate exchange)
        options_exchange = self.options_exchange if self.use_index_spot else self.exchange
        self.ce_info, self.pe_info = get_atm_options(
            self.db_name,
            self.atm_strike,
            options_exchange,
            self.options_type,
            strike_divisor=self.strike_divisor
        )
        
        if not self.ce_info or not self.pe_info:
            raise ValueError(f"Cannot find ATM options for {self.instrument_name} at strike {self.atm_strike}")
        
        # Get nearest options expiry for trading
        self.expiry = self.ce_info.get('expiry')
        
        # Mark as finalized
        self._awaiting_live_price = False
        
        logger.info(f"✅ CE: {self.ce_info['symbol']} (Token: {self.ce_info['token']})")
        logger.info(f"✅ PE: {self.pe_info['symbol']} (Token: {self.pe_info['token']})")
        logger.info(f"📅 Options Expiry: {self.expiry}")
        logger.info(f"🎯 {self.instrument_name} FULLY INITIALIZED - Ready for trading!")
        
        return True
    
    def is_awaiting_live_price(self) -> bool:
        """Check if manager is waiting for live price to finalize"""
        return getattr(self, '_awaiting_live_price', False)
    
    def get_phase1_tokens(self) -> list:
        """
        Get tokens for Phase 1 subscription (spot/futures only).
        For indices: just the spot token.
        For commodities: just the futures token.
        """
        if self.use_index_spot:
            return [int(self.spot_token)]
        elif self.futures_info:
            return [int(self.futures_info['token'])]
        else:
            raise RuntimeError("No spot/futures token available")
    
    def get_phase2_tokens(self) -> list:
        """
        Get tokens for Phase 2 subscription (options after ATM calculated).
        Call only after finalize_with_live_price() for indices.
        """
        if self.is_awaiting_live_price():
            raise RuntimeError("Cannot get Phase 2 tokens - still awaiting live price. Call finalize_with_live_price() first.")
        
        tokens = []
        if self.ce_info:
            tokens.append(int(self.ce_info['token']))
        if self.pe_info:
            tokens.append(int(self.pe_info['token']))
        return tokens
    
    def _load_commodity_symbols(self):
        """
        Load symbols for commodity instruments (CRUDEOIL, GOLD, etc.)
        
        MCX APPROACH:
        - If Redis has cached price → Calculate ATM immediately (full initialization)
        - If no cached price → TWO-PHASE like indices (subscribe first, wait for tick)
        """
        logger.info(f"🛢️ Loading COMMODITY symbols for {self.instrument_name}")
        
        # 1. Get nearest futures
        self.futures_info = get_nearest_expiry_futures(
            self.db_name, 
            self.exchange, 
            self.futures_type
        )
        
        if not self.futures_info:
            raise ValueError(f"No futures found for {self.instrument_name}")
        
        self.expiry = self.futures_info.get('expiry')
        logger.info(f"✅ Futures: {self.futures_info['symbol']} (Expiry: {self.expiry})")
        
        # 2. Try to get ATM strike from Redis cached price
        live_price = self._get_live_futures_price()
        
        if live_price:
            # Redis has price - full initialization
            self.atm_strike = round(live_price / self.atm_interval) * self.atm_interval
            self._atm_source = "REDIS_CACHED"
            self._awaiting_live_price = False
            logger.info(f"🎯 ATM Strike: {self.atm_strike} (from cached price ₹{live_price:.2f})")
            
            # 3. Get ATM CE and PE options
            self.ce_info, self.pe_info = get_atm_options(
                self.db_name,
                self.atm_strike,
                self.exchange,
                self.options_type,
                strike_divisor=self.strike_divisor
            )
            
            if not self.ce_info or not self.pe_info:
                raise ValueError(f"Cannot find ATM options for {self.instrument_name}")
            
            logger.info(f"✅ CE: {self.ce_info['symbol']} (Token: {self.ce_info['token']})")
            logger.info(f"✅ PE: {self.pe_info['symbol']} (Token: {self.pe_info['token']})")
        else:
            # No cached price - TWO-PHASE like indices
            logger.info(f"⏳ No cached price for {self.instrument_name} - using TWO-PHASE approach")
            self._awaiting_live_price = True
            self._atm_source = "PENDING_LIVE_TICK"
            self.atm_strike = None
            self.ce_info = None
            self.pe_info = None
            logger.info(f"📋 Call finalize_with_live_price(price) after receiving first tick")
    
    @property
    def spot_price(self) -> Optional[float]:
        """Get current spot/underlying price (property for easy access)"""
        return self._get_spot_price()
    
    def get_spot_token(self) -> int:
        """Get spot/underlying token (index for NSE, futures for MCX)"""
        if self.use_index_spot and self.spot_token:
            return int(self.spot_token)
        elif self.futures_info:
            return int(self.futures_info['token'])
        else:
            raise RuntimeError("Spot/Futures not loaded")
    
    def get_futures_token(self) -> int:
        """Get futures token (for commodities) or spot token (for indices)"""
        if self.use_index_spot:
            # For indices, return spot token as the "underlying"
            return self.get_spot_token()
        if not self.futures_info:
            raise RuntimeError("Futures not loaded")
        return int(self.futures_info['token'])
    
    def get_ce_token(self) -> int:
        """Get CE option token"""
        if not self.ce_info:
            raise RuntimeError("CE option not loaded")
        return int(self.ce_info['token'])
    
    def get_pe_token(self) -> int:
        """Get PE option token"""
        if not self.pe_info:
            raise RuntimeError("PE option not loaded")
        return int(self.pe_info['token'])
    
    def get_all_tokens(self) -> list:
        """
        Get all tokens [spot/futures, ce, pe].
        For indices awaiting live price, returns only spot token.
        """
        if self.is_awaiting_live_price():
            # Phase 1: Only spot token available
            return self.get_phase1_tokens()
        
        # Phase 2 or MCX: All tokens available
        return [
            self.get_spot_token(),
            self.get_ce_token(),
            self.get_pe_token()
        ]
    
    def get_token_type_map(self) -> dict:
        """Get token to type mapping"""
        spot_type = 'SPOT' if self.use_index_spot else 'FUT'
        
        if self.is_awaiting_live_price():
            # Phase 1: Only spot token
            return {str(self.get_spot_token()): spot_type}
        
        # Phase 2 or MCX: All tokens
        return {
            str(self.get_spot_token()): spot_type,
            str(self.get_ce_token()): 'CE',
            str(self.get_pe_token()): 'PE'
        }
    
    def get_token_exchange_map(self) -> dict:
        """Get token to exchange mapping (for multi-exchange subscriptions)"""
        # Handle TWO-PHASE: Only spot/futures token available in Phase 1
        if self.is_awaiting_live_price():
            if self.use_index_spot:
                return {str(self.get_spot_token()): self.spot_exchange}
            else:
                return {str(self.get_spot_token()): self.exchange}
        
        # Phase 2 or fully initialized: All tokens available
        if self.use_index_spot:
            return {
                str(self.get_spot_token()): self.spot_exchange,  # NSE for index
                str(self.get_ce_token()): self.options_exchange,  # NFO for options
                str(self.get_pe_token()): self.options_exchange   # NFO for options
            }
        else:
            return {
                str(self.get_spot_token()): self.exchange,  # MCX for futures
                str(self.get_ce_token()): self.exchange,     # MCX for options
                str(self.get_pe_token()): self.exchange      # MCX for options
            }
    
    def get_ce_info(self) -> dict:
        """Get complete CE info"""
        if not self.ce_info:
            raise RuntimeError("CE option not loaded")
        return self.ce_info
    
    def get_pe_info(self) -> dict:
        """Get complete PE info"""
        if not self.pe_info:
            raise RuntimeError("PE option not loaded")
        return self.pe_info
    
    def get_futures_info(self) -> dict:
        """Get complete futures info (or spot info for indices)"""
        if self.use_index_spot:
            return self.spot_info or {'token': self.spot_token, 'symbol': self.instrument_name}
        if not self.futures_info:
            raise RuntimeError("Futures not loaded")
        return self.futures_info
    
    def get_session_info(self) -> dict:
        """Get complete session information"""
        spot_info = self.spot_info if self.use_index_spot else self.futures_info
        
        # Handle TWO-PHASE: some fields may not be available yet
        if self.is_awaiting_live_price():
            return {
                'instrument': self.instrument_name,
                'exchange': self.exchange,
                'options_exchange': self.options_exchange if self.use_index_spot else self.exchange,
                'atm_strike': None,  # Not yet calculated
                'expiry': None,
                'lot_size': self.lot_size,
                'tick_size': self.tick_size,
                'use_index_spot': self.use_index_spot,
                'spot': spot_info,
                'futures': self.futures_info,
                'ce': None,  # Not yet calculated
                'pe': None,
                'tokens': self.get_phase1_tokens(),  # Only Phase 1 tokens
                'token_map': self.get_token_type_map(),
                'token_exchange_map': self.get_token_exchange_map(),
                'phase': 1,
                'awaiting_live_price': True
            }
        
        return {
            'instrument': self.instrument_name,
            'exchange': self.exchange,
            'options_exchange': self.options_exchange if self.use_index_spot else self.exchange,
            'atm_strike': self.atm_strike,
            'expiry': self.expiry,
            'lot_size': self.lot_size,
            'tick_size': self.tick_size,
            'use_index_spot': self.use_index_spot,
            'spot': spot_info,
            'futures': self.futures_info,
            'ce': self.ce_info,
            'pe': self.pe_info,
            'tokens': self.get_all_tokens(),
            'token_map': self.get_token_type_map(),
            'token_exchange_map': self.get_token_exchange_map(),
            'phase': 2,
            'awaiting_live_price': False
        }
    
    def validate_symbols(self) -> bool:
        """Validate that real symbols are loaded (no synthetic garbage)"""
        # Skip validation if awaiting live price (Phase 1)
        if self.is_awaiting_live_price():
            logger.info(f"⏳ Symbol validation skipped - awaiting live price for {self.instrument_name}")
            return True
        
        ce_symbol = self.ce_info.get('symbol', '') if self.ce_info else ''
        pe_symbol = self.pe_info.get('symbol', '') if self.pe_info else ''
        
        # Check for synthetic placeholder symbols
        if 'placeholder' in ce_symbol.lower() or 'placeholder' in pe_symbol.lower():
            raise ValueError("Synthetic placeholder symbols detected")
        
        # Check for fallback symbols
        if 'FALLBACK' in ce_symbol.upper() or 'FALLBACK' in pe_symbol.upper():
            raise ValueError("Fallback symbols detected - live data required")
        
        # Check symbol format
        if not ce_symbol.endswith('CE'):
            raise ValueError(f"Invalid CE symbol format: {ce_symbol}")
        
        if not pe_symbol.endswith('PE'):
            raise ValueError(f"Invalid PE symbol format: {pe_symbol}")
        
        logger.info(f"✅ Symbol validation passed: {ce_symbol} | {pe_symbol}")
        return True
    
    def refresh(self):
        """Refresh symbols (e.g., after ATM change)"""
        logger.info(f"🔄 Refreshing symbols for {self.instrument_name}...")
        self._load_symbols()
    
    def close(self):
        """Clean up resources"""
        if self.redis_client:
            try:
                self.redis_client.close()
            except Exception:
                pass
        logger.info(f"🏗️ SolidSymbolManager closed for {self.instrument_name}")


def test_solid_symbol_manager():
    """Test the dynamic symbol manager"""
    print("🏗️ TESTING SOLID SYMBOL MANAGER")
    print("=" * 60)
    
    # Test with different instruments
    test_cases = [
        ('CRUDEOIL', 'MCX'),
        ('NATURALGAS', 'MCX'),
    ]
    
    for instrument, exchange in test_cases:
        print(f"\n📊 Testing {instrument} on {exchange}")
        print("-" * 40)
        
        try:
            manager = SolidSymbolManager(instrument, exchange)
            
            print(f"✅ Futures: {manager.futures_info['symbol']}")
            print(f"✅ CE: {manager.ce_info['symbol']} (Token: {manager.ce_info['token']})")
            print(f"✅ PE: {manager.pe_info['symbol']} (Token: {manager.pe_info['token']})")
            print(f"🎯 ATM Strike: {manager.atm_strike}")
            print(f"📅 Expiry: {manager.expiry}")
            
            # Validate
            manager.validate_symbols()
            
            manager.close()
            print(f"✅ {instrument} on {exchange} - SUCCESS!")
            
        except Exception as e:
            print(f"❌ {instrument} on {exchange} - FAILED: {e}")
    
    print("\n" + "=" * 60)
    print("🏗️ TEST COMPLETE")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    test_solid_symbol_manager()
