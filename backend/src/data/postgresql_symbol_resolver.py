#!/usr/bin/env python3
"""
PostgreSQL Symbol Resolver
Replace synthetic symbol fallbacks with real PostgreSQL lookups
"""

import psycopg2
from psycopg2.extras import RealDictCursor
import logging
import os
from dotenv import load_dotenv
from datetime import datetime, timedelta

load_dotenv()

DB_CONFIG = {
    'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'postgres'),
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432'),
    'connect_timeout': 3  # 🔒 Fail fast (v9.0)
}

logger = logging.getLogger(__name__)

class PostgreSQLSymbolResolver:
    """Smart symbol resolver using PostgreSQL database"""
    
    def __init__(self):
        self.conn = None
        self._connect()
    
    def _connect(self):
        """Establish PostgreSQL connection"""
        try:
            self.conn = psycopg2.connect(**DB_CONFIG)
            logger.info("✅ PostgreSQL Symbol Resolver connected")
        except Exception as e:
            logger.error(f"❌ PostgreSQL connection failed: {e}")
            self.conn = None
    
    def get_smart_crudeoil_symbols(self, current_price=None):
        """
        Get appropriate CRUDEOIL CE/PE symbols from PostgreSQL
        Returns real symbols instead of synthetic fallbacks
        """
        if not self.conn:
            logger.warning("❌ No PostgreSQL connection - cannot resolve symbols")
            return None, None
        
        try:
            cur = self.conn.cursor(cursor_factory=RealDictCursor)
            
            # Get current or near-expiry CRUDEOIL options
            # Priority: Current month, then next month
            today = datetime.now().date()
            next_month = today + timedelta(days=30)
            
            query = """
                SELECT symbol, token, strike, expiry, instrumenttype
                FROM instruments 
                WHERE exch_seg = 'MCX' 
                AND name = 'CRUDEOIL' 
                AND instrumenttype = 'OPTFUT'
                AND expiry >= %s
                AND expiry <= %s
                ORDER BY expiry ASC, ABS(strike - %s) ASC
                LIMIT 20
            """
            
            # Use current price or default ATM strike
            atm_strike = current_price if current_price else 6100
            atm_strike_scaled = atm_strike * 100  # Convert to strike format (610000)
            
            cur.execute(query, (today, next_month, atm_strike_scaled))
            options = cur.fetchall()
            
            if not options:
                logger.warning("❌ No CRUDEOIL options found in PostgreSQL")
                return None, None
            
            # Find best CE and PE
            ce_option = None
            pe_option = None
            
            for option in options:
                if option['symbol'].endswith('CE') and not ce_option:
                    ce_option = option
                elif option['symbol'].endswith('PE') and not pe_option:
                    pe_option = option
                
                if ce_option and pe_option:
                    break
            
            logger.info(f"✅ PostgreSQL resolved symbols:")
            if ce_option:
                logger.info(f"   CE: {ce_option['symbol']} (Token: {ce_option['token']}, Strike: {ce_option['strike']})")
            if pe_option:
                logger.info(f"   PE: {pe_option['symbol']} (Token: {pe_option['token']}, Strike: {pe_option['strike']})")
            
            cur.close()
            return ce_option, pe_option
            
        except Exception as e:
            logger.error(f"❌ PostgreSQL symbol resolution failed: {e}")
            return None, None
    
    def get_symbol_by_token(self, token):
        """Get symbol details by token from PostgreSQL"""
        if not self.conn:
            return None
        
        try:
            cur = self.conn.cursor(cursor_factory=RealDictCursor)
            
            query = """
                SELECT symbol, token, strike, expiry, lotsize, instrumenttype
                FROM instruments 
                WHERE token = %s
                AND exch_seg = 'MCX'
                AND name = 'CRUDEOIL'
            """
            
            cur.execute(query, (token,))
            result = cur.fetchone()
            cur.close()
            
            if result:
                logger.info(f"✅ Token {token} resolved to: {result['symbol']}")
                return dict(result)
            else:
                logger.warning(f"❌ Token {token} not found in PostgreSQL")
                return None
                
        except Exception as e:
            logger.error(f"❌ Token lookup failed: {e}")
            return None
    
    def close(self):
        """Close PostgreSQL connection"""
        if self.conn:
            self.conn.close()
            logger.info("PostgreSQL Symbol Resolver disconnected")

def test_symbol_resolver():
    """Test the PostgreSQL symbol resolver"""
    resolver = PostgreSQLSymbolResolver()
    
    print("🔍 Testing PostgreSQL Symbol Resolver")
    print("=" * 50)
    
    # Test smart symbol resolution
    ce_option, pe_option = resolver.get_smart_crudeoil_symbols(current_price=6100)
    
    if ce_option and pe_option:
        print("✅ SUCCESS: Real symbols found in PostgreSQL!")
        print(f"   CE: {ce_option['symbol']} (Token: {ce_option['token']})")
        print(f"   PE: {pe_option['symbol']} (Token: {pe_option['token']})")
        print(f"   ✅ NO MORE SYNTHETIC SYMBOLS NEEDED!")
    else:
        print("❌ FAILED: Could not resolve symbols from PostgreSQL")
    
    # Test token lookup
    if ce_option:
        token_test = resolver.get_symbol_by_token(ce_option['token'])
        if token_test:
            print(f"✅ Token lookup works: {token_test['symbol']}")
    
    resolver.close()
    return ce_option, pe_option

if __name__ == "__main__":
    test_symbol_resolver()
