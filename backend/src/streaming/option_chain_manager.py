"""
Option Chain Manager
ATM/OTM/ITM strike calculation and option instrument lookup

Adapted for QuantAlgo from live trading script
"""
import logging
import time
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class OptionChainManager:
    """
    Manages option chain lookups and strike calculations.
    
    Features:
    - ATM/OTM/ITM strike calculation
    - Expiry date calculation (weekly/monthly)
    - Option instrument lookup with caching
    - Multi-exchange support (NFO, BFO, MCX)
    """
    
    # Strike intervals by underlying
    STRIKE_INTERVALS = {
        # NSE Indices
        'NIFTY': 50,
        'BANKNIFTY': 100,
        'FINNIFTY': 50,
        'MIDCPNIFTY': 25,
        # BSE Indices
        'SENSEX': 100,
        'BANKEX': 100,
        # MCX Commodities
        'CRUDEOIL': 50,
        'NATURALGAS': 5,
        'GOLD': 100,
        'GOLDM': 50,
        'SILVER': 500,
        'SILVERM': 250,
    }
    
    # Lot sizes
    LOT_SIZES = {
        'NIFTY': 75,
        'BANKNIFTY': 30,
        'FINNIFTY': 40,
        'MIDCPNIFTY': 75,
        'SENSEX': 20,
        'BANKEX': 30,
        'CRUDEOIL': 100,
        'NATURALGAS': 1250,
        'GOLD': 100,
        'GOLDM': 10,
        'SILVER': 30,
        'SILVERM': 5,
    }
    
    def __init__(self, smart_api=None, cache_expiry: int = 300):
        """
        Initialize Option Chain Manager.
        
        Args:
            smart_api: Angel One SmartConnect instance (optional for offline use)
            cache_expiry: Cache expiry in seconds (default 5 minutes)
        """
        self.smart_api = smart_api
        self.cache_expiry = cache_expiry
        self.option_chain_cache: Dict[str, Tuple[List[Dict], float]] = {}
    
    def get_strike_interval(self, symbol: str) -> int:
        """Get strike interval for a symbol"""
        return self.STRIKE_INTERVALS.get(symbol.upper(), 50)
    
    def get_lot_size(self, symbol: str) -> int:
        """Get lot size for a symbol"""
        return self.LOT_SIZES.get(symbol.upper(), 1)
    
    def get_atm_strike(self, spot_price: float, symbol: str = None, 
                       strike_diff: int = None) -> float:
        """
        Calculate ATM (At The Money) strike price.
        
        Args:
            spot_price: Current spot price
            symbol: Symbol name (for auto strike interval)
            strike_diff: Manual strike interval (overrides symbol lookup)
        
        Returns:
            ATM strike price
        """
        if strike_diff is None and symbol:
            strike_diff = self.get_strike_interval(symbol)
        strike_diff = strike_diff or 50
        
        return round(spot_price / strike_diff) * strike_diff
    
    def get_otm_strike(self, spot_price: float, option_type: str,
                       points_away: int = 1, symbol: str = None,
                       strike_diff: int = None) -> float:
        """
        Calculate OTM (Out of The Money) strike price.
        
        Args:
            spot_price: Current spot price
            option_type: 'CE' or 'PE'
            points_away: Number of strikes away from ATM
            symbol: Symbol name
            strike_diff: Strike interval
        
        Returns:
            OTM strike price
        """
        if strike_diff is None and symbol:
            strike_diff = self.get_strike_interval(symbol)
        strike_diff = strike_diff or 50
        
        atm = self.get_atm_strike(spot_price, symbol, strike_diff)
        
        if option_type.upper() == 'CE':
            return atm + (strike_diff * points_away)
        else:  # PE
            return atm - (strike_diff * points_away)
    
    def get_itm_strike(self, spot_price: float, option_type: str,
                       points_away: int = 1, symbol: str = None,
                       strike_diff: int = None) -> float:
        """
        Calculate ITM (In The Money) strike price.
        
        Args:
            spot_price: Current spot price
            option_type: 'CE' or 'PE'
            points_away: Number of strikes away from ATM
            symbol: Symbol name
            strike_diff: Strike interval
        
        Returns:
            ITM strike price
        """
        if strike_diff is None and symbol:
            strike_diff = self.get_strike_interval(symbol)
        strike_diff = strike_diff or 50
        
        atm = self.get_atm_strike(spot_price, symbol, strike_diff)
        
        if option_type.upper() == 'CE':
            return atm - (strike_diff * points_away)
        else:  # PE
            return atm + (strike_diff * points_away)
    
    def get_strike_by_strategy(self, spot_price: float, option_type: str,
                                strategy: str = 'ATM', symbol: str = None,
                                strike_diff: int = None) -> float:
        """
        Get strike based on strategy string.
        
        Args:
            spot_price: Current spot price
            option_type: 'CE' or 'PE'
            strategy: 'ATM', 'OTM1', 'OTM2', 'ITM1', 'ITM2'
            symbol: Symbol name
            strike_diff: Strike interval
        
        Returns:
            Target strike price
        """
        strategy = strategy.upper()
        
        if strategy == 'ATM':
            return self.get_atm_strike(spot_price, symbol, strike_diff)
        elif strategy.startswith('OTM'):
            points = int(strategy[3:]) if len(strategy) > 3 else 1
            return self.get_otm_strike(spot_price, option_type, points, symbol, strike_diff)
        elif strategy.startswith('ITM'):
            points = int(strategy[3:]) if len(strategy) > 3 else 1
            return self.get_itm_strike(spot_price, option_type, points, symbol, strike_diff)
        else:
            return self.get_atm_strike(spot_price, symbol, strike_diff)
    
    def get_nearest_expiry(self, symbol: str, exchange: str = 'NFO') -> str:
        """
        Get nearest expiry date for symbol.
        
        Args:
            symbol: Symbol name
            exchange: Exchange (NFO, BFO, MCX)
        
        Returns:
            Expiry date string in format 'DDMMMYY' (e.g., '02JAN25')
        """
        today = datetime.now()
        
        # Weekly expiry indices
        weekly_indices = ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'SENSEX', 'BANKEX']
        
        if symbol.upper() in weekly_indices:
            # Weekly expiry - find next Thursday (or Wednesday for FINNIFTY)
            expiry_day = 3  # Thursday
            if symbol.upper() == 'FINNIFTY':
                expiry_day = 1  # Tuesday
            
            days_ahead = expiry_day - today.weekday()
            if days_ahead <= 0:  # Already past this week's expiry
                days_ahead += 7
            
            expiry_date = today + timedelta(days=days_ahead)
        else:
            # Monthly expiry - last Thursday of month
            # Go to next month's first day
            if today.month == 12:
                next_month = today.replace(year=today.year + 1, month=1, day=1)
            else:
                next_month = today.replace(month=today.month + 1, day=1)
            
            # Go back to last day of current month
            last_day = next_month - timedelta(days=1)
            
            # Find last Thursday
            days_to_subtract = (last_day.weekday() - 3) % 7
            expiry_date = last_day - timedelta(days=days_to_subtract)
            
            # If expiry already passed, go to next month
            if expiry_date < today:
                if last_day.month == 12:
                    next_next_month = last_day.replace(year=last_day.year + 1, month=2, day=1)
                else:
                    next_next_month = last_day.replace(month=last_day.month + 2, day=1)
                last_day = next_next_month - timedelta(days=1)
                days_to_subtract = (last_day.weekday() - 3) % 7
                expiry_date = last_day - timedelta(days=days_to_subtract)
        
        return expiry_date.strftime('%d%b%y').upper()
    
    def build_option_symbol(self, underlying: str, strike: float,
                            option_type: str, expiry: str = None,
                            exchange: str = 'NFO') -> str:
        """
        Build option trading symbol.
        
        Args:
            underlying: Underlying symbol (NIFTY, BANKNIFTY, etc.)
            strike: Strike price
            option_type: 'CE' or 'PE'
            expiry: Expiry date (auto-calculated if None)
            exchange: Exchange
        
        Returns:
            Trading symbol (e.g., 'NIFTY02JAN25C21500')
        """
        if not expiry:
            expiry = self.get_nearest_expiry(underlying, exchange)
        
        # Format varies by exchange
        if exchange == 'MCX':
            # MCX format: CRUDEOIL16JAN26C5300
            return f"{underlying.upper()}{expiry}{option_type.upper()}{int(strike)}"
        else:
            # NFO/BFO format: NIFTY02JAN25C21500
            return f"{underlying.upper()}{expiry}{option_type.upper()}{int(strike)}"
    
    def find_option_instrument(self, symbol: str, strike: float,
                               option_type: str, expiry: str = None,
                               exchange: str = 'NFO') -> Optional[Dict]:
        """
        Find option instrument with token from Angel One API.
        
        Args:
            symbol: Underlying symbol
            strike: Strike price
            option_type: 'CE' or 'PE'
            expiry: Expiry date
            exchange: Exchange
        
        Returns:
            Dict with instrument details or None
        """
        if not self.smart_api:
            logger.error("SmartAPI not initialized — refusing mock instrument (fail-closed)")
            raise RuntimeError(
                "OptionChainManager requires SmartAPI; mock instruments are disabled"
            )
        
        try:
            if not expiry:
                expiry = self.get_nearest_expiry(symbol, exchange)
            
            option_symbol = self.build_option_symbol(symbol, strike, option_type, expiry, exchange)
            
            result = self.smart_api.searchScrip(exchange, option_symbol)
            
            if result and 'data' in result and result.get('data'):
                data = result['data'][0] if isinstance(result['data'], list) else result['data']
                return {
                    'symbol': data.get('tradingsymbol', option_symbol),
                    'token': data.get('symboltoken', data.get('token', '')),
                    'exchange': exchange,
                    'strike': strike,
                    'option_type': option_type,
                    'expiry': expiry,
                    'lot_size': data.get('lotsize', self.get_lot_size(symbol)),
                    'underlying': symbol
                }
            
            # Log API failure details
            if result and result.get('status') == False:
                error_msg = result.get('message', 'Unknown error')
                logger.warning(f"searchScrip failed for {option_symbol}: {error_msg}")
            
            return None
            
        except Exception as e:
            logger.error(f"Error finding option instrument {option_symbol}: {e}")
            return None
    
    def get_option_with_strategy(self, symbol: str, spot_price: float,
                                  option_type: str, strategy: str = 'ATM',
                                  exchange: str = 'NFO') -> Optional[Dict]:
        """
        Get option instrument based on strategy.
        
        Args:
            symbol: Underlying symbol
            spot_price: Current spot price
            option_type: 'CE' or 'PE'
            strategy: 'ATM', 'OTM1', 'OTM2', 'ITM1', 'ITM2'
            exchange: Exchange
        
        Returns:
            Option instrument dict or None
        """
        strike = self.get_strike_by_strategy(spot_price, option_type, strategy, symbol)
        return self.find_option_instrument(symbol, strike, option_type, exchange=exchange)
    
    def get_option_chain_strikes(self, symbol: str, spot_price: float,
                                  num_strikes: int = 5) -> Dict[str, List[float]]:
        """
        Get list of strikes around ATM.
        
        Args:
            symbol: Underlying symbol
            spot_price: Current spot price
            num_strikes: Number of strikes on each side
        
        Returns:
            Dict with 'ce_strikes' and 'pe_strikes' lists
        """
        strike_diff = self.get_strike_interval(symbol)
        atm = self.get_atm_strike(spot_price, symbol)
        
        ce_strikes = []
        pe_strikes = []
        
        for i in range(-num_strikes, num_strikes + 1):
            strike = atm + (i * strike_diff)
            if i >= 0:  # ATM and OTM for CE
                ce_strikes.append(strike)
            if i <= 0:  # ATM and OTM for PE
                pe_strikes.append(strike)
        
        return {
            'ce_strikes': sorted(ce_strikes),
            'pe_strikes': sorted(pe_strikes, reverse=True),
            'atm_strike': atm
        }
    
    def _mock_instrument(self, symbol: str, strike: float, option_type: str,
                         expiry: str, exchange: str) -> Dict:
        """Removed: mocks must not enter the trading instrument path."""
        raise RuntimeError(
            "Mock instruments are disabled; initialize SmartAPI and resolve real tokens"
        )
    
    def __repr__(self) -> str:
        api_status = "connected" if self.smart_api else "offline"
        return f"OptionChainManager(api={api_status})"
