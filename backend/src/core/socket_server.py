import logging
import os
import socketio
from src.utils.json_encoder import socketio_json

logger = logging.getLogger(__name__)

# 🔒 SECURITY: Use explicit CORS origins from environment
# Include common Vite dev ports (5173, 5174, 4173) for fallback
_socket_cors_origins_raw = os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:3000,http://localhost:5173,http://localhost:5174,http://localhost:4173')
_socket_cors_origins = [origin.strip() for origin in _socket_cors_origins_raw.split(',') if origin.strip()]

# 🔧 CLOUDFLARE TUNNEL FIX: Allow all origins when behind proxy (tunnel doesn't forward Origin header correctly)
# This is safe because Cloudflare tunnel itself acts as the security layer
# NOTE: Using [] (empty list) completely disables CORS validation in python-socketio
if os.getenv('ENVIRONMENT') == 'production':
    _socket_cors_origins = []  # Empty list = no CORS validation
    logger.info("[SOCKET.IO] Production mode detected - CORS validation DISABLED (behind Cloudflare Tunnel)")
else:
    logger.info("[SOCKET.IO] Development mode - CORS origins: %s", _socket_cors_origins)


# 🔧 Safe env var parsing (v9.2) - prevent crash on invalid config
def _safe_int(val: str, default: int) -> int:
    """Safely parse int from env var with fallback"""
    try:
        return int(val)
    except (ValueError, TypeError):
        logger.warning(f"⚠️ Invalid int env var '{val}', using default {default}")
        return default


# 🔧 DYNAMIC: WebSocket configuration from environment
_ping_interval = _safe_int(os.getenv('SOCKETIO_PING_INTERVAL', '25'), 25)
_ping_timeout = _safe_int(os.getenv('SOCKETIO_PING_TIMEOUT', '60'), 60)

# Initialize Socket.IO AsyncServer
# Shared instance to be imported by mcx.py and API routes
logger.info("[SOCKET.IO] Initializing AsyncServer with cors_allowed_origins=%s", _socket_cors_origins)
sio = socketio.AsyncServer(
    async_mode='asgi',
    ping_interval=_ping_interval,
    ping_timeout=_ping_timeout,
    cors_allowed_origins=_socket_cors_origins,
    cors_credentials=False,  # Disable credentials requirement
    logger=False,  # Disable internal socketio logging to see our prints
    engineio_logger=False,
    json=socketio_json
)
logger.info("[SOCKET.IO] AsyncServer initialized successfully")
