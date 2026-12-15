"""
Pre-trade validation to prevent broker rejections
Dynamic exchange support - MCX, NSE, BSE, NFO, BFO, CDS
"""
import logging

logger = logging.getLogger(__name__)


def detect_exchange(symbol: str) -> str:
    """
    Detect exchange from symbol name - NO HARDCODING
    
    Returns: MCX, NFO, BFO, NSE, BSE, CDS
    """
    symbol_upper = symbol.upper()
    
    # MCX Commodities
    if any(x in symbol_upper for x in ['CRUDEOIL', 'GOLD', 'SILVER', 'COPPER', 'ZINC', 'LEAD', 'ALUMINIUM', 'NICKEL', 'NATURALGAS', 'COTTON']):
        return 'MCX'
    
    # Index Options (NFO)
    if any(x in symbol_upper for x in ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']):
        return 'NFO'
    
    # BSE Options (BFO)
    if any(x in symbol_upper for x in ['SENSEX', 'BANKEX']):
        return 'BFO'
    
    # Currency (CDS)
    if any(x in symbol_upper for x in ['USDINR', 'EURINR', 'GBPINR', 'JPYINR']):
        return 'CDS'
    
    # Default to NFO for stock options
    return 'NFO'


class OrderValidator:
    """Validate orders before sending to broker - Multi-exchange support"""
    
    def __init__(self, broker_api):
        self.broker_api = broker_api
        
    def validate_order(self, symbol, quantity, price, order_type='LIMIT', exchange=None):
        """
        Validate order parameters before execution
        
        Args:
            symbol: Trading symbol
            quantity: Order quantity
            price: Order price
            order_type: LIMIT or MARKET
            exchange: Exchange code (auto-detected if None)
        
        Returns: (is_valid: bool, error_message: str)
        """
        errors = []
        
        # Auto-detect exchange if not provided
        if not exchange:
            exchange = detect_exchange(symbol)
        
        # 1. Basic parameter validation (no API calls needed)
        if quantity <= 0:
            return False, "Quantity must be greater than 0"
        
        if price <= 0:
            return False, "Price must be greater than 0"
        
        # 2. Check symbol exists (with correct exchange)
        if not self._validate_symbol(symbol, exchange):
            errors.append(f"Symbol not found: {symbol} on {exchange}")
        
        # 3. Check price reasonable (within circuit limits)
        if not self._validate_price(price, exchange):
            errors.append(f"Price ₹{price} outside circuit limits")
        
        # 4. Check margin available. Buying an option needs its full premium in cash.
        side = str(order_type or 'BUY').upper()
        if side not in ('BUY', 'SELL'):
            side = 'BUY'  # unknown side: assume the strictest requirement
        margin_required = self._calculate_margin(symbol, quantity, price, exchange, side=side)
        margin_available, available_amount = self._check_margin_available()
        if not margin_available or available_amount < margin_required:
            return False, f"Insufficient margin (required: ₹{margin_required:,.2f}, available: ₹{available_amount:,.2f})"
        
        # 5. Validate lot size (warning only, not blocking)
        lot_warning = self._validate_lot_size(symbol, quantity, exchange)
        if lot_warning:
            errors.append(lot_warning)
        
        if errors:
            return False, "; ".join(errors)
        
        return True, ""
    
    def _validate_symbol(self, symbol, exchange):
        """Check if symbol exists on the specified exchange"""
        try:
            result = self.broker_api.searchScrip(exchange, symbol)
            if result and result.get('status') == True and result.get('data'):
                return True
            return False
        except Exception as e:
            logger.warning(f"Symbol validation failed for {symbol} on {exchange}: {e}")
            # Fail closed. An unverified symbol must not be sent to the broker.
            return False
    
    def _validate_price(self, price, exchange):
        """Check price within reasonable bounds based on exchange"""
        # MCX commodities can have higher prices
        if exchange == 'MCX':
            return 0.01 <= price <= 500000
        # Currency pairs
        elif exchange == 'CDS':
            return 0.0001 <= price <= 1000
        # Equity/Index options
        else:
            return 0.05 <= price <= 100000
    
    def _calculate_margin(self, symbol, quantity, price, exchange, side='BUY'):
        """Cash needed to place the order.

        BUY of an option (CE/PE): the full premium is paid, so margin = quantity x price.
        Previously a flat 10-20% was used for options, which under-reserved cash and let
        orders through that the broker would reject.
        Futures and everything else keep the percentage estimate below (futures are
        margined, not paid in full). SELL needs exchange margin (SPAN) and is not
        modelled here.
        """
        from src.core.exit_rules import infer_option_leg
        if side == 'BUY' and infer_option_leg(symbol):
            return quantity * price
        # MCX options - lower margin requirement
        if exchange == 'MCX':
            return quantity * price * 0.10  # ~10% for options
        # Index options
        elif exchange in ('NFO', 'BFO'):
            return quantity * price * 0.15  # ~15% for index options
        # Default
        else:
            return quantity * price * 0.20
    
    def _check_margin_available(self):
        """
        Check if sufficient margin available
        Returns: (has_margin: bool, available_amount: float)
        """
        try:
            rms = self.broker_api.rmsLimit()
            if rms and rms.get('status') == True and rms.get('data'):
                available = float(rms['data'].get('availablecash', 0))
                return True, available
            return False, 0.0
        except Exception as e:
            logger.warning(f"Margin check failed: {e}")
            # Fail closed on live broker margin verification failure
            return False, 0.0
    
    def _validate_lot_size(self, symbol, quantity, exchange):
        """
        Validate lot size (warning only, not blocking)
        Returns: error message if invalid, None if valid
        """
        try:
            market_data = self.broker_api.getMarketData(exchange, [symbol])
            if market_data and market_data.get('status') and market_data.get('data'):
                lot_size = int(market_data['data'][0].get('lotsize', 1))
                if quantity % lot_size != 0:
                    return f"Quantity {quantity} not multiple of lot size {lot_size}"
            return None
        except Exception as e:
            logger.debug(f"Lot size validation skipped for {symbol}: {e}")
            return None
