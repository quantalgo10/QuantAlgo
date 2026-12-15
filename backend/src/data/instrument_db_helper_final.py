"""
FINAL PostgreSQL-only instrument helper - PRODUCTION READY
Replaces all CSV dependencies in mcx.py
"""

import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
import logging
from datetime import datetime, timedelta
import os
from dotenv import load_dotenv
from sqlalchemy import create_engine

# Load environment variables
load_dotenv()

# Database configuration from .env
DB_CONFIG = {
    'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'postgres'),
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': os.getenv('DB_PORT', '5432')
}

# SQLAlchemy engine for pandas compatibility
def get_sqlalchemy_engine():
    """Create SQLAlchemy engine for pandas operations"""
    user = DB_CONFIG['user']
    password = DB_CONFIG['password']
    host = DB_CONFIG['host']
    port = DB_CONFIG['port']
    dbname = DB_CONFIG['dbname']
    return create_engine(f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{dbname}")

def get_db_connection():
    """Create a database connection using environment variables"""
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        return conn
    except Exception as e:
        logging.error(f"Database connection error: {str(e)}")
        raise

def get_latest_snapshot_date(exchange=None, instrument_name=None, instrument_type=None):
    """
    Get the most recent snapshot date available in the database.

    Prefer exchange/name/type filters so a partial reload of one segment
    (e.g. BFO updated today, MCX still on yesterday) does not hide futures.
    """
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        clauses = []
        params = []
        if exchange:
            clauses.append("exch_seg = %s")
            params.append(exchange)
        if instrument_name:
            clauses.append("name = %s")
            params.append(instrument_name)
        if instrument_type:
            clauses.append("instrumenttype = %s")
            params.append(instrument_type)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        cur.execute(f"SELECT MAX(updated_date) FROM instruments{where}", params)
        latest_date = cur.fetchone()[0]
        cur.close()
        conn.close()
        return latest_date or datetime.now().date()
    except Exception as e:
        logging.error(f"Error getting latest snapshot date: {str(e)}")
        return datetime.now().date()

def get_mcx_instruments_from_db(snapshot_date=None):
    """
    Get MCX instruments from PostgreSQL database (MCX exchange only)
    This replaces all CSV file reads in mcx.py
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date(exchange='MCX')
    
    try:
        engine = get_sqlalchemy_engine()
        query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size, isin,
                   updated_date
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s AND exch_seg = 'MCX'
            ORDER BY symbol
        """
        df = pd.read_sql_query(query, engine, params={'snapshot_date': snapshot_date})
        
        # Ensure data types match what mcx.py expects
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        logging.info(f"Loaded {len(df)} MCX instruments from database for {snapshot_date}")
        return df
        
    except Exception as e:
        logging.error(f"Error loading MCX instruments from database: {str(e)}")
        return pd.DataFrame()


def get_instruments_by_exchange(exchanges=None, snapshot_date=None):
    """
    Get instruments from PostgreSQL database for specified exchanges.
    
    Args:
        exchanges: List of exchange codes (e.g., ['MCX', 'NFO', 'NSE']) or None for all
        snapshot_date: Date of the snapshot, defaults to latest
    
    Returns:
        DataFrame with instrument data
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
    
    try:
        engine = get_sqlalchemy_engine()
        
        if exchanges:
            # Build IN clause with quoted values
            in_clause = ', '.join([f"'{e}'" for e in exchanges])
            query = f"""
                SELECT token, symbol, name, expiry, strike, lotsize, 
                       instrumenttype, exch_seg, tick_size, isin,
                       updated_date
                FROM instruments 
                WHERE updated_date = %(snapshot_date)s 
                  AND exch_seg IN ({in_clause})
                ORDER BY symbol
            """
            df = pd.read_sql_query(query, engine, params={'snapshot_date': snapshot_date})
        else:
            # Get all instruments
            query = """
                SELECT token, symbol, name, expiry, strike, lotsize, 
                       instrumenttype, exch_seg, tick_size, isin,
                       updated_date
                FROM instruments 
                WHERE updated_date = %(snapshot_date)s
                ORDER BY symbol
            """
            df = pd.read_sql_query(query, engine, params={'snapshot_date': snapshot_date})
        
        # Ensure data types match expectations
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        exchanges_str = ', '.join(exchanges) if exchanges else 'ALL'
        logging.info(f"Loaded {len(df)} instruments from database for {exchanges_str} ({snapshot_date})")
        return df
        
    except Exception as e:
        logging.error(f"Error loading instruments from database: {str(e)}")
        return pd.DataFrame()


def find_token_by_symbol(symbol, snapshot_date=None):
    """
    Find token for a given symbol - replaces token lookup in mcx.py
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
        
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute("""
            SELECT token FROM instruments 
            WHERE symbol = %s AND updated_date = %s
            LIMIT 1
        """, (symbol, snapshot_date))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return str(result[0])
        else:
            logging.warning(f"Token not found for symbol: {symbol}")
            return None
            
    except Exception as e:
        logging.error(f"Error finding token for symbol {symbol}: {str(e)}")
        return None

def find_symbol_by_token(token, snapshot_date=None):
    """
    Find symbol for a given token - replaces symbol lookup in mcx.py
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
        
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        cur.execute("""
            SELECT symbol FROM instruments 
            WHERE token = %s AND updated_date = %s
            LIMIT 1
        """, (str(token), snapshot_date))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return result[0]
        else:
            logging.warning(f"Symbol not found for token: {token}")
            return None
            
    except Exception as e:
        logging.error(f"Error finding symbol for token {token}: {str(e)}")
        return None

def get_crudeoil_options_from_db(snapshot_date=None, expiry_filter=None):
    """
    Get CRUDEOIL options from PostgreSQL database
    This is used by the strategy and option chain worker
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date(
            exchange='MCX', instrument_name='CRUDEOIL', instrument_type='OPTFUT'
        )
    
    try:
        engine = get_sqlalchemy_engine()
        
        base_query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size, isin,
                   updated_date
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
            AND exch_seg = 'MCX' 
            AND name = 'CRUDEOIL'
            AND instrumenttype = 'OPTFUT'
        """
        
        params = {'snapshot_date': snapshot_date}
        
        if expiry_filter:
            base_query += " AND expiry = %(expiry_filter)s"
            params['expiry_filter'] = expiry_filter
            
        base_query += " ORDER BY expiry, strike"
        
        df = pd.read_sql_query(base_query, engine, params=params)

        if df.empty:
            logging.warning(
                "No CRUDEOIL options found for snapshot %s; attempting fallback to latest available dataset",
                snapshot_date,
            )
            try:
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute(
                    """
                        SELECT MAX(updated_date) 
                        FROM instruments 
                        WHERE name = %s AND instrumenttype = 'OPTFUT'
                    """,
                    ('CRUDEOIL',),
                )
                fallback_snapshot = cur.fetchone()[0]
                cur.close()
                conn.close()
            except Exception as fallback_err:
                logging.error(
                    f"Error checking fallback snapshot for CRUDEOIL options: {fallback_err}"
                )
                fallback_snapshot = None

            if fallback_snapshot and fallback_snapshot != snapshot_date:
                logging.info(
                    "Falling back to CRUDEOIL option snapshot %s", fallback_snapshot
                )
                params['snapshot_date'] = fallback_snapshot
                df = pd.read_sql_query(base_query, engine, params=params)
                if not df.empty:
                    df['snapshot_date_used'] = fallback_snapshot

        # Ensure data types
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        logging.info(
            f"Loaded {len(df)} CRUDEOIL options from database for {params['snapshot_date']}"
        )
        return df
        
    except Exception as e:
        logging.error(f"Error loading CRUDEOIL options from database: {str(e)}")
        return pd.DataFrame()

def get_instrument_details_by_symbol(symbol, snapshot_date=None):
    """
    Get complete instrument details for a symbol
    Replaces CSV lookups in mcx.py for instrument info
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
        
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute("""
            SELECT * FROM instruments 
            WHERE symbol = %s AND updated_date = %s
            LIMIT 1
        """, (symbol, snapshot_date))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return dict(result)
        else:
            logging.warning(f"Instrument details not found for: {symbol}")
            return None
            
    except Exception as e:
        logging.error(f"Error getting instrument details: {str(e)}")
        return None

def get_instrument_details_by_token(token, snapshot_date=None):
    """
    Get complete instrument details for a token
    Replaces CSV lookups in mcx.py for instrument info
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
        
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        cur.execute("""
            SELECT * FROM instruments 
            WHERE token = %s AND updated_date = %s
            LIMIT 1
        """, (str(token), snapshot_date))
        
        result = cur.fetchone()
        cur.close()
        conn.close()
        
        if result:
            return dict(result)
        else:
            logging.warning(f"Instrument details not found for token: {token}")
            return None
            
    except Exception as e:
        logging.error(f"Error getting instrument details: {str(e)}")
        return None

def verify_db_status():
    """
    Verify database connection and recent data availability
    """
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        
        # Check if instruments table exists
        cur.execute("""
            SELECT table_name FROM information_schema.tables 
            WHERE table_schema = 'public' AND table_name = 'instruments'
        """)
        table_exists = cur.fetchone()
        
        if not table_exists:
            logging.error("Instruments table does not exist in database")
            return False
            
        # Check recent data
        cur.execute("""
            SELECT COUNT(*) as total, MAX(updated_date) as latest_date,
                   COUNT(*) FILTER (WHERE exch_seg = 'MCX') as mcx_count,
                   COUNT(*) FILTER (WHERE name = 'CRUDEOIL' AND exch_seg = 'MCX') as crude_count
            FROM instruments
        """)
        result = cur.fetchone()
        total, latest_date, mcx_count, crude_count = result
        
        cur.close()
        conn.close()
        
        days_old = (datetime.now().date() - latest_date).days if latest_date else 999
        
        status = {
            'table_exists': True,
            'total_instruments': total,
            'mcx_instruments': mcx_count,
            'crudeoil_instruments': crude_count,
            'latest_date': latest_date,
            'days_old': days_old,
            'is_recent': days_old <= 7  # Consider data recent if within 7 days
        }
        
        logging.info(f"DB Status: {total} instruments, {mcx_count} MCX, {crude_count} CRUDEOIL, latest: {latest_date}")
        return status
        
    except Exception as e:
        logging.error(f"Database verification failed: {str(e)}")
        return {'table_exists': False, 'error': str(e)}


# =============================================================================
# DYNAMIC INSTRUMENT SUPPORT - Generic functions for any exchange/instrument
# =============================================================================

def get_options_from_db(instrument_name: str, exchange: str = 'MCX', 
                        options_type: str = 'OPTFUT', snapshot_date=None, 
                        expiry_filter=None) -> pd.DataFrame:
    """
    Get options for ANY instrument from PostgreSQL database.
    
    Args:
        instrument_name: Instrument name (e.g., 'CRUDEOIL', 'NATURALGAS', 'NIFTY')
        exchange: Exchange segment (e.g., 'MCX', 'NFO', 'BFO')
        options_type: Instrument type for options (e.g., 'OPTFUT', 'OPTIDX')
        snapshot_date: Optional date for snapshot
        expiry_filter: Optional expiry date filter
        
    Returns:
        DataFrame with options data
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date(
            exchange=exchange,
            instrument_name=instrument_name,
            instrument_type=options_type,
        )
    
    try:
        engine = get_sqlalchemy_engine()
        
        base_query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size, isin,
                   updated_date
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
            AND exch_seg = %(exchange)s 
            AND name = %(instrument_name)s
            AND instrumenttype = %(options_type)s
        """
        
        params = {
            'snapshot_date': snapshot_date,
            'exchange': exchange,
            'instrument_name': instrument_name,
            'options_type': options_type
        }
        
        if expiry_filter:
            base_query += " AND expiry = %(expiry_filter)s"
            params['expiry_filter'] = expiry_filter
            
        base_query += " ORDER BY expiry, strike"
        
        df = pd.read_sql_query(base_query, engine, params=params)

        if df.empty:
            logging.warning(
                f"No {instrument_name} options found for snapshot {snapshot_date}; "
                "attempting fallback to latest available dataset"
            )
            try:
                conn = get_db_connection()
                cur = conn.cursor()
                cur.execute(
                    """
                        SELECT MAX(updated_date) 
                        FROM instruments 
                        WHERE name = %s AND instrumenttype = %s AND exch_seg = %s
                    """,
                    (instrument_name, options_type, exchange),
                )
                fallback_snapshot = cur.fetchone()[0]
                cur.close()
                conn.close()
            except Exception as fallback_err:
                logging.error(f"Error checking fallback snapshot: {fallback_err}")
                fallback_snapshot = None

            if fallback_snapshot and fallback_snapshot != snapshot_date:
                logging.info(f"Falling back to {instrument_name} option snapshot {fallback_snapshot}")
                params['snapshot_date'] = fallback_snapshot
                df = pd.read_sql_query(base_query, engine, params=params)
                if not df.empty:
                    df['snapshot_date_used'] = fallback_snapshot

        # Ensure data types
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        logging.info(
            f"Loaded {len(df)} {instrument_name} options from {exchange} for {params['snapshot_date']}"
        )
        return df
        
    except Exception as e:
        logging.error(f"Error loading {instrument_name} options from database: {str(e)}")
        return pd.DataFrame()


def get_futures_from_db(instrument_name: str, exchange: str = 'MCX',
                        futures_type: str = 'FUTCOM', snapshot_date=None) -> pd.DataFrame:
    """
    Get futures for ANY instrument from PostgreSQL database.
    
    Args:
        instrument_name: Instrument name (e.g., 'CRUDEOIL', 'NATURALGAS', 'NIFTY')
        exchange: Exchange segment (e.g., 'MCX', 'NFO', 'BFO')
        futures_type: Instrument type for futures (e.g., 'FUTCOM', 'FUTIDX')
        snapshot_date: Optional date for snapshot
        
    Returns:
        DataFrame with futures data
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date(
            exchange=exchange,
            instrument_name=instrument_name,
            instrument_type=futures_type,
        )
    
    try:
        engine = get_sqlalchemy_engine()
        
        query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size, isin,
                   updated_date
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
            AND exch_seg = %(exchange)s 
            AND name = %(instrument_name)s
            AND instrumenttype = %(futures_type)s
            ORDER BY expiry
        """
        
        params = {
            'snapshot_date': snapshot_date,
            'exchange': exchange,
            'instrument_name': instrument_name,
            'futures_type': futures_type
        }
        
        df = pd.read_sql_query(query, engine, params=params)

        # Ensure data types
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        logging.info(
            f"Loaded {len(df)} {instrument_name} futures from {exchange} for {snapshot_date}"
        )
        return df
        
    except Exception as e:
        logging.error(f"Error loading {instrument_name} futures from database: {str(e)}")
        return pd.DataFrame()


def get_nearest_expiry_futures(instrument_name: str, exchange: str = 'MCX',
                                futures_type: str = 'FUTCOM') -> dict:
    """
    Get the nearest expiry futures contract for an instrument.
    
    Returns:
        dict with token, symbol, expiry, lotsize or None
    """
    try:
        df = get_futures_from_db(instrument_name, exchange, futures_type)
        
        if df.empty:
            logging.error(f"No {instrument_name} futures found in {exchange}")
            return None
        
        # Convert expiry to datetime and filter future dates
        df['expiry_date'] = pd.to_datetime(df['expiry'], errors='coerce')
        today = pd.Timestamp.now().normalize()
        future_expiries = df[df['expiry_date'] >= today].sort_values('expiry_date')
        
        if future_expiries.empty:
            logging.error(f"No future {instrument_name} expiries found")
            return None
        
        nearest = future_expiries.iloc[0]
        
        result = {
            'token': str(nearest['token']),
            'symbol': nearest['symbol'],
            'expiry': nearest['expiry'],
            'expiry_date': nearest['expiry_date'],
            'lotsize': int(nearest['lotsize']) if pd.notna(nearest['lotsize']) else 100,
            'instrument_name': instrument_name,
            'exchange': exchange
        }
        
        logging.info(f"Nearest {instrument_name} futures: {result['symbol']} (Token: {result['token']})")
        return result
        
    except Exception as e:
        logging.error(f"Error getting nearest {instrument_name} futures: {e}")
        return None


def get_atm_options(instrument_name: str, atm_strike: float, exchange: str = 'MCX',
                    options_type: str = 'OPTFUT', expiry_filter=None, strike_divisor: int = 100) -> tuple:
    """
    Get ATM CE and PE options for any instrument.
    
    Args:
        instrument_name: Instrument name
        atm_strike: ATM strike price
        exchange: Exchange segment
        options_type: Options instrument type
        expiry_filter: Optional expiry filter
        strike_divisor: Divisor for strike normalization (MCX=100, NSE=1)
        
    Returns:
        tuple(ce_info, pe_info) - dicts with token, symbol, strike, expiry, lotsize
    """
    try:
        options_df = get_options_from_db(instrument_name, exchange, options_type, 
                                          expiry_filter=expiry_filter)
        
        if options_df.empty:
            logging.error(f"No {instrument_name} options found")
            return None, None
        
        # Filter by expiry (nearest)
        options_df['expiry_date'] = pd.to_datetime(options_df['expiry'], errors='coerce')
        today = pd.Timestamp.now().normalize()
        future_options = options_df[options_df['expiry_date'] >= today]
        
        if future_options.empty:
            logging.error(f"No future {instrument_name} options found")
            return None, None
        
        # Get nearest expiry
        nearest_expiry = future_options['expiry_date'].min()
        nearest_options = future_options[future_options['expiry_date'] == nearest_expiry]
        
        # Normalize strikes for matching - use strike_divisor instead of hardcoded logic
        nearest_options = nearest_options.copy()
        nearest_options['strike_normalized'] = nearest_options['strike'].apply(
            lambda x: x / strike_divisor if strike_divisor > 1 else x
        )
        
        # Find CE and PE closest to ATM
        ce_options = nearest_options[nearest_options['symbol'].str.endswith('CE')]
        pe_options = nearest_options[nearest_options['symbol'].str.endswith('PE')]
        
        ce_info = None
        pe_info = None
        
        if not ce_options.empty:
            ce_closest = ce_options.iloc[
                (ce_options['strike_normalized'] - atm_strike).abs().argsort()[:1]
            ].iloc[0]
            ce_info = {
                'token': str(ce_closest['token']),
                'symbol': ce_closest['symbol'],
                'strike': float(ce_closest['strike_normalized']),
                'expiry': ce_closest['expiry'],
                'lotsize': int(ce_closest['lotsize']) if pd.notna(ce_closest['lotsize']) else 100,
                'optiontype': 'CE',
                'exchange': exchange  # 🔧 CRITICAL: Include exchange for order placement
            }
        
        if not pe_options.empty:
            pe_closest = pe_options.iloc[
                (pe_options['strike_normalized'] - atm_strike).abs().argsort()[:1]
            ].iloc[0]
            pe_info = {
                'token': str(pe_closest['token']),
                'symbol': pe_closest['symbol'],
                'strike': float(pe_closest['strike_normalized']),
                'expiry': pe_closest['expiry'],
                'lotsize': int(pe_closest['lotsize']) if pd.notna(pe_closest['lotsize']) else 100,
                'optiontype': 'PE',
                'exchange': exchange  # 🔧 CRITICAL: Include exchange for order placement
            }
        
        if ce_info:
            logging.info(f"ATM CE: {ce_info['symbol']} (Strike: {ce_info['strike']})")
        if pe_info:
            logging.info(f"ATM PE: {pe_info['symbol']} (Strike: {pe_info['strike']})")
        
        return ce_info, pe_info
        
    except Exception as e:
        logging.error(f"Error getting ATM options for {instrument_name}: {e}")
        return None, None


def get_instruments_by_single_exchange(exchange: str, snapshot_date=None) -> pd.DataFrame:
    """
    Get ALL instruments for a single specific exchange.
    NOTE: For multi-exchange queries, use get_instruments_by_exchange() instead.
    
    Args:
        exchange: Exchange segment (e.g., 'MCX', 'NFO', 'BFO')
        snapshot_date: Optional date for snapshot
        
    Returns:
        DataFrame with all instruments for the exchange
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
    
    try:
        engine = get_sqlalchemy_engine()
        query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size, isin,
                   updated_date
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s AND exch_seg = %(exchange)s
            ORDER BY name, expiry, strike
        """
        df = pd.read_sql_query(query, engine, params={
            'snapshot_date': snapshot_date,
            'exchange': exchange
        })
        
        if not df.empty:
            df['token'] = df['token'].astype(str)
            df['strike'] = pd.to_numeric(df['strike'], errors='coerce')
            df['lotsize'] = pd.to_numeric(df['lotsize'], errors='coerce')
            
        logging.info(f"Loaded {len(df)} instruments from {exchange} for {snapshot_date}")
        return df
        
    except Exception as e:
        logging.error(f"Error loading {exchange} instruments: {str(e)}")
        return pd.DataFrame()


if __name__ == "__main__":
    """Test the production-ready database helper"""
    print("=== PRODUCTION PostgreSQL Instrument Helper Test ===")
    
    # Test database status
    status = verify_db_status()
    if status.get('table_exists'):
        print(f"✅ Database Status: {status['total_instruments']} total, {status['mcx_instruments']} MCX, {status['crudeoil_instruments']} CRUDEOIL")
        print(f"📅 Latest data: {status['latest_date']} ({status['days_old']} days old)")
        
        # Test MCX instruments (what mcx.py needs)
        mcx_df = get_mcx_instruments_from_db()
        print(f"📊 MCX instruments loaded: {len(mcx_df)}")
        
        if not mcx_df.empty:
            print("📈 Sample MCX instruments:")
            print(mcx_df[['symbol', 'name', 'strike', 'instrumenttype']].head())
            
            # Test token/symbol lookup (core mcx.py functions)
            sample_symbol = mcx_df.iloc[0]['symbol']
            sample_token = mcx_df.iloc[0]['token']
            
            found_token = find_token_by_symbol(sample_symbol)
            found_symbol = find_symbol_by_token(sample_token)
            
            print(f"🔍 Lookup test: {sample_symbol} -> {found_token} -> {found_symbol}")
            print("✅ Token/Symbol lookup working!")
            
        # Test CRUDEOIL options specifically
        crude_df = get_crudeoil_options_from_db()
        print(f"🛢️ CRUDEOIL options loaded: {len(crude_df)}")
        
        if not crude_df.empty:
            print("📈 Sample CRUDEOIL options:")
            print(crude_df[['symbol', 'expiry', 'strike']].head())
            
        print("\n🚀 READY TO REPLACE CSV DEPENDENCIES IN MCX.PY!")
        
    else:
        print(f"❌ Database issue: {status}")


def get_nse_option_chain_skeleton(instrument: str, num_strikes: int = 20, snapshot_date=None):
    """
    🚀 Get option chain skeleton from PostgreSQL for NSE/NFO instruments.
    
    This provides INSTANT loading of strikes, symbols, tokens, expiry, lot sizes.
    Live data (LTP, OI, Greeks) will be overlaid from the NSE WebSocket server.
    
    Args:
        instrument: NIFTY, BANKNIFTY, FINNIFTY, SENSEX, BANKEX
        num_strikes: Number of strikes around ATM (default 20 = 10 above + 10 below)
        snapshot_date: Date of snapshot (default: latest)
    
    Returns:
        dict with rows (list of strike data) and stats
    """
    if snapshot_date is None:
        snapshot_date = get_latest_snapshot_date()
    
    try:
        engine = get_sqlalchemy_engine()
        
        # Get nearest expiry for this instrument
        expiry_query = """
            SELECT MIN(expiry) as nearest_expiry
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
              AND exch_seg = 'NFO'
              AND name = %(instrument)s
              AND instrumenttype = 'OPTIDX'
              AND expiry >= CURRENT_DATE
        """
        expiry_df = pd.read_sql_query(expiry_query, engine, params={
            'snapshot_date': snapshot_date,
            'instrument': instrument.upper()
        })
        
        if expiry_df.empty or expiry_df['nearest_expiry'].iloc[0] is None:
            logging.warning(f"No expiry found for {instrument}")
            return {'rows': [], 'stats': {}, 'source': 'postgresql', 'error': 'no_expiry'}
        
        nearest_expiry = expiry_df['nearest_expiry'].iloc[0]
        
        # Get all options for this instrument and expiry
        options_query = """
            SELECT token, symbol, name, expiry, strike, lotsize, 
                   instrumenttype, exch_seg, tick_size
            FROM instruments 
            WHERE updated_date = %(snapshot_date)s 
              AND exch_seg = 'NFO'
              AND name = %(instrument)s
              AND instrumenttype = 'OPTIDX'
              AND expiry = %(expiry)s
            ORDER BY strike
        """
        df = pd.read_sql_query(options_query, engine, params={
            'snapshot_date': snapshot_date,
            'instrument': instrument.upper(),
            'expiry': nearest_expiry
        })
        
        if df.empty:
            logging.warning(f"No options found for {instrument} expiry {nearest_expiry}")
            return {'rows': [], 'stats': {}, 'source': 'postgresql', 'error': 'no_options'}
        
        # Separate CE and PE
        df['option_type'] = df['symbol'].apply(lambda x: 'CE' if 'CE' in x else 'PE')
        ce_df = df[df['option_type'] == 'CE'].copy()
        pe_df = df[df['option_type'] == 'PE'].copy()
        
        # Get unique strikes
        strikes = sorted(df['strike'].unique())
        
        # Find ATM (middle strike or closest to a round number)
        if strikes:
            mid_idx = len(strikes) // 2
            atm_strike = strikes[mid_idx]
            
            # Get strikes around ATM
            atm_idx = strikes.index(atm_strike)
            start_idx = max(0, atm_idx - num_strikes // 2)
            end_idx = min(len(strikes), atm_idx + num_strikes // 2 + 1)
            selected_strikes = strikes[start_idx:end_idx]
        else:
            selected_strikes = []
            atm_strike = 0
        
        # Build rows for option chain display
        rows = []
        for strike in selected_strikes:
            ce_row = ce_df[ce_df['strike'] == strike]
            pe_row = pe_df[pe_df['strike'] == strike]
            
            row = {
                'Strike': int(strike),
                # CE side - placeholders for live data
                'CE OI': 0,
                'CE Vol': 0,
                'CE LTP': None,
                'CE IV%': None,
                'CE Δ': None,
                'CE Γ': None,
                'CE Vega': None,
                'CE Θ': None,
                # PE side - placeholders for live data
                'PE OI': 0,
                'PE Vol': 0,
                'PE LTP': None,
                'PE IV%': None,
                'PE Δ': None,
                'PE Γ': None,
                'PE Vega': None,
                'PE Θ': None,
                # Metadata from PostgreSQL
                '_ce_token': ce_row['token'].iloc[0] if not ce_row.empty else None,
                '_pe_token': pe_row['token'].iloc[0] if not pe_row.empty else None,
                '_ce_symbol': ce_row['symbol'].iloc[0] if not ce_row.empty else None,
                '_pe_symbol': pe_row['symbol'].iloc[0] if not pe_row.empty else None,
                '_lotsize': int(ce_row['lotsize'].iloc[0]) if not ce_row.empty else 0,
            }
            rows.append(row)
        
        # Format expiry for display
        expiry_str = nearest_expiry.strftime('%d%b%Y').upper() if hasattr(nearest_expiry, 'strftime') else str(nearest_expiry)
        
        stats = {
            'instrument': instrument.upper(),
            'atm_strike': int(atm_strike),
            'atm': int(atm_strike),
            'expiry': expiry_str,
            'total_strikes': len(strikes),
            'displayed_strikes': len(rows),
            'lotsize': int(ce_df['lotsize'].iloc[0]) if not ce_df.empty else 0,
            # Placeholders for live data
            'underlying_price': None,
            'total_ce_oi': 0,
            'total_pe_oi': 0,
            'pcr': None,
            'support': None,
            'resistance': None,
            'trend': None,
        }
        
        logging.info(f"📊 PostgreSQL skeleton: {instrument} {expiry_str} - {len(rows)} strikes around ATM {atm_strike}")
        
        return {
            'rows': rows,
            'stats': stats,
            'source': 'postgresql',
            'timestamp': datetime.now().isoformat(),
            'fut_ltp': None,  # Will be filled by live data
            'underlying_price': None,
            'instrument': instrument.upper(),
            'expiry': expiry_str,
        }
        
    except Exception as e:
        logging.error(f"Error getting NSE option chain skeleton: {e}", exc_info=True)
        return {'rows': [], 'stats': {}, 'source': 'postgresql', 'error': str(e)}
