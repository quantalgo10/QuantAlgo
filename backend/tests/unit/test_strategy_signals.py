"""
Unit Tests for Strategy Signal Generation
Tests: Signal scoring, threshold logic, direction gate, signal persistence
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
import json
from pathlib import Path
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))


class TestSignalScoring:
    """Test signal score calculation components"""
    
    def test_signal_weights_sum_to_one(self):
        """Verify signal weights sum to 1.0 for proper threshold comparison"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        weights = config.get('signal_weights', {})
        
        # Remove comment keys
        weight_values = [v for k, v in weights.items() if not k.startswith('_')]
        
        total = sum(weight_values)
        assert abs(total - 1.0) < 0.01, f"Weights sum to {total}, expected 1.0"
    
    def test_threshold_bounds(self):
        """Test threshold stays within min/max bounds"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        thresholds = config.get('signal_thresholds', {})
        
        base = thresholds.get('base_threshold', 0.50)
        min_t = thresholds.get('min_threshold', 0.40)
        max_t = thresholds.get('max_threshold', 0.70)
        
        assert min_t <= base <= max_t
        assert min_t > 0
        assert max_t < 1.0


class TestDirectionGate:
    """Test direction gate logic"""
    
    def test_gate_config_exists(self):
        """Test direction gate config is present"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        gate = config.get('direction_gate', {})
        
        assert 'enabled' in gate
        assert 'ema_fast_1m' in gate
        assert 'ema_slow_1m' in gate
        assert 'vwap_min_dist' in gate
        assert 'atr_min_pct' in gate
    
    def test_gate_ema_periods_valid(self):
        """Test EMA periods are sensible"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        gate = config.get('direction_gate', {})
        
        # Fast EMA should be shorter than slow
        assert gate['ema_fast_1m'] < gate['ema_slow_1m']
        assert gate['ema_fast_5m'] < gate['ema_slow_5m']
        
        # Periods should be positive
        assert gate['ema_fast_1m'] > 0
        assert gate['ema_slow_1m'] > 0


class TestAdaptiveThreshold:
    """Test adaptive threshold adjustments"""
    
    def test_iv_adjustments_defined(self):
        """Test IV-based threshold adjustments exist"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        adaptive = config.get('adaptive_threshold', {})
        iv_adj = adaptive.get('iv_adjustments', {})
        
        assert 'high_iv_penalty' in iv_adj
        assert 'low_iv_bonus' in iv_adj
        
        # High IV should increase threshold (penalty > 0)
        assert iv_adj['high_iv_penalty'] > 0
        # Low IV should decrease threshold (bonus < 0)
        assert iv_adj['low_iv_bonus'] < 0
    
    def test_regime_adjustments_defined(self):
        """Test market regime adjustments exist"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        adaptive = config.get('adaptive_threshold', {})
        regime_adj = adaptive.get('regime_adjustments', {})
        
        assert 'trending_bonus' in regime_adj
        assert 'volatile_penalty' in regime_adj
        assert 'ranging_penalty' in regime_adj
    
    def test_performance_adjustments(self):
        """Test P&L-based adjustments exist"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        adaptive = config.get('adaptive_threshold', {})
        perf_adj = adaptive.get('performance_adjustments', {})
        
        # Losing streak should increase threshold (be more selective)
        assert perf_adj.get('losing_streak_penalty', 0) > 0


class TestAdaptivePersistence:
    """Test adaptive signal persistence (confirmation time)"""
    
    def test_persistence_bounds(self):
        """Test persistence stays within bounds"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        persist = config.get('adaptive_persistence', {})
        
        base = persist.get('base_seconds', 15)
        min_s = persist.get('min_seconds', 5)
        max_s = persist.get('max_seconds', 60)
        
        assert min_s <= base <= max_s
        assert min_s >= 0
        assert max_s <= 120  # Reasonable upper bound
    
    def test_strong_signal_reduces_persistence(self):
        """Test strong signals have shorter confirmation time"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        persist = config.get('adaptive_persistence', {})
        score_adj = persist.get('score_adjustments', {})
        
        # Strong score should subtract time
        assert score_adj.get('strong_score_subtract', 0) > 0


class TestTechnicalIndicatorConfig:
    """Test technical indicator configuration"""
    
    def test_indicator_periods_valid(self):
        """Test indicator periods are sensible"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        indicators = config.get('technical_indicators', {})
        
        # Fast EMA < Slow EMA
        assert indicators['fast_ema_period'] < indicators['slow_ema_period']
        
        # RSI period typically 9-14
        assert 5 <= indicators['rsi_period'] <= 21
        
        # ATR period typically 14
        assert 7 <= indicators['atr_period'] <= 21
    
    def test_indicator_toggles_exist(self):
        """Test indicator enable/disable flags exist"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        indicators = config.get('technical_indicators', {})
        
        assert 'use_fast_ema' in indicators
        assert 'use_rsi' in indicators
        assert 'use_atr' in indicators
        assert 'use_vwap' in indicators


