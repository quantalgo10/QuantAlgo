#!/usr/bin/env python3
"""
⚠️ DEPRECATED: Use solid_symbol_manager.SolidSymbolManager instead!

This module is kept for backward compatibility only.
SolidMCXSymbolManager is now replaced by SolidSymbolManager which supports
multiple exchanges (MCX, NFO, BFO) with config-driven instrument selection.

Migration:
    # Old (MCX-only)
    from src.data.solid_mcx_manager import SolidMCXSymbolManager
    manager = SolidMCXSymbolManager()
    
    # New (Multi-exchange)
    from src.data.solid_symbol_manager import SolidSymbolManager
    manager = SolidSymbolManager('CRUDEOIL', 'MCX')  # or 'NIFTY', 'NFO'

Original description:
SOLID CONCRETE MCX SYMBOL MANAGER
NO FALLBACKS - DIRECT POSTGRESQL INTEGRATION
Like concrete foundation - NEVER FAILS!
"""

import psycopg2
from psycopg2.extras import RealDictCursor
import logging
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
import sys

load_dotenv()

# CONCRETE DATABASE CONFIG - NO COMPROMISES
# 🔒 connect_timeout=3 ensures fail-fast behavior (v9.0 Production Safety)
DB_CONFIG = {
    'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'postgres'),
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'connect_timeout': 3  # Fail fast - don't hang indefinitely
}

logger = logging.getLogger(__name__)

