"""Admin API Router - User Session Management & Analytics.

Provides endpoints for:
- Viewing active sessions
- Force logout sessions
- User management
- Authentication event history
- Dashboard statistics
- Instrument configuration management
- Runtime configuration (log level, feature flags)
"""

import json
import logging
import os
import secrets
import shutil
import time
import requests
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, status, Request, Response, Header
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from src.data.user_repository import UserRepository, get_repository
from src.utils.config import Config

logger = logging.getLogger(__name__)

# 📝 Admin Audit Logger (v9.2)
audit_logger = logging.getLogger('admin_audit')
if not audit_logger.handlers:
    # Create dedicated audit log file
    audit_log_path = Path(__file__).parent.parent.parent / 'logs' / 'admin_audit.log'
    audit_log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(audit_log_path, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(asctime)s | %(message)s'))
    audit_logger.addHandler(handler)
    audit_logger.setLevel(logging.INFO)


def log_admin_action(action: str, details: dict = None, request: Request = None):
    """
    📝 Log admin action for audit trail (v9.2)
    
    Args:
        action: Action name (e.g., 'CONFIG_UPDATE', 'USER_DELETE')
        details: Additional details dict
        request: FastAPI request for IP extraction
    """
    ip = "unknown"
    if request:
        ip = request.client.host if request.client else "unknown"
    
    log_entry = {
        'action': action,
        'ip': ip,
        'timestamp': datetime.now().isoformat(),
        'details': details or {}
    }
    audit_logger.info(json.dumps(log_entry))
    logger.info(f"📝 ADMIN AUDIT: {action} from {ip}")

router = APIRouter(prefix="/api/admin", tags=["Admin"])


# ============================================================================
# RUNTIME CONFIGURATION ENDPOINTS
# ============================================================================

class LogLevelRequest(BaseModel):
    level: str  # DEBUG, INFO, WARNING, ERROR, CRITICAL


@router.get('/log_level')
async def get_log_level():
    """Get current log level."""
    current_level = logging.getLogger().level
    level_name = logging.getLevelName(current_level)
    return {"level": level_name, "numeric": current_level}


# NOTE: POST /log_level endpoint is defined after verify_admin_session (line ~320)
# to avoid Pylance "undefined variable" warning


@router.get('/feature_flags')
async def get_feature_flags():
    """Get all feature flags and their current status."""
    flags = {
        "live_trading": os.getenv('FEATURE_LIVE_TRADING', 'true').lower() == 'true',
        "paper_trading": os.getenv('FEATURE_PAPER_TRADING', 'true').lower() == 'true',
        "notifications": os.getenv('FEATURE_NOTIFICATIONS', 'true').lower() == 'true',
        "greeks_api": os.getenv('FEATURE_GREEKS_API', 'true').lower() == 'true',
        "admin_dashboard": os.getenv('FEATURE_ADMIN_DASHBOARD', 'true').lower() == 'true',
    }
    return {"feature_flags": flags}


@router.get('/config')
async def get_runtime_config():
    """Get all runtime configuration (non-sensitive)."""
    return {
        "environment": os.getenv('ENVIRONMENT', 'development'),
        "debug": os.getenv('DEBUG', 'False').lower() == 'true',
        "log_level": logging.getLevelName(logging.getLogger().level),
        "cors_origins": os.getenv('CORS_ALLOWED_ORIGINS', '').split(','),
        "socketio": {
            "ping_interval": int(os.getenv('SOCKETIO_PING_INTERVAL', '25')),
            "ping_timeout": int(os.getenv('SOCKETIO_PING_TIMEOUT', '60')),
        },
        "feature_flags": {
            "live_trading": os.getenv('FEATURE_LIVE_TRADING', 'true').lower() == 'true',
            "paper_trading": os.getenv('FEATURE_PAPER_TRADING', 'true').lower() == 'true',
            "notifications": os.getenv('FEATURE_NOTIFICATIONS', 'true').lower() == 'true',
        }
    }


# -------------------------------------------------------------------------
# Admin Auth State (Redis-backed for persistence across restarts)
# -------------------------------------------------------------------------
# v2.0: OTP and sessions stored in Redis for HA deployments
# Falls back to in-memory if Redis unavailable

import redis as sync_redis

def _get_redis() -> sync_redis.Redis:
    """Get Redis connection for OTP storage"""
    redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
    return sync_redis.from_url(redis_url, decode_responses=True)

def _get_otp_from_redis() -> tuple:
    """Get OTP and expiry from Redis (or memory fallback)"""
    try:
        r = _get_redis()
        code = r.get("admin:otp:code")
        expires = r.get("admin:otp:expires")
        if code and expires:
            return code, float(expires)
    except Exception as e:
        logger.debug(f"Redis OTP fetch failed, using memory: {e}")
    # Fallback to memory
    return ADMIN_OTP_CACHE.get("code"), ADMIN_OTP_CACHE.get("expires_at", 0)

def _set_otp_in_redis(code: str, expires_at: float):
    """Store OTP in Redis with expiry"""
    try:
        r = _get_redis()
        ttl = int(expires_at - time.time())
        r.setex("admin:otp:code", ttl, code)
        r.setex("admin:otp:expires", ttl, str(expires_at))
        logger.debug("✅ OTP stored in Redis")
    except Exception as e:
        logger.warning(f"Redis OTP store failed, using memory: {e}")
    # Always also store in memory as fallback
    ADMIN_OTP_CACHE["code"] = code
    ADMIN_OTP_CACHE["expires_at"] = expires_at

def _clear_otp():
    """Clear OTP from both Redis and memory"""
    try:
        r = _get_redis()
        r.delete("admin:otp:code", "admin:otp:expires")
    except Exception:
        pass
    ADMIN_OTP_CACHE.clear()

def _get_session_from_redis(token: str) -> float:
    """Get session expiry from Redis"""
    try:
        r = _get_redis()
        expires = r.get(f"admin:session:{token}")
        if expires:
            return float(expires)
    except Exception:
        pass
    return ADMIN_SESSIONS.get(token, 0)

def _set_session_in_redis(token: str, expires_at: float):
    """Store session in Redis"""
    try:
        r = _get_redis()
        ttl = int(expires_at - time.time())
        r.setex(f"admin:session:{token}", ttl, str(expires_at))
    except Exception:
        pass
    ADMIN_SESSIONS[token] = expires_at

def _delete_session(token: str):
    """Delete session from Redis and memory"""
    try:
        r = _get_redis()
        r.delete(f"admin:session:{token}")
    except Exception:
        pass
    ADMIN_SESSIONS.pop(token, None)

# Legacy in-memory fallback
ADMIN_OTP_CACHE: Dict[str, float] = {}

# Session cookie name for admin
ADMIN_COOKIE_NAME = "admin_session_token"
# Simple token storage for active admin sessions (token -> expires_at)
ADMIN_SESSIONS: Dict[str, float] = {}
ADMIN_SESSION_DURATION = 3600  # 1 hour

# 🛡️ OTP Rate Limiting (v9.4) - prevents brute-force attacks
OTP_RATE_LIMIT_ATTEMPTS = 5  # Max attempts per IP
OTP_RATE_LIMIT_WINDOW = 300  # 5 minutes
OTP_LOCKOUT_DURATION = 900  # 15 minute lockout after max attempts
_otp_attempts: Dict[str, list] = {}  # IP -> list of attempt timestamps
_otp_lockouts: Dict[str, float] = {}  # IP -> lockout until timestamp


def _check_otp_rate_limit(ip: str) -> tuple[bool, str]:
    """
    🛡️ Check if IP is rate limited for OTP attempts (v9.4)
    
    Returns: (is_allowed, message)
    """
    now = time.time()
    
    # Check if IP is locked out
    if ip in _otp_lockouts:
        if now < _otp_lockouts[ip]:
            remaining = int(_otp_lockouts[ip] - now)
            return False, f"Too many failed attempts. Try again in {remaining} seconds."
        else:
            # Lockout expired, clear it
            del _otp_lockouts[ip]
            _otp_attempts.pop(ip, None)
    
    # Clean old attempts outside window
    if ip in _otp_attempts:
        _otp_attempts[ip] = [t for t in _otp_attempts[ip] if now - t < OTP_RATE_LIMIT_WINDOW]
    
    # Check attempt count
    attempts = _otp_attempts.get(ip, [])
    if len(attempts) >= OTP_RATE_LIMIT_ATTEMPTS:
        # Lockout this IP
        _otp_lockouts[ip] = now + OTP_LOCKOUT_DURATION
        logger.warning(f"🚨 OTP rate limit exceeded for IP {ip}, locked out for {OTP_LOCKOUT_DURATION}s")
        return False, f"Too many failed attempts. Try again in {OTP_LOCKOUT_DURATION} seconds."
    
    return True, ""


def _record_otp_attempt(ip: str):
    """Record a failed OTP attempt for rate limiting."""
    if ip not in _otp_attempts:
        _otp_attempts[ip] = []
    _otp_attempts[ip].append(time.time())


def _clear_otp_attempts(ip: str):
    """Clear OTP attempts after successful login."""
    _otp_attempts.pop(ip, None)
    _otp_lockouts.pop(ip, None)


class AdminLoginRequest(BaseModel):
    otp: str


class AdminAccessRequest(BaseModel):
    # Just a trigger, no payload needed really, but kept for extensibility
    pass


# 🔄 Session renewal window (v9.4) - extend session if activity within last 10 mins of expiry
SESSION_RENEWAL_WINDOW = 600  # 10 minutes before expiry


def verify_admin_session(request: Request):
    """Dependency to protecting admin routes. Auto-renews session on activity (v9.4)."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")
    
    expiry = _get_session_from_redis(token)
    if not expiry or time.time() > expiry:
        # cleanup
        _delete_session(token)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired")
    
    # 🔄 Session renewal (v9.4): Extend session if close to expiry
    time_until_expiry = expiry - time.time()
    if time_until_expiry < SESSION_RENEWAL_WINDOW:
        # Renew session for another full duration
        new_expiry = time.time() + ADMIN_SESSION_DURATION
        _set_session_in_redis(token, new_expiry)
        logger.debug(f"🔄 Admin session auto-renewed, new expiry in {ADMIN_SESSION_DURATION}s")
    
    return True


# ============================================================================
# POST /log_level - Protected endpoint (defined after verify_admin_session)
# ============================================================================
@router.post('/log_level')
async def set_log_level(
    request_body: LogLevelRequest, 
    request: Request,
    auth: bool = Depends(verify_admin_session)
):
    """Change log level at runtime without restart. Requires admin auth."""
    valid_levels = ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL']
    level = request_body.level.upper()
    
    if level not in valid_levels:
        raise HTTPException(status_code=400, detail=f"Invalid level. Use: {valid_levels}")
    
    old_level = logging.getLevelName(logging.getLogger().level)
    
    # Set root logger level
    logging.getLogger().setLevel(getattr(logging, level))
    
    # Also update uvicorn loggers
    for name in ['uvicorn', 'uvicorn.access', 'uvicorn.error']:
        logging.getLogger(name).setLevel(getattr(logging, level))
    
    # 📝 Audit log (v9.2)
    log_admin_action('LOG_LEVEL_CHANGE', {'old_level': old_level, 'new_level': level}, request)
    
    logger.info(f"🔧 Log level changed to {level}")
    return {"success": True, "level": level, "message": f"Log level set to {level}"}


@router.post("/request-access")
async def request_admin_access():
    """Generates an OTP and sends it via Telegram."""
    try:
        if not Config.TELEGRAM_BOT_TOKEN or not Config.TELEGRAM_CHAT_ID:
            logger.error("Telegram credentials not configured")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, 
                detail="Admin notification channel not configured"
            )

        # Generate 6-digit OTP
        otp = "".join([str(secrets.randbelow(10)) for _ in range(6)])
        
        # Store with 5-minute expiration (Redis + memory)
        expires_at = time.time() + 300
        _set_otp_in_redis(otp, expires_at)
        
        # Send via Telegram
        message = f"🔐 *QuantAlgo Admin Access*\n\nYour Login Code: `{otp}`\n\nValid for 5 minutes."
        url = f"https://api.telegram.org/bot{Config.TELEGRAM_BOT_TOKEN}/sendMessage"
        payload = {
            "chat_id": Config.TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "Markdown"
        }
        
        resp = requests.post(url, json=payload, timeout=5)
        if not resp.ok:
            logger.error(f"Telegram API error: {resp.text}")
            raise HTTPException(status_code=500, detail="Failed to send access code")

        return {"success": True, "message": "Access code sent to admin device"}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Admin auth init failed: {e}")
        raise HTTPException(status_code=500, detail="Internal auth error")


@router.post("/login")
async def admin_login(payload: AdminLoginRequest, response: Response, request: Request):
    """Verifies OTP and creates admin session."""
    # 🛡️ Rate limiting check (v9.4)
    client_ip = request.client.host if request.client else "unknown"
    is_allowed, rate_limit_msg = _check_otp_rate_limit(client_ip)
    if not is_allowed:
        raise HTTPException(status_code=429, detail=rate_limit_msg)
    
    stored_otp, expires_at = _get_otp_from_redis()
    
    if not stored_otp or time.time() > expires_at:
        _record_otp_attempt(client_ip)
        raise HTTPException(status_code=400, detail="Invalid or expired code")
        
    if payload.otp != stored_otp:
        # Record failed attempt and delay
        _record_otp_attempt(client_ip)
        import asyncio
        await asyncio.sleep(1) 
        raise HTTPException(status_code=401, detail="Invalid code")
        
    # Clear used OTP from Redis and memory
    _clear_otp()
    
    # 🛡️ Clear rate limit attempts on successful login (v9.4)
    _clear_otp_attempts(client_ip)
    
    # Create Session (store in Redis)
    token = secrets.token_urlsafe(32)
    session_expires = time.time() + ADMIN_SESSION_DURATION
    _set_session_in_redis(token, session_expires)
    
    # Set Cookie
    # 🔒 v9.3: secure flag is environment-driven
    is_production = os.getenv('APP_ENV', 'production') == 'production'
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=token,
        max_age=ADMIN_SESSION_DURATION,
        httponly=True,
        samesite="lax",
        secure=is_production  # Auto-enable in production (requires HTTPS)
    )
    
    return {"success": True, "message": "Admin authenticated"}


@router.post("/logout")
async def admin_logout(response: Response, request: Request):
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if token and token in ADMIN_SESSIONS:
        del ADMIN_SESSIONS[token]
    
    response.delete_cookie(ADMIN_COOKIE_NAME)
    return {"success": True}


def get_user_repo() -> UserRepository:
    return get_repository()


# -------------------------------------------------------------------------
# Response Models
# -------------------------------------------------------------------------
class ForceLogoutRequest(BaseModel):
    reason: Optional[str] = "admin_action"


# -------------------------------------------------------------------------
# Dashboard Statistics
# -------------------------------------------------------------------------
@router.get("/stats")
async def get_dashboard_stats(
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Get dashboard statistics including:
    - Total registered users
    - Active sessions count
    - Active users (unique)
    - Logins/signups/failed logins today
    """
    try:
        # Same cleanup as the sessions list, so the card count matches the table
        repo.cleanup_expired_sessions()
        stats = repo.get_session_stats()
        return {
            "success": True,
            "stats": stats,
        }
    except Exception as exc:
        logger.error(f"Failed to get stats: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve statistics"
        ) from exc


# -------------------------------------------------------------------------
# Active Sessions
# -------------------------------------------------------------------------
@router.get("/sessions")
async def get_active_sessions(
    limit: int = Query(default=100, le=500),
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Get all active user sessions.
    
    Returns session details including:
    - Session ID, username, full name
    - IP address, device info
    - Created at, last activity
    """
    try:
        # Cleanup expired sessions first
        repo.cleanup_expired_sessions()
        
        sessions = repo.get_active_sessions(limit=limit)
        
        # Format sessions for frontend
        formatted = []
        for s in sessions:
            formatted.append({
                "id": s["id"],
                "session_id": s["session_id"],
                "username": s["username"],
                "full_name": s.get("full_name") or s["username"],
                "ip_address": s["ip_address"],
                "device_info": s["device_info"] if isinstance(s["device_info"], dict) else {},
                "created_at": s["created_at"].isoformat() if s["created_at"] else None,
                "last_activity": s["last_activity"].isoformat() if s["last_activity"] else None,
                "expires_at": s["expires_at"].isoformat() if s["expires_at"] else None,
            })
        
        return {
            "success": True,
            "sessions": formatted,
            "count": len(formatted),
        }
    except Exception as exc:
        logger.error(f"Failed to get sessions: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve sessions"
        ) from exc


@router.delete("/sessions/{session_id}")
async def force_logout_session(
    session_id: str,
    http_request: Request,
    request: ForceLogoutRequest = None,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Force logout a specific session by session_id.
    """
    try:
        success = repo.delete_session(session_id)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found or already inactive"
            )
        
        # 📝 Audit log (v9.2)
        log_admin_action('SESSION_FORCE_LOGOUT', {
            'session_id': session_id,
            'reason': request.reason if request else "admin_action"
        }, http_request)
        
        return {
            "success": True,
            "message": "Session terminated successfully",
            "reason": request.reason if request else "admin_action",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Failed to terminate session: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to terminate session"
        ) from exc


@router.delete("/users/{username}/sessions")
async def force_logout_user(
    username: str,
    http_request: Request,
    request: ForceLogoutRequest = None,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Force logout all sessions for a specific user.
    """
    try:
        count = repo.delete_user_sessions(username)
        
        # 📝 Audit log (v9.2)
        log_admin_action('USER_SESSIONS_FORCE_LOGOUT', {
            'username': username,
            'sessions_terminated': count,
            'reason': request.reason if request else "admin_action"
        }, http_request)
        
        return {
            "success": True,
            "message": f"Terminated {count} session(s) for user {username}",
            "sessions_terminated": count,
            "reason": request.reason if request else "admin_action",
        }
    except Exception as exc:
        logger.error(f"Failed to terminate user sessions: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to terminate user sessions"
        ) from exc


# -------------------------------------------------------------------------
# User Management
# -------------------------------------------------------------------------
@router.get("/users")
async def get_all_users(
    limit: int = Query(default=100, le=500),
    offset: int = Query(default=0, ge=0),
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Get all registered users with their session and activity info.
    """
    try:
        users = repo.get_all_users(limit=limit, offset=offset)
        
        # Format users for frontend
        formatted = []
        for u in users:
            formatted.append({
                "id": u["id"],
                "full_name": u["full_name"],
                "username": u["username"],
                "created_at": u["created_at"].isoformat() if u["created_at"] else None,
                "active_sessions": u.get("active_sessions", 0),
                "last_login": u["last_login"].isoformat() if u.get("last_login") else None,
                "metadata": u.get("extra_metadata") or {},
            })
        
        return {
            "success": True,
            "users": formatted,
            "count": len(formatted),
            "offset": offset,
        }
    except Exception as exc:
        logger.error(f"Failed to get users: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve users"
        ) from exc


# -------------------------------------------------------------------------
# Auth Events History
# -------------------------------------------------------------------------
@router.get("/auth-events")
async def get_auth_events(
    limit: int = Query(default=50, le=200),
    event_type: Optional[str] = Query(default=None),
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """
    Get recent authentication events.
    
    Optionally filter by event_type: login, signup, forgot_password, reset_password
    """
    try:
        events = repo.get_auth_events(limit=limit, event_type=event_type)
        
        # Format events for frontend
        formatted = []
        for e in events:
            formatted.append({
                "id": e["id"],
                "username": e["username"],
                "event_type": e["event_type"],
                "success": e["success"],
                "ip_address": e["ip_address"],
                "note": e.get("note"),
                "created_at": e["created_at"].isoformat() if e["created_at"] else None,
            })
        
        return {
            "success": True,
            "events": formatted,
            "count": len(formatted),
        }
    except Exception as exc:
        logger.error(f"Failed to get auth events: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve auth events"
        ) from exc


# -------------------------------------------------------------------------
# User CRUD Operations
# -------------------------------------------------------------------------
class UpdateUserRequest(BaseModel):
    full_name: Optional[str] = None
    username: Optional[str] = None


class ResetUserPasswordRequest(BaseModel):
    new_password: str


@router.get("/users/{user_id}")
async def get_user_by_id(
    user_id: int,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """Get a specific user by ID."""
    try:
        user = repo.get_user_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        return {
            "success": True,
            "user": {
                "id": user["id"],
                "full_name": user["full_name"],
                "username": user["username"],
                "created_at": user["created_at"].isoformat() if user.get("created_at") else None,
            },
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Failed to get user: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve user"
        ) from exc


@router.put("/users/{user_id}")
async def update_user(
    user_id: int,
    payload: UpdateUserRequest,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """Update a user's information."""
    try:
        updated = repo.update_user(
            user_id=user_id,
            full_name=payload.full_name,
            username=payload.username,
        )
        if not updated:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        return {
            "success": True,
            "message": "User updated successfully",
            "user": updated,
        }
    except HTTPException:
        raise
    except ValueError as ve:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(ve)
        ) from ve
    except Exception as exc:
        logger.error(f"Failed to update user: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to update user"
        ) from exc


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """Delete a user and all their sessions."""
    try:
        # First terminate all sessions
        user = repo.get_user_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # Delete sessions first
        repo.delete_user_sessions(user["username"])
        
        # Delete the user
        deleted = repo.delete_user(user_id)
        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        # 📝 Audit log (v9.2)
        log_admin_action('USER_DELETE', {
            'user_id': user_id,
            'username': user['username']
        }, request)
        
        return {
            "success": True,
            "message": f"User '{user['username']}' deleted successfully",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Failed to delete user: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete user"
        ) from exc


@router.post("/users/{user_id}/reset-password")
async def admin_reset_password(
    user_id: int,
    payload: ResetUserPasswordRequest,
    request: Request,
    repo: UserRepository = Depends(get_user_repo),
    auth: bool = Depends(verify_admin_session)
):
    """Admin can reset a user's password."""
    try:
        user = repo.get_user_by_id(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        
        repo.update_password(user["username"], payload.new_password)
        
        # Terminate all sessions for security
        sessions_terminated = repo.delete_user_sessions(user["username"])
        
        # 📝 Audit log (v9.2)
        log_admin_action('USER_PASSWORD_RESET', {
            'user_id': user_id,
            'username': user['username'],
            'sessions_terminated': sessions_terminated
        }, request)
        
        return {
            "success": True,
            "message": f"Password reset for user '{user['username']}'. {sessions_terminated} session(s) terminated.",
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.error(f"Failed to reset password: {exc}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to reset password"
        ) from exc


# =========================================================================
# INSTRUMENT CONFIGURATION MANAGEMENT
# =========================================================================

# Path to instruments config
INSTRUMENTS_CONFIG_FILE = Path(__file__).parent.parent.parent / 'config' / 'instruments.json'


class InstrumentCreate(BaseModel):
    id: str
    name: Optional[str] = None
    lot_size: int = 1
    tick_size: float = 0.05
    atm_interval: int = 50
    futures_type: str = "FUTIDX"
    options_type: str = "OPTIDX"
    use_index_spot: bool = True
    enabled: bool = False
    trading_hours: Optional[dict] = None
    spot_token: Optional[str] = None
    spot_exchange: Optional[str] = None
    options_exchange: Optional[str] = None


class InstrumentUpdate(BaseModel):
    display_name: Optional[str] = None
    lot_size: Optional[int] = None
    tick_size: Optional[float] = None
    atm_interval: Optional[int] = None
    enabled: Optional[bool] = None
    use_index_spot: Optional[bool] = None
    trading_hours: Optional[dict] = None
    spot_token: Optional[str] = None
    spot_exchange: Optional[str] = None
    options_exchange: Optional[str] = None


class ExchangeCreate(BaseModel):
    code: str
    name: Optional[str] = None
    segment: Optional[str] = None


def _load_instruments_config() -> dict:
    """Load instruments configuration from JSON file."""
    try:
        with open(INSTRUMENTS_CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return {"exchanges": {}, "defaults": {"exchange": "MCX", "instrument": "CRUDEOIL"}}
    except json.JSONDecodeError as e:
        raise ValueError(f"Invalid JSON in config file: {e}")


def _backup_config_file(file_path: Path) -> Optional[Path]:
    """
    📦 Create timestamped backup before config changes (v9.2)
    
    Returns backup path or None if backup failed.
    """
    if not file_path.exists():
        return None
    
    try:
        backup_dir = file_path.parent / 'backups'
        backup_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_name = f"{file_path.stem}_{timestamp}{file_path.suffix}"
        backup_path = backup_dir / backup_name
        
        shutil.copy2(file_path, backup_path)
        logger.info(f"📦 Config backup created: {backup_path}")
        
        # Keep only last 10 backups
        backups = sorted(backup_dir.glob(f"{file_path.stem}_*{file_path.suffix}"))
        for old_backup in backups[:-10]:
            old_backup.unlink()
            logger.debug(f"🗑️ Removed old backup: {old_backup}")
        
        return backup_path
    except Exception as e:
        logger.warning(f"⚠️ Config backup failed: {e}")
        return None


def _save_instruments_config(config: dict) -> None:
    """
    Persist app-level instrument meta (enabled, atm_interval, hours) to instruments.json.

    Note: Angel scrip master (tokens/expiries) remains PostgreSQL `instruments` table.
    This JSON file is seed/export for SolidSymbolManager InstrumentConfig — not trade tokens.
    """
    """Save instruments configuration to JSON file with backup (v9.2)."""
    # Create backup before saving
    _backup_config_file(INSTRUMENTS_CONFIG_FILE)
    
    config['_updated'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    with open(INSTRUMENTS_CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)


@router.get('/config/instruments')
async def get_instruments_config():
    """Get the complete instruments configuration."""
    try:
        config = _load_instruments_config()
        return config
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/config/exchanges')
async def get_exchanges():
    """Get list of all exchanges with their instruments (for admin UI)."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        result = []
        for code, data in exchanges.items():
            instruments = []
            for inst_id, inst_data in data.get('instruments', {}).items():
                instruments.append({
                    "id": inst_id,
                    "name": inst_data.get('display_name', inst_id),
                    "lot_size": inst_data.get('lot_size', 1),
                    "tick_size": inst_data.get('tick_size', 0.05),
                    "atm_interval": inst_data.get('atm_interval', 50),
                    "enabled": inst_data.get('enabled', False),
                    "use_index_spot": inst_data.get('use_index_spot', False),
                })
            
            result.append({
                "code": code,
                "name": data.get('name', code),
                "segment": data.get('segment', code),
                "instruments": instruments
            })
        
        return {"exchanges": result}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/config/instruments/all')
async def get_all_instruments():
    """Get flat list of all instruments across exchanges."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        instruments = []
        for exchange_code, exchange_data in exchanges.items():
            for inst_id, inst_data in exchange_data.get('instruments', {}).items():
                instruments.append({
                    "id": inst_id,
                    "exchange": exchange_code,
                    "name": inst_data.get('display_name', inst_id),
                    "lot_size": inst_data.get('lot_size', 1),
                    "tick_size": inst_data.get('tick_size', 0.05),
                    "atm_interval": inst_data.get('atm_interval', 50),
                    "enabled": inst_data.get('enabled', False),
                    "use_index_spot": inst_data.get('use_index_spot', False),
                    "trading_hours": inst_data.get('trading_hours', {}),
                })
        
        return {"instruments": instruments}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/config/instruments/active')
async def get_active_instruments():
    """Get only enabled instruments (for trading UI)."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        instruments = []
        for exchange_code, exchange_data in exchanges.items():
            for inst_id, inst_data in exchange_data.get('instruments', {}).items():
                if inst_data.get('enabled', False):
                    instruments.append({
                        "id": inst_id,
                        "exchange": exchange_code,
                        "name": inst_data.get('display_name', inst_id),
                        "lot_size": inst_data.get('lot_size', 1),
                    })
        
        return {"instruments": instruments}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/config/instrument/{exchange}/{instrument_id}')
async def get_instrument_config(exchange: str, instrument_id: str):
    """Get a specific instrument's configuration."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        exchange_data = exchanges.get(exchange.upper())
        if not exchange_data:
            raise HTTPException(status_code=404, detail=f"Exchange '{exchange}' not found")
        
        instruments = exchange_data.get('instruments', {})
        inst_data = instruments.get(instrument_id.upper())
        if not inst_data:
            raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found")
        
        return {
            "id": instrument_id.upper(),
            "exchange": exchange.upper(),
            **inst_data
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put('/config/instrument/{exchange}/{instrument_id}')
async def update_instrument_config(
    exchange: str, 
    instrument_id: str, 
    updates: InstrumentUpdate,
    request: Request,
    auth: bool = Depends(verify_admin_session)
):
    """Update an existing instrument's configuration. Requires admin auth."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        exchange_upper = exchange.upper()
        inst_upper = instrument_id.upper()
        
        if exchange_upper not in exchanges:
            raise HTTPException(status_code=404, detail=f"Exchange '{exchange}' not found")
        
        instruments = exchanges[exchange_upper].get('instruments', {})
        if inst_upper not in instruments:
            raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found")
        
        # Update only provided fields
        update_data = updates.model_dump(exclude_none=True)
        for field, value in update_data.items():
            instruments[inst_upper][field] = value
        
        _save_instruments_config(config)
        
        # 📝 Audit log (v9.2)
        log_admin_action('INSTRUMENT_CONFIG_UPDATE', {
            'exchange': exchange_upper,
            'instrument': inst_upper,
            'changes': update_data
        }, request)
        
        logger.info(f"Admin updated instrument {inst_upper} on {exchange_upper}")
        
        return {
            "success": True,
            "message": f"Updated {inst_upper} on {exchange_upper}",
            "instrument": instruments[inst_upper]
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/config/instrument/{exchange}')
async def add_instrument_config(
    exchange: str, 
    data: InstrumentCreate,
    auth: bool = Depends(verify_admin_session)
):
    """Add a new instrument to an exchange. Requires admin auth."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        exchange_upper = exchange.upper()
        inst_id = data.id.upper()
        
        if exchange_upper not in exchanges:
            raise HTTPException(status_code=404, detail=f"Exchange '{exchange}' not found")
        
        instruments = exchanges[exchange_upper].setdefault('instruments', {})
        if inst_id in instruments:
            raise HTTPException(status_code=409, detail=f"Instrument '{inst_id}' already exists")
        
        # Create new instrument
        instruments[inst_id] = {
            "display_name": data.name or inst_id,
            "db_name": inst_id,
            "tick_size": data.tick_size,
            "lot_size": data.lot_size,
            "atm_interval": data.atm_interval,
            "futures_type": data.futures_type,
            "options_type": data.options_type,
            "price_divisor": 100,
            "strike_divisor": 1,
            "use_index_spot": data.use_index_spot,
            "trading_hours": data.trading_hours or {"start": "09:15", "end": "15:30"},
            "enabled": data.enabled,
        }
        
        # Optional fields
        if data.spot_token:
            instruments[inst_id]['spot_token'] = data.spot_token
        if data.spot_exchange:
            instruments[inst_id]['spot_exchange'] = data.spot_exchange
        if data.options_exchange:
            instruments[inst_id]['options_exchange'] = data.options_exchange
        
        _save_instruments_config(config)
        logger.info(f"Admin added instrument {inst_id} to {exchange_upper}")
        
        return {
            "success": True,
            "message": f"Added {inst_id} to {exchange_upper}",
            "instrument": instruments[inst_id]
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete('/config/instrument/{exchange}/{instrument_id}')
async def delete_instrument_config(
    exchange: str, 
    instrument_id: str,
    auth: bool = Depends(verify_admin_session)
):
    """Delete an instrument from an exchange. Requires admin auth."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        exchange_upper = exchange.upper()
        inst_upper = instrument_id.upper()
        
        if exchange_upper not in exchanges:
            raise HTTPException(status_code=404, detail=f"Exchange '{exchange}' not found")
        
        instruments = exchanges[exchange_upper].get('instruments', {})
        if inst_upper not in instruments:
            raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found")
        
        del instruments[inst_upper]
        _save_instruments_config(config)
        logger.info(f"Admin deleted instrument {inst_upper} from {exchange_upper}")
        
        return {
            "success": True,
            "message": f"Deleted {inst_upper} from {exchange_upper}"
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/config/instrument/{exchange}/{instrument_id}/toggle')
async def toggle_instrument_config(
    exchange: str, 
    instrument_id: str,
    auth: bool = Depends(verify_admin_session)
):
    """Toggle an instrument's enabled status. Requires admin auth."""
    try:
        config = _load_instruments_config()
        exchanges = config.get('exchanges', {})
        
        exchange_upper = exchange.upper()
        inst_upper = instrument_id.upper()
        
        if exchange_upper not in exchanges:
            raise HTTPException(status_code=404, detail=f"Exchange '{exchange}' not found")
        
        instruments = exchanges[exchange_upper].get('instruments', {})
        if inst_upper not in instruments:
            raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found")
        
        # Toggle
        current = instruments[inst_upper].get('enabled', False)
        instruments[inst_upper]['enabled'] = not current
        
        _save_instruments_config(config)
        
        status_str = "enabled" if instruments[inst_upper]['enabled'] else "disabled"
        logger.info(f"Admin toggled instrument {inst_upper}: now {status_str}")
        
        return {
            "success": True,
            "message": f"{inst_upper} is now {status_str}",
            "enabled": instruments[inst_upper]['enabled']
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/config/exchange')
async def add_exchange_config(
    data: ExchangeCreate,
    auth: bool = Depends(verify_admin_session)
):
    """Add a new exchange. Requires admin auth."""
    try:
        config = _load_instruments_config()
        exchanges = config.setdefault('exchanges', {})
        
        code = data.code.upper()
        
        if code in exchanges:
            raise HTTPException(status_code=409, detail=f"Exchange '{code}' already exists")
        
        exchanges[code] = {
            "name": data.name or code,
            "segment": data.segment or code,
            "instruments": {}
        }
        
        _save_instruments_config(config)
        logger.info(f"Admin added exchange {code}")
        
        return {
            "success": True,
            "message": f"Created exchange {code}",
            "exchange": exchanges[code]
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/config/defaults')
async def get_instrument_defaults():
    """Get default exchange/instrument."""
    try:
        config = _load_instruments_config()
        return config.get('defaults', {})
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put('/config/defaults')
async def update_instrument_defaults(
    exchange: Optional[str] = Query(None),
    instrument: Optional[str] = Query(None),
    auth: bool = Depends(verify_admin_session)
):
    """Update default exchange/instrument. Requires admin auth."""
    try:
        config = _load_instruments_config()
        defaults = config.setdefault('defaults', {})
        
        if exchange:
            defaults['exchange'] = exchange.upper()
        if instrument:
            defaults['instrument'] = instrument.upper()
        
        _save_instruments_config(config)
        logger.info(f"Admin updated defaults: {defaults}")
        
        return {
            "success": True,
            "defaults": defaults
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# TRADE JOURNAL EXPORT (v9.1)
# =========================================================================

class TradeExportRequest(BaseModel):
    start_date: Optional[str] = None  # YYYY-MM-DD
    end_date: Optional[str] = None    # YYYY-MM-DD
    event_types: Optional[list] = None  # ['POSITION_CLOSED', 'ORDER_PLACED']
    mode: Optional[str] = None  # 'LIVE' or 'PAPER'
    format: str = "json"  # 'json' or 'csv'


@router.get('/trades/export')
async def export_trade_journal(
    start_date: Optional[str] = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: Optional[str] = Query(None, description="End date (YYYY-MM-DD)"),
    event_types: Optional[str] = Query(None, description="Comma-separated event types"),
    mode: Optional[str] = Query(None, description="LIVE or PAPER"),
    format: str = Query("json", description="Output format: json or csv"),
    auth: bool = Depends(verify_admin_session)
):
    """
    📊 Export trade journal with filtering options.
    
    Requires admin authentication.
    
    Query Parameters:
    - start_date: Filter from date (YYYY-MM-DD)
    - end_date: Filter to date (YYYY-MM-DD)
    - event_types: Comma-separated list (e.g., "POSITION_CLOSED,ORDER_PLACED")
    - mode: Filter by mode ("LIVE" or "PAPER")
    - format: Output format ("json" or "csv")
    
    Returns trade history with summary statistics.
    """
    try:
        from src.utils.trade_logger import get_trade_logger
        
        trade_logger = get_trade_logger()
        
        # Parse event_types if provided
        event_type_list = None
        if event_types:
            event_type_list = [e.strip().upper() for e in event_types.split(',')]
        
        result = trade_logger.export_trades(
            start_date=start_date,
            end_date=end_date,
            event_types=event_type_list,
            mode=mode.upper() if mode else None,
            format=format.lower()
        )
        
        if format.lower() == "csv":
            return Response(
                content=result.get("csv", ""),
                media_type="text/csv",
                headers={
                    "Content-Disposition": f"attachment; filename=trade_journal_{datetime.now().strftime('%Y%m%d')}.csv"
                }
            )
        
        return {
            "success": True,
            "trades": result.get("trades", []),
            "summary": result.get("summary", {}),
            "count": result.get("count", 0),
            "filters": {
                "start_date": start_date,
                "end_date": end_date,
                "event_types": event_type_list,
                "mode": mode
            }
        }
        
    except Exception as e:
        logger.error(f"Trade export failed: {e}")
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


@router.post('/trades/export')
async def export_trade_journal_post(
    request: TradeExportRequest,
    auth: bool = Depends(verify_admin_session)
):
    """
    📊 Export trade journal (POST version for complex filters).
    
    Same as GET but accepts JSON body for complex filtering.
    """
    try:
        from src.utils.trade_logger import get_trade_logger
        
        trade_logger = get_trade_logger()
        
        result = trade_logger.export_trades(
            start_date=request.start_date,
            end_date=request.end_date,
            event_types=request.event_types,
            mode=request.mode.upper() if request.mode else None,
            format=request.format.lower()
        )
        
        if request.format.lower() == "csv":
            return Response(
                content=result.get("csv", ""),
                media_type="text/csv",
                headers={
                    "Content-Disposition": f"attachment; filename=trade_journal_{datetime.now().strftime('%Y%m%d')}.csv"
                }
            )
        
        return {
            "success": True,
            "trades": result.get("trades", []),
            "summary": result.get("summary", {}),
            "count": result.get("count", 0)
        }
        
    except Exception as e:
        logger.error(f"Trade export failed: {e}")
        raise HTTPException(status_code=500, detail=f"Export failed: {str(e)}")


# =========================================================================
# RUNTIME TRADING CONFIGURATION (v9.3)
# =========================================================================

class RiskSettingsRequest(BaseModel):
    """Risk management settings update request."""
    max_trades_per_day: Optional[int] = None
    daily_loss_limit: Optional[float] = None
    daily_profit_target: Optional[float] = None
    max_risk_per_trade: Optional[float] = None


class CircuitBreakerRequest(BaseModel):
    """Circuit breaker settings update request."""
    threshold: Optional[int] = Field(default=None, ge=2, le=10)
    window_seconds: Optional[int] = Field(default=None, ge=60, le=3600)
    cooldown_seconds: Optional[int] = Field(default=None, ge=60, le=3600)


class TelegramConfigRequest(BaseModel):
    """Telegram notification settings."""
    token: Optional[str] = None
    chat_id: Optional[str] = None


class StrategyConfigRequest(BaseModel):
    """Strategy configuration settings."""
    signal_threshold: Optional[float] = None
    min_persistence: Optional[int] = None
    warmup_time: Optional[int] = None
    ema5_period: Optional[int] = None
    ema21_period: Optional[int] = None
    confirmation_required: Optional[bool] = None
    trend_alignment: Optional[bool] = None
    use_greeks: Optional[bool] = None
    profit_bias_enabled: Optional[bool] = None


@router.get('/settings/risk')
async def get_risk_settings(auth: bool = Depends(verify_admin_session)):
    """
    📊 Get risk management settings (Postgres SSOT; live status overlay only).
    """
    try:
        from mcx import app
        from src.core.risk_settings_store import load_risk_settings, risk_defaults

        # Editable fields come from store — do not overwrite with in-memory engine values
        risk_settings = load_risk_settings()
        risk_settings.update({
            'trades_today': 0,
            'daily_pnl': 0.0,
            'daily_loss_exceeded': False,
            'daily_profit_reached': False,
        })

        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
            engine = app.ws.live_engine
            risk_settings.update({
                'trades_today': engine.trades_today,
                'daily_pnl': engine.daily_pnl,
                'daily_loss_exceeded': engine._daily_loss_exceeded,
                'daily_profit_reached': getattr(engine, '_daily_profit_reached', False),
            })
        
        return {'success': True, 'settings': risk_settings}
    except Exception as e:
        logger.error(f"Failed to get risk settings: {e}")
        from src.core.risk_settings_store import risk_defaults
        return {'success': True, 'settings': risk_defaults()}


@router.post('/settings/risk')
async def update_risk_settings(
    payload: RiskSettingsRequest,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    📊 Update risk settings — persist to Postgres, env, live engine, and sizer.
    """
    try:
        from mcx import app
        from src.core.risk_settings_store import load_risk_settings, save_risk_settings
        
        current = load_risk_settings()
        updated = {}
        
        if payload.max_trades_per_day is not None:
            current['max_trades_per_day'] = payload.max_trades_per_day
            updated['max_trades_per_day'] = payload.max_trades_per_day
            
        if payload.daily_loss_limit is not None:
            current['daily_loss_limit'] = payload.daily_loss_limit
            updated['daily_loss_limit'] = payload.daily_loss_limit
            
        if payload.daily_profit_target is not None:
            current['daily_profit_target'] = payload.daily_profit_target
            updated['daily_profit_target'] = payload.daily_profit_target
            
        if payload.max_risk_per_trade is not None:
            current['max_risk_per_trade'] = payload.max_risk_per_trade
            updated['max_risk_per_trade'] = payload.max_risk_per_trade

        # Persist + sync env for current process
        save_risk_settings(
            current,
            updated_by=request.client.host if request.client else 'api',
        )
        os.environ['MAX_TRADES_PER_DAY'] = str(int(current['max_trades_per_day']))
        os.environ['DAILY_LOSS_LIMIT'] = str(float(current['daily_loss_limit']))
        os.environ['DAILY_PROFIT_TARGET'] = str(float(current['daily_profit_target']))
        os.environ['MAX_RISK_PER_TRADE'] = str(float(current['max_risk_per_trade']))
        
        # Update live engine if running
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
            engine = app.ws.live_engine
            engine.max_trades_per_day = int(current['max_trades_per_day'])
            engine.daily_loss_limit = float(current['daily_loss_limit'])
            engine.daily_profit_target = float(current['daily_profit_target'])
            engine.max_risk_per_trade = float(current['max_risk_per_trade'])
            if current.get('min_order_gap_seconds') is not None:
                engine.min_order_gap_seconds = int(current['min_order_gap_seconds'])
            # Clear latches so raised limits can take effect immediately
            engine._daily_loss_exceeded = False
            engine._daily_profit_reached = False
            engine.check_daily_loss_limit()
            engine.check_daily_profit_target()

        # Push max risk onto existing PositionSizer singleton (env alone won't update it)
        try:
            from src.trading.position_sizer import get_position_sizer
            sizer = get_position_sizer()
            sizer.max_risk_per_trade = float(current['max_risk_per_trade'])
        except Exception as sizer_err:
            logger.debug(f"PositionSizer risk update skipped: {sizer_err}")
        
        # Audit log
        log_admin_action('RISK_SETTINGS_UPDATE', updated, request)
        
        logger.info(f"📊 Risk settings updated (persisted): {updated}")
        return {'success': True, 'updated': updated, 'persisted': True}
        
    except Exception as e:
        logger.error(f"Failed to update risk settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/settings/circuit_breaker')
async def get_circuit_breaker_settings(auth: bool = Depends(verify_admin_session)):
    """
    🛡️ Get circuit breaker settings (Postgres SSOT; live status overlay only).
    """
    try:
        from mcx import app
        from src.core.circuit_breaker_store import load_circuit_breaker_settings, circuit_breaker_defaults

        settings = load_circuit_breaker_settings()
        settings.update({
            'active': False,
            'remaining_seconds': 0,
            'recent_losses': 0,
        })
        
        # Live status only — keep editable threshold/window/cooldown from store
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
            gt = app.ws.live_engine.global_trader
            if gt:
                cb_status = gt.get_circuit_breaker_status()
                settings.update({
                    'active': cb_status.get('active', False),
                    'remaining_seconds': cb_status.get('remaining_seconds', 0),
                    'recent_losses': cb_status.get('recent_losses', 0),
                })
        
        return {'success': True, 'settings': settings}
    except Exception as e:
        logger.error(f"Failed to get circuit breaker settings: {e}")
        from src.core.circuit_breaker_store import circuit_breaker_defaults
        return {'success': True, 'settings': circuit_breaker_defaults()}


@router.post('/settings/circuit_breaker')
async def update_circuit_breaker_settings(
    payload: CircuitBreakerRequest,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    🛡️ Update circuit breaker settings — persist to Postgres + runtime.
    """
    try:
        from mcx import app
        from src.core.circuit_breaker_store import (
            load_circuit_breaker_settings,
            save_circuit_breaker_settings,
        )

        current = load_circuit_breaker_settings()
        updated = {}
        
        if payload.threshold is not None:
            current['threshold'] = int(payload.threshold)
            updated['threshold'] = current['threshold']
            
        if payload.window_seconds is not None:
            current['window_seconds'] = int(payload.window_seconds)
            updated['window_seconds'] = current['window_seconds']
            
        if payload.cooldown_seconds is not None:
            current['cooldown_seconds'] = int(payload.cooldown_seconds)
            updated['cooldown_seconds'] = current['cooldown_seconds']

        save_circuit_breaker_settings(
            current,
            updated_by=request.client.host if request.client else 'api',
        )
        os.environ['CIRCUIT_BREAKER_LOSSES'] = str(current['threshold'])
        os.environ['CIRCUIT_BREAKER_WINDOW_SECONDS'] = str(current['window_seconds'])
        os.environ['CIRCUIT_BREAKER_COOLDOWN_SECONDS'] = str(current['cooldown_seconds'])
        
        # Update live global trader if running
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
            gt = app.ws.live_engine.global_trader
            if gt:
                if hasattr(gt, 'apply_circuit_breaker_settings'):
                    gt.apply_circuit_breaker_settings(
                        threshold=int(current['threshold']),
                        window_seconds=int(current['window_seconds']),
                        cooldown_seconds=int(current['cooldown_seconds']),
                    )
                else:
                    gt._circuit_breaker_threshold = int(current['threshold'])
                    gt._circuit_breaker_window = int(current['window_seconds'])
                    gt._circuit_breaker_cooldown = int(current['cooldown_seconds'])
        
        log_admin_action('CIRCUIT_BREAKER_UPDATE', updated, request)
        
        logger.info(f"🛡️ Circuit breaker settings updated (persisted): {updated}")
        return {'success': True, 'updated': updated, 'persisted': True}
        
    except Exception as e:
        logger.error(f"Failed to update circuit breaker settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/settings/circuit_breaker/reset')
async def reset_circuit_breaker(
    request: Request,
    auth: bool = Depends(verify_admin_session)
):
    """
    🔄 Manually reset circuit breaker (v9.3). Requires admin auth.
    """
    try:
        from mcx import app
        
        if hasattr(app, 'ws') and app.ws and hasattr(app.ws, 'live_engine'):
            gt = app.ws.live_engine.global_trader
            if gt:
                gt._circuit_breaker_active = False
                gt._circuit_breaker_until = None
                gt._recent_losses.clear()
                
                log_admin_action('CIRCUIT_BREAKER_RESET', {}, request)
                logger.info("🔄 Circuit breaker manually reset")
                return {'success': True, 'message': 'Circuit breaker reset'}
        
        return {'success': False, 'message': 'Trading engine not running'}
        
    except Exception as e:
        logger.error(f"Failed to reset circuit breaker: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get('/settings/telegram')
async def get_telegram_settings(auth: bool = Depends(verify_admin_session)):
    """
    📱 Get Telegram notification settings (v9.3)
    
    Returns masked token for security.
    """
    try:
        token = os.getenv('TELEGRAM_TOKEN') or os.getenv('TELEGRAM_BOT_TOKEN', '')
        chat_id = os.getenv('TELEGRAM_CHAT_ID', '')
        
        # Mask token for security (show first 5 and last 5 chars)
        masked_token = ''
        if token and len(token) > 15:
            masked_token = f"{token[:5]}...{token[-5:]}"
        elif token:
            masked_token = '***configured***'
        
        return {
            'success': True,
            'settings': {
                'token_configured': bool(token),
                'token_masked': masked_token,
                'chat_id': chat_id,
                'enabled': bool(token and chat_id),
            }
        }
    except Exception as e:
        logger.error(f"Failed to get telegram settings: {e}")
        return {'success': True, 'settings': {'enabled': False}}


@router.post('/settings/telegram')
async def update_telegram_settings(
    payload: TelegramConfigRequest,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    📱 Update Telegram notification settings (v9.3)
    
    Updates environment and reinitializes notifier.
    """
    try:
        updated = {}
        
        if payload.token is not None:
            os.environ['TELEGRAM_TOKEN'] = payload.token
            os.environ['TELEGRAM_BOT_TOKEN'] = payload.token
            updated['token'] = '***updated***'
            
        if payload.chat_id is not None:
            os.environ['TELEGRAM_CHAT_ID'] = payload.chat_id
            updated['chat_id'] = payload.chat_id
        
        # Reinitialize notifier with new settings
        try:
            from src.utils.notifier import get_notifier
            notifier = get_notifier()
            notifier.telegram_token = os.getenv('TELEGRAM_TOKEN') or os.getenv('TELEGRAM_BOT_TOKEN')
            notifier.telegram_chat_id = os.getenv('TELEGRAM_CHAT_ID')
            notifier.telegram_enabled = bool(notifier.telegram_token and notifier.telegram_chat_id)
        except Exception as e:
            logger.warning(f"Could not reinitialize notifier: {e}")
        
        log_admin_action('TELEGRAM_SETTINGS_UPDATE', {'chat_id': payload.chat_id}, request)
        
        logger.info(f"📱 Telegram settings updated")
        return {'success': True, 'updated': updated}
        
    except Exception as e:
        logger.error(f"Failed to update telegram settings: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/settings/telegram/test')
async def test_telegram_notification(auth: bool = Depends(verify_admin_session)):
    """
    🧪 Send test Telegram notification (v9.3)
    """
    try:
        from src.utils.notifier import get_notifier
        
        notifier = get_notifier()
        result = notifier.test_notifications()
        
        return {
            'success': result.get('telegram', False),
            'telegram_enabled': result.get('telegram_enabled', False),
            'message': 'Test notification sent!' if result.get('telegram') else 'Failed to send notification'
        }
        
    except Exception as e:
        logger.error(f"Telegram test failed: {e}")
        return {'success': False, 'message': str(e)}


@router.get('/settings/strategy')
async def get_strategy_settings(auth: bool = Depends(verify_admin_session)):
    """
    🎯 Get strategy configuration settings (v10.0)
    
    Returns strategy thresholds, filters, and EMA settings from PostgreSQL.
    Creates app_config + seeds defaults when missing (VPS parity with Settings UI).
    """
    try:
        from src.core.app_config_store import load_strategy_settings, DEFAULT_STRATEGY_SETTINGS
        settings = load_strategy_settings(seed_if_missing=True)
        return {'success': True, 'settings': settings}
    except Exception as e:
        logger.error(f"Failed to get strategy settings: {e}", exc_info=True)
        from src.core.app_config_store import DEFAULT_STRATEGY_SETTINGS
        return {'success': True, 'settings': dict(DEFAULT_STRATEGY_SETTINGS)}


@router.post('/settings/strategy')
async def update_strategy_settings(
    payload: StrategyConfigRequest,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    🎯 Update strategy configuration at runtime (v10.0)
    
    Saves to PostgreSQL app_config table. Requires session restart to take effect.
    """
    try:
        from src.core.app_config_store import save_strategy_settings

        updated = {}
        if payload.signal_threshold is not None:
            updated['signal_threshold'] = payload.signal_threshold
        if payload.min_persistence is not None:
            updated['min_persistence'] = payload.min_persistence
        if payload.warmup_time is not None:
            updated['warmup_time'] = payload.warmup_time
        if payload.ema5_period is not None:
            updated['ema5_period'] = payload.ema5_period
        if payload.ema21_period is not None:
            updated['ema21_period'] = payload.ema21_period
        if payload.confirmation_required is not None:
            updated['confirmation_required'] = payload.confirmation_required
        if payload.trend_alignment is not None:
            updated['trend_alignment'] = payload.trend_alignment
        if payload.use_greeks is not None:
            updated['use_greeks'] = payload.use_greeks
        if payload.profit_bias_enabled is not None:
            updated['profit_bias_enabled'] = payload.profit_bias_enabled

        settings = save_strategy_settings(
            updated,
            updated_by=(request.client.host if request.client else 'unknown'),
            merge=True,
        )

        # Keep runtime profit-bias flag in sync (no restart needed for this flag)
        if 'profit_bias_enabled' in updated:
            try:
                from mcx import app as mcx_app
                mcx_app.profit_bias_enabled = bool(updated['profit_bias_enabled'])
            except Exception as sync_err:
                logger.warning(f"Could not sync profit_bias_enabled to app: {sync_err}")

        # Bust signal_executor strategy_settings cache so toggles apply immediately
        try:
            from mcx import app as mcx_app
            ws = getattr(mcx_app, 'ws', None)
            executor = getattr(ws, 'signal_executor', None) if ws else None
            if executor is not None:
                for attr in ('_strategy_settings_cache', '_strategy_settings_cache_time'):
                    if hasattr(executor, attr):
                        setattr(executor, attr, None if 'time' not in attr else 0)
        except Exception as cache_err:
            logger.debug(f"Could not clear strategy settings cache: {cache_err}")
        
        # Audit log
        log_admin_action('STRATEGY_SETTINGS_UPDATE', updated, request)
        
        logger.info(f"🎯 Strategy settings saved to PostgreSQL: {updated}")
        # Analyser toggles apply immediately via signal_executor DB reads / app flag;
        # EMA/threshold/persistence still need session restart.
        restart_needed = any(
            k in updated for k in (
                'signal_threshold', 'min_persistence', 'warmup_time',
                'ema5_period', 'ema21_period',
            )
        )
        if restart_needed:
            logger.warning("⚠️ Some strategy changes require session restart to take effect")
        
        return {
            'success': True,
            'updated': updated,
            'restart_required': restart_needed,
            'message': (
                'Settings saved. Restart trading session to apply EMA/threshold/persistence changes.'
                if restart_needed else
                'Settings saved and applied.'
            )
        }
        
    except Exception as e:
        logger.error(f"Failed to update strategy settings: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# =========================================================================
# BACKUP & EXPORT ENDPOINTS (v10.0)
# =========================================================================

@router.get('/backup/last')
async def get_last_backup_time(auth: bool = Depends(verify_admin_session)):
    """Get timestamp of last database backup."""
    try:
        backup_dir = Path(__file__).parent.parent.parent / 'backups'
        if not backup_dir.exists():
            return {'success': True, 'last_backup': None}
        
        # Find most recent backup file
        backups = list(backup_dir.glob('backup_*.sql'))
        if not backups:
            return {'success': True, 'last_backup': None}
        
        latest = max(backups, key=lambda p: p.stat().st_mtime)
        last_backup = datetime.fromtimestamp(latest.stat().st_mtime).isoformat()
        
        return {'success': True, 'last_backup': last_backup}
    except Exception as e:
        logger.error(f"Failed to get last backup time: {e}")
        return {'success': False, 'error': str(e)}


@router.post('/backup/database')
async def create_database_backup(
    request: Request,
    auth: bool = Depends(verify_admin_session)
):
    """Create PostgreSQL database backup. Requires admin auth."""
    try:
        backup_dir = Path(__file__).parent.parent.parent / 'backups'
        backup_dir.mkdir(exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        backup_file = backup_dir / f'backup_{timestamp}.sql'
        
        # Get database credentials from environment
        db_host = os.getenv('DB_HOST', 'localhost')
        db_port = os.getenv('DB_PORT', '5432')
        db_name = os.getenv('DB_NAME', 'quantalgo')
        db_user = os.getenv('DB_USER', 'postgres')
        db_password = os.getenv('DB_PASSWORD', '')
        
        # Use pg_dump to create backup
        import subprocess
        env = os.environ.copy()
        env['PGPASSWORD'] = db_password
        
        cmd = [
            'pg_dump',
            '-h', db_host,
            '-p', db_port,
            '-U', db_user,
            '-d', db_name,
            '-f', str(backup_file),
            '--no-password'
        ]
        
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
        
        if result.returncode != 0:
            raise Exception(f"pg_dump failed: {result.stderr}")
        
        # Audit log
        log_admin_action('DATABASE_BACKUP', {'file': backup_file.name}, request)
        
        logger.info(f"💾 Database backup created: {backup_file.name}")
        return {
            'success': True,
            'file': backup_file.name,
            'size_mb': round(backup_file.stat().st_size / (1024*1024), 2),
            'timestamp': datetime.now().isoformat()
        }
        
    except subprocess.TimeoutExpired:
        return {'success': False, 'error': 'Backup timed out after 60 seconds'}
    except FileNotFoundError:
        return {'success': False, 'error': 'pg_dump not found. Install PostgreSQL client tools.'}
    except Exception as e:
        logger.error(f"Failed to create backup: {e}")
        return {'success': False, 'error': str(e)}


# =========================================================================
# SCHEDULER MANAGEMENT (v9.3)
# =========================================================================

@router.get('/scheduler/status')
async def get_scheduler_status(auth: bool = Depends(verify_admin_session)):
    """
    🕐 Get scheduler status and scheduled jobs (v9.3)
    """
    try:
        from src.services.scheduler import get_scheduler
        scheduler = get_scheduler()
        return {'success': True, 'scheduler': scheduler.get_status()}
    except Exception as e:
        logger.error(f"Failed to get scheduler status: {e}")
        return {'success': False, 'error': str(e)}


@router.post('/scheduler/trigger/{job_id}')
async def trigger_scheduler_job(
    job_id: str,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    🔄 Manually trigger a scheduled job (v9.3)
    """
    try:
        from src.services.scheduler import get_scheduler
        scheduler = get_scheduler()
        success = scheduler.trigger_job(job_id)
        
        if success:
            log_admin_action('SCHEDULER_JOB_TRIGGERED', {'job_id': job_id}, request)
            return {'success': True, 'message': f'Job {job_id} triggered'}
        else:
            return {'success': False, 'message': f'Job {job_id} not found'}
    except Exception as e:
        logger.error(f"Failed to trigger scheduler job: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class SchedulerConfigRequest(BaseModel):
    """Scheduler configuration update request."""
    auto_square_off_enabled: Optional[bool] = None
    auto_daily_reset_enabled: Optional[bool] = None
    nse_square_off_time: Optional[str] = None
    mcx_square_off_time: Optional[str] = None
    warning_minutes: Optional[int] = None


@router.post('/scheduler/config')
async def update_scheduler_config(
    payload: SchedulerConfigRequest,
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    🕐 Update scheduler configuration (v9.3)
    
    Note: Changes take effect on next scheduler restart.
    """
    try:
        updated = {}
        
        if payload.auto_square_off_enabled is not None:
            os.environ['AUTO_SQUARE_OFF_ENABLED'] = str(payload.auto_square_off_enabled).lower()
            updated['auto_square_off_enabled'] = payload.auto_square_off_enabled
            
        if payload.auto_daily_reset_enabled is not None:
            os.environ['AUTO_DAILY_RESET_ENABLED'] = str(payload.auto_daily_reset_enabled).lower()
            updated['auto_daily_reset_enabled'] = payload.auto_daily_reset_enabled
            
        if payload.nse_square_off_time is not None:
            os.environ['NSE_SQUARE_OFF_TIME'] = payload.nse_square_off_time
            updated['nse_square_off_time'] = payload.nse_square_off_time
            
        if payload.mcx_square_off_time is not None:
            os.environ['MCX_SQUARE_OFF_TIME'] = payload.mcx_square_off_time
            updated['mcx_square_off_time'] = payload.mcx_square_off_time
            
        if payload.warning_minutes is not None:
            os.environ['SQUARE_OFF_WARNING_MINUTES'] = str(payload.warning_minutes)
            updated['warning_minutes'] = payload.warning_minutes
        
        log_admin_action('SCHEDULER_CONFIG_UPDATE', updated, request)
        
        logger.info(f"🕐 Scheduler config updated: {updated}")
        return {
            'success': True, 
            'updated': updated,
            'note': 'Restart scheduler for changes to take effect'
        }
        
    except Exception as e:
        logger.error(f"Failed to update scheduler config: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post('/scheduler/restart')
async def restart_scheduler(
    request: Request,
    auth: bool = Depends(verify_admin_session),
):
    """
    🔄 Restart the scheduler with new configuration (v9.3)
    """
    try:
        from src.services.scheduler import get_scheduler
        scheduler = get_scheduler()
        
        # Stop current scheduler
        scheduler.stop()
        
        # Reload configuration
        scheduler.enabled = os.getenv('SCHEDULER_ENABLED', 'true').lower() == 'true'
        scheduler.auto_square_off_enabled = os.getenv('AUTO_SQUARE_OFF_ENABLED', 'true').lower() == 'true'
        scheduler.auto_daily_reset_enabled = os.getenv('AUTO_DAILY_RESET_ENABLED', 'true').lower() == 'true'
        scheduler.nse_square_off_time = os.getenv('NSE_SQUARE_OFF_TIME', '15:25')
        scheduler.mcx_square_off_time = os.getenv('MCX_SQUARE_OFF_TIME', '23:25')
        scheduler.warning_minutes = int(os.getenv('SQUARE_OFF_WARNING_MINUTES', '5'))
        
        # Start with new config
        scheduler.start()
        
        log_admin_action('SCHEDULER_RESTART', {}, request)
        
        return {'success': True, 'message': 'Scheduler restarted', 'status': scheduler.get_status()}
        
    except Exception as e:
        logger.error(f"Failed to restart scheduler: {e}")
        raise HTTPException(status_code=500, detail=str(e))
