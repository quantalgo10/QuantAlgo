"""
Pytest Configuration and Shared Fixtures
"""
import pytest
import sys
import os
from pathlib import Path
from unittest.mock import Mock, patch

# Add backend to path
backend_dir = Path(__file__).parent.parent
sys.path.insert(0, str(backend_dir))
os.environ.setdefault("QUANTALGO_ENV", "test")

# Change to backend directory for config file access
os.chdir(backend_dir)


@pytest.fixture(autouse=True)
def _unit_test_trading_day_isolation(monkeypatch):
    """Ensure unit tests execute deterministically on weekends/holidays without touching prod logs.

    Individual tests that explicitly test holiday blocking can still patch
    `src.trading.paper_trader.check_trading_day` within their test body.
    """
    try:
        import src.trading.paper_trader as pt_mod
        monkeypatch.setattr(pt_mod, "check_trading_day", lambda exchange="MCX": True, raising=False)
    except Exception:
        pass
    yield


@pytest.fixture(scope="session")
def backend_path():
    """Return backend directory path"""
    return backend_dir


@pytest.fixture
def mock_redis():
    """Mock Redis connection"""
    with patch('redis.Redis') as mock:
        mock_instance = Mock()
        mock_instance.ping.return_value = True
        mock_instance.get.return_value = None
        mock_instance.set.return_value = True
        mock.return_value = mock_instance
        yield mock_instance


@pytest.fixture
def mock_postgres():
    """Mock PostgreSQL connection"""
    with patch('psycopg2.connect') as mock:
        mock_conn = Mock()
        mock_cursor = Mock()
        mock_cursor.fetchone.return_value = (1,)
        mock_conn.cursor.return_value = mock_cursor
        mock.return_value = mock_conn
        yield mock_conn


@pytest.fixture
def mock_questdb():
    """Mock QuestDB connection"""
    with patch('questdb.ingress.Sender') as mock:
        yield mock


@pytest.fixture
def sample_candles():
    """Sample OHLCV candle data for testing"""
    return [
        {'o': 100, 'h': 105, 'l': 95, 'c': 102, 'v': 1000, 't': 1700000000},
        {'o': 102, 'h': 108, 'l': 100, 'c': 106, 'v': 1200, 't': 1700000060},
        {'o': 106, 'h': 110, 'l': 104, 'c': 108, 'v': 1500, 't': 1700000120},
        {'o': 108, 'h': 112, 'l': 106, 'c': 110, 'v': 1100, 't': 1700000180},
        {'o': 110, 'h': 115, 'l': 108, 'c': 113, 'v': 1800, 't': 1700000240},
        {'o': 113, 'h': 118, 'l': 111, 'c': 116, 'v': 2000, 't': 1700000300},
        {'o': 116, 'h': 120, 'l': 114, 'c': 118, 'v': 1600, 't': 1700000360},
        {'o': 118, 'h': 122, 'l': 116, 'c': 120, 'v': 1400, 't': 1700000420},
        {'o': 120, 'h': 125, 'l': 118, 'c': 123, 'v': 1900, 't': 1700000480},
        {'o': 123, 'h': 128, 'l': 121, 'c': 126, 'v': 2200, 't': 1700000540},
    ]


@pytest.fixture
def sample_risk_config():
    """Sample risk management configuration"""
    return {
        'stop_loss_percentage': 0.20,
        'target_percentage': 0.40,
        'trailing_sl_percentage': 0.20,
        'trailing_sl_distance': 0.10,
        'partial_exit_percentage': 0.50,
        'partial_exit_target': 0.20,
        'daily_loss_cap': 2000,
        'max_trades_per_day': 6,
        'atr_multiplier_trending': 2.5,
        'atr_multiplier_ranging': 1.5,
        'min_stop_distance_percentage': 0.02
    }


@pytest.fixture
def sample_signal():
    """Sample trading signal"""
    return {
        'direction': 'CE',
        'score': 0.65,
        'threshold': 0.50,
        'components': {
            'price_momentum': 0.18,
            'greeks_edge': 0.15,
            'volatility_edge': 0.10,
            'volume_surge': 0.08,
            'oi_momentum': 0.05,
            'rsi_confirmation': 0.09
        },
        'timestamp': '2025-12-07T10:30:00'
    }


@pytest.fixture
def mock_broker_api():
    """Mock broker API responses"""
    mock = Mock()
    mock.get_positions.return_value = []
    mock.get_orders.return_value = []
    mock.place_order.return_value = {'order_id': 'TEST123', 'status': 'PLACED'}
    return mock


# Markers for test categories
def pytest_configure(config):
    config.addinivalue_line("markers", "unit: Unit tests")
    config.addinivalue_line("markers", "integration: Integration tests")
    config.addinivalue_line("markers", "slow: Slow running tests")
    config.addinivalue_line("markers", "requires_db: Tests requiring database")
    config.addinivalue_line("markers", "requires_redis: Tests requiring Redis")