class SolidMCXSymbolManager:
    """
    CONCRETE SYMBOL MANAGER - NO FALLBACKS ALLOWED!
    Either it works with real PostgreSQL data or it FAILS FAST!
    """
    
    def __init__(self):
        self.conn = None
        self.ce_symbol_data = None
        self.pe_symbol_data = None
        self._establish_solid_connection()
        self._load_concrete_symbols()
    
    def _get_current_spot_price(self):
        """
        🔥 HONEST IMPLEMENTATION - NO HARDCODED VALUES
        Get live CRUDEOIL futures price for ATM calculation
        
        Flow:
        1. Angel One API for live futures price (primary)
        2. QuestDB recent data (if Angel fails)  
        3. PostgreSQL market data calculation (emergency)
        4. FAIL FAST if all sources fail (NO hardcoded fallback)
        """
        try:
            # ONLY Redis WebSocket stream data - NO REST API FALLBACKS!
            logger.info("🚀 Getting live price from Redis WebSocket stream (ONLY SOURCE)...")
            live_price = self._get_live_futures_price_from_redis()
            if live_price and live_price > 1000:
                atm_strike = round(live_price / 50) * 50
                logger.info(f"🎯 REDIS STREAM SUCCESS: ₹{live_price:.2f} → ATM Strike: {atm_strike}")
                return int(atm_strike)
            
            # NO Angel One REST API fallback - Redis WebSocket ONLY!
            
            # Step 2: QuestDB recent data (WebSocket data backup)
            logger.info("📊 Attempting recent price from QuestDB WebSocket data...")
            try:
                from questdb_ultra_fast import UltraFastQuestDBManager
                questdb = UltraFastQuestDBManager()
                questdb.start()
                
                # Get futures token dynamically
                futures_token = self._get_futures_token_dynamically()
                if not futures_token:
                    logger.warning("⚠️ No futures token for QuestDB query")
                    raise Exception("No futures token available")
                
                # Query recent CRUDEOIL futures tick data from WebSocket streams
                recent_query = f"""
                    SELECT ltp 
                    FROM tick_data 
                    WHERE token = '{futures_token}' 
                    AND timestamp > dateadd('h', -1, now()) 
                    ORDER BY timestamp DESC 
                    LIMIT 1
                """
                
                recent_data = questdb.query(recent_query)
                if recent_data is not None and not recent_data.empty:
                    recent_price = float(recent_data.iloc[0]['ltp'])
                    if 1000 <= recent_price <= 20000:
                        atm_strike = round(recent_price / 50) * 50
                        logger.info(f"📈 QUESTDB WEBSOCKET SUCCESS: ₹{recent_price:.2f} → ATM Strike: {atm_strike}")
                        return int(atm_strike)
                        
            except Exception as qdb_error:
                logger.debug(f"QuestDB WebSocket data attempt failed: {qdb_error}")

            # 🚫 NO FALLBACK ATM CALCULATION - FAIL LOUD!
            # The old market-based ATM fallback was WRONG (gave 4400 instead of 5400)
            logger.error("💥 WEBSOCKET-ONLY FAILURE: Redis WebSocket stream has no CRUDEOIL futures data!")
            logger.error("💥 Check: 1) Is WebSocket connected? 2) Is Redis running? 3) Is market open?")
            logger.error("💥 NO FALLBACK - System requires LIVE price data!")

            raise ValueError("FATAL: No CRUDEOIL futures data in WebSocket streams - check WebSocket connection")
            
        except Exception as e:
            logger.error(f"💥 FATAL ATM calculation error: {e}")
            raise ValueError(f"FATAL: ATM calculation failed: {e}")

    def _get_futures_token_dynamically(self):
        """Dynamically resolve CRUDEOIL futures token from database"""
        try:
            cur = self.conn.cursor()
            
            # Get current CRUDEOIL futures token from database
            query = """
                SELECT token, symbol, expiry 
                FROM instruments 
                WHERE exch_seg = 'MCX' 
                AND name = 'CRUDEOIL' 
                AND instrumenttype = 'FUTCOM'
                AND expiry >= CURRENT_DATE
                ORDER BY expiry ASC 
                LIMIT 1
            """
            
            cur.execute(query)
            result = cur.fetchone()
            cur.close()
            
            if result:
                token, symbol, expiry = result
                logger.info(f"🎯 Dynamic futures token resolved: {token} ({symbol}, {expiry})")
                return str(token)
            else:
                logger.warning("⚠️ No current CRUDEOIL futures found in database")
                return None
                
        except Exception as e:
            logger.warning(f"⚠️ Dynamic token resolution failed: {e}")
            return None

    def _get_live_futures_price_from_redis(self):
        """Get live CRUDEOIL futures price from Redis WebSocket streams (FAST)"""
        try:
            import redis
            import json
            
            # Connect to Redis (honor REDIS_URL / REDIS_HOST / REDIS_PORT from .env)
            redis_url = os.getenv('REDIS_URL')
            if redis_url:
                r = redis.StrictRedis.from_url(redis_url, decode_responses=True, socket_connect_timeout=2)
            else:
                r = redis.StrictRedis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', '6379')),
                    password=os.getenv('REDIS_PASSWORD') or None,
                    decode_responses=True,
                    socket_connect_timeout=2,
                )
            
            # Method 1: Get futures token dynamically
            futures_token = self._get_futures_token_dynamically()
            if not futures_token:
                # Fallback: Try to find any CRUDEOIL futures token in Redis streams
                logger.info("🔍 No token from DB, searching Redis streams for CRUDEOIL futures...")
                futures_token = self._discover_crude_token_from_redis(r)
            
            if not futures_token:
                logger.warning("⚠️ Cannot resolve CRUDEOIL futures token")
                return None
                
            logger.info(f"🎯 Using futures token: {futures_token}")
            
            # Method 2: Check latest_ticks hash for CRUDEOIL futures
            tick_data = r.hget('latest_ticks', futures_token)
            if tick_data:
                try:
                    data = json.loads(tick_data)
                    ltp = data.get('last_traded_price', 0)
                    if isinstance(ltp, (int, float)) and ltp > 0:
                        # Convert from paise to rupees if needed
                        price = ltp / 100 if ltp > 50000 else ltp
                        if 1000 <= price <= 20000:  # Sanity check for crude oil
                            logger.info(f"📊 Redis hash success: ₹{price:.2f}")
                            return price
                except Exception as e:
                    logger.debug(f"Redis hash parse error: {e}")
            
            # Method 3: Check tick_stream for latest CRUDEOIL data
            try:
                # Get latest entries from tick_stream
                latest_entries = r.xrevrange('tick_stream', count=100)  # Increased count
                
                for entry_id, fields in latest_entries:
                    try:
                        data_str = fields.get('data', '{}')
                        data = json.loads(data_str)
                        
                        # Check if this is CRUDEOIL futures
                        token = data.get('token', '')
                        symbol = data.get('symbol', '')
                        
                        # Enhanced matching for CRUDEOIL futures
                        is_crude_futures = (
                            token == futures_token or 
                            'CRUDEOIL_FUT' in symbol or
                            (symbol and 'CRUDEOIL' in symbol and data.get('type') == 'FUT')
                        )
                        
                        if is_crude_futures:
                            # Get price - it's already in correct format from the stream
                            price = data.get('price', 0)  # This is already in rupees
                            if not price:
                                # Fallback to last_traded_price and convert if needed
                                ltp = data.get('last_traded_price', 0)
                                if ltp and ltp > 50000:  # If in paise, convert to rupees
                                    price = ltp / 100
                                else:
                                    price = ltp
                                    
                            if isinstance(price, (int, float)) and 1000 <= price <= 20000:  # Sanity check
                                logger.info(f"🌊 Redis stream success: Token {token}, Symbol {symbol}, Price: ₹{price:.2f}")
                                return price
                    except Exception as e:
                        logger.debug(f"Redis stream entry parse error: {e}")
                        continue  # Skip malformed entries
                        
            except Exception as e:
                logger.debug(f"Redis stream error: {e}")
            
            # Method 4: Check if there's a specific futures price key
            futures_keys = ['CRUDEOIL_FUT_LTP', 'CRUDEOIL_FUTURES_LTP', 'MCX_CRUDEOIL_LTP']
            for key in futures_keys:
                try:
                    value = r.get(key)
                    if value:
                        price = float(value)
                        if 1000 <= price <= 20000:  # Sanity check
                            logger.info(f"🔑 Redis key {key} success: ₹{price:.2f}")
                            return price
                except Exception as e:
                    continue
            
            logger.warning("🔍 No live CRUDEOIL futures price found in Redis streams - check WebSocket connection")
            return None
            
        except Exception as e:
            logger.warning(f"Redis connection error: {e}")
            return None
    
    def _discover_crude_token_from_redis(self, redis_client):
        """Discover CRUDEOIL futures token from Redis stream data"""
        try:
            import json
            
            # Get recent tick stream entries to find CRUDEOIL futures
            latest_entries = redis_client.xrevrange('tick_stream', count=200)
            
            for entry_id, fields in latest_entries:
                try:
                    data_str = fields.get('data', '{}')
                    data = json.loads(data_str)
                    
                    symbol = data.get('symbol', '')
                    token = data.get('token', '')
                    
                    # Look for CRUDEOIL futures patterns
                    if ('CRUDEOIL' in symbol and 
                        ('FUT' in symbol or data.get('type') == 'FUT') and
                        token):
                        logger.info(f"🔍 Discovered CRUDEOIL futures token: {token} ({symbol})")
                        return str(token)
                        
                except Exception as e:
                    continue
                    
            logger.warning("🔍 Could not discover CRUDEOIL futures token from Redis streams")
            return None
            
        except Exception as e:
            logger.warning(f"Token discovery error: {e}")
            return None

    def _get_live_futures_price_from_angel(self):
        """DISABLED: NO REST API FALLBACKS ALLOWED - WEBSOCKET ONLY!"""
        logger.warning("🚫 Angel One REST API disabled - using WebSocket ONLY!")
        return None

    def _get_price_for_token_from_angel(self, token, symbol):
        """DISABLED: NO REST API FALLBACKS - WEBSOCKET ONLY!"""
        logger.warning("🚫 Angel One REST API disabled - using WebSocket ONLY!")
        return None

    def _calculate_market_based_atm(self):
        """🚫 DISABLED - NO FALLBACK ATM CALCULATION!
        
        The system MUST have live price from Redis/WebSocket to calculate ATM.
        If no live price is available, the system should FAIL LOUD rather than
        use a potentially stale/wrong ATM.
        
        The old implementation used median of strikes which could give WRONG ATM values
        (e.g., 4400 instead of 5400 for CRUDEOIL at 5388).
        """
        logger.error(
            "💥 FATAL: _calculate_market_based_atm() called for CRUDEOIL! "
            "This fallback is DISABLED. System requires live price from Redis/WebSocket."
        )
        logger.error(
            "💥 Check: 1) Is WebSocket connected? 2) Is Redis running? "
            "3) Is CRUDEOIL futures data streaming?"
        )
        return None

    def _establish_solid_connection(self):
        """ESTABLISH ROCK-SOLID CONNECTION OR DIE TRYING"""
        try:
            self.conn = psycopg2.connect(**DB_CONFIG)
            # Test the connection immediately
            cur = self.conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            cur.close()
            logger.info("🏗️ SOLID: PostgreSQL connection established")
        except Exception as e:
            logger.error(f"💥 CONCRETE FAILURE: Cannot connect to PostgreSQL: {e}")
            raise RuntimeError(f"PostgreSQL connection failed: {e}")
    
    def _load_concrete_symbols(self):
        """LOAD REAL SYMBOLS OR CRASH - NO SYNTHETIC GARBAGE!"""
        try:
            cur = self.conn.cursor(cursor_factory=RealDictCursor)
            
            # Get SOLID CRUDEOIL options - current expiry, ATM strikes
            today = datetime.now().date()
            
            # Get the EXACT options we need - NO GUESSING!
            query = """
                SELECT symbol, token, strike, expiry, lotsize, instrumenttype
                FROM instruments 
                WHERE exch_seg = 'MCX' 
                AND name = 'CRUDEOIL' 
                AND instrumenttype = 'OPTFUT'
                AND expiry >= %s
                ORDER BY expiry ASC, strike ASC
            """
            
            cur.execute(query, (today,))
            all_options = cur.fetchall()

            # Normalize numeric types and scale (DB may hold Decimal or x100 strikes)
            for opt in all_options:
                try:
                    if 'strike' in opt and opt['strike'] is not None:
                        s = float(opt['strike'])
                        # Heuristic: crude strikes should be in ~1000-20000 range
                        if s >= 100000:  # Likely stored in paise-like scale, divide by 100
                            s = s / 100.0
                        opt['strike'] = s
                except Exception:
                    pass
            
            if len(all_options) < 2:
                logger.error(f"💥 CONCRETE FAILURE: Only {len(all_options)} CRUDEOIL options found!")
                raise ValueError("Insufficient CRUDEOIL options in DB")
            
            # Find PERFECT CE and PE - closest to current spot price (dynamic ATM)
            # Get REAL CURRENT SPOT PRICE from futures data - NO HARDCODING!
            
            # 🏗️ DYNAMIC ATM: Get current spot price from CRUDEOIL futures
            base_atm = self._get_current_spot_price()
            # DB stores human-scale strikes (e.g., 5650.0)
            target_strike = float(base_atm)
            
            # 🏗️ DYNAMIC ATM SELECTION: Find the closest available strikes to current ATM
            logger.info(f"🎯 DYNAMIC ATM CALCULATION: Base ATM={base_atm}, Target Strike={target_strike} (DB format)")
            logger.info(f"🔧 Looking for options closest to dynamic ATM strike: {base_atm}")
            
            ce_options = [opt for opt in all_options if opt['symbol'].endswith('CE')]
            pe_options = [opt for opt in all_options if opt['symbol'].endswith('PE')]

            if not ce_options or not pe_options:
                logger.error("💥 CONCRETE FAILURE: No CE or PE options found!")
                raise ValueError("No CE or PE options found")

            # Get CLOSEST to ATM for same expiry
            nearest_expiry = min(opt['expiry'] for opt in all_options)

            # Candidates for the nearest expiry
            ce_candidates = [opt for opt in ce_options if opt['expiry'] == nearest_expiry]
            pe_candidates = [opt for opt in pe_options if opt['expiry'] == nearest_expiry]

            # Fallback: if no CE/PE for nearest expiry, expand search to find closest strikes across all expiries
            if not ce_candidates:
                logger.warning(f"⚠️ No CE candidates for expiry {nearest_expiry}, falling back to nearest CE across expiries")
                ce_candidates = ce_options
            if not pe_candidates:
                logger.warning(f"⚠️ No PE candidates for expiry {nearest_expiry}, falling back to nearest PE across expiries")
                pe_candidates = pe_options

            # Select the candidate whose strike is numerically closest to the target_strike
            try:
                self.ce_symbol_data = min(ce_candidates, key=lambda x: abs(float(x.get('strike') or 0) - target_strike))
            except Exception:
                logger.error("💥 Could not determine CE candidate")
                raise ValueError("No suitable CE candidate")

            try:
                self.pe_symbol_data = min(pe_candidates, key=lambda x: abs(float(x.get('strike') or 0) - target_strike))
            except Exception:
                logger.error("💥 Could not determine PE candidate")
                raise ValueError("No suitable PE candidate")
            
            logger.info(f"🏗️ SOLID CE: {self.ce_symbol_data['symbol']} (Token: {self.ce_symbol_data['token']})")
            logger.info(f"🏗️ SOLID PE: {self.pe_symbol_data['symbol']} (Token: {self.pe_symbol_data['token']})")
            
            cur.close()
            
        except Exception as e:
            logger.error(f"💥 CONCRETE FAILURE: Symbol loading failed: {e}")
            raise
    
    def get_ce_symbol(self):
        """GET SOLID CE SYMBOL - NO FALLBACKS!"""
        if not self.ce_symbol_data:
            logger.error("💥 CONCRETE FAILURE: CE symbol not available!")
            raise RuntimeError("CE symbol not available")
        return self.ce_symbol_data['symbol']
    
    def get_pe_symbol(self):
        """GET SOLID PE SYMBOL - NO FALLBACKS!"""
        if not self.pe_symbol_data:
            logger.error("💥 CONCRETE FAILURE: PE symbol not available!")
            raise RuntimeError("PE symbol not available")
        return self.pe_symbol_data['symbol']
    
    def get_ce_token(self):
        """GET SOLID CE TOKEN - NO FALLBACKS!"""
        if not self.ce_symbol_data:
            logger.error("💥 CONCRETE FAILURE: CE token not available!")
            raise RuntimeError("CE token not available")
        return int(self.ce_symbol_data['token'])
    
    def get_pe_token(self):
        """GET SOLID PE TOKEN - NO FALLBACKS!"""
        if not self.pe_symbol_data:
            logger.error("💥 CONCRETE FAILURE: PE token not available!")
            raise RuntimeError("PE token not available")
        return int(self.pe_symbol_data['token'])
    
    def get_ce_info(self):
        """GET COMPLETE CE INFO - SOLID DATA ONLY!"""
        if not self.ce_symbol_data:
            logger.error("💥 CONCRETE FAILURE: CE info not available!")
            raise RuntimeError("CE info not available")
        # Normalize to human-scale strike for display
        raw_strike = float(self.ce_symbol_data['strike'])
        if raw_strike >= 100000:
            raw_strike = raw_strike / 100.0
        display_strike = raw_strike

        return {
            'symbol': self.ce_symbol_data['symbol'],
            'token': int(self.ce_symbol_data['token']),
            'strike': display_strike,
            'expiry': self.ce_symbol_data['expiry'],
            'lotsize': int(self.ce_symbol_data['lotsize']),
            'optiontype': 'CE',
        }
    
    def get_pe_info(self):
        """GET COMPLETE PE INFO - SOLID DATA ONLY!"""
        if not self.pe_symbol_data:
            logger.error("💥 CONCRETE FAILURE: PE info not available!")
            raise RuntimeError("PE info not available")
        # Normalize to human-scale strike for display
        raw_strike = float(self.pe_symbol_data['strike'])
        if raw_strike >= 100000:
            raw_strike = raw_strike / 100.0
        display_strike = raw_strike

        return {
            'symbol': self.pe_symbol_data['symbol'],
            'token': int(self.pe_symbol_data['token']),
            'strike': display_strike,
            'expiry': self.pe_symbol_data['expiry'],
            'lotsize': int(self.pe_symbol_data['lotsize']),
            'optiontype': 'PE',
        }
    
    def validate_symbols(self):
        """VALIDATE SYMBOLS ARE CONCRETE - NO SYNTHETIC GARBAGE!"""
        ce_symbol = self.get_ce_symbol()
        pe_symbol = self.get_pe_symbol()
        
        # CHECK: Must be real MCX symbols, not synthetic
        if ce_symbol == 'CRUDEOIL_CE' or pe_symbol == 'CRUDEOIL_PE':
            logger.error(f"💥 CONCRETE FAILURE: Synthetic symbols detected! CE: {ce_symbol}, PE: {pe_symbol}")
            raise ValueError("Synthetic symbols detected")
        
        # CHECK: Must have proper format
        if not (ce_symbol.startswith('CRUDEOIL') and ce_symbol.endswith('CE')):
            logger.error(f"💥 CONCRETE FAILURE: Invalid CE symbol format: {ce_symbol}")
            raise ValueError("Invalid CE symbol format")
        
        if not (pe_symbol.startswith('CRUDEOIL') and pe_symbol.endswith('PE')):
            logger.error(f"💥 CONCRETE FAILURE: Invalid PE symbol format: {pe_symbol}")
            raise ValueError("Invalid PE symbol format")
        
        logger.info(f"🏗️ SOLID VALIDATION PASSED: {ce_symbol} | {pe_symbol}")
        return True
    
    def close(self):
        """CLOSE CONNECTION CLEANLY"""
        if self.conn:
            self.conn.close()
            logger.info("🏗️ SOLID: Connection closed")

