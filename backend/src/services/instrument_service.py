"""
Instrument Service
Functions for ATM strike calculation and token resolution.
"""
import os
import logging
import traceback
from datetime import date
import pandas as pd

logger = logging.getLogger(__name__)


def get_crude_atm_strike():
    """Get ATM strike for CRUDEOIL using mcxlib, and return nearest MCX OPTFUT expiry for options trading.
    
    Returns:
        tuple: (atm_strike, spot_price, opt_expiry) or (None, None, None) on failure
    """
    try:
        from mcxlib.market_data import get_market_watch
        from src.data.instrument_db_helper_final import get_crudeoil_options_from_db
        
        market_data = get_market_watch()
        logger.info(f"Market watch columns: {list(market_data.columns)}")

        # Get futures data for spot price
        crude_fut = market_data[
            (market_data['Symbol'] == 'CRUDEOIL') &
            (market_data['InstrumentName'] == 'FUTCOM')
        ].copy()

        if crude_fut.empty:
            raise Exception("No CRUDEOIL futures found")

        crude_fut['ExpiryDate'] = pd.to_datetime(crude_fut['ExpiryDate'], format='%d%b%Y', errors='coerce')
        crude_fut = crude_fut.sort_values('ExpiryDate')

        spot_price = float(crude_fut.iloc[0]['LTP'])
        fut_expiry = crude_fut.iloc[0]['ExpiryDate'].strftime('%d%b%Y').upper()

        logger.info(f"Spot price from MCX nearest futures: {spot_price}")
        logger.info(f"Futures expiry: {fut_expiry}")

        # Calculate ATM strike
        atm_strike = round(spot_price / 50) * 50
        logger.info(f"Calculated ATM strike: {atm_strike}")

        # Get options expiry (OPTFUT) from PostgreSQL
        opt_df = get_crudeoil_options_from_db()
        if opt_df.empty:
            logger.error("No CRUDEOIL options found in database")
            return None, None, None
        
        # Process expiry dates
        opt_df = opt_df.copy()
        opt_df.loc[:, 'expiry_date'] = pd.to_datetime(opt_df['expiry'], errors='coerce')
        opt_df = opt_df.dropna(subset=['expiry_date']).copy()
        today = pd.Timestamp.now().normalize()
        future_expiries = opt_df[opt_df['expiry_date'] >= today]
        
        if future_expiries.empty:
            raise Exception("No future MCX OPTFUT expiries found for CRUDEOIL")
            
        opt_expiry = future_expiries.iloc[0]['expiry']
        logger.info(f"Options expiry: {opt_expiry}")

        return atm_strike, spot_price, opt_expiry

    except Exception as e:
        logger.error(f"Error getting ATM strike: {str(e)}")
        logger.error(traceback.format_exc())
        logger.error("FATAL: Cannot get ATM strike from market data!")
        return None, None, None