class TestRSIThresholds:
    """Test RSI overbought/oversold thresholds"""
    
    def test_rsi_thresholds_valid(self):
        """Test RSI thresholds are sensible"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        thresholds = config.get('signal_thresholds', {})
        
        oversold = thresholds.get('rsi_oversold', 30)
        overbought = thresholds.get('rsi_overbought', 70)
        
        # Valid RSI range
        assert 0 < oversold < 50
        assert 50 < overbought < 100
        assert oversold < overbought


class TestGreeksFilters:
    """Test options Greeks filters"""
    
    def test_delta_range_valid(self):
        """Test delta filter range is valid"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        greeks = config.get('greeks_filters', {})
        
        min_delta = greeks.get('min_delta', 0.15)
        max_delta = greeks.get('max_delta', 0.70)
        
        # Delta range 0-1
        assert 0 <= min_delta <= 1
        assert 0 <= max_delta <= 1
        assert min_delta < max_delta
    
    def test_iv_range_valid(self):
        """Test IV filter range is valid"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        greeks = config.get('greeks_filters', {})
        
        min_iv = greeks.get('min_iv', 0.05)
        max_iv = greeks.get('max_iv', 0.70)
        
        assert 0 < min_iv < max_iv
        assert max_iv <= 2.0  # 200% IV is extreme but possible


class TestReversalFlip:
    """Test reversal flip configuration"""
    
    def test_flip_config_exists(self):
        """Test reversal flip config is present"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        risk = config.get('risk_management', {})
        flip = risk.get('reversal_flip', {})
        
        assert 'enabled' in flip
        assert flip.get('mode') == 'dynamic_signal'
        assert 'min_loss_R' in flip
        assert 'min_hold_before_flip_seconds' in flip
        assert 'max_flips_per_day' in flip
    
    def test_flip_uses_dynamic_signal_gates(self):
        """Dynamic flip uses live opposite THR + R×stop — not a fixed score gate."""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        flip = config.get('risk_management', {}).get('reversal_flip', {})
        
        assert flip.get('mode') == 'dynamic_signal'
        assert 'flip_threshold' not in flip
        assert 'min_loss_to_flip' not in flip
        assert float(flip.get('min_loss_R', 0)) > 0
    
    def test_flip_limits_reasonable(self):
        """Test flip limits are reasonable"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        flip = config.get('risk_management', {}).get('reversal_flip', {})
        
        # Max flips per day should be limited
        assert 1 <= flip.get('max_flips_per_day', 3) <= 10
        
        # Min hold chop guard
        assert flip.get('min_hold_before_flip_seconds', 60) >= 30


class TestTradingSession:
    """Test trading session configuration"""
    
    def test_session_times_valid(self):
        """Test trading session times are valid"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        session = config.get('trading_session', {})
        
        assert 'start_time' in session
        assert 'end_time' in session
        assert 'eod_square_off_time' in session
        assert session.get('timezone') == 'Asia/Kolkata'
    
    def test_eod_before_end(self):
        """Test EOD square-off is before session end"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        session = config.get('trading_session', {})
        
        eod = session.get('eod_square_off_time', '23:25')
        end = session.get('end_time', '23:59')
        
        # EOD should be before end
        eod_mins = int(eod.split(':')[0]) * 60 + int(eod.split(':')[1])
        end_mins = int(end.split(':')[0]) * 60 + int(end.split(':')[1])
        
        assert eod_mins <= end_mins


class TestDataRequirements:
    """Test data requirements configuration"""
    
    def test_min_data_requirements(self):
        """Test minimum data requirements are set"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        data_req = config.get('data_requirements', {})
        
        min_data = data_req.get('min_data_for_signals', 20)
        
        # Need enough data for indicators
        assert min_data >= 14  # At least RSI period
    
    def test_graceful_startup_periods(self):
        """Test graceful startup periods match indicator periods"""
        config_path = Path('src/config/strategy_params.json')
        
        if not config_path.exists():
            pytest.skip("strategy_params.json not found")
        
        config = json.loads(config_path.read_text())
        
        indicators = config.get('technical_indicators', {})
        startup = config.get('data_requirements', {}).get('graceful_startup_periods', {})
        
        # RSI startup should match RSI period
        assert startup.get('rsi', 14) >= indicators.get('rsi_period', 9)
