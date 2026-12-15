"""
Timezone Helpers
Utilities for consistent IST (Asia/Kolkata) timestamp handling.
"""
import logging
from datetime import datetime
import pytz
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# IST timezone
IST = pytz.timezone('Asia/Kolkata')


def _to_ist_iso(ts):
    """Convert various timestamp types to ISO string in Asia/Kolkata timezone.

    Handles:
    - datetime (naive or aware)
    - pandas Timestamp
    - epoch seconds (int/float)
    - ISO string passthrough
    - None / NaN → empty string
    """
    if ts is None:
        return ''
    
    try:
        # Handle pandas NaT
        if pd.isna(ts):
            return ''
        
        # Already a string - return as-is
        if isinstance(ts, str):
            return ts
        
        # Pandas Timestamp
        if isinstance(ts, pd.Timestamp):
            if ts.tzinfo is None:
                ts = ts.tz_localize(IST)
            else:
                ts = ts.tz_convert(IST)
            return ts.isoformat()
        
        # Python datetime
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                ts = IST.localize(ts)
            else:
                ts = ts.astimezone(IST)
            return ts.isoformat()
        
        # Epoch seconds (int/float)
        if isinstance(ts, (int, float)):
            dt = datetime.fromtimestamp(ts, tz=IST)
            return dt.isoformat()
        
        # Fallback: try string conversion
        return str(ts)
    
    except Exception as e:
        logger.debug(f"Timestamp conversion error: {e}")
        return ''


def _to_ist_epoch_ms(ts):
    """Convert a timestamp to epoch milliseconds in Asia/Kolkata timezone.

    Handles:
    - datetime (naive or aware)
    - pandas Timestamp
    - epoch seconds (int/float)
    - ISO string
    - None / NaN → None
    """
    if ts is None:
        return None
    
    try:
        # Handle pandas NaT
        if pd.isna(ts):
            return None
        
        # Pandas Timestamp
        if isinstance(ts, pd.Timestamp):
            if ts.tzinfo is None:
                ts = ts.tz_localize(IST)
            return int(ts.timestamp() * 1000)
        
        # Python datetime
        if isinstance(ts, datetime):
            if ts.tzinfo is None:
                ts = IST.localize(ts)
            return int(ts.timestamp() * 1000)
        
        # Epoch seconds (int/float)
        if isinstance(ts, (int, float)):
            return int(ts * 1000)
        
        # ISO string - parse it
        if isinstance(ts, str):
            dt = pd.to_datetime(ts)
            if dt.tzinfo is None:
                dt = IST.localize(dt)
            return int(dt.timestamp() * 1000)
        
        return None
    
    except Exception as e:
        logger.debug(f"Epoch conversion error: {e}")
        return None


def _now_ist():
    """Return current datetime in Asia/Kolkata tzinfo."""
    try:
        return datetime.now(IST)
    except Exception:
        # Fallback to naive datetime if pytz fails
        return datetime.now()


def _now_ist_str_ms():
    """IST timestamp string with milliseconds (YYYY-mm-dd HH:MM:SS.mmm)."""
    return _now_ist().strftime('%Y-%m-%d %H:%M:%S.%f')[:-3]


def _now_ist_str():
    """IST timestamp string (YYYY-mm-dd HH:MM:SS)."""
    return _now_ist().strftime('%Y-%m-%d %H:%M:%S')


def _today_ist_yyyymmdd():
    """Return today's date formatted as YYYYmmdd in IST."""
    return _now_ist().strftime('%Y%m%d')


def _normalize_strike_to_rupees(value):
    """Normalize instrument strike to rupees for display and matching.

    MCX stores strikes in rupees (e.g., 5400.0), but some sources may
    provide them in paise (540000). This function normalizes to rupees.
    """
    if value is None:
        return None
    
    try:
        val = float(value)
        
        # If value > 100000, assume it's in paise and convert
        if val > 100000:
            return val / 100
        
        return val
    
    except (TypeError, ValueError):
        return None


def _serialize_ohlc_df(df, limit=100):
    """Serialize OHLC DataFrame to list[dict] with IST ISO timestamps.

    Args:
        df: pandas DataFrame with OHLC data
        limit: Maximum number of records to return (most recent)

    Returns:
        List of dicts with ISO timestamp strings
    """
    if df is None or df.empty:
        return []
    
    try:
        # Take last N records
        df = df.tail(limit)
        
        # Convert to records
        records = df.to_dict('records')
        
        # Normalize timestamps
        for rec in records:
            ts = rec.get('timestamp')
            if ts is not None:
                rec['timestamp'] = _to_ist_iso(ts)
        
        return records
    
    except Exception as e:
        logger.error(f"OHLC serialization error: {e}")
        return []
