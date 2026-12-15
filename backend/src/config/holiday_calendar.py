#!/usr/bin/env python3
"""
📅 INDIA EXCHANGE HOLIDAY CALENDAR v1.0
========================================

Comprehensive holiday calendar for Indian exchanges:
- NSE/NFO - National Stock Exchange
- BSE/BFO - Bombay Stock Exchange  
- MCX - Multi Commodity Exchange

Features:
- 2024-2026 holidays pre-loaded
- Weekend checking
- Custom holiday support
- Special trading sessions (Muhurat)
- Market timing adjustments

Usage:
    from src.config.holiday_calendar import HolidayCalendar, is_trading_day
    
    calendar = HolidayCalendar()
    
    # Check if today is a trading day
    if calendar.is_trading_day():
        print("Market is open today!")
    
    # Check specific date and exchange
    is_open = calendar.is_trading_day(
        date=datetime.date(2025, 1, 26),  # Republic Day
        exchange='NSE'
    )  # Returns False
"""

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class Exchange(Enum):
    """Supported exchanges"""
    NSE = "NSE"
    BSE = "BSE"
    MCX = "MCX"
    NFO = "NFO"  # NSE F&O
    BFO = "BFO"  # BSE F&O
    ALL = "ALL"


@dataclass
class Holiday:
    """Holiday definition"""
    date: date
    name: str
    exchanges: List[Exchange] = field(default_factory=lambda: [Exchange.ALL])
    is_partial: bool = False  # True for half-day trading
    notes: str = ""


