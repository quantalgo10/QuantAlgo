"""
Session API Router - Dynamic Instrument Selection

Endpoints:
- POST /api/session/start - Start trading session with selected instrument
- POST /api/session/stop - Stop current trading session
- GET /api/session/status - Get current session status
- GET /api/session/instruments - Get available instruments
"""

import logging
import asyncio
from typing import Optional
from pydantic import BaseModel
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from src.api.auth_deps import require_user_session_or_api_key

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/session", tags=["session"])

# 🔥 Import centralized session manager - SINGLE SOURCE OF TRUTH
from src.core.session_manager import session_manager


class SessionStartRequest(BaseModel):
    """Request body for starting a session"""
    exchange: str = "MCX"
    instrument: str = "CRUDEOIL"


class SessionStopRequest(BaseModel):
    """Request body for stopping a session"""
    reason: Optional[str] = "user_requested"
    # Stop even if positions are open (monitoring/SL/TP for them will be lost!)
    force: bool = False
    # Square off all open Live/Paper positions first, verify flat, then stop
    square_off_first: bool = False


def collect_open_positions(app_obj) -> list:
    """
    Return a list of currently open Live/Paper positions.

    Each item: {'source': 'live'|'paper', 'symbol': str, 'qty': int|None, 'side': str|None}
    Never raises; unknown/missing attributes are treated as "no position".
    """
    open_positions = []
    if app_obj is None:
        return open_positions

    ws = getattr(app_obj, 'ws', None)
    live_engine = getattr(ws, 'live_engine', None) if ws is not None else None
    if live_engine is not None:
        gt = getattr(live_engine, 'global_trader', None)
        if gt is not None and getattr(gt, 'current_trade', None):
            open_positions.append({
                'source': 'live',
                'symbol': getattr(gt, 'trade_symbol', None) or str(gt.current_trade),
                'qty': getattr(gt, 'trade_quantity', None),
                'side': str(gt.current_trade),
            })
        active = getattr(live_engine, 'active_positions', None)
        if isinstance(active, dict):
            known = {p['symbol'] for p in open_positions}
            for key, pos in active.items():
                pos = pos if isinstance(pos, dict) else {}
                sym = str(key)
                if sym in known:
                    continue
                try:
                    qty = int(pos.get('lots', 0) or 0) * int(pos.get('lot_size', 0) or 0) or None
                except (TypeError, ValueError):
                    qty = None
                open_positions.append({
                    'source': 'live',
                    'symbol': sym,
                    'qty': qty,
                    'side': pos.get('option_type'),
                })

    paper_trader = getattr(app_obj, 'paper_trader', None)
    positions = getattr(paper_trader, 'positions', None) if paper_trader is not None else None
    if isinstance(positions, dict):
        for sym, pos in positions.items():
            try:
                qty = int((pos or {}).get('qty', 0) or 0)
            except (TypeError, ValueError):
                qty = 0
            if qty > 0:
                open_positions.append({'source': 'paper', 'symbol': str(sym), 'qty': qty, 'side': 'LONG'})

    return open_positions


def _start_option_chain_worker(instrument: str, exchange: str):
    """
    Start option chain data collection for the selected instrument.
    
    - MCX (CRUDEOIL, etc.) → Reads from Redis (populated by option_chain_worker.py Docker container)
    - NSE/BSE (NIFTY, BANKNIFTY, etc.) → Calls option_chain_nse.py server to switch instrument
    """
    import os
    import requests
    
    NSE_INSTRUMENTS = {'NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX'}
    
    if instrument.upper() in NSE_INSTRUMENTS or exchange.upper() in ('NSE', 'NFO', 'BSE', 'BFO'):
        # Call NSE option chain server to switch instrument
        nse_server_url = os.getenv('NSE_OPTION_CHAIN_URL', 'http://localhost:8081')
        try:
            response = requests.post(
                f"{nse_server_url}/api/switch/{instrument.upper()}",
                timeout=10
            )
            if response.status_code == 200:
                logger.info(f"✅ NSE Option Chain server switched to {instrument}")
                return True
            else:
                logger.warning(f"⚠️ NSE Option Chain server switch failed: {response.text}")
                return False
        except requests.exceptions.ConnectionError:
            logger.warning(f"⚠️ NSE Option Chain server not reachable at {nse_server_url}")
            return False
        except Exception as e:
            logger.warning(f"⚠️ Failed to switch NSE Option Chain: {e}")
            return False
    else:
        # MCX instruments - data comes from Redis (populated by Docker worker)
        logger.info(f"📦 MCX Option chain for {instrument} handled by Docker worker")
        return True


