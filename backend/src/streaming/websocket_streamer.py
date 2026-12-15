"""
WebSocket Streamer for Angel One
Real-time tick data via SmartWebSocketV2

Integrates with ML Observer for signal prediction
"""
import asyncio
import logging
import os
import queue
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional

import redis

from .streaming_indicators import StreamingIndicators
from .option_chain_manager import OptionChainManager

logger = logging.getLogger(__name__)

# Angel One imports
try:
    from SmartApi import SmartConnect
    from SmartApi.smartWebSocketV2 import SmartWebSocketV2
    import pyotp
    from src.utils.smartapi_ws_compat import apply_smartapi_ws_compat

    apply_smartapi_ws_compat(SmartWebSocketV2)
    ANGEL_AVAILABLE = True
except ImportError:
    ANGEL_AVAILABLE = False
    logger.warning("SmartAPI not available: pip install smartapi-python pyotp")


class WebSocketStreamer:
    """
    Angel One WebSocket streamer with ML Observer integration.
    
    Flow:
    1. Connect to Angel One WebSocket
    2. Subscribe to symbols
    3. Process ticks → Update StreamingIndicators
    4. Generate signal snapshots → Publish to Redis
    5. ML Observer reads from Redis → Makes predictions
    """
    
    # Exchange codes for Angel One
    EXCHANGE_CODES = {
        'NSE': 1,
        'NFO': 2,
        'BSE': 3,
        'BFO': 4,
        'MCX': 5,
        'NCDEX': 7
    }
    
    def __init__(self, redis_host: str = 'localhost', redis_port: int = 6379):
        """
        Initialize WebSocket streamer.
        
        Args:
            redis_host: Redis host for signal publishing
            redis_port: Redis port
        """
        self.smart_api: Optional[SmartConnect] = None
        self.ws: Optional[SmartWebSocketV2] = None
        self.feed_token: Optional[str] = None
        
        # Redis for ML Observer integration
        self.redis_client: Optional[redis.Redis] = None
        self.redis_host = redis_host
        self.redis_port = redis_port
        
        # Symbol management
        self.subscribed_tokens: Dict[str, Dict] = {}  # token -> symbol info
        self.indicators_map: Dict[str, StreamingIndicators] = {}  # token -> indicators
        
        # Option chain manager
        self.option_manager: Optional[OptionChainManager] = None
        
        # State
        self.is_streaming = False
        self.is_connected = False
        
        # Callbacks
        self.on_signal: Optional[Callable[[Dict], None]] = None
        self.on_tick: Optional[Callable[[Dict], None]] = None
        
        # Stats
        self.stats = {
            'ticks_received': 0,
            'signals_generated': 0,
            'start_time': None
        }
    
    def connect(self, api_key: str = None, client_code: str = None,
                password: str = None, totp_secret: str = None) -> bool:
        """
        Connect to Angel One API.
        
        Uses environment variables if credentials not provided.
        """
        if not ANGEL_AVAILABLE:
            logger.error("SmartAPI not installed")
            return False
        
        # Get credentials from env if not provided
        api_key = api_key or os.getenv('ANGEL_ONE_API_KEY') or os.getenv('ANGELONE_API_KEY')
        client_code = client_code or os.getenv('ANGEL_ONE_CLIENT_CODE') or os.getenv('ANGELONE_CLIENT_ID')
        password = password or os.getenv('ANGEL_ONE_PASSWORD') or os.getenv('ANGELONE_PASSWORD')
        totp_secret = totp_secret or os.getenv('ANGEL_ONE_TOTP_SECRET') or os.getenv('ANGELONE_TOTP_SECRET')
        
        if not all([api_key, client_code, password, totp_secret]):
            logger.error("Missing Angel One credentials")
            return False
        
        try:
            self.smart_api = SmartConnect(api_key=api_key)
            from src.brokers.angel_client import apply_real_client_address
            apply_real_client_address(self.smart_api)
            totp = pyotp.TOTP(totp_secret).now()
            
            session = self.smart_api.generateSession(client_code, password, totp)
            
            if session.get('status') and session.get('data'):
                self.feed_token = self.smart_api.getfeedToken()
                self.option_manager = OptionChainManager(self.smart_api)
                self.is_connected = True
                
                logger.info("=" * 60)
                logger.info("✅ Angel One WebSocket Connected")
                logger.info(f"   Client: {client_code}")
                logger.info(f"   Feed Token: {self.feed_token[:20]}...")
                logger.info("=" * 60)
                
                # Connect to Redis
                self._connect_redis()
                
                return True
            else:
                logger.error(f"Login failed: {session.get('message', 'Unknown error')}")
                return False
                
        except Exception as e:
            logger.error(f"Connection error: {e}")
            return False
    
    def _connect_redis(self) -> bool:
        """Connect to Redis for ML Observer integration"""
        try:
            self.redis_client = redis.Redis(
                host=self.redis_host,
                port=self.redis_port,
                decode_responses=True
            )
            self.redis_client.ping()
            logger.info(f"✅ Redis connected: {self.redis_host}:{self.redis_port}")
            return True
        except Exception as e:
            logger.warning(f"Redis connection failed: {e}")
            self.redis_client = None
            return False
    
    def subscribe(self, symbols: List[Dict]) -> None:
        """
        Subscribe to symbols for streaming.
        
        Args:
            symbols: List of dicts with 'symbol', 'exchange', 'token'
                    e.g., [{'symbol': 'NIFTY', 'exchange': 'NSE', 'token': '99926000'}]
        """
        for sym in symbols:
            token = str(sym['token'])
            self.subscribed_tokens[token] = sym
            self.indicators_map[token] = StreamingIndicators()
            logger.info(f"✓ Subscribed: {sym['symbol']} ({sym['exchange']}) - Token: {token}")
    
    def start_streaming(self) -> None:
        """Start WebSocket streaming"""
        if not self.subscribed_tokens:
            logger.error("No symbols subscribed")
            return
        
        if not self.feed_token:
            logger.error("Not connected to Angel One")
            return
        
        self.is_streaming = True
        self.stats['start_time'] = datetime.now()
        
        # Prepare token list
        token_list = []
        for token, info in self.subscribed_tokens.items():
            exchange_code = self.EXCHANGE_CODES.get(info['exchange'].upper(), 1)
            token_list.append({
                "exchangeType": exchange_code,
                "tokens": [token]
            })
        
        # WebSocket callbacks
        def on_data(wsapp, message):
            self._process_tick(message)
        
        def on_open(wsapp):
            logger.info("")
            logger.info("=" * 60)
            logger.info("🔴 WEBSOCKET CONNECTED - STREAMING LIVE DATA")
            logger.info("=" * 60)
            # Subscribe (mode 2 = Quote with OHLC)
            wsapp.subscribe(2, token_list)
        
        def on_error(wsapp, error):
            logger.error(f"WebSocket error: {error}")
        
        def on_close(wsapp):
            logger.info("⚫ WebSocket closed")
            self.is_streaming = False
        
        try:
            self.ws = SmartWebSocketV2(
                auth_token=self.feed_token,
                api_key=self.smart_api.api_key,
                client_code=self.smart_api.userId,
                feed_token=self.feed_token
            )
            
            self.ws.on_open = on_open
            self.ws.on_data = on_data
            self.ws.on_error = on_error
            self.ws.on_close = on_close
            
            # Run in thread
            threading.Thread(target=self.ws.connect, daemon=True).start()
            
        except Exception as e:
            logger.error(f"WebSocket connection error: {e}")
    
    def _process_tick(self, message: Dict) -> None:
        """Process incoming tick data"""
        try:
            token = str(message.get('token', ''))
            
            if token not in self.subscribed_tokens:
                return
            
            self.stats['ticks_received'] += 1
            
            # Update indicators
            indicators_obj = self.indicators_map[token]
            indicators_obj.update(message)
            
            # Callback for raw tick
            if self.on_tick:
                self.on_tick(message)
            
            # Check if enough data for signals
            indicators = indicators_obj.calculate_all()
            if not indicators:
                return
            
            sym_info = self.subscribed_tokens[token]
            
            # Generate signal snapshot
            snapshot = indicators_obj.get_signal_snapshot()
            snapshot['symbol'] = sym_info['symbol']
            snapshot['exchange'] = sym_info['exchange']
            snapshot['token'] = token
            snapshot['spot_price'] = indicators['current_price']
            
            # Determine option type based on trend
            if indicators['rsi'] < 35 or indicators['bb_position'] < 0.2:
                option_type = 'CE'  # Bullish signal
            elif indicators['rsi'] > 65 or indicators['bb_position'] > 0.8:
                option_type = 'PE'  # Bearish signal
            else:
                option_type = None  # No clear signal
            
            # Publish to Redis for ML Observer
            if option_type and self.redis_client:
                self._publish_snapshot(option_type, snapshot)
            
            # Callback for signal
            if self.on_signal and option_type:
                snapshot['option_type'] = option_type
                self.on_signal(snapshot)
                self.stats['signals_generated'] += 1
                
        except Exception as e:
            logger.error(f"Error processing tick: {e}")
    
    def _publish_snapshot(self, option_type: str, snapshot: Dict) -> None:
        """Publish signal snapshot to Redis for ML Observer"""
        if not self.redis_client:
            return
        
        try:
            import json
            key = f"signal_snapshot:{option_type}"
            self.redis_client.set(key, json.dumps(snapshot, default=str))
            self.redis_client.set(f"{key}:timestamp", datetime.now().isoformat())
            logger.debug(f"Published snapshot to {key}")
        except Exception as e:
            logger.error(f"Failed to publish snapshot: {e}")
    
    def stop(self) -> None:
        """Stop streaming"""
        self.is_streaming = False
        if self.ws:
            try:
                self.ws.close_connection()
            except:
                pass
        logger.info("WebSocket streamer stopped")
    
    def get_stats(self) -> Dict:
        """Get streaming statistics"""
        uptime = None
        if self.stats['start_time']:
            uptime = (datetime.now() - self.stats['start_time']).total_seconds()
        
        return {
            **self.stats,
            'uptime_seconds': uptime,
            'is_streaming': self.is_streaming,
            'symbols_subscribed': len(self.subscribed_tokens)
        }


# Convenience function for quick start
def create_streamer(symbols: List[Dict] = None) -> WebSocketStreamer:
    """
    Create and connect a WebSocket streamer.
    
    Uses credentials from environment variables.
    
    Example:
        symbols = [
            {'symbol': 'NIFTY', 'exchange': 'NSE', 'token': '99926000'},
            {'symbol': 'BANKNIFTY', 'exchange': 'NSE', 'token': '99926009'}
        ]
        streamer = create_streamer(symbols)
        streamer.start_streaming()
    """
    streamer = WebSocketStreamer()
    
    if streamer.connect():
        if symbols:
            streamer.subscribe(symbols)
        return streamer
    
    return None
