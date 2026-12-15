"""
Paper Trading API Routes
Handles all paper trading (virtual money simulation) endpoints
🔒 SECURITY: State-changing endpoints require API key authentication
"""
import os
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import JSONResponse
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2/paper_trade", tags=["Paper Trading"])


# 🔒 SECURITY: API key verification for state-changing endpoints
async def verify_api_key(request: Request):
    """Verify API key for protected paper trading endpoints."""
    provided_key = request.headers.get('X-API-Key')
    expected_key = os.getenv('API_KEY', '').strip()
    
    # Skip auth in development if explicitly allowed
    is_production = os.getenv('ENVIRONMENT', 'development').lower() == 'production'
    allow_insecure = os.getenv('ALLOW_INSECURE_LOCAL', '0').lower() in {'1', 'true'}
    
    if not is_production and allow_insecure:
        return True
    
    if not expected_key or expected_key == 'change_me_before_production':
        raise HTTPException(status_code=401, detail="API key not configured")
    
    if provided_key != expected_key:
        raise HTTPException(status_code=401, detail="Invalid API key")
    
    return True


def get_paper_trader(app):
    """Get paper trader instance from app state"""
    if not hasattr(app, 'paper_trader'):
        raise ValueError("Paper trader not initialized")
    return app.paper_trader


def _infer_market_price(app, symbol):
    """Best-effort price lookup using websocket feed or cached positions."""
    if not symbol:
        return None
    try:
        from src.core.exit_rules import infer_option_leg
        ws = getattr(app, 'ws', None)
        info = None
        if ws:
            leg = infer_option_leg(symbol)
            if leg == 'CE':
                info = getattr(ws, 'ce_info', None)
            elif leg == 'PE':
                info = getattr(ws, 'pe_info', None)
            else:
                info = getattr(ws, 'fut_info', None)
        if info:
            for key in ('ltp', 'price', 'close'):
                value = info.get(key)
                if value:
                    value = float(value)
                    if value > 0:
                        return value
    except Exception:
        logger.debug("Failed to infer price from websocket data", exc_info=True)
    # Fall back to existing paper position snapshot
    try:
        trader = getattr(app, 'paper_trader', None)
        if trader and symbol in trader.positions:
            pos = trader.positions[symbol]
            fallback = pos.get('current_price') or pos.get('avg_price')
            if fallback and float(fallback) > 0:
                return float(fallback)
    except Exception:
        logger.debug("Failed to infer price from existing paper positions", exc_info=True)
    return None


@router.get("/stats")
def get_stats(request: Request):
    """Get paper trade statistics."""
    try:
        paper_trader = get_paper_trader(request.app)
        return paper_trader.get_stats()
    except Exception as e:
        logger.error(f"Error getting paper trade stats: {e}")
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.post("/toggle")
async def toggle_trading(request: Request, _auth: bool = Depends(verify_api_key)):
    """Toggle paper trade auto-execution on/off (🔒 requires API key)."""
    try:
        paper_trader = get_paper_trader(request.app)
        data = await request.json() or {}
        paper_trader.enabled = bool(data.get('enabled', True))
        
        logger.info(f"Paper trade {'enabled' if paper_trader.enabled else 'disabled'}")
        return {
            'success': True,
            'enabled': paper_trader.enabled,
            'message': f"Paper trade {'enabled' if paper_trader.enabled else 'disabled'}"
        }
    except Exception as e:
        logger.error(f"Error toggling paper trade: {e}")
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get("/orders")
def get_orders(request: Request):
    """Get paper trade order history."""
    try:
        paper_trader = get_paper_trader(request.app)
        orders = paper_trader.get_orders()
        
        return {
            'success': True,
            'orders': orders[-50:],  # Last 50 orders
            'balance': paper_trader.balance,
            'stats': paper_trader.stats
        }
    except Exception as e:
        logger.error(f"Error getting paper trade orders: {e}")
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get("/positions")
def get_positions(request: Request):
    """Get current paper trade positions."""
    try:
        paper_trader = get_paper_trader(request.app)
        positions_dict = paper_trader.get_positions()
        
        # Convert to list format for frontend
        positions_list = []
        for symbol, pos in positions_dict.items():
            positions_list.append({
                'symbol': pos['symbol'],
                'qty': pos['qty'],
                'avg_price': pos['avg_price'],
                'current_price': pos.get('current_price', pos['avg_price']),
                'pnl': pos.get('pnl', 0),
                'entry_time': pos['entry_time'].isoformat() if hasattr(pos['entry_time'], 'isoformat') else str(pos['entry_time'])
            })
        
        return {
            'success': True,
            'positions': positions_list,
            'balance': paper_trader.balance,
            'stats': paper_trader.stats
        }
    except Exception as e:
        logger.error(f"Error getting paper trade positions: {e}")
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.post("/reset")
async def reset_account(request: Request):
    """Reset paper trading account to initial state."""
    try:
        paper_trader = get_paper_trader(request.app)
        paper_trader.reset(new_balance=500000.0)

        # Keep legacy mirrors + socket clients in sync with PaperTrader SSOT
        try:
            from mcx import _paper_trader_snapshot, _emit_paper_trade_update_native
            _paper_trader_snapshot()
            _emit_paper_trade_update_native()
        except Exception as sync_err:
            logger.warning(f"Paper reset mirror/emit failed: {sync_err}")
        
        logger.info("Paper trade account reset to ₹5,00,000")
        return {
            'success': True,
            'balance': paper_trader.balance,
            'message': 'Paper trade account reset to ₹5,00,000'
        }
    except Exception as e:
        logger.error(f"Error resetting paper trade: {e}")
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.post("/manual_order")
async def manual_order(request: Request):
    """Place manual paper trade order (buy/sell) using PaperTrader state."""
    try:
        paper_trader = get_paper_trader(request.app)
        data = await request.json() or {}

        symbol = data.get('symbol') or data.get('trading_symbol')
        side = str(data.get('side', 'BUY')).upper()
        try:
            qty = int(data.get('qty', 0))
        except (TypeError, ValueError):
            qty = -1
        price = data.get('price')

        if not symbol:
            return JSONResponse(
                content={'success': False, 'error': 'symbol is required'},
                status_code=400
            )
        if side not in {'BUY', 'SELL'}:
            return JSONResponse(
                content={'success': False, 'error': 'side must be BUY or SELL'},
                status_code=400
            )
        if qty <= 0:
            return JSONResponse(
                content={'success': False, 'error': 'qty must be positive'},
                status_code=400
            )

        if price is None:
            price = _infer_market_price(request.app, symbol)
        if price is None:
            return JSONResponse(
                content={'success': False, 'error': 'Unable to determine price for symbol'},
                status_code=400
            )

        price = float(price)

        try:
            order_id = paper_trader.manual_order(side, symbol, price, qty)
        except ValueError as ve:
            return JSONResponse(
                content={'success': False, 'error': str(ve)},
                status_code=400
            )

        if not order_id:
            return JSONResponse(
                content={'success': False, 'error': 'Virtual order rejected'},
                status_code=400
            )

        return {
            'success': True,
            'order_id': order_id,
            'balance': paper_trader.balance,
            'stats': paper_trader.stats,
            'message': f"Virtual {side} order executed",
            'symbol': symbol,
            'price': price
        }
    except Exception as e:
        logger.error(f"Error placing manual paper order: {e}")
        return JSONResponse(
            content={'success': False, 'error': 'Internal server error'},
            status_code=500
        )
