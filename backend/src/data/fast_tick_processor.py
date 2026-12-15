"""
FastTickProcessor - Ultra-Low Latency Tick Processing for Live Trading

Architecture:
┌─────────────────────────────────────────────────────────────────┐
│                      HOT PATH (<3ms)                            │
│  Broker WS → on_tick() → strategy_callback() → Trade Decision   │
└─────────────────────────────────────────────────────────────────┘
                              │
                              │ Queue (non-blocking)
                              ▼
┌─────────────────────────────────────────────────────────────────┐
│                     COLD PATH (async)                           │
│  Redis Storage │ QuestDB Persistence │ SocketIO UI Updates      │
└─────────────────────────────────────────────────────────────────┘

Performance Targets:
- Tick-to-Strategy: <3ms
- Tick-to-Redis: <1ms (batched)
- Tick-to-UI: <100ms (batched, acceptable for display)
"""

import asyncio
import logging
import os
import time
import threading
from collections import deque
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Dict, List, Optional, Set
from queue import Queue, Empty
import pytz

logger = logging.getLogger(__name__)

# Pre-compute timezone ONCE at module load
IST = pytz.timezone('Asia/Kolkata')


@dataclass(slots=True)
class FastTick:
    """
    Memory-efficient tick representation using __slots__.
    ~100 bytes vs ~2KB for dict with same data.
    """
    token: str
    ltp: float
    volume: int
    oi: int
    tick_type: str  # 'FUT', 'CE', 'PE', 'SPOT'
    timestamp: float  # Unix timestamp (faster than datetime)
    
    # Optional fields for full tick data
    open: float = 0.0
    high: float = 0.0
    low: float = 0.0
    
    def to_dict(self) -> dict:
        """Convert to dict only when needed (cold path)"""
        return {
            'token': self.token,
            'ltp': self.ltp,
            'volume': self.volume,
            'oi': self.oi,
            'type': self.tick_type,
            'timestamp': self.timestamp,
            'open': self.open,
            'high': self.high,
            'low': self.low
        }


