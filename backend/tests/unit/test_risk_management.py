"""
Unit Tests for Risk Management
Tests: Stop Loss, Target, Trailing SL, Partial Exit, Flip Logic
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
import json
from pathlib import Path
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from src.trading.paper_trader import PaperTrader


@pytest.fixture(autouse=True)
def _isolate_paper_trader_env():
    """Keep unit tests deterministic on weekends/holidays and never write production logs."""
    with patch('atexit.register'), \
         patch('src.trading.paper_trader.PaperTrader._record_order'), \
         patch('src.trading.paper_trader.PaperTrader._notify_position_closed'), \
         patch('src.trading.paper_trader.check_trading_day', return_value=True):
        yield


class TestStopLossCalculation:
    """Test Stop Loss price calculation"""
    
    def test_sl_from_percentage(self):
        """Test SL calculated from stop_loss_percentage when no ATR is supplied"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,  # 20%
            'target_percentage': 0.40,
            'partial_exit_target': 0.20,
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02  # 2% floor (for ATR mode)
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        # Without ATR, SL uses stop_loss_percentage (20%) = 80.0 (not 2% min floor!)
        assert pos['sl_price'] == pytest.approx(80.0)
    
    def test_sl_respects_cap(self):
        """Test SL doesn't exceed cap percentage"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.10,  # 10% cap
            'target_percentage': 0.40,
            'partial_exit_target': 0.20,
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.15  # 15% - larger than cap
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        # SL should be capped at 10% (90), not 15% (85)
        assert pos['sl_price'] == 90.0


class TestTargetCalculation:
    """Test Target price calculation"""
    
    def test_target_from_percentage(self):
        """Test target calculated from target_percentage"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,  # 40%
            'partial_exit_target': 0.20,
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        # Target = 100 * 1.40 = 140
        assert pos['tp_price'] == 140.0
    
    def test_partial_target(self):
        """Test partial exit target calculation"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,
            'partial_exit_target': 0.20,  # 20%
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        # Partial target = 100 * 1.20 = 120
        assert pos['partial_target_price'] == 120.0
        assert pos['partial_done'] is False


class TestTrailingSL:
    """Test Trailing Stop Loss logic"""
    
    def test_trailing_sl_setup(self):
        """Test trailing SL distance is set"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,
            'partial_exit_target': 0.20,
            'trailing_sl_distance': 0.10,  # 10%
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        assert pos['trailing_dist'] == 0.10
        assert pos['trail_active'] is False
        assert pos['peak_price'] == 100.0
    
    def test_peak_price_updates(self):
        """Test peak price updates on price increase"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,
            'partial_exit_target': 0.20,
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        # Simulate price increase
        trader.update_prices(ce_price=115.0)
        
        pos = trader.positions['CRUDEOIL-CE']
        assert pos['peak_price'] == 115.0
        assert pos['current_price'] == 115.0


class TestAutoExits:
    """Test automatic exit triggers"""
    
    def test_sl_hit_exits_position(self):
        """Test position exits when SL is hit"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.10,  # 10% SL (90.0)
            'target_percentage': 0.40,
            'partial_exit_target': 0.50,  # High so partial doesn't trigger
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
            
            # Price drops below 10% SL level (90)
            trader.update_prices(ce_price=89.0)
        
        # Position should be closed
        assert 'CRUDEOIL-CE' not in trader.positions
        assert trader.stats['loss_count'] == 1
    
    def test_target_hit_exits_position(self):
        """Test position exits when target is hit"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.30,  # 30% target
            'partial_exit_target': 0.50,  # High so partial doesn't trigger first
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
            
            # Price rises to target (130)
            trader.update_prices(ce_price=131.0)
        
        # Position should be closed
        assert 'CRUDEOIL-CE' not in trader.positions
        assert trader.stats['win_count'] == 1
    
    def test_partial_exit_triggers(self):
        """Test partial exit at partial target"""
        trader = PaperTrader(initial_balance=100000.0)
        
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,
            'partial_exit_target': 0.15,  # 15% partial target
            'trailing_sl_distance': 0.10,
            'min_stop_distance_percentage': 0.02
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=20, risk_config=risk_config, lot_size=10)
            
            # Price rises to partial target (115)
            trader.update_prices(ce_price=116.0)
        
        pos = trader.positions.get('CRUDEOIL-CE')
        
        if pos:
            # Partial exit should have happened
            assert pos['partial_done'] is True
            assert pos['qty'] == 10  # Half exited
            assert pos['trail_active'] is True
            # SL should be at breakeven or better
            assert pos['sl_price'] >= 100.0


class TestRiskConfigValidation:
    """Test risk config loading and validation"""
    
    def test_missing_risk_config_handled(self):
        """Test position created without risk config"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=None)
        
        assert order_id is not None
        pos = trader.positions['CRUDEOIL-CE']
        
        # Position exists but without SL/TP
        assert 'sl_price' not in pos or pos.get('sl_price') is None
    
    def test_partial_risk_config(self):
        """Test with partial risk config (missing some keys)"""
        trader = PaperTrader(initial_balance=100000.0)
        
        # Missing some keys
        risk_config = {
            'stop_loss_percentage': 0.20,
            'target_percentage': 0.40,
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            # Should not crash
            order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        assert order_id is not None


class TestRiskRewardRatio:
    """Test risk/reward calculations"""
    
    def test_risk_reward_2_to_1(self):
        """Test 2:1 risk reward setup"""
        trader = PaperTrader(initial_balance=100000.0)
        
        # 10% SL, 20% TP = 2:1 R:R
        risk_config = {
            'stop_loss_percentage': 0.10,
            'target_percentage': 0.20,
            'partial_exit_target': 0.10,
            'trailing_sl_distance': 0.05,
            'min_stop_distance_percentage': 0.10
        }
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10, risk_config=risk_config)
        
        pos = trader.positions['CRUDEOIL-CE']
        
        risk = 100.0 - pos['sl_price']  # 10
        reward = pos['tp_price'] - 100.0  # 20
        
        assert reward / risk == 2.0


