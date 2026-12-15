"""
WebSocket Authentication Middleware
====================================
Secure WebSocket connections with JWT token validation.

Features:
- Token validation on connection
- User context injection
- Automatic disconnect on token expiry
- Rate limiting per connection

Usage:
    from src.core.ws_auth import authenticate_websocket, get_ws_user
    
    @sio.event
    async def connect(sid, environ, auth):
        user = await authenticate_websocket(sid, auth)
        if not user:
            raise ConnectionRefusedError("Authentication failed")
"""

import os
import jwt
import logging
from typing import Optional, Dict, Any
from datetime import datetime, timedelta
from dataclasses import dataclass
from functools import wraps

logger = logging.getLogger(__name__)

# Store authenticated sessions
_ws_sessions: Dict[str, 'WSSession'] = {}


@dataclass
class WSSession:
    """WebSocket session data"""
    sid: str
    user_id: str
    email: str
    role: str
    connected_at: datetime
    token_exp: datetime
    ip_address: str = ""
    user_agent: str = ""


def get_secret_key() -> str:
    """Get JWT secret key"""
    key = os.getenv("SECRET_KEY", "")
    if not key or len(key) < 32:
        raise ValueError("SECRET_KEY not configured or too short")
    return key


async def authenticate_websocket(
    sid: str,
    auth: Optional[Dict[str, Any]],
    environ: Optional[Dict] = None
) -> Optional[WSSession]:
    """
    Authenticate a WebSocket connection.
    
    Args:
        sid: Socket.IO session ID
        auth: Auth data from client (should contain 'token')
        environ: WSGI environ dict (for IP, user agent)
    
    Returns:
        WSSession if authenticated, None otherwise
    """
    if not auth:
        logger.warning(f"WS auth failed [{sid}]: No auth data provided")
        return None
    
    token = auth.get("token") or auth.get("access_token")
    if not token:
        logger.warning(f"WS auth failed [{sid}]: No token in auth data")
        return None
    
    # Remove 'Bearer ' prefix if present
    if token.startswith("Bearer "):
        token = token[7:]
    
    try:
        # Decode JWT token
        payload = jwt.decode(
            token,
            get_secret_key(),
            algorithms=["HS256"],
            options={"verify_exp": True}
        )
        
        # Extract user info
        user_id = payload.get("sub") or payload.get("user_id")
        email = payload.get("email", "")
        role = payload.get("role", "user")
        exp = payload.get("exp", 0)
        
        if not user_id:
            logger.warning(f"WS auth failed [{sid}]: No user_id in token")
            return None
        
        # Extract connection info from environ
        ip_address = ""
        user_agent = ""
        if environ:
            ip_address = environ.get("REMOTE_ADDR", "")
            # Handle X-Forwarded-For for proxied connections
            forwarded = environ.get("HTTP_X_FORWARDED_FOR", "")
            if forwarded:
                ip_address = forwarded.split(",")[0].strip()
            user_agent = environ.get("HTTP_USER_AGENT", "")[:200]
        
        # Create session
        session = WSSession(
            sid=sid,
            user_id=user_id,
            email=email,
            role=role,
            connected_at=datetime.utcnow(),
            token_exp=datetime.fromtimestamp(exp) if exp else datetime.utcnow() + timedelta(hours=24),
            ip_address=ip_address,
            user_agent=user_agent
        )
        
        # Store session
        _ws_sessions[sid] = session
        
        logger.info(f"WS authenticated [{sid}]: user={user_id}, role={role}, ip={ip_address}")
        return session
        
    except jwt.ExpiredSignatureError:
        logger.warning(f"WS auth failed [{sid}]: Token expired")
        return None
    except jwt.InvalidTokenError as e:
        logger.warning(f"WS auth failed [{sid}]: Invalid token - {e}")
        return None
    except Exception as e:
        logger.error(f"WS auth error [{sid}]: {e}")
        return None


def get_ws_user(sid: str) -> Optional[WSSession]:
    """Get authenticated user for a WebSocket session"""
    session = _ws_sessions.get(sid)
    
    if session:
        # Check if token has expired
        if datetime.utcnow() > session.token_exp:
            logger.info(f"WS session expired [{sid}]: user={session.user_id}")
            remove_ws_session(sid)
            return None
    
    return session


