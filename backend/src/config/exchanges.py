"""
🏦 EXCHANGE CONFIGURATION v1.0
==============================
Dynamic exchange configuration with market hours, instruments, and rules.
"""

import os
from datetime import time as dt_time
from typing import Any, Dict, List, Optional, Set
from enum import Enum
from dataclasses import dataclass, field


class Exchange(Enum):
    """Supported exchanges"""
    MCX = "MCX"
    NSE = "NSE"
    BSE = "BSE"
    NFO = "NFO"
    BFO = "BFO"
    CDS = "CDS"


class InstrumentType(Enum):
    """Instrument categories"""
    EQUITY = "EQ"
    FUTURES = "FUT"
    OPTIONS_CE = "CE"
    OPTIONS_PE = "PE"
    INDEX = "INDEX"
    COMMODITY = "COMMODITY"
    CURRENCY = "CURRENCY"


@dataclass
class ExchangeConfig:
    """Configuration for a single exchange"""
    
    code: Exchange
    name: str
    country: str = "India"
    currency: str = "INR"
    timezone: str = "Asia/Kolkata"
    
    # Market hours
    pre_open: dt_time = dt_time(9, 0)
    market_open: dt_time = dt_time(9, 15)
    market_close: dt_time = dt_time(15, 30)
    post_close: dt_time = dt_time(15, 45)
    
    # Trading rules
    lot_size_default: int = 1
    tick_size: float = 0.05
    circuit_limit_pct: float = 20.0
    
    # Supported instrument types
    instrument_types: Set[InstrumentType] = field(default_factory=set)
    
    # Popular instruments on this exchange
    popular_instruments: List[str] = field(default_factory=list)
    
    # API endpoint suffix (for broker integration)
    segment_code: str = ""
    
    # Rate limits
    orders_per_second: int = 10
    quotes_per_second: int = 50
    
    def is_market_open(self, current_time: dt_time) -> bool:
        """Check if market is currently open"""
        return self.market_open <= current_time <= self.market_close
    
    def is_pre_market(self, current_time: dt_time) -> bool:
        """Check if in pre-market session"""
        return self.pre_open <= current_time < self.market_open
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'code': self.code.value,
            'name': self.name,
            'currency': self.currency,
            'timezone': self.timezone,
            'market_open': self.market_open.isoformat(),
            'market_close': self.market_close.isoformat(),
            'lot_size': self.lot_size_default,
            'tick_size': self.tick_size,
            'instrument_types': [it.value for it in self.instrument_types],
            'popular_instruments': self.popular_instruments
        }


# =============================================================================
# EXCHANGE CONFIGURATIONS
# =============================================================================

