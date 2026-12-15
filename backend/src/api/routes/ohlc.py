"""
OHLC Data Routes
API endpoints for OHLC candlestick data.
"""
import logging
from datetime import datetime
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api", tags=["OHLC Data"])
logger = logging.getLogger(__name__)


def get_app():
    """Get FastAPI app instance"""
    from mcx import app
    return app


def _to_ist_iso(ts):
    """Convert timestamp to IST ISO string"""
    from mcx import _to_ist_iso as convert_fn
    return convert_fn(ts)


def _get_ohlc_data(interval: str = '1min', limit: int = 100):
    """Get OHLC data from WebSocket handler"""
    from mcx import get_ohlc_data
    return get_ohlc_data(interval=interval, limit=limit)


@router.get('/ohlc_data')
async def api_ohlc_data(interval: str = '1min', limit: int = 100):
    """API: OHLC Data for Charts"""
    try:
        ohlc_data = _get_ohlc_data(interval=interval, limit=limit)

        # Normalize timestamps to IST ISO strings for consistent display on charts
        def _norm_list(arr):
            out = []
            for rec in arr or []:
                rec = dict(rec)
                ts = rec.get('timestamp')
                if ts is not None:
                    rec['timestamp'] = _to_ist_iso(ts)
                out.append(rec)
            return out

        ohlc_data = {
            'fut': _norm_list(ohlc_data.get('fut')),
            'ce': _norm_list(ohlc_data.get('ce')),
            'pe': _norm_list(ohlc_data.get('pe')),
        }
        
        return {
            'status': 'success',
            'data': ohlc_data,
            'interval': interval,
            'limit': limit,
            'timestamp': datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"OHLC API error: {e}")
        return JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=500)


@router.get('/order_history')
async def api_order_history():
    """API: Consolidated Order History (Live + Paper)"""
    try:
        from mcx import get_live_orders
        app = get_app()
        
        # Get live orders
        live_orders = []
        try:
            orders_data = get_live_orders()
            if orders_data and 'orders' in orders_data:
                live_orders = orders_data['orders'][:20]
        except Exception as e:
            logger.warning(f"Could not fetch live orders: {e}")
        
        # Get paper trades from trading manager
        paper_trades = []
        try:
            if hasattr(app, 'trading_manager') and app.trading_manager:
                paper_trades = app.trading_manager.get_recent_trades(limit=20)
        except Exception as e:
            logger.warning(f"Could not fetch paper trades: {e}")
        
        return {
            'status': 'success',
            'data': {
                'live_orders': live_orders,
                'paper_trades': paper_trades,
                'total_live': len(live_orders),
                'total_paper': len(paper_trades)
            },
            'timestamp': datetime.now().isoformat()
        }
    except Exception as e:
        logger.error(f"Order History API error: {e}")
        return JSONResponse(content={'status': 'error', 'message': str(e)}, status_code=500)