class HolidayCalendar:
    """
    📅 INDIA EXCHANGE HOLIDAY CALENDAR
    
    Manages trading holidays for NSE, BSE, and MCX exchanges.
    Prevents trading on non-trading days to avoid failed orders.
    """
    
    def __init__(self, additional_holidays: List[Holiday] = None):
        """
        Initialize holiday calendar.
        
        Args:
            additional_holidays: Custom holidays to add
        """
        self._holidays: Dict[date, Holiday] = {}
        self._special_sessions: Dict[date, str] = {}
        
        # Load all holidays
        self._load_2024_holidays()
        self._load_2025_holidays()
        self._load_2026_holidays()
        
        # Add any custom holidays
        if additional_holidays:
            for holiday in additional_holidays:
                self.add_holiday(holiday)
        
        logger.info(f"📅 HolidayCalendar initialized with {len(self._holidays)} holidays")
    
    def _load_2024_holidays(self):
        """Load 2024 holidays (for historical reference)"""
        holidays_2024 = [
            Holiday(date(2024, 1, 26), "Republic Day"),
            Holiday(date(2024, 3, 8), "Maha Shivaratri"),
            Holiday(date(2024, 3, 25), "Holi"),
            Holiday(date(2024, 3, 29), "Good Friday"),
            Holiday(date(2024, 4, 11), "Id-ul-Fitr (Eid)"),
            Holiday(date(2024, 4, 14), "Dr. Ambedkar Jayanti"),
            Holiday(date(2024, 4, 17), "Ram Navami"),
            Holiday(date(2024, 4, 21), "Mahavir Jayanti"),
            Holiday(date(2024, 5, 1), "Maharashtra Day", [Exchange.NSE, Exchange.BSE]),
            Holiday(date(2024, 5, 23), "Buddha Purnima"),
            Holiday(date(2024, 6, 17), "Bakri Eid (Id-ul-Adha)"),
            Holiday(date(2024, 7, 17), "Muharram"),
            Holiday(date(2024, 8, 15), "Independence Day"),
            Holiday(date(2024, 8, 26), "Janmashtami"),
            Holiday(date(2024, 10, 2), "Mahatma Gandhi Jayanti"),
            Holiday(date(2024, 10, 12), "Dussehra"),
            Holiday(date(2024, 11, 1), "Diwali - Laxmi Pujan", is_partial=True, 
                   notes="Muhurat Trading: 18:15-19:30"),
            Holiday(date(2024, 11, 2), "Diwali Balipratipada"),
            Holiday(date(2024, 11, 15), "Guru Nanak Jayanti"),
            Holiday(date(2024, 12, 25), "Christmas"),
        ]
        
        for h in holidays_2024:
            self.add_holiday(h)
    
    def _load_2025_holidays(self):
        """Load 2025 holidays - Primary calendar year"""
        holidays_2025 = [
            # January
            Holiday(date(2025, 1, 26), "Republic Day"),
            
            # February
            Holiday(date(2025, 2, 26), "Maha Shivaratri"),
            
            # March
            Holiday(date(2025, 3, 14), "Holi"),
            Holiday(date(2025, 3, 31), "Idul Fitr (Eid-ul-Fitr)"),
            
            # April
            Holiday(date(2025, 4, 6), "Ram Navami"),
            Holiday(date(2025, 4, 10), "Mahavir Jayanti"),
            Holiday(date(2025, 4, 14), "Dr. Ambedkar Jayanti"),
            Holiday(date(2025, 4, 18), "Good Friday"),
            
            # May
            Holiday(date(2025, 5, 1), "Maharashtra Day", [Exchange.NSE, Exchange.BSE, Exchange.NFO, Exchange.BFO]),
            Holiday(date(2025, 5, 12), "Buddha Purnima"),
            
            # June
            Holiday(date(2025, 6, 7), "Bakri Eid (Eid-ul-Adha)"),
            
            # July
            Holiday(date(2025, 7, 6), "Muharram"),
            
            # August
            Holiday(date(2025, 8, 15), "Independence Day"),
            Holiday(date(2025, 8, 16), "Janmashtami"),
            
            # September
            Holiday(date(2025, 9, 5), "Milad-un-Nabi (Prophet's Birthday)"),
            
            # October
            Holiday(date(2025, 10, 2), "Mahatma Gandhi Jayanti"),
            Holiday(date(2025, 10, 21), "Dussehra (Vijaya Dashami)"),
            
            # November
            Holiday(date(2025, 11, 5), "Diwali Balipratipada"),
            Holiday(date(2025, 11, 4), "Diwali - Laxmi Pujan", is_partial=True,
                   notes="Muhurat Trading: 18:00-19:15"),
            
            # December
            Holiday(date(2025, 12, 25), "Christmas"),
        ]
        
        # Add special session for Muhurat trading
        self._special_sessions[date(2025, 11, 4)] = "Muhurat Trading: 18:00-19:15"
        
        for h in holidays_2025:
            self.add_holiday(h)
    
    def _load_2026_holidays(self):
        """Load 2026 holidays (tentative - subject to official notification)"""
        holidays_2026 = [
            # January
            Holiday(date(2026, 1, 26), "Republic Day"),
            
            # February  
            Holiday(date(2026, 2, 17), "Maha Shivaratri"),
            
            # March
            Holiday(date(2026, 3, 4), "Holi"),
            Holiday(date(2026, 3, 20), "Idul Fitr (Eid-ul-Fitr)"),
            Holiday(date(2026, 3, 26), "Ram Navami"),
            
            # April
            Holiday(date(2026, 4, 3), "Good Friday"),
            Holiday(date(2026, 4, 6), "Mahavir Jayanti"),
            Holiday(date(2026, 4, 14), "Dr. Ambedkar Jayanti"),
            
            # May
            Holiday(date(2026, 5, 1), "Maharashtra Day / Buddha Purnima"),
            Holiday(date(2026, 5, 27), "Bakri Eid (Eid-ul-Adha)"),
            
            # June
            Holiday(date(2026, 6, 26), "Muharram"),
            
            # August
            Holiday(date(2026, 8, 15), "Independence Day / Janmashtami"),
            Holiday(date(2026, 8, 26), "Milad-un-Nabi"),
            
            # October
            Holiday(date(2026, 10, 2), "Mahatma Gandhi Jayanti"),
            Holiday(date(2026, 10, 10), "Dussehra"),
            
            # November
            Holiday(date(2026, 10, 24), "Diwali Balipratipada"),
            Holiday(date(2026, 10, 23), "Diwali - Laxmi Pujan", is_partial=True,
                   notes="Muhurat Trading"),
            
            # December
            Holiday(date(2026, 12, 25), "Christmas"),
        ]
        
        for h in holidays_2026:
            self.add_holiday(h)
    
    def add_holiday(self, holiday: Holiday):
        """Add a holiday to the calendar"""
        self._holidays[holiday.date] = holiday
    
    def remove_holiday(self, holiday_date: date):
        """Remove a holiday from the calendar"""
        if holiday_date in self._holidays:
            del self._holidays[holiday_date]
    
    def get_holiday(self, check_date: date) -> Optional[Holiday]:
        """Get holiday details for a date, if it's a holiday"""
        return self._holidays.get(check_date)
    
    def is_weekend(self, check_date: date = None) -> bool:
        """Check if date is a weekend (Saturday=5, Sunday=6)"""
        if check_date is None:
            check_date = date.today()
        return check_date.weekday() >= 5
    
    def is_holiday(
        self, 
        check_date: date = None, 
        exchange: Exchange = Exchange.ALL
    ) -> Tuple[bool, Optional[str]]:
        """
        Check if date is a holiday for the given exchange.
        
        Args:
            check_date: Date to check (default: today)
            exchange: Exchange to check (default: ALL)
        
        Returns:
            Tuple of (is_holiday: bool, holiday_name: Optional[str])
        """
        if check_date is None:
            check_date = date.today()
        
        holiday = self._holidays.get(check_date)
        
        if holiday is None:
            return False, None
        
        # Check if holiday applies to this exchange
        if Exchange.ALL in holiday.exchanges:
            return True, holiday.name
        
        # Map derivative exchanges to their parent
        exchange_map = {
            Exchange.NFO: Exchange.NSE,
            Exchange.BFO: Exchange.BSE,
        }
        parent_exchange = exchange_map.get(exchange, exchange)
        
        if exchange in holiday.exchanges or parent_exchange in holiday.exchanges:
            return True, holiday.name
        
        return False, None
    
    def is_trading_day(
        self, 
        check_date: date = None, 
        exchange: str = None
    ) -> bool:
        """
        Check if the given date is a trading day.
        
        Args:
            check_date: Date to check (default: today)
            exchange: Exchange code as string (e.g., 'NSE', 'MCX')
        
        Returns:
            True if it's a trading day, False otherwise
        """
        if check_date is None:
            check_date = date.today()
        
        # Convert string to Exchange enum
        try:
            exchange_enum = Exchange(exchange.upper()) if exchange else Exchange.ALL
        except (ValueError, AttributeError):
            exchange_enum = Exchange.ALL
        
        # Weekend check
        if self.is_weekend(check_date):
            logger.debug(f"📅 {check_date} is a weekend")
            return False
        
        # Holiday check
        is_hol, holiday_name = self.is_holiday(check_date, exchange_enum)
        if is_hol:
            # Check if it's partial day (Muhurat trading)
            holiday = self._holidays.get(check_date)
            if holiday and holiday.is_partial:
                logger.info(f"📅 {check_date} is {holiday_name} (partial day: {holiday.notes})")
                return True  # Muhurat trading allowed
            
            logger.info(f"📅 {check_date} is {holiday_name} - NOT a trading day")
            return False
        
        return True
    
    def get_next_trading_day(
        self, 
        from_date: date = None, 
        exchange: str = None
    ) -> date:
        """
        Get the next trading day from the given date.
        
        Args:
            from_date: Starting date (default: today)
            exchange: Exchange code
        
        Returns:
            Next trading day
        """
        if from_date is None:
            from_date = date.today()
        
        next_day = from_date + timedelta(days=1)
        
        # Loop until we find a trading day (max 10 days to prevent infinite loop)
        for _ in range(10):
            if self.is_trading_day(next_day, exchange):
                return next_day
            next_day += timedelta(days=1)
        
        # Fallback: return next Monday if nothing found
        days_until_monday = (7 - next_day.weekday()) % 7 or 7
        return next_day + timedelta(days=days_until_monday)
    
    def get_previous_trading_day(
        self, 
        from_date: date = None, 
        exchange: str = None
    ) -> date:
        """Get the previous trading day from the given date."""
        if from_date is None:
            from_date = date.today()
        
        prev_day = from_date - timedelta(days=1)
        
        for _ in range(10):
            if self.is_trading_day(prev_day, exchange):
                return prev_day
            prev_day -= timedelta(days=1)
        
        return prev_day
    
    def get_holidays_in_month(
        self, 
        year: int, 
        month: int, 
        exchange: str = None
    ) -> List[Holiday]:
        """Get all holidays in a specific month."""
        holidays = []
        
        try:
            exchange_enum = Exchange(exchange.upper()) if exchange else Exchange.ALL
        except (ValueError, AttributeError):
            exchange_enum = Exchange.ALL
        
        for holiday_date, holiday in self._holidays.items():
            if holiday_date.year == year and holiday_date.month == month:
                # Check if applies to exchange
                if Exchange.ALL in holiday.exchanges or exchange_enum in holiday.exchanges:
                    holidays.append(holiday)
        
        return sorted(holidays, key=lambda h: h.date)
    
    def get_trading_days_in_month(
        self, 
        year: int, 
        month: int, 
        exchange: str = None
    ) -> int:
        """Count trading days in a specific month."""
        count = 0
        
        # Get first and last day of month
        first_day = date(year, month, 1)
        if month == 12:
            last_day = date(year + 1, 1, 1) - timedelta(days=1)
        else:
            last_day = date(year, month + 1, 1) - timedelta(days=1)
        
        current = first_day
        while current <= last_day:
            if self.is_trading_day(current, exchange):
                count += 1
            current += timedelta(days=1)
        
        return count
    
    def get_all_holidays(
        self, 
        year: int = None, 
        exchange: str = None
    ) -> List[Holiday]:
        """Get all holidays for a year."""
        if year is None:
            year = date.today().year
        
        try:
            exchange_enum = Exchange(exchange.upper()) if exchange else Exchange.ALL
        except (ValueError, AttributeError):
            exchange_enum = Exchange.ALL
        
        holidays = []
        for holiday_date, holiday in self._holidays.items():
            if holiday_date.year == year:
                if Exchange.ALL in holiday.exchanges or exchange_enum in holiday.exchanges:
                    holidays.append(holiday)
        
        return sorted(holidays, key=lambda h: h.date)
    
    def get_special_session(self, check_date: date) -> Optional[str]:
        """Check if there's a special trading session on this date."""
        return self._special_sessions.get(check_date)


