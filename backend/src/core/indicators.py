"""
Technical Indicators Module
Add technical indicators to OHLC DataFrames using Numba JIT compilation.
"""
import logging
import time
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# Import Numba JIT-compiled indicators
try:
    from src.core.numba_indicators import calculate_all_indicators
    NUMBA_AVAILABLE = True
except ImportError:
    NUMBA_AVAILABLE = False
    logger.warning("Numba indicators not available, using pandas fallback")


def add_indicators_to_ohlc(df):
    """Add technical indicators to OHLC DataFrame using Numba JIT compilation (10-100x faster).
    
    Args:
        df: pandas DataFrame with columns: open, high, low, close, volume
        
    Returns:
        DataFrame with added indicator columns: fast_ema, slow_ema, rsi, atr, vwap, macd, macd_signal
    """
    try:
        if df.empty:
            return df
        
        # Performance cache - avoid recalculating if data hasn't changed
        # Key includes boundaries + OHLC fingerprint to avoid cross-series/cross-interval collisions
        first_idx = str(df.index[0]) if len(df) > 0 else ''
        last_idx = str(df.index[-1]) if len(df) > 0 else ''
        df_hash = (
            len(df),
            first_idx,
            last_idx,
            float(df['close'].iloc[0]) if not df.empty else 0.0,
            float(df['close'].iloc[-1]) if not df.empty else 0.0,
            float(df['high'].iloc[-1]) if not df.empty else 0.0,
            float(df['low'].iloc[-1]) if not df.empty else 0.0,
            float(df['volume'].iloc[-1]) if 'volume' in df.columns and not df.empty else 0.0,
        )
        if hasattr(add_indicators_to_ohlc, '_cache') and add_indicators_to_ohlc._cache.get('hash') == df_hash:
            logger.debug("Using cached indicators (no recalculation needed)")
            return add_indicators_to_ohlc._cache['result'].copy()
        
        start_time = time.time()
        
        # Load strategy parameters from config
        try:
            from src.strategies.strategy import HighWinRateStrategy
            temp_strategy = HighWinRateStrategy(contract_hub=None)
            params = temp_strategy.get_params()
            fast_ema_period = params.get('fast_ema_period', 9)
            slow_ema_period = params.get('slow_ema_period', 21)
            rsi_period = params.get('rsi_period', 14)
            atr_period = params.get('atr_period', 14)
        except Exception as e:
            logger.warning(f"Could not load strategy params: {e}, using defaults")
            fast_ema_period = 9
            slow_ema_period = 21
            rsi_period = 14
            atr_period = 14
        
        if NUMBA_AVAILABLE:
            # Extract numpy arrays for Numba processing
            high_prices = df['high'].values.astype(np.float64)
            low_prices = df['low'].values.astype(np.float64)
            close_prices = df['close'].values.astype(np.float64)
            volumes = df['volume'].values.astype(np.float64)
            
            # Check data sufficiency
            data_length = len(df)
            min_required = max(rsi_period + 1, atr_period, slow_ema_period)
            
            if data_length < min_required:
                logger.warning(f"Insufficient data for indicators: {data_length} bars (need {min_required})")
            
            # Call Numba batch calculation
            indicators = calculate_all_indicators(
                high=high_prices,
                low=low_prices,
                close=close_prices,
                volume=volumes,
                fast_ema_period=fast_ema_period,
                slow_ema_period=slow_ema_period,
                rsi_period=rsi_period,
                atr_period=atr_period
            )
            
            # Map results back to DataFrame
            df['fast_ema'] = indicators['fast_ema']
            df['slow_ema'] = indicators['slow_ema']
            df['rsi'] = indicators['rsi']
            df['atr'] = indicators['atr']
            df['vwap'] = indicators['vwap']
            df['macd'] = indicators['macd']
            df['macd_signal'] = indicators['macd_signal']
            
        else:
            # Pandas fallback (slower)
            df = _add_indicators_pandas(df, fast_ema_period, slow_ema_period, rsi_period, atr_period)
        
        calc_time = (time.time() - start_time) * 1000
        logger.info(f"Indicators calculated in {calc_time:.2f}ms (DataFrame size: {len(df)})")
        
        # Cache result (store copy so external mutations don't poison cache)
        add_indicators_to_ohlc._cache = {'hash': df_hash, 'result': df.copy()}
        
        return df
        
    except Exception as e:
        logger.error(f"Error adding indicators: {e}")
        return df


def _add_indicators_pandas(df, fast_ema_period, slow_ema_period, rsi_period, atr_period):
    """Pandas fallback for indicator calculation (slower than Numba)."""
    try:
        # EMA
        df['fast_ema'] = df['close'].ewm(span=fast_ema_period, adjust=False).mean()
        df['slow_ema'] = df['close'].ewm(span=slow_ema_period, adjust=False).mean()
        
        # RSI
        delta = df['close'].diff()
        gain = delta.where(delta > 0, 0).rolling(window=rsi_period).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(window=rsi_period).mean()
        rs = gain / loss.replace(0, np.nan)
        df['rsi'] = 100 - (100 / (1 + rs))
        df['rsi'] = df['rsi'].fillna(50)
        
        # ATR
        high_low = df['high'] - df['low']
        high_close = (df['high'] - df['close'].shift()).abs()
        low_close = (df['low'] - df['close'].shift()).abs()
        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
        df['atr'] = tr.rolling(window=atr_period).mean()
        
        # VWAP
        typical_price = (df['high'] + df['low'] + df['close']) / 3
        df['vwap'] = (typical_price * df['volume']).cumsum() / df['volume'].cumsum()
        
        # MACD
        ema12 = df['close'].ewm(span=12, adjust=False).mean()
        ema26 = df['close'].ewm(span=26, adjust=False).mean()
        df['macd'] = ema12 - ema26
        df['macd_signal'] = df['macd'].ewm(span=9, adjust=False).mean()
        
        return df
        
    except Exception as e:
        logger.error(f"Pandas indicator calculation error: {e}")
        return df


def _ema(values, span):
    """Calculate EMA for a list of values."""
    if not values:
        return None
    s = pd.Series(values)
    span = max(1, min(span, len(s)))
    return float(s.ewm(span=span, adjust=False).mean().iloc[-1])


def _atr_from_candles(candles, period=14):
    """Calculate ATR from candle data."""
    if len(candles) < 2:
        return None
    df = pd.DataFrame(candles)
    high_low = df['h'] - df['l']
    high_close = (df['h'] - df['c'].shift()).abs()
    low_close = (df['l'] - df['c'].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.rolling(window=min(period, len(tr))).mean().iloc[-1]
    return float(atr)


def _vwap_from_candles(candles):
    """Calculate VWAP from candle data."""
    if not candles:
        return None
    df = pd.DataFrame(candles)
    tp = (df['h'] + df['l'] + df['c']) / 3.0
    vol = df['v'].fillna(0.0)
    cum_v = vol.cumsum()
    cum_v[cum_v == 0] = np.nan
    vwap = (tp * vol).cumsum() / cum_v
    return float(vwap.iloc[-1]) if not np.isnan(vwap.iloc[-1]) else None
