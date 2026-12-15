"""Simple Angel One broker wrapper with DRY-RUN support.

This isolates SmartAPI calls so the rest of the codebase remains testable.
"""
from __future__ import annotations

import logging
import os
import time
import random
from collections import OrderedDict
from datetime import datetime
from typing import Any, Dict, Optional
from threading import Lock
import threading
import json
import types

try:
    from SmartApi import SmartConnect  # type: ignore
    from SmartApi.smartWebSocketOrderUpdate import SmartWebSocketOrderUpdate  # type: ignore
except ImportError:  # pragma: no cover – keeps mypy happy if library absent
    SmartConnect = Any  # pylint: disable=invalid-name
    SmartWebSocketOrderUpdate = Any  # pylint: disable=invalid-name

logger = logging.getLogger(__name__)

class RateLimiter:
    """Simple rate limiter to prevent API abuse."""
    def __init__(self, max_calls: int = 10, time_window: int = 60):
        self.max_calls = max_calls
        self.time_window = time_window
        # 🔒 FIX: Use deque with maxlen to prevent unbounded memory growth
        from collections import deque
        self.calls = deque(maxlen=max_calls * 2)  # Allow some buffer for cleanup
        self.lock = Lock()
    
    def can_proceed(self) -> bool:
        """Check if we can make another API call."""
        with self.lock:
            now = time.time()
            # Remove old calls outside the time window (deque-safe)
            while self.calls and (now - self.calls[0]) >= self.time_window:
                self.calls.popleft()
            
            if len(self.calls) < self.max_calls:
                self.calls.append(now)
                return True
            return False
    
    def wait_time(self) -> float:
        """Get time to wait before next call is allowed."""
        with self.lock:
            if not self.calls:
                return 0.0
            return max(0.0, self.time_window - (time.time() - self.calls[0]))
    
    def acquire(self) -> None:
        """Block until we can proceed with an API call (rate-limit aware)."""
        while not self.can_proceed():
            wait = self.wait_time()
            if wait > 0:
                time.sleep(min(wait + 0.1, 1.0))  # Sleep with small buffer, max 1s per iteration

