"""
Unit Tests for Paper Trader Module
Tests: Order execution, P&L calculations, position management, slippage, risk management
"""
import pytest
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime
import threading

# Import the module under test
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from src.trading.paper_trader import PaperTrader, SLIPPAGE_CONFIG


class TestPaperTraderInit:
    """Test PaperTrader initialization"""
    
    def test_default_initialization(self):
        """Test default balance and stats initialization"""
        trader = PaperTrader()
        assert trader.balance == 500000.0
        assert trader.positions == {}
        assert trader.orders == []
        assert trader.enabled is True
        assert trader.stats['total_pnl'] == 0.0
        assert trader.stats['trades_today'] == 0
    
    def test_custom_balance(self):
        """Test initialization with custom balance"""
        trader = PaperTrader(initial_balance=100000.0)
        assert trader.balance == 100000.0
    
    def test_with_socketio(self):
        """Test initialization with SocketIO instance"""
        mock_sio = Mock()
        trader = PaperTrader(sio=mock_sio)
        assert trader.sio == mock_sio


class TestBuyExecution:
    """Test BUY order execution"""
    
    def test_simple_buy(self):
        """Test basic BUY execution"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        assert order_id is not None
        assert 'CRUDEOIL-CE' in trader.positions
        assert trader.positions['CRUDEOIL-CE']['qty'] == 10
        assert trader.positions['CRUDEOIL-CE']['avg_price'] == 100.0
        assert trader.balance == 99000.0  # 100000 - (100 * 10)
        assert trader.stats['entries_today'] == 1
    
    def test_buy_with_slippage(self):
        """Test BUY with slippage applied"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=1.5):
            order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        # Price should be 100 + 1.5 = 101.5
        assert trader.positions['CRUDEOIL-CE']['avg_price'] == 101.5
        assert trader.balance == 98985.0  # 100000 - (101.5 * 10)
    
    def test_buy_insufficient_balance(self):
        """Test BUY fails with insufficient balance"""
        trader = PaperTrader(initial_balance=500.0)
        
        order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        assert order_id is None
        assert 'CRUDEOIL-CE' not in trader.positions
        assert trader.balance == 500.0  # Unchanged
        # Audit: REJECTED row, not FILLED
        assert len(trader.orders) == 1
        assert trader.orders[0]['status'] == 'REJECTED'
        assert trader.orders[0]['reason'] == 'insufficient_balance'
        assert trader.orders[0]['event_phase'] == 'REJECTION'