class FastTickProcessor:
    """
    Ultra-low latency tick processor with HOT/COLD path separation.
    
    HOT PATH: Direct function calls, no dict creation, no I/O
    COLD PATH: Async queue processing for storage and UI
    
    Usage:
        processor = FastTickProcessor()
        processor.set_strategy_callback(my_strategy.on_tick)
        processor.register_tokens({'12345': 'FUT', '12346': 'CE', '12347': 'PE'})
        processor.start()
        
        # In WebSocket on_data:
        processor.process_tick(message)
    """
    
    def __init__(
        self,
        redis_client=None,
        socketio=None,
        instrument_name: str = 'CRUDEOIL',
        ui_batch_size: int = 10,
        ui_batch_interval: float = 0.1,  # 100ms max delay for UI
        redis_batch_size: int = 50,
        redis_batch_interval: float = 0.05,  # 50ms max delay for Redis
    ):
        self.instrument_name = instrument_name
        self.redis_client = redis_client
        self.socketio = socketio
        
        # Token registry (use set for O(1) lookup)
        self._token_set: Set[str] = set()
        self._token_type_map: Dict[str, str] = {}
        
        # Strategy callback (HOT PATH)
        self._strategy_callback: Optional[Callable] = None
        self._price_callback: Optional[Callable] = None  # For ATM tracking
        
        # Cold path queues
        self._cold_queue: Queue = Queue(maxsize=10000)
        self._ui_batch: List[dict] = []
        self._redis_batch: List[FastTick] = []
        
        # Batching config
        self._ui_batch_size = ui_batch_size
        self._ui_batch_interval = ui_batch_interval
        self._redis_batch_size = redis_batch_size
        self._redis_batch_interval = redis_batch_interval
        self._last_ui_emit = time.time()
        self._last_redis_flush = time.time()
        
        # Latest prices (for instant access)
        self._latest_prices: Dict[str, float] = {}
        self._latest_ticks: Dict[str, FastTick] = {}
        
        # Performance metrics
        self._metrics = {
            'ticks_processed': 0,
            'hot_path_time_us': 0,  # Microseconds
            'cold_queue_size': 0,
            'ui_batches_sent': 0,
            'redis_batches_sent': 0,
            'strategy_calls': 0,
            'last_tick_time': 0,
        }
        self._tick_times: deque = deque(maxlen=1000)  # For latency tracking
        
        # Threading
        self._running = False
        self._cold_thread: Optional[threading.Thread] = None
        
        logger.info(f"🚀 FastTickProcessor initialized for {instrument_name}")
    
    def register_tokens(self, token_type_map: Dict[str, str]):
        """
        Register tokens to process.
        
        Args:
            token_type_map: {'token_id': 'FUT'|'CE'|'PE'|'SPOT'}
        """
        self._token_type_map = {str(k): v for k, v in token_type_map.items()}
        self._token_set = set(self._token_type_map.keys())
        logger.info(f"📋 Registered {len(self._token_set)} tokens: {self._token_type_map}")
    
    def set_strategy_callback(self, callback: Callable[[str, float, FastTick], None]):
        """
        Set the strategy callback for HOT PATH processing.
        
        Callback signature: callback(tick_type: str, ltp: float, tick: FastTick)
        This is called SYNCHRONOUSLY in the hot path - keep it fast!
        """
        self._strategy_callback = callback
        logger.info("🎯 Strategy callback registered")
    
    def set_price_callback(self, callback: Callable[[str, float], None]):
        """
        Set callback for price updates (e.g., ATM tracking).
        
        Callback signature: callback(tick_type: str, ltp: float)
        """
        self._price_callback = callback
    
    def start(self):
        """Start the cold path processing thread"""
        if self._running:
            logger.warning("FastTickProcessor already running")
            return
        
        self._running = True
        self._cold_thread = threading.Thread(
            target=self._cold_path_worker,
            name="FastTick-ColdPath",
            daemon=True
        )
        self._cold_thread.start()
        logger.info("🚀 FastTickProcessor started (cold path worker running)")
    
    def stop(self):
        """Stop the cold path processing thread"""
        self._running = False
        if self._cold_thread:
            self._cold_thread.join(timeout=2)
        logger.info("🛑 FastTickProcessor stopped")
    
    def process_tick(self, message: dict) -> bool:
        """
        Process incoming tick - HOT PATH entry point.
        
        This method is called from WebSocket on_data and must be FAST.
        Target: <3ms total execution time.
        
        Args:
            message: Raw tick message from broker WebSocket
            
        Returns:
            True if tick was processed, False if filtered out
        """
        hot_start = time.perf_counter_ns()
        
        # ═══════════════════════════════════════════════════════════════
        # HOT PATH - Every microsecond counts here
        # ═══════════════════════════════════════════════════════════════
        
        # Fast token check (O(1) set lookup)
        token = str(message.get('token', ''))
        if token not in self._token_set:
            return False
        
        # Extract essential data (no dict creation)
        raw_ltp = message.get('last_traded_price', 0)
        ltp = raw_ltp / 100 if raw_ltp > 0 else 0
        
        if ltp <= 0:
            return False
        
        tick_type = self._token_type_map.get(token, 'UNKNOWN')
        
        # Update latest price (atomic, no lock needed for single writer)
        self._latest_prices[tick_type] = ltp
        
        # Create FastTick (slots = fast allocation)
        tick = FastTick(
            token=token,
            ltp=ltp,
            volume=message.get('volume_trade_for_the_day', 0),
            oi=message.get('open_interest', 0),
            tick_type=tick_type,
            timestamp=time.time(),
            open=message.get('open_price_of_the_day', 0) / 100,
            high=message.get('high_price_of_the_day', 0) / 100,
            low=message.get('low_price_of_the_day', 0) / 100,
        )
        
        self._latest_ticks[tick_type] = tick
        
        # Strategy callback (HOT - must be fast!)
        if self._strategy_callback:
            try:
                self._strategy_callback(tick_type, ltp, tick)
                self._metrics['strategy_calls'] += 1
            except Exception as e:
                # Log but don't block hot path
                logger.error(f"Strategy callback error: {e}")
        
        # Price callback for ATM tracking
        if self._price_callback:
            try:
                self._price_callback(tick_type, ltp)
            except Exception:
                pass
        
        # ═══════════════════════════════════════════════════════════════
        # COLD PATH - Queue for async processing (non-blocking)
        # ═══════════════════════════════════════════════════════════════
        try:
            self._cold_queue.put_nowait((tick, message))
        except Exception:
            # Queue full - drop tick for cold path (hot path still processed)
            pass
        
        # Metrics
        hot_end = time.perf_counter_ns()
        hot_time_us = (hot_end - hot_start) / 1000  # Convert to microseconds
        self._metrics['hot_path_time_us'] = hot_time_us
        self._metrics['ticks_processed'] += 1
        self._metrics['last_tick_time'] = time.time()
        self._tick_times.append(hot_time_us)
        
        return True
    
    def _cold_path_worker(self):
        """
        Background worker for cold path processing.
        Handles: Redis storage, QuestDB persistence, SocketIO UI updates
        """
        logger.info("❄️ Cold path worker started")
        
        while self._running:
            try:
                # Process queue with timeout
                try:
                    tick, message = self._cold_queue.get(timeout=0.01)
                except Empty:
                    # No tick, check if we need to flush batches
                    self._maybe_flush_batches()
                    continue
                
                # Add to batches
                self._redis_batch.append(tick)
                self._ui_batch.append({
                    'type': tick.tick_type,
                    'ltp': tick.ltp,
                    'volume': tick.volume,
                    'oi': tick.oi,
                    'timestamp': tick.timestamp
                })
                
                # Check if we should flush
                self._maybe_flush_batches()
                
                self._metrics['cold_queue_size'] = self._cold_queue.qsize()
                
            except Exception as e:
                logger.error(f"Cold path error: {e}")
                time.sleep(0.01)
        
        # Final flush on shutdown
        self._flush_redis_batch()
        self._flush_ui_batch()
        logger.info("❄️ Cold path worker stopped")
    
    def _maybe_flush_batches(self):
        """Check and flush batches if thresholds reached"""
        now = time.time()
        
        # Redis batch
        if (len(self._redis_batch) >= self._redis_batch_size or 
            (self._redis_batch and now - self._last_redis_flush >= self._redis_batch_interval)):
            self._flush_redis_batch()
        
        # UI batch
        if (len(self._ui_batch) >= self._ui_batch_size or 
            (self._ui_batch and now - self._last_ui_emit >= self._ui_batch_interval)):
            self._flush_ui_batch()
    
    def _flush_redis_batch(self):
        """Flush accumulated ticks to Redis using pipeline"""
        if not self._redis_batch or not self.redis_client:
            return
        
        try:
            pipe = self.redis_client.pipeline()
            
            for tick in self._redis_batch:
                # Store compact live metrics without overwriting full JSON tick dict in latest_ticks
                # (LiveOptionChainBuilder expects JSON in latest_ticks written by RedisTickBuffer)
                price_key = f"latest_ltp"
                pipe.hset(price_key, tick.token, tick.ltp)
                
                # Store full tick data
                tick_key = f"tick:{self.instrument_name}:{tick.tick_type}"
                pipe.hset(tick_key, mapping={
                    'ltp': tick.ltp,
                    'volume': tick.volume,
                    'oi': tick.oi,
                    'timestamp': tick.timestamp
                })
                pipe.expire(tick_key, 3600)  # 1 hour TTL
            
            pipe.execute()
            
            self._metrics['redis_batches_sent'] += 1
            self._redis_batch.clear()
            self._last_redis_flush = time.time()
            
        except Exception as e:
            logger.error(f"Redis batch flush error: {e}")
    
    def _flush_ui_batch(self):
        """Flush accumulated ticks to SocketIO"""
        if not self._ui_batch or not self.socketio:
            self._ui_batch.clear()
            return

        # market_data / market_data_batch have no frontend listener; they only add socket load
        if os.getenv('EMIT_RAW_TICK_EVENTS', '0') != '1':
            self._ui_batch.clear()
            self._last_ui_emit = time.time()
            return
        
        try:
            # Import here to avoid circular imports
            from src.utils.websocket_helpers import safe_emit_from_thread
            
            # Send batch update
            safe_emit_from_thread(self.socketio, 'market_data_batch', {
                'instrument': self.instrument_name,
                'ticks': self._ui_batch.copy(),
                'timestamp': time.time()
            })
            
            # Also send individual latest prices for backward compatibility
            for tick_data in self._ui_batch:
                safe_emit_from_thread(self.socketio, 'market_data', tick_data)
            
            self._metrics['ui_batches_sent'] += 1
            self._ui_batch.clear()
            self._last_ui_emit = time.time()
            
        except Exception as e:
            logger.error(f"UI batch flush error: {e}")
            self._ui_batch.clear()
    
    # ═══════════════════════════════════════════════════════════════════
    # Public API for instant data access
    # ═══════════════════════════════════════════════════════════════════
    
    def get_latest_price(self, tick_type: str) -> Optional[float]:
        """Get latest price for a tick type (instant, no I/O)"""
        return self._latest_prices.get(tick_type)
    
    def get_latest_tick(self, tick_type: str) -> Optional[FastTick]:
        """Get latest full tick for a tick type (instant, no I/O)"""
        return self._latest_ticks.get(tick_type)
    
    def get_all_prices(self) -> Dict[str, float]:
        """Get all latest prices (instant, no I/O)"""
        return self._latest_prices.copy()
    
    def get_fut_price(self) -> Optional[float]:
        """Convenience: Get futures/spot price"""
        return self._latest_prices.get('FUT') or self._latest_prices.get('SPOT')
    
    def get_ce_price(self) -> Optional[float]:
        """Convenience: Get CE option price"""
        return self._latest_prices.get('CE')
    
    def get_pe_price(self) -> Optional[float]:
        """Convenience: Get PE option price"""
        return self._latest_prices.get('PE')
    
    # ═══════════════════════════════════════════════════════════════════
    # Performance Metrics
    # ═══════════════════════════════════════════════════════════════════
    
    def get_metrics(self) -> dict:
        """Get performance metrics"""
        metrics = self._metrics.copy()
        
        # Calculate latency stats
        if self._tick_times:
            times = list(self._tick_times)
            metrics['hot_path_avg_us'] = sum(times) / len(times)
            metrics['hot_path_p99_us'] = sorted(times)[int(len(times) * 0.99)] if len(times) > 100 else max(times)
            metrics['hot_path_max_us'] = max(times)
        
        return metrics
    
    def log_performance(self):
        """Log performance summary"""
        metrics = self.get_metrics()
        logger.info(
            f"📊 FastTickProcessor Performance:\n"
            f"   Ticks processed: {metrics['ticks_processed']:,}\n"
            f"   Hot path avg: {metrics.get('hot_path_avg_us', 0):.1f}μs\n"
            f"   Hot path p99: {metrics.get('hot_path_p99_us', 0):.1f}μs\n"
            f"   Strategy calls: {metrics['strategy_calls']:,}\n"
            f"   Redis batches: {metrics['redis_batches_sent']:,}\n"
            f"   UI batches: {metrics['ui_batches_sent']:,}"
        )


# ═══════════════════════════════════════════════════════════════════════════
# Integration helper for CrudeATMWebSocket
# ═══════════════════════════════════════════════════════════════════════════

def create_fast_processor_for_session(
    symbol_manager,
    redis_client,
    socketio,
    strategy_callback=None
) -> FastTickProcessor:
    """
    Factory function to create FastTickProcessor for a trading session.
    
    Args:
        symbol_manager: SolidSymbolManager instance
        redis_client: Redis client instance
        socketio: SocketIO instance
        strategy_callback: Optional strategy callback function
        
    Returns:
        Configured FastTickProcessor ready to start
    """
    processor = FastTickProcessor(
        redis_client=redis_client,
        socketio=socketio,
        instrument_name=symbol_manager.instrument_name
    )
    
    # Register tokens from symbol manager
    token_type_map = symbol_manager.get_token_type_map()
    processor.register_tokens(token_type_map)
    
    # Set strategy callback if provided
    if strategy_callback:
        processor.set_strategy_callback(strategy_callback)
    
    return processor
