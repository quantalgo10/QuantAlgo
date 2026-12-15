"""
Signal Monitoring Routes
API endpoints for trading signal data.
"""
import logging
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter(prefix="/api", tags=["Signals"])
logger = logging.getLogger(__name__)


def get_app():
    """Get FastAPI app instance"""
    from mcx import app
    return app


def get_signal_monitor():
    """Get signal monitor instance"""
    from mcx import signal_monitor
    return signal_monitor


@router.get('/signals/monitor')
def api_signals_monitor(limit: int = 60):
    """Get signal monitoring data"""
    try:
        # 🛡️ v9.2: Bound limit to prevent memory abuse
        limit = min(max(1, limit), 1000)
        signal_monitor = get_signal_monitor()
        payload = signal_monitor.to_payload(limit=limit)
        return JSONResponse(content=payload)
    except Exception as e:
        logger.error(f"Error getting signal monitor data: {e}", exc_info=True)
        return JSONResponse(
            content={
                'error': str(e),
                'status': 'error',
                'message': 'Failed to retrieve signal monitor data'
            },
            status_code=500
        )


@router.get('/signals/history')
def api_signals_history(limit: int = 100):
    """Get historical signal data"""
    try:
        # 🛡️ v9.2: Bound limit to prevent memory abuse
        limit = min(max(1, limit), 1000)
        signal_monitor = get_signal_monitor()
        
        # Get history from signal monitor if available
        history = []
        if hasattr(signal_monitor, 'get_history'):
            history = signal_monitor.get_history(limit=limit)
        elif hasattr(signal_monitor, 'history'):
            history = list(signal_monitor.history)[-limit:]
        
        return {
            'success': True,
            'signals': history,
            'count': len(history)
        }
    except Exception as e:
        logger.error(f"Error getting signal history: {e}")
        return JSONResponse(
            content={'error': str(e), 'status': 'error'},
            status_code=500
        )


@router.get('/signals/latest')
def api_signals_latest():
    """Get latest CE and PE signals"""
    try:
        signal_monitor = get_signal_monitor()
        payload = signal_monitor.to_payload(limit=1)
        
        return {
            'success': True,
            'ce': payload.get('CE'),
            'pe': payload.get('PE'),
            'timestamp': payload.get('timestamp')
        }
    except Exception as e:
        logger.error(f"Error getting latest signals: {e}")
        return JSONResponse(
            content={'error': str(e), 'status': 'error'},
            status_code=500
        )