class TestPaperAuditLifecycle:
    """SIGNAL → REJECTED must never look like FILLED execution."""

    def test_entry_quality_reject_reason_never_fills(self):
        trader = PaperTrader(initial_balance=100000.0)
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            order_id = trader.execute_signal(
                'BUY', 'CRUDEOIL16DEC267600CE', 184.05, qty=100, reason='entry_quality_reject'
            )
        assert order_id is None
        assert 'CRUDEOIL16DEC267600CE' not in trader.positions
        assert trader.balance == 100000.0
        assert len(trader.orders) == 1
        row = trader.orders[0]
        assert row['status'] == 'REJECTED'
        assert row['reason'] == 'entry_quality_reject'
        assert row['event_phase'] == 'REJECTION'
        assert row['side'] == 'BUY'
        assert row['pnl'] == 0.0

    def test_record_rejection_does_not_move_balance(self):
        trader = PaperTrader(initial_balance=100000.0)
        rid = trader.record_rejection(
            symbol='CRUDEOIL16DEC267600CE',
            side='BUY',
            reason='entry_quality_reject',
            price=184.05,
            qty=100,
            detail='flip_abort_after_PE_exit',
        )
        assert rid.startswith('PAPER-REJECT-')
        assert trader.balance == 100000.0
        assert trader.positions == {}
        row = trader.orders[0]
        assert row['status'] == 'REJECTED'
        assert row['event_phase'] == 'REJECTION'
        assert row['detail'] == 'flip_abort_after_PE_exit'

    def test_filled_buy_has_execution_phase(self):
        trader = PaperTrader(initial_balance=100000.0)
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            order_id = trader.execute_signal(
                'BUY', 'CRUDEOIL-CE', 100.0, qty=10, reason='EMA_TREND | VWAP+'
            )
        assert order_id is not None
        row = trader.orders[0]
        assert row['status'] == 'FILLED'
        assert row['event_phase'] == 'EXECUTION'
        assert row['reason'] == 'EMA_TREND | VWAP+'

    def test_record_order_fence_downgrades_filled_gate_reason(self):
        trader = PaperTrader(initial_balance=100000.0)
        trader._record_order(
            'PAPER-BAD-1', 'CRUDEOIL-CE', 'BUY', 100, 184.05,
            reason='entry_quality_reject', status='FILLED', event_phase='EXECUTION',
        )
        row = trader.orders[0]
        assert row['status'] == 'REJECTED'
        assert row['event_phase'] == 'REJECTION'
    
    def test_buy_averaging_up(self):
        """Test averaging up existing position"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 110.0, qty=10)
        
        # Average price: (100*10 + 110*10) / 20 = 105
        assert trader.positions['CRUDEOIL-CE']['qty'] == 20
        assert trader.positions['CRUDEOIL-CE']['avg_price'] == 105.0
        assert trader.stats['entries_today'] == 2
    
    def test_buy_disabled_trader(self):
        """Test BUY fails when trader is disabled"""
        trader = PaperTrader()
        trader.enabled = False
        
        order_id = trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        assert order_id is None


class TestSellExecution:
    """Test SELL order execution"""
    
    def test_simple_sell_profit(self):
        """Test SELL with profit"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            order_id = trader.execute_signal('SELL', 'CRUDEOIL-CE', 120.0, qty=10)
        
        assert order_id is not None
        assert 'CRUDEOIL-CE' not in trader.positions  # Position closed
        # P&L: (120 - 100) * 10 = 200
        assert trader.stats['total_pnl'] == 200.0
        assert trader.stats['win_count'] == 1
        assert trader.stats['trades_today'] == 1
        # Balance: 100000 - 1000 (buy) + 1200 (sell) = 100200
        assert trader.balance == 100200.0
    
    def test_simple_sell_loss(self):
        """Test SELL with loss"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.execute_signal('SELL', 'CRUDEOIL-CE', 80.0, qty=10)
        
        # P&L: (80 - 100) * 10 = -200
        assert trader.stats['total_pnl'] == -200.0
        assert trader.stats['loss_count'] == 1
        assert trader.stats['win_count'] == 0
    
    def test_sell_with_slippage(self):
        """Test SELL with slippage (executes at lower price)"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        with patch.object(trader, '_calculate_slippage', return_value=1.0):
            trader.execute_signal('SELL', 'CRUDEOIL-CE', 120.0, qty=10)
        
        # Executed at 120 - 1 = 119
        # P&L: (119 - 100) * 10 = 190
        assert trader.stats['total_pnl'] == 190.0
    
    def test_sell_no_position(self):
        """Test SELL fails when no position exists"""
        trader = PaperTrader()
        
        order_id = trader.execute_signal('SELL', 'CRUDEOIL-CE', 100.0, qty=10)
        
        assert order_id is None
    
    def test_partial_sell(self):
        """Test partial position exit"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=20)
            trader.execute_signal('SELL', 'CRUDEOIL-CE', 110.0, qty=10)
        
        # Remaining position
        assert trader.positions['CRUDEOIL-CE']['qty'] == 10
        # P&L: (110 - 100) * 10 = 100
        assert trader.stats['total_pnl'] == 100.0


class TestWinLossStreaks:
    """Test win/loss streak tracking"""
    
    def test_win_streak(self):
        """Test consecutive wins tracking"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            # 3 winning trades
            for i in range(3):
                trader.execute_signal('BUY', f'SYM{i}', 100.0, qty=10)
                trader.execute_signal('SELL', f'SYM{i}', 110.0, qty=10)
        
        assert trader.stats['current_streak'] == 3
        assert trader.stats['max_win_streak'] == 3
        assert trader.stats['streak_type'] == 'win'
    
    def test_loss_streak(self):
        """Test consecutive losses tracking"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            # 2 losing trades
            for i in range(2):
                trader.execute_signal('BUY', f'SYM{i}', 100.0, qty=10)
                trader.execute_signal('SELL', f'SYM{i}', 90.0, qty=10)
        
        assert trader.stats['current_streak'] == -2
        assert trader.stats['max_loss_streak'] == 2
        assert trader.stats['streak_type'] == 'loss'
    
    def test_streak_reset_on_opposite(self):
        """Test streak resets when opposite result occurs"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            # Win
            trader.execute_signal('BUY', 'SYM1', 100.0, qty=10)
            trader.execute_signal('SELL', 'SYM1', 110.0, qty=10)
            assert trader.stats['current_streak'] == 1
            
            # Loss - resets streak
            trader.execute_signal('BUY', 'SYM2', 100.0, qty=10)
            trader.execute_signal('SELL', 'SYM2', 90.0, qty=10)
            assert trader.stats['current_streak'] == -1


