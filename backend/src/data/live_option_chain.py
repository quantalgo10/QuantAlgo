#!/usr/bin/env python3
"""
🔥 UNIFIED LIVE OPTION CHAIN BUILDER
=====================================

Builds option chain from:
1. PostgreSQL → Get ALL option tokens for an instrument
2. Redis → Get live tick data (LTP, OI, Volume)
3. option_chain_greeks.py → Calculate IV and Greeks

NO mcxlib dependency! Works for MCX, NSE, BSE - any exchange.

Usage:
    from src.data.live_option_chain import LiveOptionChainBuilder
    
    builder = LiveOptionChainBuilder('NIFTY', 'NSE')
    chain = builder.build_chain(underlying_price=24500, num_strikes=10)
"""

import json
import logging
import os
import redis
import time
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd
from dotenv import load_dotenv

from src.data.instrument_db_helper_final import (
    get_db_connection,
    get_latest_snapshot_date,
    get_sqlalchemy_engine
)

load_dotenv()
logger = logging.getLogger(__name__)


class LiveOptionChainBuilder:
    """
    Build live option chain for ANY instrument using:
    - PostgreSQL for tokens
    - Redis for live ticks
    - Local Greeks calculation
    """
    
    # Instrument configurations
    # NOTE: strike_divisor=1 because DB already stores normalized strikes (5650, not 565000)
    INSTRUMENT_CONFIG = {
        # MCX Commodities - strikes already normalized in DB
        'CRUDEOIL': {'exchange': 'MCX', 'atm_interval': 50, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        'CRUDEOILM': {'exchange': 'MCX', 'atm_interval': 50, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        'NATURALGAS': {'exchange': 'MCX', 'atm_interval': 5, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        'GOLD': {'exchange': 'MCX', 'atm_interval': 100, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        'SILVER': {'exchange': 'MCX', 'atm_interval': 500, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        'COPPER': {'exchange': 'MCX', 'atm_interval': 5, 'options_type': 'OPTFUT', 'price_divisor': 100, 'strike_divisor': 1},
        
        # NSE Indices — Redis latest_ticks stores last_traded_price as rupees×100
        'NIFTY': {'exchange': 'NFO', 'atm_interval': 50, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
        'BANKNIFTY': {'exchange': 'NFO', 'atm_interval': 100, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
        'FINNIFTY': {'exchange': 'NFO', 'atm_interval': 50, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
        'MIDCPNIFTY': {'exchange': 'NFO', 'atm_interval': 25, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
        
        # BSE Indices — same Redis ×100 LTP convention
        'SENSEX': {'exchange': 'BFO', 'atm_interval': 100, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
        'BANKEX': {'exchange': 'BFO', 'atm_interval': 100, 'options_type': 'OPTIDX', 'price_divisor': 100, 'strike_divisor': 1},
    }
    
    def __init__(self, instrument: str, exchange: str = None):
        """
        Initialize builder for an instrument.
        
        Args:
            instrument: Symbol name (e.g., 'NIFTY', 'CRUDEOIL')
            exchange: Exchange code (optional, auto-detected from config)
        """
        self.instrument = instrument.upper()
        
        # Get config or use defaults
        config = self.INSTRUMENT_CONFIG.get(self.instrument, {})
        self.exchange = exchange or config.get('exchange', 'NFO')
        self.atm_interval = config.get('atm_interval', 50)
        self.options_type = config.get('options_type', 'OPTIDX')
        self.price_divisor = config.get('price_divisor', 100)
        self.strike_divisor = config.get('strike_divisor', 100)
        
        # Redis connection
        self.redis_client = None
        self._init_redis()
        
        # Greeks engine
        self.greeks_engine = None
        self._init_greeks_engine()
        
        logger.info(f"📊 LiveOptionChainBuilder initialized for {self.instrument} on {self.exchange}")
    
    def _init_redis(self):
        """Initialize Redis connection"""
        try:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            self.redis_client = redis.Redis.from_url(redis_url, decode_responses=True)
            self.redis_client.ping()
            logger.debug("✅ Redis connected")
        except Exception as e:
            logger.warning(f"⚠️ Redis not available: {e}")
            self.redis_client = None
    
    def _init_greeks_engine(self):
        """Initialize Greeks calculation engine"""
        try:
            from src.utils.option_chain_greeks import GreeksEngine
            self.greeks_engine = GreeksEngine()
            logger.debug("✅ Greeks engine initialized")
        except Exception as e:
            logger.warning(f"⚠️ Greeks engine not available: {e}")
            self.greeks_engine = None
    
    def get_option_tokens_from_db(self, expiry: str = None, num_strikes: int = 20) -> pd.DataFrame:
        """
        Get all option tokens for the instrument from PostgreSQL.
        
        Args:
            expiry: Specific expiry date (YYYY-MM-DD) or None for nearest
            num_strikes: Number of strikes around ATM to fetch
        
        Returns:
            DataFrame with columns: token, symbol, strike, option_type, expiry, lotsize
        """
        try:
            snapshot_date = get_latest_snapshot_date()
            engine = get_sqlalchemy_engine()
            
            # Build query based on instrument type
            if self.options_type == 'OPTIDX':
                # NSE/BSE Index options
                query = f"""
                    SELECT token, symbol, name, strike, expiry, lotsize, instrumenttype
                    FROM instruments 
                    WHERE updated_date = %(snapshot_date)s 
                      AND exch_seg = %(exchange)s
                      AND instrumenttype = %(options_type)s
                      AND name = %(instrument)s
                    ORDER BY expiry, strike
                """
            else:
                # MCX Futures options (OPTFUT)
                query = f"""
                    SELECT token, symbol, name, strike, expiry, lotsize, instrumenttype
                    FROM instruments 
                    WHERE updated_date = %(snapshot_date)s 
                      AND exch_seg = %(exchange)s
                      AND instrumenttype = %(options_type)s
                      AND name = %(instrument)s
                    ORDER BY expiry, strike
                """
            
            params = {
                'snapshot_date': snapshot_date,
                'exchange': self.exchange,
                'options_type': self.options_type,
                'instrument': self.instrument
            }
            
            df = pd.read_sql_query(query, engine, params=params)
            
            if df.empty:
                logger.warning(f"⚠️ No options found for {self.instrument} on {self.exchange}")
                return pd.DataFrame()
            
            # Normalize strike prices (some are stored as paise × 100)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            if df['strike'].max() > 100000:  # Likely in paise
                df['strike'] = df['strike'] / self.strike_divisor
            
            # Parse expiry dates
            df['expiry'] = pd.to_datetime(df['expiry'], errors='coerce')
            
            # Filter to nearest *future* expiry if not specified (skip expired contracts)
            if expiry:
                target_expiry = pd.to_datetime(expiry)
                df = df[df['expiry'].dt.normalize() == pd.Timestamp(target_expiry).normalize()]
            else:
                today = pd.Timestamp.now().normalize()
                future = df['expiry'].dropna()
                future = future[future.dt.normalize() >= today]
                nearest_expiry = future.min() if len(future) else df['expiry'].dropna().min()
                df = df[df['expiry'] == nearest_expiry]
            
            # Determine option type from symbol
            df['option_type'] = df['symbol'].apply(
                lambda s: 'CE' if str(s).endswith('CE') else ('PE' if str(s).endswith('PE') else None)
            )
            df = df[df['option_type'].notna()]
            
            # Convert token to string
            df['token'] = df['token'].astype(str)
            
            logger.info(f"📊 Found {len(df)} options for {self.instrument} (Expiry: {df['expiry'].iloc[0].date() if len(df) > 0 else 'N/A'})")
            
            return df
            
        except Exception as e:
            logger.error(f"❌ Error fetching option tokens: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return pd.DataFrame()
    
    def get_live_ticks_from_redis(self, tokens: List[str]) -> Dict[str, dict]:
        """
        Get live tick data from Redis for given tokens.
        
        Args:
            tokens: List of token strings
        
        Returns:
            Dict mapping token to tick data {ltp, oi, volume, ...}
        """
        if not self.redis_client:
            logger.warning("⚠️ Redis not available")
            return {}
        
        result = {}
        
        try:
            # Batch read from latest_ticks (written by WS tick buffer / OC path)
            token_keys = [str(t) for t in tokens]
            raw_vals = self.redis_client.hmget('latest_ticks', token_keys)
            for token_key, tick_data in zip(token_keys, raw_vals or []):
                if not tick_data:
                    continue
                try:
                    data = json.loads(tick_data)

                    # Redis writers store last_traded_price as rupees×100. Prefer
                    # already-scaled `price` when present; never skip ÷100 when
                    # config mistakenly had price_divisor=1 for NFO.
                    scale = self.price_divisor if self.price_divisor and self.price_divisor > 1 else 100
                    ltp = 0.0
                    try:
                        priced = data.get('price')
                        if priced is not None:
                            p = float(priced)
                            if 0 < p < 500_000:
                                ltp = p
                    except (TypeError, ValueError):
                        pass
                    if ltp <= 0:
                        try:
                            ltp_raw = float(data.get('last_traded_price', 0) or 0)
                        except (TypeError, ValueError):
                            ltp_raw = 0.0
                        if ltp_raw > 0:
                            ltp = ltp_raw / float(scale)

                    def _scaled_ohlc(key: str) -> float:
                        raw = data.get(key)
                        if raw in (None, 0, '0', ''):
                            return 0.0
                        try:
                            return float(raw) / float(scale)
                        except (TypeError, ValueError):
                            return 0.0

                    result[token_key] = {
                        'ltp': ltp,
                        'oi': data.get('open_interest', 0) or data.get('oi', 0) or 0,
                        'volume': data.get('volume_trade_for_the_day', 0) or data.get('volume', 0) or 0,
                        'open': _scaled_ohlc('open_price_of_the_day'),
                        'high': _scaled_ohlc('high_price_of_the_day'),
                        'low': _scaled_ohlc('low_price_of_the_day'),
                        'oi_change_pct': data.get('open_interest_change_percentage', 0),
                        'timestamp': data.get('exchange_timestamp', 0),
                    }
                except Exception as e:
                    logger.debug(f"No tick for token {token_key}: {e}")

            # Fallback: compact latest_ltp hash (FastTickProcessor) when JSON ticks missing
            missing = [t for t in token_keys if t not in result]
            if missing:
                try:
                    ltp_vals = self.redis_client.hmget('latest_ltp', missing)
                    for token_key, ltp_raw in zip(missing, ltp_vals or []):
                        if ltp_raw is None:
                            continue
                        try:
                            ltp = float(ltp_raw)
                        except (TypeError, ValueError):
                            continue
                        if ltp <= 0:
                            continue
                        # latest_ltp is already in rupees (FastTick.ltp)
                        result[token_key] = {
                            'ltp': ltp,
                            'oi': 0,
                            'volume': 0,
                            'open': 0,
                            'high': 0,
                            'low': 0,
                            'oi_change_pct': 0,
                            'timestamp': 0,
                        }
                except Exception as e:
                    logger.debug(f"latest_ltp fallback failed: {e}")

            logger.info(f"📊 Got live ticks for {len(result)}/{len(tokens)} tokens")
            return result
            
        except Exception as e:
            logger.error(f"❌ Error fetching Redis ticks: {e}")
            return {}
    
    def calculate_atm_strike(self, underlying_price: float) -> int:
        """Calculate ATM strike from underlying price"""
        return int(round(underlying_price / self.atm_interval) * self.atm_interval)
    
    def build_chain(
        self,
        underlying_price: float,
        num_strikes: int = 10,
        expiry: str = None
    ) -> dict:
        """
        Build complete option chain with live data and Greeks.
        
        Args:
            underlying_price: Current spot/futures price
            num_strikes: Number of strikes on each side of ATM
            expiry: Specific expiry or None for nearest
        
        Returns:
            Dict with:
            - rows: List of option chain rows
            - stats: PCR, support/resistance, trend
            - expiry: Expiry date
            - fut_ltp: Underlying price
            - ts: Timestamp
        """
        try:
            start_time = time.time()
            
            # 1. Calculate ATM
            atm_strike = self.calculate_atm_strike(underlying_price)
            logger.info(f"🎯 ATM Strike: {atm_strike} (from ₹{underlying_price:.2f})")
            
            # 2. Get all option tokens from DB
            options_df = self.get_option_tokens_from_db(expiry)
            
            if options_df.empty:
                return self._empty_chain_response("No options found in database")
            
            # 3. Filter strikes around ATM
            strike_range = num_strikes * self.atm_interval
            lower_strike = atm_strike - strike_range
            upper_strike = atm_strike + strike_range
            
            options_df = options_df[
                (options_df['strike'] >= lower_strike) &
                (options_df['strike'] <= upper_strike)
            ]
            
            if options_df.empty:
                return self._empty_chain_response("No options in strike range")
            
            # 4. Get live ticks from Redis
            all_tokens = options_df['token'].tolist()
            live_ticks = self.get_live_ticks_from_redis(all_tokens)
            
            # 5. Calculate time to expiry
            expiry_date = options_df['expiry'].iloc[0]
            now = datetime.now()
            T = max((expiry_date - now).total_seconds() / (365.25 * 24 * 3600), 0.001)
            
            # 6. Build chain rows with Greeks
            rows = []
            ce_oi_total = 0
            pe_oi_total = 0
            max_ce_oi = 0
            max_pe_oi = 0
            max_ce_oi_strike = atm_strike
            max_pe_oi_strike = atm_strike
            
            # Group by strike
            strikes = sorted(options_df['strike'].unique())
            
            for strike in strikes:
                strike_options = options_df[options_df['strike'] == strike]
                
                ce_row = strike_options[strike_options['option_type'] == 'CE']
                pe_row = strike_options[strike_options['option_type'] == 'PE']
                
                # CE data
                ce_token = str(ce_row['token'].iloc[0]) if len(ce_row) > 0 else None
                ce_tick = live_ticks.get(ce_token, {}) if ce_token else {}
                ce_ltp = ce_tick.get('ltp', 0)
                ce_oi = ce_tick.get('oi', 0)
                ce_vol = ce_tick.get('volume', 0)
                
                # PE data
                pe_token = str(pe_row['token'].iloc[0]) if len(pe_row) > 0 else None
                pe_tick = live_ticks.get(pe_token, {}) if pe_token else {}
                pe_ltp = pe_tick.get('ltp', 0)
                pe_oi = pe_tick.get('oi', 0)
                pe_vol = pe_tick.get('volume', 0)
                
                # Calculate Greeks
                ce_greeks = {}
                pe_greeks = {}
                
                if self.greeks_engine and underlying_price > 0:
                    if ce_ltp > 0:
                        ce_result = self.greeks_engine.calculate(
                            self.instrument, self.exchange,
                            underlying_price, strike, T, ce_ltp, 'CE'
                        )
                        if ce_result:
                            ce_greeks = ce_result
                    
                    if pe_ltp > 0:
                        pe_result = self.greeks_engine.calculate(
                            self.instrument, self.exchange,
                            underlying_price, strike, T, pe_ltp, 'PE'
                        )
                        if pe_result:
                            pe_greeks = pe_result
                
                # Track totals for PCR
                ce_oi_total += ce_oi
                pe_oi_total += pe_oi
                
                # Track max OI for support/resistance
                if ce_oi > max_ce_oi:
                    max_ce_oi = ce_oi
                    max_ce_oi_strike = strike
                if pe_oi > max_pe_oi:
                    max_pe_oi = pe_oi
                    max_pe_oi_strike = strike
                
                # Build row
                row = {
                    'Strike': int(strike),
                    
                    # CE side
                    'CE OI': ce_oi,
                    'CE Vol': ce_vol,
                    'CE LTP': round(ce_ltp, 2) if ce_ltp else 0,
                    'CE IV%': round(ce_greeks.get('iv', 0), 1) if ce_greeks else 'N/A',
                    'CE Δ': round(ce_greeks.get('delta', 0), 3) if ce_greeks else 'N/A',
                    # Keys must match the frontend column keys ('CE Γ', 'CE Vega', 'CE Θ');
                    # the unprefixed names left the CALLS Γ/Vega/Θ columns blank.
                    'CE Γ': round(ce_greeks.get('gamma', 0), 4) if ce_greeks else 'N/A',
                    'CE Vega': round(ce_greeks.get('vega', 0), 2) if ce_greeks else 'N/A',
                    'CE Θ': round(ce_greeks.get('theta', 0), 2) if ce_greeks else 'N/A',
                    
                    # PE side  
                    'PE Δ': round(pe_greeks.get('delta', 0), 3) if pe_greeks else 'N/A',
                    'PE Γ': round(pe_greeks.get('gamma', 0), 4) if pe_greeks else 'N/A',
                    'PE Vega': round(pe_greeks.get('vega', 0), 2) if pe_greeks else 'N/A',
                    'PE Θ': round(pe_greeks.get('theta', 0), 2) if pe_greeks else 'N/A',
                    'PE IV%': round(pe_greeks.get('iv', 0), 1) if pe_greeks else 'N/A',
                    'PE LTP': round(pe_ltp, 2) if pe_ltp else 0,
                    'PE Vol': pe_vol,
                    'PE OI': pe_oi,
                    
                    # Tokens for reference
                    '_ce_token': ce_token,
                    '_pe_token': pe_token,
                }
                
                rows.append(row)
            
            # 7. Calculate stats
            pcr = round(pe_oi_total / ce_oi_total, 2) if ce_oi_total > 0 else 0
            
            # ATM PCR
            atm_row = next((r for r in rows if r['Strike'] == atm_strike), None)
            atm_pcr = 0
            if atm_row:
                atm_ce_oi = atm_row.get('CE OI', 0)
                atm_pe_oi = atm_row.get('PE OI', 0)
                atm_pcr = round(atm_pe_oi / atm_ce_oi, 2) if atm_ce_oi > 0 else 0
            
            # Trend based on PCR
            if pcr > 1.2 and atm_pcr > 1.1:
                trend = 'BULLISH'
            elif pcr < 0.7 and atm_pcr < 0.8:
                trend = 'BEARISH'
            else:
                trend = 'NEUTRAL'
            
            stats = {
                'atm': atm_strike,
                'pcr': pcr,
                'atm_pcr': atm_pcr,
                'support': int(max_pe_oi_strike),      # Highest PE OI = Support
                'resistance': int(max_ce_oi_strike),   # Highest CE OI = Resistance
                'trend': trend,
                'ce_oi_total': ce_oi_total,
                'pe_oi_total': pe_oi_total,
            }
            
            elapsed = time.time() - start_time
            logger.info(f"✅ Built chain: {len(rows)} strikes, PCR={pcr:.2f}, Trend={trend} ({elapsed:.2f}s)")
            
            return {
                'expiry': expiry_date.strftime('%d%b%Y').upper() if expiry_date else 'N/A',
                'rows': rows,
                'stats': stats,
                'ts': int(time.time()),
                'fut_ltp': underlying_price,
                'instrument': self.instrument,
                'exchange': self.exchange,
                'ticks_available': len(live_ticks),
                'total_tokens': len(all_tokens),
            }
            
        except Exception as e:
            logger.error(f"❌ Error building chain: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return self._empty_chain_response(str(e))
    
    def _empty_chain_response(self, error: str) -> dict:
        """Return empty chain response"""
        return {
            'expiry': 'N/A',
            'rows': [],
            'stats': {'error': error},
            'ts': int(time.time()),
            'fut_ltp': 0,
            'instrument': self.instrument,
            'exchange': self.exchange,
        }
    
    def get_subscribed_tokens(self, num_strikes: int = 10, underlying_price: float = None) -> List[str]:
        """
        Get list of tokens to subscribe for live option chain.
        
        Useful for WebSocket subscription.
        """
        options_df = self.get_option_tokens_from_db()
        
        if options_df.empty:
            return []
        
        if underlying_price:
            atm_strike = self.calculate_atm_strike(underlying_price)
            strike_range = num_strikes * self.atm_interval
            lower = atm_strike - strike_range
            upper = atm_strike + strike_range
            options_df = options_df[
                (options_df['strike'] >= lower) &
                (options_df['strike'] <= upper)
            ]
        
        return options_df['token'].tolist()


# ============================================================================
# REDIS KEY UPDATER - Stores chain for frontend
# ============================================================================

def update_option_chain_in_redis(
    instrument: str,
    exchange: str,
    underlying_price: float,
    num_strikes: int = 10
) -> bool:
    """
    Build and store option chain in Redis for frontend.
    
    Call this periodically or on tick updates.
    
    Args:
        instrument: Symbol name
        exchange: Exchange code
        underlying_price: Current underlying price
        num_strikes: Number of strikes on each side
    
    Returns:
        True if successful
    """
    try:
        builder = LiveOptionChainBuilder(instrument, exchange)
        chain = builder.build_chain(underlying_price, num_strikes)
        
        if chain.get('rows'):
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            r = redis.Redis.from_url(redis_url, decode_responses=True)
            
            # Ensure instrument is always on the payload (fence for UI / relay)
            chain.setdefault('instrument', instrument.upper())
            chain.setdefault('exchange', exchange)
            
            # Store with dynamic key
            key = f"{instrument.lower()}:option_chain"
            payload = json.dumps(chain)
            r.set(key, payload, ex=120)  # 2 min TTL
            # Pub/sub so Socket relay can push MCX chains too (relay drops ≠ session)
            try:
                r.publish('option_chain_updates', payload)
            except Exception as pub_err:
                logger.debug(f"option_chain_updates publish skipped: {pub_err}")
            
            logger.info(f"✅ Stored {instrument} option chain in Redis ({len(chain['rows'])} rows)")
            return True
        else:
            logger.warning(f"⚠️ No rows to store for {instrument}")
            return False
            
    except Exception as e:
        logger.error(f"❌ Failed to update Redis: {e}")
        return False


# ============================================================================
# TEST
# ============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    
    print("🧪 TESTING LIVE OPTION CHAIN BUILDER")
    print("=" * 60)
    
    # Test CRUDEOIL (MCX)
    print("\n📊 Testing CRUDEOIL (MCX):")
    builder = LiveOptionChainBuilder('CRUDEOIL', 'MCX')
    chain = builder.build_chain(underlying_price=5350, num_strikes=5)
    print(f"   Rows: {len(chain.get('rows', []))}")
    print(f"   Stats: {chain.get('stats', {})}")
    
    # Test NIFTY (NFO)
    print("\n📊 Testing NIFTY (NFO):")
    builder = LiveOptionChainBuilder('NIFTY', 'NFO')
    chain = builder.build_chain(underlying_price=24500, num_strikes=5)
    print(f"   Rows: {len(chain.get('rows', []))}")
    print(f"   Stats: {chain.get('stats', {})}")
    
    print("\n✅ Test complete!")