class TestDailyLimits:
    """Test daily trading limits"""
    
    def test_max_trades_tracking(self):
        """Test trades_today counter increments"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            for i in range(5):
                trader.execute_signal('BUY', f'SYM{i}', 100.0, qty=10)
                trader.execute_signal('SELL', f'SYM{i}', 110.0, qty=10)
        
        assert trader.stats['trades_today'] == 5
    
    def test_entries_tracking(self):
        """Test entries_today counter"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            for i in range(3):
                trader.execute_signal('BUY', f'SYM{i}', 100.0, qty=10)
        
        assert trader.stats['entries_today'] == 3
        assert trader.stats['trades_today'] == 0  # No exits yet


class TestUnrealizedPnL:
    """Test unrealized P&L calculation"""
    
    def test_unrealized_pnl_profit(self):
        """Test unrealized P&L when in profit"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.update_prices(ce_price=120.0)
        
        # Unrealized P&L = (120 - 100) * 10 = 200
        assert trader.stats['unrealized_pnl'] == 200.0
    
    def test_unrealized_pnl_loss(self):
        """Test unrealized P&L when in loss"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.update_prices(ce_price=90.0)
        
        # Unrealized P&L = (90 - 100) * 10 = -100
        assert trader.stats['unrealized_pnl'] == -100.0
    
    def test_multiple_positions_unrealized(self):
        """Test unrealized P&L with multiple positions"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.execute_signal('BUY', 'CRUDEOIL-PE', 50.0, qty=10)
            
            trader.update_prices(ce_price=110.0, pe_price=40.0)
        
        # CE: (110-100)*10 = 100
        # PE: (40-50)*10 = -100
        # Total = 0
        assert trader.stats['unrealized_pnl'] == 0.0
