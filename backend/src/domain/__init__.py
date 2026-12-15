"""
Domain Models Package

This package contains immutable domain models (frozen dataclasses) that represent
the core business entities of the trading platform:

- Position: An open trading position
- Trade: A completed trade (closed position)
- Order: A trading order
- Signal: A trading signal from strategy
- Tick: Market tick data (exchange-aware)

All domain models are:
- Immutable (frozen dataclasses)
- Validated on construction
- Type-hinted throughout

Exceptions:
- TradingError: Base exception for trading errors
- PositionError: Position state errors
- BrokerError: Broker API errors
- ConfigError: Configuration errors
"""

# Exceptions
from .exceptions import (
    TradingError,
    PositionError,
    BrokerError,
    ConfigError,
    DataError,
)

# Domain models will be exported here as they are implemented
# from .position import Position, Trade
# from .order import Order, OrderStatus
# from .signal import Signal, SignalDirection
# from .tick import Tick, TickType

__all__ = [
    # Exceptions
    "TradingError",
    "PositionError",
    "BrokerError",
    "ConfigError",
    "DataError",
    
    # Domain models (to be implemented in Tasks 1.2-1.5)
    # "Position",
    # "Trade",
    # "Order",
    # "OrderStatus",
    # "Signal",
    # "SignalDirection",
    # "Tick",
    # "TickType",
]
