"""
Session Manager — ephemeral runtime, explicit resume offer

Design Philosophy:
- Runtime session is cleared on backend restart (no silent ghost risk)
- Last instrument/exchange is preserved in `session:last` for a Welcome "Resume?" prompt
- User must explicitly start/resume — never auto-bootstrap trades after restart
"""
import logging
import asyncio
import os
import json
import redis
from datetime import datetime
import pytz

logger = logging.getLogger(__name__)

class SessionManager:
    """
    Centralized manager for trading session state.

    Restart: clears live session + caches, but keeps `session:last` so FE can
    offer "Resume NIFTY?" without silently re-opening risk.
    """
    def __init__(self):
        # 🔒 Session lock to prevent race conditions during start/stop
        self._lock = asyncio.Lock()
        
        # In-memory session state (single source of truth during runtime)
        self._current_session = {
            'active': False,
            'exchange': None,
            'instrument': None,
            'started_at': None,
            'session_info': None
        }
        
        # Redis connection (lazy loaded)
        self._redis_client = None

    def _get_redis(self):
        """Lazy load Redis client"""
        if not self._redis_client:
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            self._redis_client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2)
        return self._redis_client

    def _remember_last_session(self, r=None):
        """Copy current/last instrument into session:last before clearing."""
        try:
            r = r or self._get_redis()
            payload = None
            raw = r.get('session:current')
            if raw:
                try:
                    payload = json.loads(raw)
                except Exception:
                    payload = None
            if not payload or not payload.get('instrument'):
                mem = self._current_session
                if mem.get('instrument'):
                    payload = {
                        'exchange': mem.get('exchange'),
                        'instrument': mem.get('instrument'),
                        'started_at': mem.get('started_at'),
                    }
            if payload and payload.get('instrument'):
                data = {
                    'exchange': payload.get('exchange') or 'MCX',
                    'instrument': payload.get('instrument'),
                    'started_at': payload.get('started_at'),
                    'saved_at': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat(),
                }
                r.set('session:last', json.dumps(data))
                logger.info(f"💾 Remembered last session for resume offer: {data.get('instrument')}")
        except Exception as e:
            logger.debug(f"Could not remember last session: {e}")

    def get_last_session(self) -> dict:
        """Return last instrument/exchange for FE resume offer (never auto-activates)."""
        try:
            r = self._get_redis()
            raw = r.get('session:last')
            if not raw:
                return {'offer_resume': False}
            data = json.loads(raw)
            instrument = data.get('instrument')
            if not instrument:
                return {'offer_resume': False}
            # Offer resume only shortly after a backend restart marker
            restart_ts = r.get('backend:restart_timestamp')
            offer = bool(restart_ts)
            return {
                'offer_resume': offer,
                'exchange': data.get('exchange') or 'MCX',
                'instrument': instrument,
                'started_at': data.get('started_at'),
                'saved_at': data.get('saved_at'),
                'backend_restarted': bool(restart_ts),
            }
        except Exception as e:
            logger.debug(f"get_last_session failed: {e}")
            return {'offer_resume': False}

    def clear_on_startup(self):
        """
        🔥 EPHEMERAL ARCHITECTURE: Clear ALL operational state on backend restart.
        
        Philosophy: Backend restart = Fresh slate
        - Clear trading session (user must explicitly restart)
        - Clear live data cache (prevents stale price bugs)
        - Clear option chain cache (prevents wrong ATM selection)
        - Keep auth sessions ONLY (login tokens in separate keys)
        - Keep session:last so Welcome can offer Resume {INSTRUMENT}?
        
        Called once when backend initializes to ensure fresh state.
        """
        try:
            r = self._get_redis()

            # 0. Remember last instrument BEFORE clearing (Resume prompt)
            self._remember_last_session(r)
            
            # 1. Clear trading session
            r.delete('session:current')
            logger.info("🧹 Cleared trading session")
            
            # 2. Clear live tick data (operational cache)
            cleared_ticks = r.delete(
                'latest_tick:CE', 'latest_tick:PE', 'latest_tick:FUTURES',
                'ce:latest_ticks', 'pe:latest_ticks', 'futures:latest_ticks'
            )
            logger.info(f"🧹 Cleared {cleared_ticks} tick cache keys")
            
            # 3. Clear option chain cache (prevents stale ATM)
            pattern_keys = r.keys('*:option_chain')
            if pattern_keys:
                cleared_chains = r.delete(*pattern_keys)
                logger.info(f"🧹 Cleared {cleared_chains} option chain caches")
            
            # 4. Clear signal snapshots (prevents showing stale signals)
            cleared_signals = r.delete(
                'signal_snapshot:CE', 'signal_snapshot:PE',
                'signal_history:CE', 'signal_history:PE'
            )
            logger.info(f"🧹 Cleared {cleared_signals} signal snapshot keys")
            
            # 5. Mark backend as freshly restarted (for frontend detection)
            r.setex('backend:restart_timestamp', 300, datetime.now().isoformat())
            
            logger.warning("⚠️ BACKEND RESTARTED - All operational state cleared")
            logger.warning("👉 User must manually start new trading session via frontend")
            
        except Exception as e:
            logger.warning(f"Could not clear operational cache from Redis: {e}")
        
        # Also clear in-memory state
        self._current_session = {
            'active': False,
            'exchange': None,
            'instrument': None,
            'started_at': None,
            'session_info': None
        }

    def get_session_sync(self) -> dict:
        """Get current session state synchronously (from memory)."""
        return self._current_session

    async def get_session(self) -> dict:
        """Get current session state (async version, from memory)."""
        return self._current_session

    async def set_session(self, active: bool, exchange: str = None, instrument: str = None, session_info: dict = None):
        """Update session state, save to Redis, and broadcast update"""
        async with self._lock:
            self._current_session['active'] = active
            self._current_session['exchange'] = exchange
            self._current_session['instrument'] = instrument
            self._current_session['session_info'] = session_info
            
            if active:
                self._current_session['started_at'] = datetime.now(pytz.timezone('Asia/Kolkata')).isoformat()
            else:
                self._current_session['started_at'] = None

            # Persist to Redis (for Docker workers like option_chain_worker to read)
            try:
                r = self._get_redis()
                data = {
                    'active': active,
                    'exchange': exchange,
                    'instrument': instrument,
                    'started_at': self._current_session['started_at']
                }
                r.set('session:current', json.dumps(data))
                if active and instrument:
                    r.set('session:last', json.dumps({
                        'exchange': exchange,
                        'instrument': instrument,
                        'started_at': self._current_session['started_at'],
                        'saved_at': datetime.now(pytz.timezone('Asia/Kolkata')).isoformat(),
                    }))
                logger.info(f"📦 Session saved to Redis: {instrument} on {exchange} (active={active})")
            except Exception as e:
                logger.warning(f"Could not store session in Redis: {e}")

            # Broadcast via Socket.IO
            await self._broadcast_update()

    async def _broadcast_update(self):
        """Emit session update to all connected clients"""
        try:
            from src.core.socket_server import sio
            data = {
                'active': self._current_session['active'],
                'exchange': self._current_session['exchange'],
                'instrument': self._current_session['instrument'],
                'started_at': self._current_session['started_at']
            }
            await sio.emit('session_update', data)
            logger.info("📢 Broadcasted session update")
        except Exception as e:
            logger.error(f"Failed to broadcast session update: {e}")

# Global singleton instance
session_manager = SessionManager()

# Helper accessors for backward compatibility or simple import
async def get_current_session():
    return await session_manager.get_session()
