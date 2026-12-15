"""
Streaming Technical Indicators
Real-time indicator calculation from tick buffers

Adapted for QuantAlgo from live trading script
"""
import numpy as np
from collections import deque
from datetime import datetime
from typing import Dict, Optional
import logging

logger = logging.getLogger(__name__)


class StreamingIndicators:
    """
    Maintains rolling buffers for real-time indicator calculation.
    
    Unlike batch calculation, this updates incrementally with each tick,
    making it suitable for WebSocket streaming data.
    """
    
    def __init__(self, window_size: int = 200):
        self.window_size = window_size
        self.price_buffer = deque(maxlen=window_size)
        self.high_buffer = deque(maxlen=window_size)
        self.low_buffer = deque(maxlen=window_size)
        self.volume_buffer = deque(maxlen=window_size)
        self.oi_buffer = deque(maxlen=window_size)
        self.timestamp_buffer = deque(maxlen=window_size)
        
        # Track last update
        self.last_update = None
        self.tick_count = 0
    
    def update(self, tick: Dict) -> None:
        """
        Update buffers with new tick data.
        
        Expected tick format (Angel One WebSocket):
        {
            'last_traded_price': float (in paise, divide by 100),
            'high_price_of_the_day': float,
            'low_price_of_the_day': float,
            'volume_trade_for_the_day': int,
            'open_interest': int (optional),
            'exchange_timestamp': datetime
        }
        """
        # Handle Angel One format (prices in paise)
        ltp = tick.get('last_traded_price', tick.get('ltp', 0))
        if ltp > 10000:  # Likely in paise
            ltp = ltp / 100
        
        high = tick.get('high_price_of_the_day', tick.get('high', ltp))
        if high > 10000:
            high = high / 100
            
        low = tick.get('low_price_of_the_day', tick.get('low', ltp))
        if low > 10000:
            low = low / 100
        
        self.price_buffer.append(float(ltp))
        self.high_buffer.append(float(high))
        self.low_buffer.append(float(low))
        self.volume_buffer.append(int(tick.get('volume_trade_for_the_day', tick.get('volume', 0))))
        self.oi_buffer.append(int(tick.get('open_interest', tick.get('oi', 0))))
        self.timestamp_buffer.append(tick.get('exchange_timestamp', datetime.now()))
        
        self.last_update = datetime.now()
        self.tick_count += 1
    
    def calculate_all(self) -> Optional[Dict]:
        """
        Calculate all indicators from current buffer.
        
        Returns None if insufficient data (< 50 ticks).
        """
        if len(self.price_buffer) < 50:
            return None
        
        prices = np.array(self.price_buffer)
        highs = np.array(self.high_buffer)
        lows = np.array(self.low_buffer)
        volumes = np.array(self.volume_buffer)
        oi = np.array(self.oi_buffer)
        
        # Core indicators
        indicators = {
            # Price
            'ltp': prices[-1],
            'current_price': prices[-1],
            'price_change': (prices[-1] / prices[-2] - 1) * 100 if len(prices) > 1 else 0,
            'price_change_5': (prices[-1] / prices[-5] - 1) * 100 if len(prices) > 5 else 0,
            
            # Moving Averages
            'sma_5': self._sma(prices, 5),
            'sma_10': self._sma(prices, 10),
            'sma_20': self._sma(prices, 20),
            'sma_50': self._sma(prices, 50),
            'ema_12': self._ema(prices, 12),
            'ema_26': self._ema(prices, 26),
            'fast_ema': self._ema(prices, 9),
            'slow_ema': self._ema(prices, 21),
            
            # RSI
            'rsi': self._rsi(prices, 14),
            'rsi_14': self._rsi(prices, 14),
            'rsi_9': self._rsi(prices, 9),
            
            # MACD
            'macd': self._macd(prices),
            'macd_signal': self._macd_signal(prices),
            'macd_diff': self._macd(prices) - self._macd_signal(prices),
            
            # Bollinger Bands
            'bb_upper': self._bb_upper(prices, 20, 2),
            'bb_lower': self._bb_lower(prices, 20, 2),
            'bb_middle': self._sma(prices, 20),
            
            # Volatility
            'atr': self._atr(highs, lows, prices, 14),
            # Match slice lengths: diff(prices[-20:]) is len 19; prices[-20:-1] is also 19.
            # (prices[-21:-1] is len 20 and broadcast-crashed once warmup filled.)
            'volatility': (
                float(np.std(np.diff(prices[-20:]) / prices[-20:-1]) * 100)
                if len(prices) > 20 else 0.0
            ),
            
            # Stochastic
            'stoch_k': self._stochastic(highs, lows, prices, 14),
            
            # Volume
            'volume': volumes[-1],
            'volume_ma': self._sma(volumes, 20),
            'volume_sma': self._sma(volumes, 20),
            
            # Open Interest
            'oi': oi[-1],
            'oi_change': oi[-1] - oi[-2] if len(oi) > 1 else 0,
        }
        
        # Derived indicators
        bb_range = indicators['bb_upper'] - indicators['bb_lower']
        if bb_range > 0:
            indicators['bb_position'] = (prices[-1] - indicators['bb_lower']) / bb_range
        else:
            indicators['bb_position'] = 0.5
        
        if indicators['sma_20'] > 0:
            indicators['price_to_sma_20'] = prices[-1] / indicators['sma_20']
        else:
            indicators['price_to_sma_20'] = 1.0
        
        if indicators['volume_sma'] > 0:
            indicators['volume_ratio'] = volumes[-1] / indicators['volume_sma']
        else:
            indicators['volume_ratio'] = 1.0
        
        # EMA cross (for trend direction)
        indicators['ema_cross'] = indicators['fast_ema'] - indicators['slow_ema']
        
        # Trend direction
        if indicators['price_to_sma_20'] > 1.01:
            indicators['trend'] = 'UP'
        elif indicators['price_to_sma_20'] < 0.99:
            indicators['trend'] = 'DOWN'
        else:
            indicators['trend'] = 'FLAT'
        
        return indicators
    
    def get_signal_snapshot(self, greeks: Optional[Dict] = None, 
                           scores: Optional[Dict] = None) -> Dict:
        """
        Create a signal snapshot compatible with ML Observer.
        
        This format matches what feature_engineer.py expects.
        """
        indicators = self.calculate_all()
        if not indicators:
            return {}
        
        return {
            'indicators': indicators,
            'greeks': greeks or {
                'delta': 0.5,
                'gamma': 0.0,
                'theta': 0.0,
                'vega': 0.0
            },
            'scores': scores or {
                'signal_score': 0.0,
                'threshold': 0.5
            },
            'adaptive': {
                'persistence_elapsed': 0
            },
            'underlying_trend': indicators.get('trend', 'FLAT'),
            'timestamp': datetime.now().isoformat()
        }
    
    # === Private calculation methods ===
    
    def _rsi(self, prices: np.ndarray, period: int) -> float:
        if len(prices) < period + 1:
            return 50.0
        deltas = np.diff(prices[-period-1:])
        gains = np.where(deltas > 0, deltas, 0)
        losses = np.where(deltas < 0, -deltas, 0)
        avg_gain = np.mean(gains)
        avg_loss = np.mean(losses)
        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100 - (100 / (1 + rs))
    
    def _sma(self, data: np.ndarray, period: int) -> float:
        if len(data) < period:
            return float(data[-1]) if len(data) > 0 else 0.0
        return float(np.mean(data[-period:]))
    
    def _ema(self, data: np.ndarray, period: int) -> float:
        if len(data) < period:
            return float(data[-1]) if len(data) > 0 else 0.0
        multiplier = 2 / (period + 1)
        ema = float(data[-period])
        for price in data[-period+1:]:
            ema = (float(price) * multiplier) + (ema * (1 - multiplier))
        return ema
    
    def _macd(self, prices: np.ndarray) -> float:
        return self._ema(prices, 12) - self._ema(prices, 26)
    
    def _macd_signal(self, prices: np.ndarray) -> float:
        if len(prices) < 35:  # Need enough for MACD history
            return self._macd(prices)
        macd_values = []
        for i in range(max(26, len(prices) - 9), len(prices)):
            macd_values.append(self._ema(prices[:i+1], 12) - self._ema(prices[:i+1], 26))
        if len(macd_values) < 9:
            return self._macd(prices)
        return self._ema(np.array(macd_values), 9)
    
    def _bb_upper(self, prices: np.ndarray, period: int, std_dev: float) -> float:
        if len(prices) < period:
            return float(prices[-1])
        sma = self._sma(prices, period)
        std = float(np.std(prices[-period:]))
        return sma + (std * std_dev)
    
    def _bb_lower(self, prices: np.ndarray, period: int, std_dev: float) -> float:
        if len(prices) < period:
            return float(prices[-1])
        sma = self._sma(prices, period)
        std = float(np.std(prices[-period:]))
        return sma - (std * std_dev)
    
    def _atr(self, highs: np.ndarray, lows: np.ndarray, 
             closes: np.ndarray, period: int) -> float:
        if len(highs) < period + 1:
            return 0.0
        tr = []
        for i in range(-period, 0):
            hl = highs[i] - lows[i]
            hc = abs(highs[i] - closes[i-1]) if i > -len(closes) else 0
            lc = abs(lows[i] - closes[i-1]) if i > -len(closes) else 0
            tr.append(max(hl, hc, lc))
        return float(np.mean(tr))
    
    def _stochastic(self, highs: np.ndarray, lows: np.ndarray, 
                    closes: np.ndarray, period: int) -> float:
        if len(highs) < period:
            return 50.0
        lowest_low = float(np.min(lows[-period:]))
        highest_high = float(np.max(highs[-period:]))
        if highest_high == lowest_low:
            return 50.0
        return 100 * (closes[-1] - lowest_low) / (highest_high - lowest_low)
    
    def __repr__(self) -> str:
        return f"StreamingIndicators(ticks={self.tick_count}, buffer={len(self.price_buffer)})"