# =============================================================================
# SINGLETON INSTANCE
# =============================================================================

_holiday_calendar: Optional[HolidayCalendar] = None


def get_holiday_calendar() -> HolidayCalendar:
    """Get or create the global holiday calendar instance."""
    global _holiday_calendar
    
    if _holiday_calendar is None:
        _holiday_calendar = HolidayCalendar()
    
    return _holiday_calendar


def is_trading_day(check_date: date = None, exchange: str = None) -> bool:
    """
    Convenience function to check if it's a trading day.
    
    Usage:
        from src.config.holiday_calendar import is_trading_day
        
        if is_trading_day():
            # Trade today
        
        if is_trading_day(date(2025, 1, 26), 'NSE'):
            # Check Republic Day for NSE
    """
    return get_holiday_calendar().is_trading_day(check_date, exchange)


# =============================================================================
# QUICK TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    calendar = HolidayCalendar()
    
    print("\n" + "="*60)
    print("INDIA EXCHANGE HOLIDAY CALENDAR")
    print("="*60)
    
    # Test today
    today = date.today()
    print(f"\n📅 Today ({today}): Trading Day = {calendar.is_trading_day()}")
    
    # Test known holidays
    test_dates = [
        (date(2025, 1, 26), "Republic Day 2025"),
        (date(2025, 8, 15), "Independence Day 2025"),
        (date(2025, 11, 4), "Diwali 2025 (Muhurat)"),
        (date(2025, 10, 2), "Gandhi Jayanti 2025"),
        (date(2025, 12, 25), "Christmas 2025"),
    ]
    
    print("\n🎯 Holiday Tests:")
    for test_date, name in test_dates:
        is_trading = calendar.is_trading_day(test_date)
        holiday = calendar.get_holiday(test_date)
        status = "✅ TRADING" if is_trading else "❌ CLOSED"
        print(f"   {test_date} ({name}): {status}")
        if holiday and holiday.is_partial:
            print(f"       ⚡ Special: {holiday.notes}")
    
    # Test weekend
    print("\n📆 Weekend Test:")
    # Find next Saturday
    next_sat = today + timedelta(days=(5 - today.weekday()) % 7)
    print(f"   {next_sat} (Saturday): Trading Day = {calendar.is_trading_day(next_sat)}")
    
    # List holidays for current year
    current_year = today.year
    all_holidays = calendar.get_all_holidays(current_year)
    print(f"\n📋 All Holidays in {current_year}:")
    for h in all_holidays:
        partial = " (Partial)" if h.is_partial else ""
        print(f"   {h.date}: {h.name}{partial}")
    
    # Trading days count
    print(f"\n📊 Trading Days Count:")
    for month in range(1, 13):
        try:
            count = calendar.get_trading_days_in_month(current_year, month)
            month_name = date(current_year, month, 1).strftime("%B")
            print(f"   {month_name} {current_year}: {count} trading days")
        except:
            pass
    
    # Next trading day
    print(f"\n➡️ Next trading day from today: {calendar.get_next_trading_day()}")
    print(f"⬅️ Previous trading day: {calendar.get_previous_trading_day()}")
    
    print("\n" + "="*60)
