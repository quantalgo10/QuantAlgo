"""
Example: How to Log Errors with Trading Context
This file demonstrates the new error logging capabilities
"""
import logging
from src.core.error_log_handler import log_with_context

logger = logging.getLogger(__name__)


# ========================================
# Example 1: Order Placement Error
# ========================================
def place_order_example():
    """Log an order placement error with full trading context"""
    try:
        # ... order placement code ...
        raise Exception("Insufficient margin")
    except Exception as e:
        log_with_context(
            logger,
            'ERROR',
            'Order placement failed',
            trading_context={
                'order_id': 'ORD20260103_001',
                'symbol': 'CRUDEOIL26FEB32500CE',
                'strategy': 'Iron Condor',
                'broker': 'AngelOne',
                'order_type': 'LIMIT',
                'quantity': 50,
                'price': 125.50,
                'market_price': 124.75,
                'account_balance': 50000,
                'required_margin': 75000
            },
            exc_info=True
        )


# ========================================
# Example 2: Greeks Calculation Error
# ========================================
def calculate_greeks_example():
    """Log a Greeks calculation error"""
    try:
        # ... Greeks calculation code ...
        raise ValueError("Invalid spot price")
    except Exception as e:
        log_with_context(
            logger,
            'ERROR',
            'Greeks calculation failed',
            trading_context={
                'symbol': 'NIFTY26JAN24000CE',
                'spot_price': None,  # This is the problem
                'strike': 24000,
                'expiry': '2026-01-30',
                'iv': 18.5
            },
            exc_info=True
        )


# ========================================
# Example 3: WebSocket Disconnection
# ========================================
def websocket_disconnect_example():
    """Log a WebSocket disconnection"""
    log_with_context(
        logger,
        'CRITICAL',
        'WebSocket disconnected unexpectedly',
        trading_context={
            'broker': 'AngelOne',
            'session_id': 'SESSION_123456',
            'active_subscriptions': 15,
            'uptime_minutes': 45,
            'reconnect_attempts': 3
        }
    )


# ========================================
# Example 4: Position Exit Failure
# ========================================
def exit_position_example():
    """Log a position exit failure"""
    try:
        # ... position exit code ...
        raise Exception("Order rejected by broker: Error code 105")
    except Exception as e:
        log_with_context(
            logger,
            'CRITICAL',  # CRITICAL because position couldn't be closed
            'Failed to exit position - manual intervention required',
            trading_context={
                'position_id': 'POS_20260103_001',
                'symbol': 'BANKNIFTY26JAN51000PE',
                'strategy': 'Short Straddle',
                'entry_price': 450.00,
                'current_price': 680.00,  # Deep loss
                'quantity': -50,
                'unrealized_pnl': -11500,
                'broker': 'AngelOne',
                'exit_reason': 'stop_loss_triggered'
            },
            exc_info=True
        )


# ========================================
# Example 5: Data Feed Error
# ========================================
def data_feed_error_example():
    """Log a data feed error"""
    log_with_context(
        logger,
        'ERROR',
        'Option chain data fetch failed',
        trading_context={
            'broker': 'AngelOne',
            'instrument': 'CRUDEOIL',
            'expiry': '2026-02-19',
            'api_endpoint': '/market-data/option-chain',
            'response_code': 429,  # Rate limited
            'retry_count': 5
        }
    )


# ========================================
# Example 6: Strategy Alert
# ========================================
def strategy_alert_example():
    """Log a strategy-specific alert"""
    log_with_context(
        logger,
        'ERROR',
        'Strategy risk threshold exceeded',
        trading_context={
            'strategy': 'Iron Condor',
            'max_loss_allowed': 5000,
            'current_loss': 6200,
            'open_positions': 4,
            'account_balance': 45000,
            'risk_percentage': 12.4,  # Exceeded 10% limit
            'action': 'auto_exit_triggered'
        }
    )


# ========================================
# Example 7: Integration in live_engine.py
# ========================================
"""
HOW TO INTEGRATE IN YOUR CODE:

# In live_engine.py (around line 318 where OrderValidator is used):

from src.core.error_log_handler import log_with_context

# Replace this:
logger.error(f"Order validation failed: {validation_result['reason']}")

# With this:
log_with_context(
    logger,
    'ERROR',
    f"Order validation failed: {validation_result['reason']}",
    trading_context={
        'order_id': order.get('id'),
        'symbol': order.get('tradingsymbol'),
        'strategy': order.get('strategy_name'),
        'broker': 'AngelOne',
        'order_type': order.get('ordertype'),
        'quantity': order.get('quantity'),
        'price': order.get('price'),
        'validation_error': validation_result['reason']
    }
)
"""


# ========================================
# What You Get:
# ========================================
"""
✅ Error Grouping: 
   - Similar errors grouped together
   - Shows "5× occurrences" badge
   - First and last occurrence timestamps

✅ Spike Detection:
   - Alerts via Telegram/Email if >5 errors in 5 minutes
   - Prevents alert spam (15-min cooldown)
   - Catches cascading failures early

✅ Trading Context:
   - Beautiful blue card in UI showing all context
   - Order ID, Symbol, Strategy, Broker visible
   - Market price, balance, and other trading data
   - Makes debugging 10x faster

✅ Example UI Output:
   
   ┌──────────────────────────────────────────────────────┐
   │ 🔴 ERROR  [5× occurrences]  • live_engine → place_order │
   │                                                          │
   │ Order placement failed: Insufficient margin              │
   │                                                          │
   │ 🕐 Last: 3:42 PM  First: 2:15 PM                        │
   └──────────────────────────────────────────────────────┘
   
   ↓ Click to expand ↓
   
   ┌──────────────────────────────────────────────────────┐
   │ 📊 Trading Context                                      │
   │ ┌────────────────┬────────────────┬────────────────┐  │
   │ │ Order ID       │ Symbol         │ Strategy       │  │
   │ │ ORD20260103_001│ CRUDEOIL26FEB..│ Iron Condor    │  │
   │ ├────────────────┼────────────────┼────────────────┤  │
   │ │ Broker         │ Market Price   │ Account Balance│  │
   │ │ AngelOne       │ ₹124.75        │ ₹50,000        │  │
   │ └────────────────┴────────────────┴────────────────┘  │
   │                                                          │
   │ 📄 Logger: src.engines.live_engine                      │
   │ 💻 Line: live_engine.py:325                             │
   │                                                          │
   │ ⚠️ Exception Details                                     │
   │ InsufficientMarginError: Required: ₹75,000             │
   │ Available: ₹50,000                                      │
   └──────────────────────────────────────────────────────┘
"""