def resolve_token(symbol: str, strike: int, expiry: str, option_type: str = None):
    """Resolve token from PostgreSQL database.
    
    Args:
        symbol: Instrument symbol (e.g., 'CRUDEOIL')
        strike: Strike price
        expiry: Expiry date string (e.g., '17NOV2025')
        option_type: 'CE' or 'PE' for options, None for futures
        
    Returns:
        Token string or None if not found
    """
    try:
        from src.data.instrument_db_helper_final import get_mcx_instruments_from_db
        
        df = get_mcx_instruments_from_db()
        if df.empty:
            logger.error("No MCX instruments found in database")
            return None

        base_mask = (df['name'] == symbol)
        base_filtered = df[base_mask]

        if base_filtered.empty:
            logger.error(f"No {symbol} contracts found in MCX")
            return None

        # Futures
        if option_type is None:
            futures_mask = (base_filtered['instrumenttype'] == 'FUTCOM')
            matches = base_filtered[futures_mask]
            if not matches.empty:
                expiry_dt = pd.to_datetime(expiry, format='%d%b%Y')
                matches = matches.copy()
                matches.loc[:, 'expiry_dt'] = pd.to_datetime(matches['expiry'], errors='coerce')
                matches = matches.dropna(subset=['expiry_dt']).copy()
                
                # Find exact match
                exact_match = matches[matches['expiry_dt'] == expiry_dt]
                if not exact_match.empty:
                    token = str(exact_match.iloc[0]['token'])
                    logger.info(f"Found futures token: {token} for {symbol} {expiry} on MCX")
                    return token
                
                # Find nearest future expiry
                future_expiries = (
                    matches[matches['expiry_dt'] >= expiry_dt]
                    .sort_values('expiry_dt')
                )
                if not future_expiries.empty:
                    nearest_row = future_expiries.iloc[0]
                    token = str(nearest_row['token'])
                    logger.info(f"Found nearest futures token: {token} for {symbol} {nearest_row['expiry']} on MCX")
                    return token

        # Options
        else:
            options_mask = (base_filtered['instrumenttype'] == 'OPTFUT')
            options = base_filtered[options_mask]
            if options.empty:
                logger.error(f"No option contracts found for {symbol}")
                return None

            try:
                strike_val = float(strike)
            except Exception:
                strike_val = None

            options = options.copy()
            try:
                options.loc[:, 'strike_f'] = options['strike'].astype(float)
            except Exception:
                options.loc[:, 'strike_f'] = options['strike'].apply(lambda x: float(x) if x is not None else 0.0)

            symbol_mask = options['symbol'].str.contains(option_type, na=False)
            if strike_val is not None:
                mask_rupee = options['strike_f'].between(strike_val - 0.5, strike_val + 0.5)
                mask_paise = options['strike_f'].between(strike_val * 100 - 50, strike_val * 100 + 50)
                mcx_matches = options[symbol_mask & (mask_rupee | mask_paise)]
            else:
                mcx_matches = options[symbol_mask]

            matches = mcx_matches
            if matches.empty:
                logger.error(f"No MCX matches found for strike {strike} and type {option_type}")
                return None

            if 'expiry' in matches.columns:
                matches = matches.copy()
                matches.loc[:, 'expiry_date'] = pd.to_datetime(matches['expiry'], format='%d%b%Y', errors='coerce')
                matches = matches.sort_values('expiry_date')

            token = str(matches.iloc[0]['token'])
            symbol_found = matches.iloc[0]['symbol']
            exch = matches.iloc[0]['exch_seg']
            logger.info(f"Found option token: {token} for symbol {symbol_found} on {exch}")
            return token

        return None

    except Exception as e:
        logger.error(f"Error resolving token: {str(e)}")
        logger.error(traceback.format_exc())
        return None


def ensure_instruments_updated(force: bool = False):
    """Ensure instruments are updated for today's trading session.

    Args:
        force: When True, always re-download Angel OpenAPI scrip master (nightly job).
    
    Returns:
        bool: True if instruments are current, False otherwise
    """
    try:
        from src.data.instrument_loader import load_instruments_from_api_to_db
        import psycopg2
        
        DB_CONFIG = {
            'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
            'user': os.getenv('DB_USER', 'postgres'),
            'password': os.getenv('DB_PASSWORD', 'postgres'),
            'host': os.getenv('DB_HOST', 'localhost'),
            'port': os.getenv('DB_PORT', '5432'),
        }
        
        logger.info("Checking if instruments are current for today...")
        
        today = date.today()
        mcx_count = 0
        conn = None
        cur = None
        try:
            conn = psycopg2.connect(**DB_CONFIG)
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM instruments WHERE updated_date = %s AND exch_seg = 'MCX'", (today,))
            result = cur.fetchone()
            mcx_count = result[0] if result else 0
        except Exception as check_err:
            # Missing table / first boot — fall through to full Angel master download
            logger.warning(f"Could not check instruments table ({check_err}); downloading fresh master…")
            mcx_count = 0
        finally:
            if cur:
                cur.close()
            if conn:
                conn.close()
        
        if mcx_count > 0 and not force:
            logger.info(f"Found {mcx_count:,} MCX instruments for {today} - Ready for trading!")
            return True

        logger.info(f"Downloading AngelOne instrument master for {today} (force={force})…")
        result = load_instruments_from_api_to_db(force=force)
        if result:
            logger.info("Fresh instrument data downloaded successfully!")
            return True
        logger.error("Failed to download instrument data!")
        return False
                
    except Exception as e:
        logger.error(f"Error checking/updating instruments: {e}")
        return False