EXCHANGES: Dict[Exchange, ExchangeConfig] = {
    
    Exchange.MCX: ExchangeConfig(
        code=Exchange.MCX,
        name="Multi Commodity Exchange",
        market_open=dt_time(9, 0),
        market_close=dt_time(23, 30),
        pre_open=dt_time(8, 55),
        post_close=dt_time(23, 35),
        lot_size_default=100,
        tick_size=1.0,
        circuit_limit_pct=9.0,
        instrument_types={InstrumentType.COMMODITY, InstrumentType.FUTURES, InstrumentType.OPTIONS_CE, InstrumentType.OPTIONS_PE},
        popular_instruments=["CRUDEOIL", "GOLD", "SILVER", "NATURALGAS", "COPPER", "ZINC", "ALUMINIUM"],
        segment_code="MCX"
    ),
    
    Exchange.NSE: ExchangeConfig(
        code=Exchange.NSE,
        name="National Stock Exchange",
        market_open=dt_time(9, 15),
        market_close=dt_time(15, 30),
        pre_open=dt_time(9, 0),
        post_close=dt_time(15, 45),
        lot_size_default=1,
        tick_size=0.05,
        circuit_limit_pct=20.0,
        instrument_types={InstrumentType.EQUITY, InstrumentType.INDEX},
        popular_instruments=["NIFTY", "BANKNIFTY", "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK"],
        segment_code="NSE"
    ),
    
    Exchange.NFO: ExchangeConfig(
        code=Exchange.NFO,
        name="NSE Futures & Options",
        market_open=dt_time(9, 15),
        market_close=dt_time(15, 30),
        pre_open=dt_time(9, 0),
        post_close=dt_time(15, 45),
        lot_size_default=50,  # Varies by instrument
        tick_size=0.05,
        circuit_limit_pct=20.0,
        instrument_types={InstrumentType.FUTURES, InstrumentType.OPTIONS_CE, InstrumentType.OPTIONS_PE},
        popular_instruments=["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"],
        segment_code="NFO"
    ),
    
    Exchange.BSE: ExchangeConfig(
        code=Exchange.BSE,
        name="Bombay Stock Exchange",
        market_open=dt_time(9, 15),
        market_close=dt_time(15, 30),
        pre_open=dt_time(9, 0),
        post_close=dt_time(15, 45),
        lot_size_default=1,
        tick_size=0.05,
        circuit_limit_pct=20.0,
        instrument_types={InstrumentType.EQUITY, InstrumentType.INDEX},
        popular_instruments=["SENSEX", "BANKEX"],
        segment_code="BSE"
    ),
    
    Exchange.BFO: ExchangeConfig(
        code=Exchange.BFO,
        name="BSE Futures & Options",
        market_open=dt_time(9, 15),
        market_close=dt_time(15, 30),
        pre_open=dt_time(9, 0),
        post_close=dt_time(15, 45),
        lot_size_default=10,
        tick_size=0.05,
        circuit_limit_pct=20.0,
        instrument_types={InstrumentType.FUTURES, InstrumentType.OPTIONS_CE, InstrumentType.OPTIONS_PE},
        popular_instruments=["SENSEX", "BANKEX"],
        segment_code="BFO"
    ),
    
    Exchange.CDS: ExchangeConfig(
        code=Exchange.CDS,
        name="Currency Derivatives",
        market_open=dt_time(9, 0),
        market_close=dt_time(17, 0),
        pre_open=dt_time(8, 55),
        post_close=dt_time(17, 5),
        lot_size_default=1000,
        tick_size=0.0025,
        circuit_limit_pct=3.0,
        instrument_types={InstrumentType.CURRENCY, InstrumentType.FUTURES, InstrumentType.OPTIONS_CE, InstrumentType.OPTIONS_PE},
        popular_instruments=["USDINR", "EURINR", "GBPINR", "JPYINR"],
        segment_code="CDS"
    ),
}


def get_exchange_config(exchange: Exchange) -> ExchangeConfig:
    """Get configuration for an exchange"""
    return EXCHANGES.get(exchange)


def get_all_exchanges() -> Dict[str, Dict]:
    """Get all exchange configurations as dict"""
    return {e.value: config.to_dict() for e, config in EXCHANGES.items()}


def get_active_exchanges() -> List[Exchange]:
    """Get exchanges that are currently open"""
    from datetime import datetime
    import pytz
    
    IST = pytz.timezone('Asia/Kolkata')
    now = datetime.now(IST).time()
    
    return [e for e, config in EXCHANGES.items() if config.is_market_open(now)]


# =============================================================================
# TRADING DAY VALIDATION (v2.0 - Holiday Calendar Integration)
# =============================================================================

def is_trading_day(exchange: Exchange = None) -> bool:
    """
    Check if today is a trading day (not weekend, not holiday).
    
    Args:
        exchange: Optional exchange to check. If None, checks all exchanges.
    
    Returns:
        True if trading is allowed today.
    """
    try:
        from src.config.holiday_calendar import get_holiday_calendar
        calendar = get_holiday_calendar()
        
        exchange_str = exchange.value if exchange else None
        return calendar.is_trading_day(exchange=exchange_str)
    except ImportError:
        # Fallback to weekend-only check if calendar not available
        from datetime import datetime
        return datetime.now().weekday() < 5


def is_market_open_now(exchange: Exchange) -> bool:
    """
    Check if market is currently open (time + trading day).
    
    Combines:
    1. Is today a trading day? (not weekend/holiday)
    2. Is current time within market hours?
    
    Args:
        exchange: Exchange to check
    
    Returns:
        True if market is open right now
    """
    from datetime import datetime
    import pytz
    
    # First check if today is a trading day
    if not is_trading_day(exchange):
        return False
    
    # Then check market hours
    config = get_exchange_config(exchange)
    if not config:
        return False
    
    IST = pytz.timezone('Asia/Kolkata')
    now = datetime.now(IST).time()
    
    return config.is_market_open(now)