class TestWinRate:
    """Test win rate calculation"""
    
    def test_win_rate_calculation(self):
        """Test win rate is calculated correctly"""
        trader = PaperTrader(initial_balance=1000000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            # 3 wins, 1 loss = 75% win rate
            for i in range(3):
                trader.execute_signal('BUY', f'WIN{i}', 100.0, qty=10)
                trader.execute_signal('SELL', f'WIN{i}', 110.0, qty=10)
            
            trader.execute_signal('BUY', 'LOSS1', 100.0, qty=10)
            trader.execute_signal('SELL', 'LOSS1', 90.0, qty=10)
        
        assert trader.stats['win_count'] == 3
        assert trader.stats['loss_count'] == 1
        assert trader.stats['win_rate'] == 75.0


class TestSlippageCalculation:
    """Test slippage simulation"""
    
    def test_slippage_within_range(self):
        """Test slippage is within configured range"""
        trader = PaperTrader()
        
        for _ in range(100):
            slippage = trader._calculate_slippage()
            assert SLIPPAGE_CONFIG['min_slippage'] <= slippage <= SLIPPAGE_CONFIG['max_slippage'] * 1.5
    
    def test_slippage_disabled(self):
        """Test slippage returns 0 when disabled"""
        trader = PaperTrader()
        
        with patch.dict(SLIPPAGE_CONFIG, {'enabled': False}):
            slippage = trader._calculate_slippage()
            assert slippage == 0.0
    
    def test_volatile_slippage_higher(self):
        """Test volatile market has higher slippage"""
        trader = PaperTrader()
        
        normal_slippages = [trader._calculate_slippage(is_volatile=False) for _ in range(50)]
        volatile_slippages = [trader._calculate_slippage(is_volatile=True) for _ in range(50)]
        
        # On average, volatile should be higher
        assert sum(volatile_slippages) / len(volatile_slippages) >= sum(normal_slippages) / len(normal_slippages)


class TestRiskManagement:
    """Test risk management setup"""
    
    def test_risk_config_applied(self):
        """Test SL/TP are set from risk config"""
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
        
        pos = trader.positions['CRUDEOIL-CE']
        assert 'sl_price' in pos
        assert 'tp_price' in pos
        assert pos['tp_price'] == 140.0  # 100 * 1.40
        assert pos['partial_target_price'] == 120.0  # 100 * 1.20


class TestManualOrder:
    """Test manual order execution"""
    
    def test_manual_buy(self):
        """Test manual BUY order"""
        trader = PaperTrader(initial_balance=100000.0)
        trader.enabled = False  # Manual works even when disabled
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            order_id = trader.manual_order('BUY', 'CRUDEOIL-CE', 100.0, 10)
        
        assert order_id is not None
        assert 'CRUDEOIL-CE' in trader.positions
    
    def test_manual_invalid_side(self):
        """Test manual order with invalid side"""
        trader = PaperTrader()
        
        with pytest.raises(ValueError, match="side must be BUY or SELL"):
            trader.manual_order('HOLD', 'CRUDEOIL-CE', 100.0, 10)
    
    def test_manual_no_price(self):
        """Test manual order without price"""
        trader = PaperTrader()
        
        with pytest.raises(ValueError, match="price required"):
            trader.manual_order('BUY', 'CRUDEOIL-CE', None, 10)
    
    def test_manual_invalid_qty(self):
        """Test manual order with invalid quantity"""
        trader = PaperTrader()
        
        with pytest.raises(ValueError, match="qty must be positive"):
            trader.manual_order('BUY', 'CRUDEOIL-CE', 100.0, 0)


class TestReset:
    """Test account reset functionality"""
    
    def test_reset_clears_all(self):
        """Test reset clears positions, orders, and stats"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
            trader.execute_signal('SELL', 'CRUDEOIL-CE', 110.0, qty=10)
        
        trader.reset(new_balance=200000.0)
        
        assert trader.balance == 200000.0
        assert trader.positions == {}
        assert trader.orders == []
        assert trader.stats['total_pnl'] == 0.0
        assert trader.stats['trades_today'] == 0
        assert trader.stats['win_count'] == 0


class TestGetters:
    """Test getter methods"""
    
    def test_get_stats(self):
        """Test get_stats returns correct structure"""
        trader = PaperTrader(initial_balance=50000.0)
        
        stats = trader.get_stats()
        
        assert stats['success'] is True
        assert stats['balance'] == 50000.0
        assert 'stats' in stats
    
    def test_get_positions(self):
        """Test get_positions returns positions dict"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        positions = trader.get_positions()
        assert 'CRUDEOIL-CE' in positions
        assert positions['CRUDEOIL-CE']['qty'] == 10
        assert positions['CRUDEOIL-CE']['avg_price'] == 100.0
    
    def test_get_orders(self):
        """Test get_orders returns order history"""
        trader = PaperTrader(initial_balance=100000.0)
        
        with patch.object(trader, '_calculate_slippage', return_value=0.0):
            trader.execute_signal('BUY', 'CRUDEOIL-CE', 100.0, qty=10)
        
        orders = trader.get_orders()
        assert len(orders) == 1
        assert orders[0]['side'] == 'BUY'


class TestThreadSafety:
    """Test thread safety of paper trader"""
    
    def test_concurrent_orders(self):
        """Test concurrent order execution"""
        trader = PaperTrader(initial_balance=1000000.0)
        errors = []
        
        def place_order(symbol):
            try:
                with patch.object(trader, '_calculate_slippage', return_value=0.0):
                    trader.execute_signal('BUY', symbol, 100.0, qty=10)
            except Exception as e:
                errors.append(e)
        
        threads = [threading.Thread(target=place_order, args=(f'SYM{i}',)) for i in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        
        assert len(errors) == 0
        assert len(trader.positions) == 10
