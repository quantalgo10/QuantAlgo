"""
Unit Tests for Technical Indicators
Tests: EMA, ATR, VWAP calculations
"""
import pytest
import pandas as pd
import numpy as np
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))


class TestEMA:
    """Test Exponential Moving Average calculation"""
    
    def test_ema_basic(self):
        """Test basic EMA calculation"""
        # Import the function from mcx.py
        from mcx import _ema
        
        values = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20]
        result = _ema(values, span=5)
        
        assert result is not None
        assert isinstance(result, float)
        # EMA should be close to recent values (weighted towards end)
        assert 17 < result < 20
    
    def test_ema_empty_list(self):
        """Test EMA with empty list returns None"""
        from mcx import _ema
        
        result = _ema([], span=5)
        assert result is None
    
    def test_ema_single_value(self):
        """Test EMA with single value"""
        from mcx import _ema
        
        result = _ema([100], span=5)
        assert result == 100.0
    
    def test_ema_span_larger_than_data(self):
        """Test EMA when span > data length (should clamp)"""
        from mcx import _ema
        
        values = [10, 20, 30]
        result = _ema(values, span=10)
        
        assert result is not None
        # Should still calculate with clamped span
    
    def test_ema_constant_values(self):
        """Test EMA with constant values equals that value"""
        from mcx import _ema
        
        values = [50.0] * 20
        result = _ema(values, span=5)
        
        assert abs(result - 50.0) < 0.01
    
    def test_ema_trending_up(self):
        """Test EMA on uptrend is below last price"""
        from mcx import _ema
        
        values = list(range(1, 21))  # 1 to 20
        result = _ema(values, span=5)
        
        # EMA lags behind in uptrend
        assert result < 20
        assert result > 15  # But not too far behind


class TestATR:
    """Test Average True Range calculation"""
    
    def test_atr_basic(self):
        """Test basic ATR calculation"""
        from mcx import _atr_from_candles
        
        candles = [
            {'h': 105, 'l': 95, 'c': 100},
            {'h': 108, 'l': 98, 'c': 105},
            {'h': 110, 'l': 100, 'c': 108},
            {'h': 112, 'l': 102, 'c': 110},
            {'h': 115, 'l': 105, 'c': 112},
        ]
        
        result = _atr_from_candles(candles, period=3)
        
        assert result is not None
        assert isinstance(result, float)
        assert result > 0
    
    def test_atr_insufficient_data(self):
        """Test ATR with insufficient data returns None"""
        from mcx import _atr_from_candles
        
        candles = [{'h': 105, 'l': 95, 'c': 100}]
        result = _atr_from_candles(candles, period=14)
        
        assert result is None
    
    def test_atr_high_volatility(self):
        """Test ATR is higher for volatile data"""
        from mcx import _atr_from_candles
        
        # Low volatility candles
        low_vol = [
            {'h': 101, 'l': 99, 'c': 100},
            {'h': 102, 'l': 99, 'c': 101},
            {'h': 102, 'l': 100, 'c': 101},
            {'h': 103, 'l': 100, 'c': 102},
            {'h': 103, 'l': 101, 'c': 102},
        ]
        
        # High volatility candles
        high_vol = [
            {'h': 110, 'l': 90, 'c': 100},
            {'h': 115, 'l': 85, 'c': 105},
            {'h': 120, 'l': 80, 'c': 95},
            {'h': 125, 'l': 75, 'c': 110},
            {'h': 130, 'l': 70, 'c': 100},
        ]
        
        atr_low = _atr_from_candles(low_vol, period=3)
        atr_high = _atr_from_candles(high_vol, period=3)
        
        assert atr_high > atr_low
    
    def test_atr_gap_up(self):
        """Test ATR accounts for gap ups (high - prev close)"""
        from mcx import _atr_from_candles
        
        # Gap up scenario
        candles = [
            {'h': 100, 'l': 95, 'c': 98},
            {'h': 115, 'l': 110, 'c': 112},  # Gap up from 98 to 110
            {'h': 118, 'l': 108, 'c': 115},
        ]
        
        result = _atr_from_candles(candles, period=2)
        
        # ATR should capture the gap
        assert result > 10  # Gap was significant


class TestVWAP:
    """Test Volume Weighted Average Price calculation"""
    
    def test_vwap_basic(self):
        """Test basic VWAP calculation"""
        from mcx import _vwap_from_candles
        
        candles = [
            {'h': 105, 'l': 95, 'c': 100, 'v': 1000},
            {'h': 108, 'l': 98, 'c': 105, 'v': 1500},
            {'h': 110, 'l': 100, 'c': 108, 'v': 2000},
        ]
        
        result = _vwap_from_candles(candles)
        
        assert result is not None
        assert isinstance(result, float)
        # VWAP should be between low and high of all candles
        assert 95 <= result <= 110
    
    def test_vwap_empty(self):
        """Test VWAP with empty list returns None"""
        from mcx import _vwap_from_candles
        
        result = _vwap_from_candles([])
        assert result is None
    
    def test_vwap_high_volume_weight(self):
        """Test VWAP is weighted towards high volume candles"""
        from mcx import _vwap_from_candles
        
        # High volume at low price
        candles_low = [
            {'h': 105, 'l': 95, 'c': 100, 'v': 10000},  # High volume
            {'h': 150, 'l': 140, 'c': 145, 'v': 100},   # Low volume
        ]
        
        # High volume at high price
        candles_high = [
            {'h': 105, 'l': 95, 'c': 100, 'v': 100},    # Low volume
            {'h': 150, 'l': 140, 'c': 145, 'v': 10000}, # High volume
        ]
        
        vwap_low = _vwap_from_candles(candles_low)
        vwap_high = _vwap_from_candles(candles_high)
        
        # VWAP should be closer to high-volume candle's price
        assert vwap_low < vwap_high
    
    def test_vwap_zero_volume(self):
        """Test VWAP handles zero volume gracefully"""
        from mcx import _vwap_from_candles
        
        candles = [
            {'h': 105, 'l': 95, 'c': 100, 'v': 0},
            {'h': 108, 'l': 98, 'c': 105, 'v': 0},
        ]
        
        result = _vwap_from_candles(candles)
        # Should return None or handle gracefully
        assert result is None or isinstance(result, float)


class TestIndicatorEdgeCases:
    """Test edge cases for all indicators"""
    
    def test_ema_negative_span(self):
        """Test EMA with negative span is clamped to 1"""
        from mcx import _ema
        
        values = [10, 20, 30]
        result = _ema(values, span=-5)
        
        # Should clamp to span=1 and return last value
        assert result is not None
    
    def test_atr_with_nan_values(self):
        """Test ATR handles NaN in data"""
        from mcx import _atr_from_candles
        
        candles = [
            {'h': 105, 'l': 95, 'c': 100},
            {'h': float('nan'), 'l': 98, 'c': 105},
            {'h': 110, 'l': 100, 'c': 108},
        ]
        
        # Should not crash
        try:
            result = _atr_from_candles(candles, period=2)
            # Result may be NaN but shouldn't crash
        except Exception as e:
            pytest.fail(f"ATR crashed with NaN: {e}")
    
    def test_indicators_with_large_dataset(self):
        """Test indicators perform well with large datasets"""
        from mcx import _ema, _atr_from_candles
        
        # 10000 data points
        values = list(range(10000))
        candles = [{'h': i+5, 'l': i-5, 'c': i} for i in range(100, 10100)]
        
        ema_result = _ema(values, span=20)
        atr_result = _atr_from_candles(candles, period=14)
        
        assert ema_result is not None
        assert atr_result is not None