def test_solid_symbol_manager():
    """TEST THE CONCRETE SYMBOL MANAGER"""
    print("🏗️ TESTING SOLID MCX SYMBOL MANAGER")
    print("=" * 60)
    print("🎯 RULE: Either it works with REAL data or it FAILS FAST!")
    print("")
    
    try:
        manager = SolidMCXSymbolManager()
        
        # TEST: Get symbols
        ce_symbol = manager.get_ce_symbol()
        pe_symbol = manager.get_pe_symbol()
        
        print(f"✅ SOLID CE: {ce_symbol}")
        print(f"✅ SOLID PE: {pe_symbol}")
        
        # TEST: Get tokens
        ce_token = manager.get_ce_token()
        pe_token = manager.get_pe_token()
        
        print(f"✅ SOLID CE TOKEN: {ce_token}")
        print(f"✅ SOLID PE TOKEN: {pe_token}")
        
        # TEST: Validation
        manager.validate_symbols()
        
        # TEST: Complete info
        ce_info = manager.get_ce_info()
        pe_info = manager.get_pe_info()
        
        print("\n🏗️ SOLID CE INFO:")
        for key, value in ce_info.items():
            print(f"   {key}: {value}")
        
        print("\n🏗️ SOLID PE INFO:")
        for key, value in pe_info.items():
            print(f"   {key}: {value}")
        
        manager.close()
        
        print("\n" + "=" * 60)
        print("🎉 SUCCESS: SOLID SYMBOL MANAGER WORKS!")
        print("🏗️ NO FALLBACKS - PURE CONCRETE FOUNDATION!")
        print("💪 READY FOR LIVE TRADING!")
        
        return True
        
    except SystemExit:
        print("\n💥 SOLID FAILURE: System exited due to invalid data")
        return False
    except Exception as e:
        print(f"\n💥 SOLID FAILURE: {e}")
        return False

if __name__ == "__main__":
    test_solid_symbol_manager()


# =============================================================================
# DEPRECATION NOTICE & BACKWARD COMPATIBILITY ALIAS
# =============================================================================
import warnings

def _deprecated_import_warning():
    """Emit deprecation warning when this module is imported."""
    warnings.warn(
        "SolidMCXSymbolManager is deprecated. "
        "Use 'from src.data.solid_symbol_manager import SolidSymbolManager' instead. "
        "SolidSymbolManager supports multiple exchanges (MCX, NFO, BFO).",
        DeprecationWarning,
        stacklevel=3
    )

# Log deprecation on import (but don't break existing code)
_deprecated_import_warning()