def remove_ws_session(sid: str):
    """Remove a WebSocket session (on disconnect)"""
    session = _ws_sessions.pop(sid, None)
    if session:
        logger.info(f"WS session removed [{sid}]: user={session.user_id}")


def get_active_sessions() -> Dict[str, WSSession]:
    """Get all active WebSocket sessions"""
    return _ws_sessions.copy()


def get_sessions_by_user(user_id: str) -> list:
    """Get all sessions for a specific user"""
    return [s for s in _ws_sessions.values() if s.user_id == user_id]


def disconnect_user(user_id: str) -> int:
    """
    Disconnect all sessions for a user.
    Returns number of sessions disconnected.
    """
    sids_to_remove = [sid for sid, s in _ws_sessions.items() if s.user_id == user_id]
    for sid in sids_to_remove:
        remove_ws_session(sid)
    return len(sids_to_remove)


def require_ws_auth(func):
    """
    Decorator to require WebSocket authentication for an event handler.
    
    Usage:
        @sio.event
        @require_ws_auth
        async def subscribe(sid, data):
            user = get_ws_user(sid)  # Guaranteed to exist
            ...
    """
    @wraps(func)
    async def wrapper(sid, *args, **kwargs):
        session = get_ws_user(sid)
        if not session:
            logger.warning(f"WS unauthorized access [{sid}]: {func.__name__}")
            return {"error": "Authentication required", "code": 401}
        return await func(sid, *args, **kwargs)
    return wrapper


def require_ws_role(required_role: str):
    """
    Decorator to require a specific role for WebSocket event.
    
    Usage:
        @sio.event
        @require_ws_role("admin")
        async def admin_broadcast(sid, data):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(sid, *args, **kwargs):
            session = get_ws_user(sid)
            if not session:
                return {"error": "Authentication required", "code": 401}
            
            # Check role hierarchy: admin > trader > user
            role_hierarchy = {"user": 0, "trader": 1, "admin": 2}
            user_level = role_hierarchy.get(session.role, 0)
            required_level = role_hierarchy.get(required_role, 0)
            
            if user_level < required_level:
                logger.warning(f"WS forbidden [{sid}]: {session.role} tried {required_role} action")
                return {"error": "Insufficient permissions", "code": 403}
            
            return await func(sid, *args, **kwargs)
        return wrapper
    return decorator


# Rate limiting for WebSocket events
_ws_rate_limits: Dict[str, list] = {}  # sid -> list of timestamps


def check_ws_rate_limit(sid: str, max_requests: int = 30, window_seconds: int = 60) -> bool:
    """
    Check if a WebSocket session has exceeded rate limits.
    
    Args:
        sid: Session ID
        max_requests: Maximum requests allowed in window
        window_seconds: Time window in seconds
    
    Returns:
        True if within limits, False if rate limited
    """
    now = datetime.utcnow().timestamp()
    cutoff = now - window_seconds
    
    if sid not in _ws_rate_limits:
        _ws_rate_limits[sid] = []
    
    # Remove old timestamps
    _ws_rate_limits[sid] = [ts for ts in _ws_rate_limits[sid] if ts > cutoff]
    
    # Check limit
    if len(_ws_rate_limits[sid]) >= max_requests:
        logger.warning(f"WS rate limit exceeded [{sid}]: {len(_ws_rate_limits[sid])}/{max_requests}")
        return False
    
    # Record this request
    _ws_rate_limits[sid].append(now)
    return True


def rate_limit_ws(max_requests: int = 30, window_seconds: int = 60):
    """
    Decorator to apply rate limiting to WebSocket events.
    
    Usage:
        @sio.event
        @rate_limit_ws(max_requests=10, window_seconds=1)
        async def high_frequency_event(sid, data):
            ...
    """
    def decorator(func):
        @wraps(func)
        async def wrapper(sid, *args, **kwargs):
            if not check_ws_rate_limit(sid, max_requests, window_seconds):
                return {"error": "Rate limit exceeded", "code": 429}
            return await func(sid, *args, **kwargs)
        return wrapper
    return decorator