class Broker:
    """Angel One SmartAPI thin wrapper for live trading."""

    def __init__(self, smart_api, sio: Any = None):
        self.smart_api = smart_api
        self.sio = sio
        
        # Rate limiters based on Angel One official API limits
        # https://smartapi.angelbroking.com/docs/RateLimit
        # ─────────────────────────────────────────────────────────────────────
        # API                     | /sec | /min | /hour
        # ─────────────────────────────────────────────────────────────────────
        # getRMS (funds)          |  2   |  -   |   -
        # getPosition             |  1   |  -   |   -
        # getOrderBook            |  1   |  -   |   -
        # getTradeBook            |  1   |  -   |   -
        # placeOrder              |  9   | 500  | 1000
        # modifyOrder             |  9   | 500  | 1000
        # cancelOrder             |  9   | 500  | 1000
        # getLtpData              | 10   | 500  | 5000
        # quote                   | 10   | 500  | 5000
        # getCandleData           |  3   | 180  | 5000
        # optionGreek             |  1   |  -   |   -
        # ─────────────────────────────────────────────────────────────────────
        self.rate_limiter = RateLimiter(max_calls=10, time_window=60)  # General fallback
        self.position_limiter = RateLimiter(max_calls=1, time_window=1)  # getPosition: 1/sec (startup sync only)
        self.order_book_limiter = RateLimiter(max_calls=1, time_window=1)  # getOrderBook: 1/sec
        # getTradeBook: NOT USED - WebSocket Order Update provides LIVE trade data
        self.order_place_limiter = RateLimiter(max_calls=9, time_window=1)  # placeOrder: 9/sec (500/min)
        self.rms_limiter = RateLimiter(max_calls=2, time_window=1)  # getRMS: 2/sec (funds)
        self.ltp_limiter = RateLimiter(max_calls=10, time_window=1)  # getLtpData: 10/sec
        self.quote_limiter = RateLimiter(max_calls=10, time_window=1)  # quote: 10/sec
        self.candle_limiter = RateLimiter(max_calls=3, time_window=1)  # getCandleData: 3/sec
        self.option_greek_limiter = RateLimiter(max_calls=1, time_window=1)  # optionGreek: 1/sec
        
        # Cache for order book to reduce API calls (1/sec limit)
        self._order_book_cache = None
        self._order_book_cache_time = 0
        self._order_book_cache_ttl = 10  # 10 seconds TTL
        
        # NO position caching - WebSocket Order Update provides LIVE position updates
        # Only need API call once at startup to sync existing positions
        
        # WebSocket order updates - real-time order tracking
        self.order_ws = None
        self._order_ws_reconnect_attempts = 0
        self._order_ws_max_reconnects = 5
        self._order_ws_reconnect_thread = None
        self._order_ws_waf_blocked = False
        self.live_orders = OrderedDict()  # Real-time order tracking (OrderedDict for O(1) FIFO eviction, v9.3)
        self.orders_lock = Lock()
        
        # Hybrid position tracking: one-time API sync + WebSocket fill updates
        self._live_positions = {}  # symbol -> {qty, avg_price, pnl, ...}
        self._positions_lock = Lock()
        self._positions_initialized = False
        
        # Daily realized P&L - persists even after positions are closed
        self._daily_realized_pnl = 0.0
        self._daily_realized_date = None  # Reset on new trading day
        
        # 🔧 v10.0: Callback to update live_engine entry prices with actual fill prices
        self._fill_price_callback = None
        
        # Cached funds data (60-second TTL - reduced from 5 min to prevent stale data, v9.3)
        self._funds_cache = None
        self._funds_cache_time = 0
        self._funds_cache_ttl = 60  # 60 seconds (was 300 - too stale for order decisions)
        
        # Cache login params for future refresh (supports ANGEL_ONE_* primary env vars and ANGEL_* aliases)
        self._login_params = {}
        if self.smart_api and hasattr(self.smart_api, "api_key"):
            self._login_params["api_key"] = getattr(self.smart_api, "api_key", None)
            self._login_params["client_code"] = getattr(self.smart_api, "client_code", None)

        self._session_refresh_lock = Lock()
        self._last_session_refresh_time = 0.0
        self._token_refresh_callbacks = []

        # Set client_code from environment if not set
        if self.smart_api is not None and (not hasattr(self.smart_api, 'client_code') or not self.smart_api.client_code):
            self.smart_api.client_code = (
                os.getenv('ANGEL_ONE_CLIENT_CODE')
                or os.getenv('ANGEL_CLIENT_CODE')
                or os.getenv('ANGEL_CLIENT_ID')
            )
        if self.smart_api is not None and not self._login_params.get("client_code"):
            self._login_params["client_code"] = getattr(self.smart_api, "client_code", None)

        # Wire AngelGreeksAPI token refresh callback so Greeks calls also self-heal on AG8001
        try:
            from src.brokers.angel_greeks import get_angel_greeks_api
            get_angel_greeks_api().set_token_refresh_callback(self._refresh_session)
        except Exception:
            pass

        # Initialize order WebSocket for real-time updates
        self._initialize_order_websocket()
            
    def _initialize_order_websocket(self):
        """Initialize WebSocket for real-time order updates."""
        if not self.smart_api:
            logger.warning("No SmartAPI instance - skipping order WebSocket initialization")
            return
            
        try:
            # Get required tokens from SmartAPI session
            auth_token = getattr(self.smart_api, 'jwtToken', None)
            api_key = getattr(self.smart_api, 'api_key', None)
            client_code = getattr(self.smart_api, 'client_code', None)
            feed_token = getattr(self.smart_api, 'feedToken', None)
            
            logger.info(f"WebSocket credentials check:")
            logger.info(f"  - auth_token: {'✅ Present' if auth_token else '❌ Missing'}")
            logger.info(f"  - api_key: {'✅ Present' if api_key else '❌ Missing'}")
            logger.info(f"  - client_code: {'✅ Present' if client_code else '❌ Missing'}")
            logger.info(f"  - feed_token: {'✅ Present' if feed_token else '❌ Missing'}")
            
            if not all([auth_token, api_key, client_code, feed_token]):
                logger.error("❌ Missing WebSocket credentials - order updates will NOT work")
                logger.error("This means order history will be empty until you place new orders")
                return
                
            # Import the WebSocket class
            try:
                from SmartApi.smartWebSocketOrderUpdate import SmartWebSocketOrderUpdate
                logger.info("✅ SmartWebSocketOrderUpdate imported successfully")
            except ImportError as e:
                logger.error(f"❌ Failed to import SmartWebSocketOrderUpdate: {e}")
                return
                
            # Create WebSocket instance
            logger.info("🔧 Creating order WebSocket instance...")
            self.order_ws = SmartWebSocketOrderUpdate(
                auth_token=auth_token,
                api_key=api_key,
                client_code=client_code,
                feed_token=feed_token
            )
            
            # Set callback after instantiation (compatibility with different versions)
            self.order_ws.order_update_callback = self._handle_order_update
            self._order_ws_waf_blocked = False

            # Compatibility shim:
            # Some SmartAPI client versions only log messages and never invoke a callback.
            # Wrap on_message so every inbound message is parsed and forwarded to our handler.
            try:
                original_on_message = getattr(self.order_ws, 'on_message', None)

                def _wrapped_on_message(this, wsapp, message):
                    try:
                        payload = message
                        if isinstance(message, (bytes, bytearray)):
                            payload = message.decode('utf-8', errors='ignore')
                        if isinstance(payload, str):
                            payload_str = payload.strip()
                            if payload_str:
                                payload = json.loads(payload_str)
                        if isinstance(payload, dict):
                            this.order_update_callback(payload)
                    except Exception as exc:
                        logger.debug(f"Order WS message parse/dispatch failed: {exc}")

                    if callable(original_on_message):
                        try:
                            return original_on_message(wsapp, message)
                        except Exception:
                            return None
                    return None

                if callable(original_on_message):
                    self.order_ws.on_message = types.MethodType(_wrapped_on_message, self.order_ws)
            except Exception as exc:
                logger.debug(f"Order WS on_message wrap failed: {exc}")

            # tns.angelone.in often returns HTTP 200 + HTML "Request Rejected" (WAF).
            # Do not ERROR-spam or retry forever — market feed can still be fine.
            try:
                from src.core.angel_ws_noise import is_angel_waf_handshake_reject

                def _order_on_error(this, wsapp, error=None, *args, **kwargs):
                    err = error if error is not None else (args[0] if args else "unknown")
                    if is_angel_waf_handshake_reject(err):
                        if not self._order_ws_waf_blocked:
                            self._order_ws_waf_blocked = True
                            logger.error(
                                "❌ Angel order-update WS WAF rejected "
                                "(wss://tns.angelone.in/smart-order-update). "
                                "Market ticks/paper can still work; live broker "
                                "fill streaming needs Angel to allow this IP on "
                                "order WS (or run from VPS static IP 5.223.57.161)."
                            )
                        try:
                            this.current_retry_attempt = this.MAX_CONNECTION_RETRY_ATTEMPTS
                        except Exception:
                            pass
                        return
                    logger.error("Order WebSocket error: %s", err)

                def _order_on_close(this, wsapp, close_status_code=None, close_msg=None, *args, **kwargs):
                    if self._order_ws_waf_blocked:
                        logger.warning(
                            "Order WebSocket closed after WAF reject — not retrying"
                        )
                        return
                    try:
                        this.retry_connect()
                    except Exception as close_err:
                        logger.debug("Order WS close/retry: %s", close_err)

                self.order_ws.on_error = types.MethodType(_order_on_error, self.order_ws)
                self.order_ws.on_close = types.MethodType(_order_on_close, self.order_ws)
            except Exception as exc:
                logger.debug(f"Order WS WAF handlers wrap failed: {exc}")
            
            # Start WebSocket in background thread with reconnection (v9.3)
            def start_order_ws_with_reconnect():
                while self._order_ws_reconnect_attempts < self._order_ws_max_reconnects:
                    if self._order_ws_waf_blocked:
                        logger.warning(
                            "Skipping order WS reconnect — Angel WAF blocked this IP"
                        )
                        break
                    try:
                        logger.info(f"🚀 Starting order update WebSocket (attempt {self._order_ws_reconnect_attempts + 1}/{self._order_ws_max_reconnects})...")
                        self.order_ws.connect()
                        if self._order_ws_waf_blocked:
                            break
                        logger.info("✅ Order WebSocket connected successfully")
                        # Reset reconnect counter on successful connection
                        self._order_ws_reconnect_attempts = 0
                        # WebSocket blocks here until disconnect
                        break
                    except Exception as e:
                        from src.core.angel_ws_noise import is_angel_waf_handshake_reject
                        if is_angel_waf_handshake_reject(e):
                            self._order_ws_waf_blocked = True
                            logger.error(
                                "❌ Angel order WS WAF rejected on connect — stopping retries"
                            )
                            break
                        self._order_ws_reconnect_attempts += 1
                        logger.error(f"❌ Order WebSocket connection failed: {e}")
                        if self._order_ws_reconnect_attempts < self._order_ws_max_reconnects:
                            wait_time = min(30, 2 ** self._order_ws_reconnect_attempts)  # Exponential backoff, max 30s
                            logger.info(f"🔄 Reconnecting in {wait_time}s...")
                            time.sleep(wait_time)
                        else:
                            logger.error(f"❌ Order WebSocket gave up after {self._order_ws_max_reconnects} attempts")
                            
            self._order_ws_reconnect_thread = threading.Thread(target=start_order_ws_with_reconnect, daemon=True, name="OrderWS-Reconnect")
            self._order_ws_reconnect_thread.start()
            logger.info("🔄 Order update WebSocket thread started with auto-reconnect")
            
            # Populate WebSocket cache with existing orders (one-time API call)
            self._populate_websocket_cache_with_existing_orders()
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize order WebSocket: {e}")
    
    def _parse_order_timestamp(self, order: dict) -> tuple:
        """
        Parse order timestamp from API response.
        Returns (timestamp_float, formatted_string) tuple.
        
        v9.0: Fixed silent exception handling - now logs parsing failures.
        """
        update_time = order.get('updatetime', '')  # "23-Jul-2025 16:20:09"
        order_date = order.get('orderdate', '')     # "2025-07-23"
        order_time = order.get('ordertime', '')     # "19:08:00"
        
        # Try updatetime first (most accurate)
        if update_time:
            try:
                parsed_time = datetime.strptime(update_time, '%d-%b-%Y %H:%M:%S')
                return parsed_time.timestamp(), parsed_time.strftime('%Y-%m-%d %H:%M:%S')
            except ValueError as e:
                logger.debug(f"updatetime parse failed (format mismatch): {e}")
        
        # Fallback to orderdate + ordertime
        if order_date and order_time:
            try:
                datetime_str = f"{order_date} {order_time}"
                parsed_time = datetime.strptime(datetime_str, '%Y-%m-%d %H:%M:%S')
                return parsed_time.timestamp(), datetime_str
            except ValueError as e:
                logger.debug(f"orderdate/ordertime parse failed: {e}")
        
        # Final fallback to current time
        return time.time(), time.strftime('%Y-%m-%d %H:%M:%S')
            
    def _populate_websocket_cache_with_existing_orders(self):
        """One-time API call to populate WebSocket cache with existing orders."""
        try:
            logger.info("📥 Fetching existing orders to populate WebSocket cache...")
            
            # Make one API call to get existing orders
            response = self._call_with_token_refresh(self.smart_api.orderBook)
            
            if response and isinstance(response, dict) and response.get('status') and response.get('data'):
                existing_orders = response['data']
                
                # Only log summary instead of full order structure
                if existing_orders:
                    logger.info(f"✅ Populated WebSocket cache with {len(existing_orders)} existing orders")
                
                with self.orders_lock:
                    for order in existing_orders:
                        order_id = order.get('orderid')
                        if order_id:
                            timestamp, formatted_timestamp = self._parse_order_timestamp(order)
                            
                            # Add to WebSocket cache with preserved timestamp
                            self.live_orders[order_id] = {
                                'timestamp': timestamp,
                                'data': order,
                                'formatted_timestamp': formatted_timestamp
                            }
                
                # Remove duplicate log message - already logged above
            else:
                logger.info("No existing orders found to populate cache")
                
        except Exception as e:
            logger.warning(f"Failed to populate WebSocket cache with existing orders: {e}")
            # This is not critical - WebSocket will still work for new orders
            
    def refresh_order_cache_from_api(self):
        """Emergency method to refresh order cache using API if WebSocket fails."""
        try:
            logger.info("🔄 Refreshing order cache from API...")
            
            if not self.rate_limiter.can_proceed():
                wait_time = self.rate_limiter.wait_time()
                logger.warning(f"Rate limit hit, waiting {wait_time:.1f}s")
                time.sleep(wait_time)
            
            response = self._call_with_token_refresh(self.smart_api.orderBook)
            
            if response and isinstance(response, dict) and response.get('status') and response.get('data'):
                orders = response['data']
                
                # Debug: Log first order to see the exact structure from API
                if orders:
                    logger.info(f"🔍 DEBUG: API order structure: {json.dumps(orders[0], indent=2)}")
                
                with self.orders_lock:
                    # Clear existing cache and repopulate
                    self.live_orders.clear()
                    for order in orders:
                        order_id = order.get('orderid')
                        if order_id:
                            timestamp, formatted_timestamp = self._parse_order_timestamp(order)
                            
                            self.live_orders[order_id] = {
                                'timestamp': timestamp,
                                'data': order,
                                'formatted_timestamp': formatted_timestamp
                            }
                
                logger.info(f"✅ Refreshed cache with {len(orders)} orders from API")
                return True
            else:
                logger.warning("API refresh failed - no valid response")
                return False
                
        except Exception as e:
            logger.error(f"Failed to refresh order cache from API: {e}")
            return False
            
    def _handle_order_update(self, order_data: dict):
        """Handle real-time order updates from WebSocket."""
        try:
            with self.orders_lock:
                # WebSocket messages have order data nested under 'orderData'
                actual_order_data = order_data.get('orderData', order_data)
                order_id = actual_order_data.get('orderid', actual_order_data.get('orderId'))
                
                logger.info(f"🔍 WebSocket order update: ID={order_id}, Status={actual_order_data.get('orderstatus', 'unknown')}")
                logger.debug(f"Raw WebSocket data structure: {json.dumps(order_data, indent=2)}")
                
                if order_id:
                    # Store/update order in real-time cache (use the actual order data, not the wrapper)
                    self.live_orders[order_id] = {
                        'timestamp': time.time(),
                        'data': actual_order_data,
                        'formatted_timestamp': time.strftime('%Y-%m-%d %H:%M:%S')
                    }
                    
                    # O(1) cleanup using FIFO eviction (v9.3 - optimized from O(n) min lookup)
                    while len(self.live_orders) > 100:
                        self.live_orders.popitem(last=False)  # Remove oldest (FIFO)
                        
                    status = actual_order_data.get('orderstatus', actual_order_data.get('orderStatus', 'unknown'))
                    logger.info(f"📬 Order update via WebSocket: {order_id} -> {status}")
                    logger.debug(f"Total orders in WebSocket cache: {len(self.live_orders)}")
                    
                    # Update position state when order is filled
                    if status.upper() in ['COMPLETE', 'FILLED']:
                        self.update_position_from_fill(actual_order_data)

                        # Emit a UI-friendly order_update event so the frontend updates instantly
                        # without waiting for the 15s summary poll.
                        try:
                            if self.sio is not None:
                                filled_qty = actual_order_data.get('filledshares') or actual_order_data.get('quantity') or 0
                                avg_price = actual_order_data.get('averageprice') or actual_order_data.get('price') or None
                                order_entry = {
                                    'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                    'order_id': order_id,
                                    'symbol': actual_order_data.get('tradingsymbol', actual_order_data.get('tradingSymbol', '')),
                                    'symbol_token': actual_order_data.get('symboltoken', actual_order_data.get('symbolToken', '')),
                                    'side': actual_order_data.get('transactiontype', actual_order_data.get('transactionType', '')),
                                    'qty': int(filled_qty) if str(filled_qty).strip() else 0,
                                    'order_type': actual_order_data.get('ordertype', actual_order_data.get('orderType', 'MARKET')),
                                    'price': float(avg_price) if avg_price not in [None, '', 'N/A'] else None,
                                    'status': status,
                                    'reason': 'Broker Fill',
                                    'source': 'BROKER_WS',
                                    'broker_response': actual_order_data,
                                }

                                self.sio.start_background_task(self.sio.emit, 'order_update', order_entry)
                        except Exception as exc:
                            logger.debug(f"Failed to emit order_update from broker WS: {exc}")

                        # Also emit position_update so the UI can reflect open/closed positions quickly.
                        try:
                            if self.sio is not None:
                                symbol = actual_order_data.get('tradingsymbol', actual_order_data.get('tradingSymbol', ''))
                                with self._positions_lock:
                                    pos = self._live_positions.get(symbol)

                                # If position was closed by this fill, pos will be missing.
                                qty = int(pos.get('quantity', 0)) if pos else 0
                                entry_price = float(pos.get('avg_price', 0)) if pos else float(actual_order_data.get('averageprice', actual_order_data.get('price', 0)) or 0)
                                current_price = float(pos.get('ltp', entry_price)) if pos else entry_price
                                unrealized_pnl = float(pos.get('unrealized_pnl', 0)) if pos else 0.0

                                position_payload = {
                                    'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                                    'symbol': symbol,
                                    'quantity': qty,
                                    'avg_price': entry_price,
                                    'current_price': current_price,
                                    'unrealized_pnl': unrealized_pnl,
                                    'status': 'OPEN' if qty != 0 else 'CLOSED',
                                    'source': 'BROKER_WS',
                                    # Back-compat keys used by frontend status patching
                                    'current_position': symbol,
                                    'entry_price': entry_price,
                                }

                                self.sio.start_background_task(self.sio.emit, 'position_update', position_payload)
                        except Exception as exc:
                            logger.debug(f"Failed to emit position_update from broker WS: {exc}")
                else:
                    logger.warning("Received order update without order ID")
                        
        except Exception as e:
            logger.error(f"Error handling order update: {e}")
            
    def get_live_orders_from_websocket(self) -> list:
        """Get orders from WebSocket cache (real-time, no API calls)."""
        try:
            with self.orders_lock:
                logger.debug(f"WebSocket cache contains {len(self.live_orders)} orders")
                
                if not self.live_orders:
                    logger.debug("No orders in WebSocket cache")
                    return []
                
                # Convert internal format to API-like format
                orders = []
                for order_id, order_info in self.live_orders.items():
                    order_data = order_info['data']
                    
                    # ISSUE-008 FIX: Moved verbose per-order dumps to DEBUG level (were INFO, flooded logs)
                    if len(orders) == 0:
                        logger.debug(f"🔍 First order {order_id} fields: {list(order_data.keys())}")
                        logger.debug(f"🔍 Full order data: {order_data}")
                        for qty_field in ['quantity', 'qty', 'filledshares', 'unfilledshares']:
                            logger.debug(f"🔍 {qty_field} = {order_data.get(qty_field, 'NOT_FOUND')}")
                    
                    # Extract quantity - try all possible field names from Angel One API
                    quantity_value = (order_data.get('quantity') or 
                                    order_data.get('qty') or 
                                    order_data.get('filledshares') or 
                                    order_data.get('unfilledshares') or '0')
                    
                    price_value = order_data.get('price', 0)  # Price field is always 'price'
                    reason_text = order_data.get('text', order_data.get('rejectionReason', ''))
                    
                    if len(orders) == 0:
                        logger.debug(f"🔍 Normalization: qty={repr(quantity_value)} price={repr(price_value)}")
                    
                    # Normalize field names to match REST API format
                    normalized_order = {
                        'orderid': order_data.get('orderid', order_data.get('orderId', order_id)),
                        'tradingsymbol': order_data.get('tradingsymbol', order_data.get('tradingSymbol', '')),
                        'symboltoken': order_data.get('symboltoken', order_data.get('symbolToken', '')),
                        'transactiontype': order_data.get('transactiontype', order_data.get('transactionType', '')),
                        'quantity': quantity_value if quantity_value and str(quantity_value) not in ['0', ''] else 'N/A',
                        'ordertype': order_data.get('ordertype', order_data.get('orderType', 'MARKET')),
                        'price': price_value if price_value and float(price_value) > 0 else 'N/A',
                        'orderstatus': order_data.get('orderstatus', order_data.get('orderStatus', 'unknown')),
                        'orderdate': order_info['formatted_timestamp'].split(' ')[0],
                        'ordertime': order_info['formatted_timestamp'].split(' ')[1],
                        'text': reason_text,
                        # Mark as WebSocket source
                        '_source': 'websocket',
                        '_ws_timestamp': order_info['timestamp']
                    }
                    
                    orders.append(normalized_order)
                    
                # Sort by timestamp (newest first)
                orders.sort(key=lambda x: x.get('_ws_timestamp', 0), reverse=True)
                logger.debug(f"Returning {len(orders)} orders from WebSocket cache")
                return orders
                
        except Exception as e:
            logger.error(f"Error getting WebSocket orders: {e}")
            return []
        

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def register_token_refresh_callback(self, callback) -> None:
        """Register a callback(jwt_token, feed_token, refresh_token) invoked after session refresh."""
        if callable(callback) and callback not in self._token_refresh_callbacks:
            self._token_refresh_callbacks.append(callback)

    @staticmethod
    def _is_invalid_token_error(resp_or_exc: Any) -> bool:
        """Return True if an Angel One response dict or raised exception indicates an expired/invalid JWT."""
        if isinstance(resp_or_exc, dict):
            code = str(resp_or_exc.get("errorcode") or "").strip().upper()
            msg = str(resp_or_exc.get("message") or "").strip().lower()
            if code in ("AG8001", "AB1010", "AB1004"):
                return True
            if "invalid token" in msg or "token expired" in msg or "session expired" in msg:
                return True
            return False
        text = str(resp_or_exc or "").strip().lower()
        return ("invalid token" in text) or ("ag8001" in text) or ("token expired" in text)

    def _call_with_token_refresh(self, api_callable):
        """Invoke a SmartAPI REST method and transparently refresh + retry once on Invalid Token."""
        try:
            response = api_callable()
        except Exception as exc:
            if self._is_invalid_token_error(exc):
                logger.warning("SmartAPI raised Invalid Token (%s) – refreshing session and retrying once", exc)
                if self._refresh_session():
                    return api_callable()
            raise

        if self._is_invalid_token_error(response):
            logger.warning("SmartAPI returned Invalid Token (%s) – refreshing session and retrying once", response)
            if self._refresh_session():
                response = api_callable()
        return response

    def _refresh_session(self) -> bool:
        """Attempt to refresh/renew SmartAPI session token and propagate tokens across subsystems."""
        if not self.smart_api:
            return False

        lock = getattr(self, "_session_refresh_lock", None)
        if lock is None:
            self._session_refresh_lock = Lock()
            lock = self._session_refresh_lock

        with lock:
            now = time.time()
            # Debounce concurrent threads hitting AG8001 simultaneously
            if (now - getattr(self, "_last_session_refresh_time", 0.0)) < 5.0:
                logger.debug("Session was already refreshed <5s ago; reusing fresh token")
                return True

            try:
                client_code = (
                    (self._login_params or {}).get("client_code")
                    or getattr(self.smart_api, "client_code", None)
                    or os.getenv("ANGEL_ONE_CLIENT_CODE")
                    or os.getenv("ANGEL_CLIENT_CODE")
                    or os.getenv("ANGEL_CLIENT_ID")
                )
                password = (
                    (self._login_params or {}).get("password")
                    or os.getenv("ANGEL_ONE_PASSWORD")
                    or os.getenv("ANGEL_PASSWORD")
                    or os.getenv("SMARTAPI_PASSWORD")
                )
                totp_secret = (
                    (self._login_params or {}).get("totp_secret")
                    or os.getenv("ANGEL_ONE_TOTP_SECRET")
                    or os.getenv("ANGEL_TOTP_SECRET")
                    or os.getenv("SMARTAPI_TOTP")
                )

                if not client_code or not password or not totp_secret:
                    logger.error(
                        "Cannot refresh session – missing credentials (client_code=%s, password=%s, totp=%s)",
                        bool(client_code),
                        bool(password),
                        bool(totp_secret),
                    )
                    return False

                import pyotp
                totp = pyotp.TOTP(totp_secret)
                data = self.smart_api.generateSession(client_code, password, totp.now())
                if data and data.get("status"):
                    session_data = data.get("data") if isinstance(data.get("data"), dict) else {}
                    jwt_token = session_data.get("jwtToken")
                    feed_token = session_data.get("feedToken")
                    refresh_token = session_data.get("refreshToken")

                    if jwt_token:
                        # Strip leading "Bearer " before setAccessToken: SmartConnect prepends
                        # "Bearer " itself on every request, so passing "Bearer ..." sends
                        # "Authorization: Bearer Bearer ..." -> AG8001 Invalid Token.
                        raw_jwt = (
                            jwt_token[7:].strip()
                            if isinstance(jwt_token, str) and jwt_token.lower().startswith("bearer ")
                            else jwt_token
                        )
                        if hasattr(self.smart_api, "setAccessToken"):
                            try:
                                self.smart_api.setAccessToken(raw_jwt)
                            except Exception:
                                pass
                        self.smart_api.jwtToken = jwt_token
                    if feed_token:
                        if hasattr(self.smart_api, "setFeedToken"):
                            try:
                                self.smart_api.setFeedToken(feed_token)
                            except Exception:
                                pass
                        self.smart_api.feedToken = feed_token

                    # Propagate new JWT to AngelGreeksAPI
                    if jwt_token:
                        try:
                            from src.brokers.angel_greeks import get_angel_greeks_api
                            get_angel_greeks_api().set_session_tokens(jwt_token, feed_token, refresh_token)
                        except Exception as greeks_err:
                            logger.debug("Could not update AngelGreeksAPI token: %s", greeks_err)

                    # Notify registered listeners (e.g. CrudeATMWebSocket / app state)
                    for cb in list(getattr(self, "_token_refresh_callbacks", [])):
                        try:
                            cb(jwt_token, feed_token, refresh_token)
                        except Exception as cb_err:
                            logger.warning("Token refresh callback failed: %s", cb_err)

                    self._last_session_refresh_time = time.time()
                    logger.info("✅ Angel One SmartAPI session refreshed and tokens propagated")
                    return True

                logger.error("Session refresh failed: %s", data)
                return False
            except Exception as exc:  # pylint: disable=broad-except
                logger.error("Session refresh exception: %s", exc)
                return False

    # ------------------------------------------------------------------
    # Public helpers
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Funds and account methods
    # ------------------------------------------------------------------
    
    def get_funds(self) -> Dict[str, Any]:
        """Get account funds and margin information (auto-refreshes expired JWT)."""
        if self.smart_api is None:
            return {"status": False, "data": {}, "message": "No SmartAPI instance available"}
        try:
            response = self._call_with_token_refresh(self.smart_api.rmsLimit)
            if response and isinstance(response, dict) and response.get("status"):
                return response
            msg = response.get("message", "Invalid funds response") if isinstance(response, dict) else "Invalid funds response"
            return {"status": False, "data": {}, "message": msg}
        except Exception as exc:
            logger.error("Failed to get funds: %s", exc)
            return {"status": False, "data": {}, "message": str(exc)}

    def get_funds_cached(self) -> Dict[str, Any]:
        """Get account funds with caching (5-minute TTL to minimize API calls)."""
        now = time.time()
        
        # Return cached value if still valid
        if self._funds_cache and (now - self._funds_cache_time) < self._funds_cache_ttl:
            return self._funds_cache
        
        # Fetch fresh funds data
        try:
            response = self.get_funds()
            if response and response.get("status"):
                self._funds_cache = response
                self._funds_cache_time = now
                logger.info(f"💰 Funds cache refreshed: ₹{response.get('data', {}).get('availablecash', 0)}")
            return response
        except Exception as exc:
            logger.error(f"Failed to get funds: {exc}")
            # Return stale cache if available
            if self._funds_cache:
                logger.warning("Returning stale funds cache due to API error")
                return self._funds_cache
            return {"status": False, "data": {}, "message": str(exc)}
    
    def initialize_funds(self) -> bool:
        """One-time API call to fetch initial funds data (called at startup)."""
        try:
            logger.info("📥 Initializing funds from broker API (one-time sync)...")
            
            # 🛡️ Rate limit check - RMS/funds API is 2/sec
            self.rms_limiter.acquire()
            
            response = self.get_funds()
            if response and response.get("status"):
                self._funds_cache = response
                self._funds_cache_time = time.time()
                funds_data = response.get('data', {})
                logger.info(f"✅ Funds initialized: Cash=₹{funds_data.get('availablecash', 0)}, Margin=₹{funds_data.get('availablemargin', 0)}")
                return True
            return False
        except Exception as e:
            logger.error(f"Failed to initialize funds: {e}")
            return False

    def check_sufficient_funds(self, symbol_token: str, qty: int, estimated_price: float = None) -> Dict[str, Any]:
        """Check if account has sufficient funds for the order (uses 60s cached funds to avoid extra HTTP latency)."""
        try:
            # Get cached funds (falls back to fresh get_funds() when cache expires)
            funds_response = self.get_funds_cached()
            if not funds_response.get("status"):
                return {"sufficient": False, "message": "Could not fetch account funds"}
            
            funds_data = funds_response.get("data", {})
            available_cash = float(funds_data.get("availablecash", 0) or 0)
            available_margin = float(funds_data.get("availablemargin", 0) or 0)
            net_balance = float(funds_data.get("net", available_cash) or available_cash)
            # Angel One often returns availablemargin=0 even when cash/net balance is positive
            effective_available = available_margin if available_margin > 0 else max(available_cash, net_balance)
            
            # Estimate order value if price not provided
            if estimated_price is None:
                # Use a conservative estimate - you might want to get LTP here
                estimated_price = 200.0  # Default for crude oil options
            
            estimated_value = estimated_price * qty
            
            # Add buffer for brokerage and charges (typically 0.1% to 0.5%)
            buffer_factor = 1.01  # 1% buffer
            required_funds = estimated_value * buffer_factor
            
            logger.info(f"Fund check: Required ₹{required_funds:.2f}, Available Cash ₹{available_cash:.2f}, Effective Available ₹{effective_available:.2f}")
            
            # Check if sufficient funds available
            if effective_available >= required_funds:
                return {
                    "sufficient": True, 
                    "required": required_funds,
                    "available": effective_available,
                    "message": f"Sufficient funds: ₹{effective_available:.2f} available, ₹{required_funds:.2f} required"
                }
            else:
                return {
                    "sufficient": False,
                    "required": required_funds,
                    "available": effective_available,
                    "message": f"Insufficient funds: ₹{effective_available:.2f} available, ₹{required_funds:.2f} required"
                }
                
        except Exception as exc:
            logger.error("Error checking funds: %s", exc)
            return {"sufficient": False, "message": f"Fund check failed: {str(exc)}"}

    # ------------------------------------------------------------------
    # Hybrid Position Tracking (One-time API + WebSocket fills)
    # ------------------------------------------------------------------
    
    def initialize_positions(self) -> bool:
        """One-time API call to sync current positions from broker (called at startup)."""
        if self._positions_initialized:
            logger.debug("Positions already initialized, skipping API call")
            return True
            
        try:
            logger.info("📥 Initializing positions from broker API (one-time sync)...")
            
            # 🛡️ Rate limit check - position API is 1/sec
            self.position_limiter.acquire()
            
            response = self._call_with_token_refresh(self.smart_api.position)
            self._last_position_api_call = time.time()  # Track for rate limiting
            
            if response and isinstance(response, dict) and response.get('status'):
                positions_data = response.get('data', [])
                
                with self._positions_lock:
                    self._live_positions.clear()
                    
                    # Reset daily realized P&L tracker for today
                    today = time.strftime('%Y-%m-%d')
                    if self._daily_realized_date != today:
                        self._daily_realized_pnl = 0.0
                        self._daily_realized_date = today
                    
                    if positions_data:
                        for pos in positions_data:
                            symbol = pos.get('tradingsymbol', '')
                            if not symbol:
                                continue
                                
                            # Parse position data from Angel One API
                            net_qty = int(pos.get('netqty', 0))
                            realized_pnl = float(pos.get('realised', 0))
                            
                            # Capture realized P&L from closed positions too
                            if net_qty == 0 and realized_pnl != 0:
                                self._daily_realized_pnl += realized_pnl
                                logger.info(f"💰 Captured closed position P&L from {symbol}: ₹{realized_pnl:.2f}")
                                continue  # Skip adding to live positions
                            
                            if net_qty == 0:
                                continue  # Skip closed positions with no P&L
                            
                            # Use buyavgprice for long, sellavgprice for short (matches Angel One ATP)
                            buy_avg = float(pos.get('buyavgprice', 0))
                            sell_avg = float(pos.get('sellavgprice', 0))
                            avg_price = buy_avg if net_qty > 0 else sell_avg
                            
                            self._live_positions[symbol] = {
                                'symbol': symbol,
                                'symbol_token': pos.get('symboltoken', ''),
                                'quantity': net_qty,
                                'buy_qty': int(pos.get('buyqty', 0)),
                                'sell_qty': int(pos.get('sellqty', 0)),
                                'avg_price': avg_price,
                                'buy_avg_price': buy_avg,
                                'sell_avg_price': sell_avg,
                                'ltp': float(pos.get('ltp', 0)),
                                'realized_pnl': float(pos.get('realised', 0)),
                                'unrealized_pnl': float(pos.get('unrealised', 0)),
                                'product_type': pos.get('producttype', 'INTRADAY'),
                                'exchange': pos.get('exchange', 'MCX'),
                                # ISSUE-010 FIX: use symbol[-2:] to avoid false matches (e.g., CRUDE19CEX)
                                'option_type': symbol[-2:] if len(symbol) >= 2 and symbol[-2:] in ('CE', 'PE') else 'FUT',
                                '_source': 'api_sync',
                                '_sync_time': time.time()
                            }
                        
                        logger.info(f"✅ Initialized {len(self._live_positions)} positions from broker")
                    else:
                        logger.info("No open positions found on broker")
                    
                    self._positions_initialized = True
                    return True
            else:
                logger.warning(f"Position API returned: {response}")
                return False
                
        except Exception as e:
            logger.error(f"Failed to initialize positions from API: {e}")
            return False
    
    def refresh_positions(self) -> bool:
        """Force refresh positions from broker API.
        
        Rate limit: 1 request per second - only call when needed.
        WebSocket Order Update handles live position changes.
        This is for initial sync or manual refresh only.
        """
        if not self.smart_api:
            logger.warning("❌ Cannot refresh positions - broker not connected (smart_api is None)")
            return False
        
        # Rate limit: 1/sec - check if we called recently (2 second buffer)
        now = time.time()
        if hasattr(self, '_last_position_api_call') and (now - self._last_position_api_call) < 2:
            logger.debug("Position API called recently, skipping to respect rate limit")
            return True
            
        try:
            self._last_position_api_call = now
            logger.info("🔄 Refreshing positions from broker API...")
            response = self._call_with_token_refresh(self.smart_api.position)
            logger.info(f"📥 Position API response: {response}")
            
            if response and isinstance(response, dict) and response.get('status'):
                positions_data = response.get('data', [])
                
                with self._positions_lock:
                    self._live_positions.clear()
                    
                    if positions_data:
                        for pos in positions_data:
                            symbol = pos.get('tradingsymbol', '')
                            if not symbol:
                                continue
                                
                            net_qty = int(pos.get('netqty', 0))
                            if net_qty == 0:
                                continue
                            
                            # Use buyavgprice for long, sellavgprice for short (matches Angel One ATP)
                            buy_avg = float(pos.get('buyavgprice', 0))
                            sell_avg = float(pos.get('sellavgprice', 0))
                            avg_price = buy_avg if net_qty > 0 else sell_avg
                            ltp = float(pos.get('ltp', 0))
                            
                            # Use broker's unrealized P&L directly (most accurate)
                            broker_unrealized = float(pos.get('unrealised', 0))
                            broker_realized = float(pos.get('realised', 0))
                            
                            self._live_positions[symbol] = {
                                'symbol': symbol,
                                'symbol_token': pos.get('symboltoken', ''),
                                'quantity': net_qty,
                                'buy_qty': int(pos.get('buyqty', 0)),
                                'sell_qty': int(pos.get('sellqty', 0)),
                                'avg_price': avg_price,
                                'buy_avg_price': buy_avg,
                                'sell_avg_price': sell_avg,
                                'ltp': ltp,
                                'realized_pnl': broker_realized,
                                'unrealized_pnl': broker_unrealized,
                                'product_type': pos.get('producttype', 'INTRADAY'),
                                'exchange': pos.get('exchange', 'MCX'),
                                # ISSUE-010 FIX: use symbol[-2:] to avoid false matches (e.g., CRUDE19CEX)
                                'option_type': symbol[-2:] if len(symbol) >= 2 and symbol[-2:] in ('CE', 'PE') else 'FUT',
                                '_source': 'api_refresh',
                                '_sync_time': time.time()
                            }
                            logger.info(f"📊 Position: {symbol} qty={net_qty} avg=₹{avg_price:.2f} ltp=₹{ltp:.2f} pnl=₹{broker_unrealized:.2f}")
                        
                        logger.info(f"✅ Refreshed {len(self._live_positions)} positions from broker")
                    else:
                        logger.info("No open positions on broker after refresh")
                    
                    return True
            else:
                logger.warning(f"Position refresh API returned: {response}")
                return False
                
        except Exception as e:
            logger.error(f"Failed to refresh positions from API: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return False
    
    def get_positions(self, force_refresh: bool = False) -> list:
        """Get current positions (uses cached state, no API call unless force_refresh)."""
        # Ensure positions are initialized on first call, with a 30s backoff after failure
        # so periodic status polls never hammer Angel One getPosition every second.
        if not self._positions_initialized:
            now = time.time()
            last_attempt = getattr(self, "_last_positions_init_attempt", 0.0)
            if force_refresh or (now - last_attempt) >= 30.0:
                self._last_positions_init_attempt = now
                self.initialize_positions()
        
        # Force refresh if requested
        if force_refresh:
            self.refresh_positions()
            
        with self._positions_lock:
            return list(self._live_positions.values())
    
    def get_daily_realized_pnl(self) -> float:
        """Get total realized P&L for today (persists after positions are closed)."""
        today = time.strftime('%Y-%m-%d')
        if self._daily_realized_date != today:
            return 0.0  # New day, no realized P&L yet
        return self._daily_realized_pnl
    
    def set_fill_price_callback(self, callback):
        """
        🔧 v10.0: Register callback to receive actual fill prices.
        Used by live_engine to update entry_price with ATP instead of signal price.
        """
        self._fill_price_callback = callback
        logger.info("✅ Fill price callback registered")
    
    def update_position_from_fill(self, order_data: dict):
        """Update internal position state when an order is filled via WebSocket."""
        try:
            status = order_data.get('orderstatus', order_data.get('orderStatus', '')).upper()
            
            # Only process filled/complete orders
            if status not in ['COMPLETE', 'FILLED']:
                return
                
            symbol = order_data.get('tradingsymbol', order_data.get('tradingSymbol', ''))
            if not symbol:
                logger.warning("Order fill missing symbol, cannot update position")
                return
                
            filled_qty = int(order_data.get('filledshares', order_data.get('quantity', 0)))
            fill_price = float(order_data.get('averageprice', order_data.get('price', 0)))
            transaction_type = order_data.get('transactiontype', order_data.get('transactionType', '')).upper()
            
            logger.info(f"💰 [FILL] {symbol}: {transaction_type} {filled_qty} @ ₹{fill_price:.2f} (ATP)")
            
            if filled_qty == 0:
                logger.warning(f"Order fill with zero quantity for {symbol}")
                return
            
            # 🔧 v10.0: Notify live_engine of actual fill price for P&L accuracy
            if self._fill_price_callback and fill_price > 0:
                try:
                    self._fill_price_callback(symbol, fill_price, transaction_type)
                except Exception as cb_err:
                    logger.warning(f"⚠️ Fill price callback error: {cb_err}")
                
            with self._positions_lock:
                if symbol in self._live_positions:
                    pos = self._live_positions[symbol]
                    old_qty = pos['quantity']
                    old_avg = pos['avg_price']
                    
                    if transaction_type == 'BUY':
                        # Adding to long or covering short
                        new_qty = old_qty + filled_qty
                        if new_qty > 0 and old_qty >= 0:
                            # Weighted average for longs
                            pos['avg_price'] = ((old_avg * old_qty) + (fill_price * filled_qty)) / new_qty
                        pos['quantity'] = new_qty
                        pos['buy_qty'] = pos.get('buy_qty', 0) + filled_qty
                    else:  # SELL
                        # Reducing long or adding to short
                        new_qty = old_qty - filled_qty
                        pos['quantity'] = new_qty
                        pos['sell_qty'] = pos.get('sell_qty', 0) + filled_qty
                        
                        # Calculate realized P&L for closed portion
                        if old_qty > 0:
                            closed_qty = min(filled_qty, old_qty)
                            realized = (fill_price - old_avg) * closed_qty
                            pos['realized_pnl'] = pos.get('realized_pnl', 0) + realized
                    
                    # Remove position if fully closed
                    if pos['quantity'] == 0:
                        closed_pnl = pos.get('realized_pnl', 0)
                        logger.info(f"📊 Position closed: {symbol}, Realized P&L: ₹{closed_pnl:.2f}")
                        
                        # Track daily realized P&L (persists after position is deleted)
                        today = time.strftime('%Y-%m-%d')
                        if self._daily_realized_date != today:
                            self._daily_realized_pnl = 0.0
                            self._daily_realized_date = today
                        self._daily_realized_pnl += closed_pnl
                        logger.info(f"💰 Daily Realized P&L: ₹{self._daily_realized_pnl:.2f}")
                        
                        del self._live_positions[symbol]
                    else:
                        pos['_source'] = 'websocket_fill'
                        pos['_last_update'] = time.time()
                        logger.info(f"📊 Position updated: {symbol} qty={pos['quantity']} avg=₹{pos['avg_price']:.2f}")
                else:
                    # New position
                    qty = filled_qty if transaction_type == 'BUY' else -filled_qty
                    self._live_positions[symbol] = {
                        'symbol': symbol,
                        'symbol_token': order_data.get('symboltoken', order_data.get('symbolToken', '')),
                        'quantity': qty,
                        'buy_qty': filled_qty if transaction_type == 'BUY' else 0,
                        'sell_qty': filled_qty if transaction_type == 'SELL' else 0,
                        'avg_price': fill_price,
                        'buy_avg_price': fill_price if transaction_type == 'BUY' else 0,
                        'sell_avg_price': fill_price if transaction_type == 'SELL' else 0,
                        'ltp': fill_price,
                        'realized_pnl': 0,
                        'unrealized_pnl': 0,
                        'product_type': order_data.get('producttype', 'INTRADAY'),
                        'exchange': order_data.get('exchange', 'MCX'),
                        'option_type': symbol[-2:] if len(symbol) >= 2 and symbol[-2:] in ('CE', 'PE') else 'FUT',
                        '_source': 'websocket_fill',
                        '_last_update': time.time()
                    }
                    logger.info(f"📊 New position opened: {symbol} qty={qty} @ ₹{fill_price:.2f}")
                    
        except Exception as e:
            logger.error(f"Error updating position from fill: {e}")
    
    def update_position_prices(self, symbol: str, ltp: float):
        """Update LTP and unrealized P&L for a position (called from price feed)."""
        with self._positions_lock:
            if symbol in self._live_positions:
                pos = self._live_positions[symbol]
                pos['ltp'] = ltp
                # Calculate unrealized P&L
                if pos['quantity'] != 0:
                    pos['unrealized_pnl'] = (ltp - pos['avg_price']) * pos['quantity']

    # ------------------------------------------------------------------
    # Order methods
    # ------------------------------------------------------------------
    
    def get_order_book_cached(self) -> dict:
        """Get order book with all orders and their status. Prioritizes WebSocket data over API."""
        if self.smart_api is None:
            return {
                "status": False,
                "data": [],
                "message": "No SmartAPI instance available"
            }
        
        # PRIORITY 1: Try WebSocket data first (real-time, no API calls)
        ws_orders = self.get_live_orders_from_websocket()
        if ws_orders:
            logger.debug(f"Returning {len(ws_orders)} orders from WebSocket (real-time)")
            return {
                "status": True,
                "data": ws_orders,
                "message": "Real-time data from WebSocket"
            }
        
        # PRIORITY 2: Check cache if WebSocket unavailable
        now = time.time()
        if (self._order_book_cache is not None and 
            now - self._order_book_cache_time < self._order_book_cache_ttl):
            logger.debug("Returning cached order book (WebSocket unavailable)")
            return self._order_book_cache
        
        # PRIORITY 3: API call as last resort (with rate limiting)
        if not self.order_book_limiter.can_proceed():
            wait_time = self.order_book_limiter.wait_time()
            logger.warning(f"Order book API rate limited. Need to wait {wait_time:.1f}s")
            if self._order_book_cache is not None:
                logger.info("Returning stale cached order book due to rate limit")
                return self._order_book_cache
            return {
                "status": False, 
                "data": [], 
                "message": f"Rate limited. Wait {wait_time:.1f}s"
            }
        
        try:
            logger.debug("Falling back to API call for order book")
            response = self._call_with_token_refresh(self.smart_api.orderBook)
            if response and isinstance(response, dict) and response.get("status"):
                # Cache successful response
                self._order_book_cache = response
                self._order_book_cache_time = now
                return response
            msg = response.get("message", "Invalid response from broker") if isinstance(response, dict) else "Invalid response from broker"
            return {"status": False, "data": [], "message": msg}
        except Exception as exc:
            error_msg = str(exc)
            if "exceeding access rate" in error_msg:
                logger.warning("Hit API rate limit - caching this request")
                # Exponential backoff for rate limit errors
                time.sleep(2.0)
                return {
                    "status": False, 
                    "data": [], 
                    "message": "API rate limit exceeded - please wait"
                }
            logger.error("Failed to get order book: %s", exc)
            # Return cached data if available
            if self._order_book_cache is not None:
                logger.info("Returning cached order book due to API error")
                return self._order_book_cache
            return {"status": False, "data": [], "message": str(exc)}

    def place_market_order(
        self,
        symbol_token: str,
        trading_symbol: str,
        transaction_type: str,
        quantity: int,
        exchange: str = "MCX",
        product_type: str = "INTRADAY",
        variety: str = "NORMAL",
        duration: str = "DAY",
    ) -> Dict[str, Any]:
        """Place a market order."""
        if self.smart_api is None:
            return {"error": "No SmartAPI instance available"}

        # Check rate limit for order placement
        if not self.order_place_limiter.can_proceed():
            wait_time = self.order_place_limiter.wait_time()
            logger.warning(f"Order placement rate limited. Need to wait {wait_time:.1f}s")
            return {"error": f"Rate limited. Wait {wait_time:.1f}s before placing order"}

        # Check funds for information but don't block order - let broker API handle rejection
        if transaction_type.upper() == "BUY":
            fund_check = self.check_sufficient_funds(symbol_token, quantity)
            if not fund_check.get("sufficient", False):
                error_msg = fund_check.get("message", "Insufficient funds")
                logger.warning(f"Fund check indicates insufficient funds: {error_msg} - Proceeding to API anyway")
            else:
                logger.info(f"Fund check passed: {fund_check.get('message', 'OK')}")

        # Resolve non-numeric symbol token if caller passed "FUT"/"CE"/"PE" etc.
        if not symbol_token.isdigit():
            from mcx import resolve_token  # late import to avoid circular at module load
            numeric = resolve_token("CRUDEOIL", None, "", option_type=symbol_token if symbol_token in {"CE", "PE"} else None)
            if numeric:
                logger.warning("Converted symboltoken %s -> %s", symbol_token, numeric)
                symbol_token = numeric
            else:
                # Fallback: try lookup by trading_symbol directly
                from pathlib import Path
                import pandas as pd
                instruments_path = Path("instruments")
                if instruments_path.exists():
                    # choose most recent csv
                    csv_files = sorted(instruments_path.glob("*_instrument_file.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
                    if csv_files:
                        df = pd.read_csv(csv_files[0], low_memory=False)
                        col = 'tradingsymbol' if 'tradingsymbol' in df.columns else 'symbol'
                        match = df[df[col] == trading_symbol]
                        if not match.empty:
                            numeric = str(match.iloc[0]['token'])
                            logger.warning("Trading symbol lookup: %s -> token %s", trading_symbol, numeric)
                            symbol_token = numeric
                        else:
                            return {"error": f"Invalid symbol_token {symbol_token}"}
                else:
                    return {"error": f"Invalid symbol_token {symbol_token}"}

        def _do_place():
            orderparams = {
                "variety": variety,
                "tradingsymbol": trading_symbol,
                "symboltoken": symbol_token,
                "transactiontype": transaction_type,
                "exchange": exchange,
                "ordertype": "MARKET",
                "producttype": product_type,
                "duration": duration,
                "quantity": quantity,
            }
            return self.smart_api.placeOrder(orderparams)

        try:
            response = self._call_with_token_refresh(_do_place)
            if response and isinstance(response, dict) and response.get("status") and response.get("data") and response["data"].get("orderid"):
                oid = response["data"]["orderid"]
                logger.info("Order placed – ID: %s", oid)
                return {"order_id": oid, "simulated": False}
            err = None
            if isinstance(response, dict):
                err = response.get("message") or response.get("errorcode")
            err = err or "order rejected"
            
            # Handle rate limit errors specifically
            if "exceeding access rate" in str(err):
                logger.warning("Order placement hit rate limit")
                time.sleep(1.0)  # Brief pause
                return {"error": "Rate limit exceeded - please try again"}
                
            logger.error("Broker error: %s", err)
            return {"error": err}
        except Exception as exc:  # pylint: disable=broad-except
            error_msg = str(exc)
            if "exceeding access rate" in error_msg:
                logger.warning("Order placement rate limited: %s", error_msg)
                time.sleep(1.0)
                return {"error": "Rate limit exceeded - please try again"}
            logger.error("Failed to place order: %s", exc, exc_info=True)
            return {"error": str(exc)}

    # ------------------------------------------------------------------
    # Unified order helper used by REST endpoint
    # ------------------------------------------------------------------
    def place_order(
        self,
        symbol_token: str,
        trading_symbol: str,
        side: str,
        qty: int,
        order_type: str = "MARKET",
        price = None,
        exchange: str = "MCX",
        product_type: str = "INTRADAY",
        variety: str = "NORMAL",
        stoploss = None,
        squareoff = None,
        trailing_sl = None,
    ) -> Dict[str, Any]:
        """Route-friendly wrapper supporting MARKET and LIMIT orders."""
        order_type = order_type.upper()
        side = side.upper()
        if order_type == "MARKET":
            return self.place_market_order(
                symbol_token=symbol_token,
                trading_symbol=trading_symbol,
                transaction_type=side,
                quantity=qty,
                exchange=exchange,
                product_type=product_type,
                 variety=variety,
            )

        # LIMIT order logic
        if price is None:
            return {"error": "price required for LIMIT order"}

        if self.smart_api is None:
            return {"error": "No SmartAPI instance available"}

        try:
            orderparams = {
                "variety": variety,
                "tradingsymbol": trading_symbol,
                "symboltoken": symbol_token,
                "transactiontype": side,
                "exchange": exchange,
                "ordertype": "LIMIT",
                "producttype": product_type,
                "price": price,
                "quantity": qty,
                "duration": "DAY",
            }
            # Add bracket-order optional params
            if stoploss is not None:
                orderparams["stoploss"] = str(stoploss)
            if squareoff is not None:
                orderparams["squareoff"] = str(squareoff)
            if trailing_sl is not None:
                orderparams["trailingStopLoss"] = str(trailing_sl)

            resp = self._call_with_token_refresh(lambda: self.smart_api.placeOrder(orderparams))
            if resp and isinstance(resp, dict) and resp.get("status") and resp.get("data") and resp["data"].get("orderid"):
                return {"order_id": resp["data"]["orderid"], "simulated": False}
            return {"error": (resp.get("message") if isinstance(resp, dict) else None) or "order rejected"}
        except Exception as exc:  # pylint: disable=broad-except
            logger.error("Failed to place LIMIT order: %s", exc, exc_info=True)
            return {"error": str(exc)}

    def get_order_book(self) -> dict:
        """
        Get order book (order history) from WebSocket cache with fallback refresh
        """
        try:
            if self.smart_api is None:
                return {"status": False, "data": [], "message": "No SmartAPI instance available"}

            # Get orders from WebSocket cache (real-time, no API calls)
            ws_orders = self.get_live_orders_from_websocket()
            if ws_orders:
                logger.info(f"Retrieved {len(ws_orders)} orders from WebSocket cache")
                return {"status": True, "data": ws_orders, "message": "From WebSocket cache"}

            # If no WebSocket data and we haven't refreshed recently, try one refresh
            current_time = time.time()
            if not hasattr(self, '_last_cache_refresh') or (current_time - self._last_cache_refresh) > 300:  # 5 minutes
                logger.info("WebSocket cache empty - attempting one-time refresh from API")
                self._last_cache_refresh = current_time
                
                if self.refresh_order_cache_from_api():
                    # Try again after refresh
                    ws_orders = self.get_live_orders_from_websocket()
                    if ws_orders:
                        logger.info(f"Retrieved {len(ws_orders)} orders after cache refresh")
                        return {"status": True, "data": ws_orders, "message": "From refreshed WebSocket cache"}

            # Return empty but successful response (prevents rate limiting)
            logger.info("No orders available in WebSocket cache")
            return {
                "status": True, 
                "data": [], 
                "message": "No orders in cache - WebSocket will capture new orders"
            }

        except Exception as e:
            logger.error(f"Error fetching order book: {str(e)}")
            return {"status": False, "message": str(e), "data": []}