def _stop_option_chain_worker():
    """No-op - Docker containers manage their own lifecycle."""
    pass


def get_current_session():
    """Get current session state (sync wrapper for session_manager)"""
    # Use sync restore to ensure session is loaded from Redis on first access
    return session_manager.get_session_sync()


def set_session_state(active: bool, exchange: str = None, instrument: str = None, 
                      session_info: dict = None):
    """
    Update session state via centralized session_manager.
    This is a sync wrapper that schedules the async update.
    
    Note: When called from async context, the update happens asynchronously.
    The in-memory state is updated immediately for consistency.
    """
    import asyncio
    from datetime import datetime
    import pytz
    
    # Always update in-memory state immediately for consistency
    session_manager._current_session['active'] = active
    session_manager._current_session['exchange'] = exchange
    session_manager._current_session['instrument'] = instrument
    session_manager._current_session['session_info'] = session_info
    
    if active:
        session_manager._current_session['started_at'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
    else:
        session_manager._current_session['started_at'] = None
    
    async def _do_async_update():
        """Async update for Redis and Socket.IO broadcast."""
        try:
            # Redis update
            import os
            import json
            r = session_manager._get_redis()
            data = {
                'active': active,
                'exchange': exchange,
                'instrument': instrument,
                'started_at': session_manager._current_session['started_at']
            }
            r.set('session:current', json.dumps(data))
            if active and instrument:
                r.set('session:last', json.dumps({
                    **data,
                    'saved_at': session_manager._current_session['started_at'],
                }))
            
            # Broadcast via Socket.IO
            await session_manager._broadcast_update()
        except Exception as e:
            logger.warning(f"Async session update failed: {e}")
    
    try:
        loop = asyncio.get_running_loop()
        # Already in async context - create task for async operations
        asyncio.create_task(_do_async_update())
    except RuntimeError:
        # No running loop - do sync Redis update only
        try:
            import os
            import json
            r = session_manager._get_redis()
            data = {
                'active': active,
                'exchange': exchange,
                'instrument': instrument,
                'started_at': session_manager._current_session['started_at']
            }
            r.set('session:current', json.dumps(data))
            if active and instrument:
                r.set('session:last', json.dumps({
                    **data,
                    'saved_at': session_manager._current_session['started_at'],
                }))
            logger.info(f"📦 Session stored in Redis: {instrument} on {exchange}")
        except Exception as e:
            logger.warning(f"Could not store session in Redis: {e}")


@router.post("/start")
async def start_session(
    body: SessionStartRequest,
    _http: Request,
    _auth: bool = Depends(require_user_session_or_api_key),
):
    """
    Start a new trading session with selected instrument.
    
    This endpoint:
    1. Validates the instrument exists
    2. Loads instrument config
    3. Initializes WebSocket with correct tokens
    4. Starts streaming data
    """
    # 🔒 Acquire lock to prevent race conditions
    async with session_manager._lock:
        try:
            from src.data.solid_symbol_manager import SolidSymbolManager, InstrumentConfig
            
            exchange = body.exchange.upper()
            instrument = body.instrument.upper()
            
            logger.info(f"🚀 Starting session: {instrument} on {exchange}")
            
            # Check if session already active
            session = session_manager._current_session
            if session['active']:
                current = f"{session['instrument']} on {session['exchange']}"
                return JSONResponse(
                    content={
                        'success': False,
                        'error': f'Session already active: {current}. Stop it first.',
                        'current_session': session
                    },
                    status_code=400
                )
            
            # Validate instrument is enabled
            config_loader = InstrumentConfig()
            if not config_loader.is_instrument_enabled(exchange, instrument):
                enabled = config_loader.get_enabled_instruments()
                return JSONResponse(
                    content={
                        'success': False,
                        'error': f'{instrument} on {exchange} is not enabled',
                        'enabled_instruments': enabled
                    },
                    status_code=400
                )
            
            # Initialize symbol manager for this instrument
            try:
                symbol_manager = SolidSymbolManager(instrument, exchange)
                session_info = symbol_manager.get_session_info()
            except Exception as e:
                logger.error(f"Failed to initialize symbol manager: {e}")
                return JSONResponse(
                    content={
                        'success': False,
                        'error': f'Failed to load instrument data: {str(e)}'
                    },
                    status_code=500
                )
            
            # Update session state
            set_session_state(
                active=True,
                exchange=exchange,
                instrument=instrument,
                session_info=session_info
            )
            
            # 📦 Start Option Chain Worker for this instrument
            # This populates Redis with option chain data for Performance page
            _start_option_chain_worker(instrument, exchange)
            
            # Import and initialize websocket with new instrument
            # Access functions via app object to avoid circular imports
            try:
                from mcx import app as mcx_app
                
                # Get the function from the module (avoids circular import at module level)
                import mcx
                if hasattr(mcx, 'initialize_websocket_for_session'):
                    ws = mcx.initialize_websocket_for_session(symbol_manager)
                else:
                    logger.error("initialize_websocket_for_session not found in mcx module")
                    ws = None
                
                if ws:
                    logger.info(f"✅ Session started: {instrument} on {exchange}")
                    
                    # Handle TWO-PHASE response
                    if session_info.get('awaiting_live_price'):
                        return {
                            'success': True,
                            'message': f'Session started for {instrument} on {exchange} (Phase 1 - awaiting live price)',
                            'phase': 1,
                            'awaiting_live_price': True,
                            'session': {
                                'instrument': instrument,
                                'exchange': exchange,
                                'atm_strike': None,
                                'expiry': None,
                                'tokens': session_info['tokens'],
                                'spot_token': session_info['tokens'][0] if session_info['tokens'] else None,
                                'note': 'ATM and options will be available after first live tick'
                            }
                        }
                    
                    # Full session info (Phase 2 or MCX with cached price)
                    # 🔧 FIX: Convert date objects to ISO strings for JSON serialization
                    expiry_str = None
                    if session_info.get('expiry'):
                        expiry = session_info['expiry']
                        if hasattr(expiry, 'isoformat'):
                            expiry_str = expiry.isoformat()
                        else:
                            expiry_str = str(expiry)
                    
                    return {
                        'success': True,
                        'message': f'Session started for {instrument} on {exchange}',
                        'phase': 2,
                        'awaiting_live_price': False,
                        'session': {
                            'instrument': instrument,
                            'exchange': exchange,
                            'atm_strike': session_info['atm_strike'],
                            'expiry': expiry_str,
                            'tokens': session_info['tokens'],
                            'futures': session_info['futures']['symbol'] if session_info.get('futures') else None,
                            'ce': session_info['ce']['symbol'] if session_info.get('ce') else None,
                            'pe': session_info['pe']['symbol'] if session_info.get('pe') else None
                        }
                    }
                else:
                    set_session_state(active=False)
                    return JSONResponse(
                        content={
                            'success': False,
                            'error': 'WebSocket initialization failed'
                        },
                        status_code=500
                    )
            except Exception as e:
                # Log full error for debugging
                logger.error(f"Error initializing WebSocket: {e}", exc_info=True)
                set_session_state(active=False)
                return JSONResponse(
                    content={
                        'success': False,
                        'error': f'WebSocket initialization error: {str(e)}'
                    },
                    status_code=500
                )
        
        except Exception as e:
            logger.error(f"Session start failed: {e}", exc_info=True)
            set_session_state(active=False)
            return JSONResponse(
                content={
                    'success': False,
                    'error': str(e)
                },
                status_code=500
            )


@router.post("/stop")
async def stop_session(
    body: SessionStopRequest = None,
    _http: Request = None,
    _auth: bool = Depends(require_user_session_or_api_key),
):
    """
    Stop the current trading session.
    
    This endpoint:
    1. Stops WebSocket connection
    2. Clears session state
    3. Allows starting a new session
    """
    # 🔒 Acquire lock to prevent race conditions
    async with session_manager._lock:
        try:
            session = session_manager._current_session
            if not session['active']:
                return {
                    'success': True,
                    'message': 'No active session to stop'
                }
            
            instrument = session['instrument']
            exchange = session['exchange']
            request = body  # keep existing field access below
            
            logger.info(f"🛑 Stopping session: {instrument} on {exchange}")

            # 🛡️ SAFETY: never orphan open positions (SL/TP/trailing monitoring dies with the websocket)
            force = bool(request.force) if request else False
            square_off_first = bool(request.square_off_first) if request else False
            try:
                from mcx import app as mcx_app
            except Exception:
                mcx_app = None
            open_positions = collect_open_positions(mcx_app)

            if open_positions and square_off_first:
                logger.warning(f"🛑 Squaring off {len(open_positions)} open position(s) before stopping session")
                try:
                    from src.services.scheduler import get_scheduler
                    scheduler = get_scheduler()
                    if getattr(scheduler, '_app_reference', None) is None and mcx_app is not None:
                        scheduler.set_app_reference(mcx_app)
                    exch_key = 'MCX' if str(exchange).upper() == 'MCX' else 'NSE'
                    await scheduler._square_off_job(exch_key)
                except Exception as sq_err:
                    logger.error(f"Square-off before stop failed: {sq_err}", exc_info=True)
                open_positions = collect_open_positions(mcx_app)
                if open_positions and not force:
                    return JSONResponse(
                        content={
                            'success': False,
                            'error': 'Square-off did not fully close all positions. Session NOT stopped.',
                            'code': 'SQUARE_OFF_INCOMPLETE',
                            'open_positions': open_positions,
                        },
                        status_code=409
                    )
            elif open_positions and not force:
                return JSONResponse(
                    content={
                        'success': False,
                        'error': (
                            f'{len(open_positions)} open position(s) exist. '
                            'Stopping the session would disable stop-loss/target monitoring. '
                            'Retry with square_off_first=true (recommended) or force=true.'
                        ),
                        'code': 'OPEN_POSITIONS',
                        'open_positions': open_positions,
                    },
                    status_code=409
                )
            elif open_positions and force:
                logger.warning(f"⚠️ FORCE STOP with {len(open_positions)} open position(s): {open_positions}")
            
            # Stop WebSocket
            try:
                import mcx
                if hasattr(mcx, 'stop_websocket_session'):
                    mcx.stop_websocket_session()
            except Exception as e:
                logger.warning(f"Error stopping websocket: {e}")
            
            # 🛑 Stop Option Chain Worker
            _stop_option_chain_worker()
            
            # Clear session state
            set_session_state(active=False)
            
            return {
                'success': True,
                'message': f'Session stopped for {instrument} on {exchange}',
                'reason': request.reason if request else 'user_requested'
            }
            
        except Exception as e:
            logger.error(f"Session stop failed: {e}", exc_info=True)
            return JSONResponse(
                content={
                    'success': False,
                    'error': str(e)
                },
                status_code=500
            )


@router.get("/last")
async def get_last_session_offer():
    """
    Last instrument after backend restart — FE Welcome "Resume CRUDEOIL?" prompt.

    Never auto-starts trading. User must POST /api/session/start explicitly.
    """
    try:
        last = session_manager.get_last_session()
        return {"success": True, **last}
    except Exception as e:
        logger.warning(f"session/last failed: {e}")
        return {"success": False, "offer_resume": False, "error": str(e)}


@router.get("/status")
async def get_session_status():
    """
    Get current session status.
    
    Returns:
    - Whether a session is active
    - Current instrument and exchange
    - Session info (tokens, ATM, expiry)
    """
    try:
        from datetime import datetime
        import pytz
        
        # 🔥 Restore session from Redis if backend just restarted
        session = get_current_session()
        
        # Get WebSocket status if available
        ws_status = None
        try:
            from mcx import app as mcx_app
            if hasattr(mcx_app, 'ws') and mcx_app.ws:
                ws = mcx_app.ws
                ws_status = {
                    'connected': getattr(ws, 'ws_connected', False),
                    'ticks_received': getattr(ws, 'ticks_received', 0),
                    'last_tick_type': getattr(ws, 'last_tick_type', None),
                    'atm_strike': getattr(ws, 'atm_strike', None),
                    'expiry': getattr(ws, 'expiry', None)
                }
        except Exception:
            pass
        
        # Check if backend recently restarted (for frontend staleness detection)
        backend_restart_at = None
        try:
            import redis
            r = redis.Redis.from_url(os.getenv('REDIS_URL', 'redis://localhost:6379/0'), decode_responses=True, socket_timeout=1)
            backend_restart_at = r.get('backend:restart_timestamp')
        except Exception:
            pass
        
        return {
            'active': session['active'],
            'exchange': session['exchange'],
            'instrument': session['instrument'],
            'started_at': session['started_at'],
            'session_info': session['session_info'],
            'websocket': ws_status,
            'backend_restart_at': backend_restart_at,  # Frontend can detect fresh restart
            'timestamp': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        }
        
    except Exception as e:
        logger.error(f"Session status failed: {e}", exc_info=True)
        return JSONResponse(
            content={
                'success': False,
                'error': str(e)
            },
            status_code=500
        )


@router.get("/instruments")
async def get_available_instruments():
    """
    Get list of available instruments.
    
    Returns:
    - All configured instruments by exchange
    - Which ones are enabled
    - Current market hours
    """
    try:
        from src.data.solid_symbol_manager import InstrumentConfig
        from datetime import datetime
        import pytz
        
        config = InstrumentConfig()
        
        # Get all enabled instruments
        enabled = config.get_enabled_instruments()
        
        # Get full config for detailed info
        exchanges_config = config._config.get('exchanges', {})
        
        result = {
            'exchanges': {},
            'enabled_count': 0,
            'total_count': 0
        }
        
        for exchange, exchange_data in exchanges_config.items():
            instruments_data = exchange_data.get('instruments', {})
            result['exchanges'][exchange] = {
                'name': exchange_data.get('name', exchange),
                'segment': exchange_data.get('segment', exchange),
                'instruments': []
            }
            
            for inst_name, inst_config in instruments_data.items():
                inst_info = {
                    'name': inst_name,
                    'display_name': inst_config.get('display_name', inst_name),
                    'enabled': inst_config.get('enabled', False),
                    'lot_size': inst_config.get('lot_size'),
                    'tick_size': inst_config.get('tick_size'),
                    'trading_hours': inst_config.get('trading_hours', {})
                }
                result['exchanges'][exchange]['instruments'].append(inst_info)
                result['total_count'] += 1
                if inst_info['enabled']:
                    result['enabled_count'] += 1
        
        result['timestamp'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
        
        return result
        
    except Exception as e:
        logger.error(f"Get instruments failed: {e}", exc_info=True)
        return JSONResponse(
            content={
                'success': False,
                'error': str(e)
            },
            status_code=500
        )
