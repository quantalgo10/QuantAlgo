"""
Prometheus Metrics for QuantAlgo Trading System.

Exposes metrics at /metrics endpoint for Prometheus scraping.
Tracks trading performance, system health, and application metrics.
"""

import time
import os
import threading
from typing import Dict, Any, Optional, Callable
from functools import wraps
from dataclasses import dataclass, field
from collections import defaultdict

# Try to import prometheus_client, provide fallback if not installed
try:
    from prometheus_client import (
        Counter, Gauge, Histogram, Summary, Info,
        CollectorRegistry, generate_latest, CONTENT_TYPE_LATEST,
        multiprocess, REGISTRY
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False
    # Dummy classes for when prometheus_client is not installed
    class DummyMetric:
        def __init__(self, *args, **kwargs): pass
        def labels(self, *args, **kwargs): return self
        def inc(self, *args, **kwargs): pass
        def dec(self, *args, **kwargs): pass
        def set(self, *args, **kwargs): pass
        def observe(self, *args, **kwargs): pass
        def info(self, *args, **kwargs): pass
        def time(self): return DummyTimer()
    
    class DummyTimer:
        def __enter__(self): return self
        def __exit__(self, *args): pass
    
    Counter = Gauge = Histogram = Summary = Info = DummyMetric
    REGISTRY = None


@dataclass
class MetricsConfig:
    """Configuration for metrics collection."""
    enabled: bool = True
    prefix: str = "quantalgo"
    include_process_metrics: bool = True
    histogram_buckets: tuple = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


class TradingMetrics:
    """
    Centralized metrics collection for the trading system.
    
    Usage:
        metrics = TradingMetrics.get_instance()
        metrics.record_trade("BUY", "CRUDEOIL", 100.0)
        metrics.record_signal("CE", 0.85, "generated")
    """
    
    _instance: Optional['TradingMetrics'] = None
    _lock = threading.Lock()
    
    @classmethod
    def get_instance(cls, config: MetricsConfig = None) -> 'TradingMetrics':
        """Get singleton instance of TradingMetrics."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls(config or MetricsConfig())
        return cls._instance
    
    def __init__(self, config: MetricsConfig):
        self.config = config
        self.prefix = config.prefix
        self._setup_metrics()
    
    def _setup_metrics(self):
        """Initialize all Prometheus metrics."""
        p = self.prefix
        
        # ============ Trading Metrics ============
        
        # Trade counters
        self.trades_total = Counter(
            f'{p}_trades_total',
            'Total number of trades executed',
            ['side', 'symbol', 'mode', 'status']
        )
        
        self.trade_pnl = Gauge(
            f'{p}_trade_pnl_rupees',
            'Current P&L in rupees',
            ['mode']  # paper/live
        )
        
        self.daily_pnl = Gauge(
            f'{p}_daily_pnl_rupees',
            'Daily P&L in rupees',
            ['mode']
        )
        
        self.position_value = Gauge(
            f'{p}_position_value_rupees',
            'Current position value',
            ['symbol', 'option_type']
        )
        
        self.open_positions = Gauge(
            f'{p}_open_positions',
            'Number of open positions',
            ['mode']
        )
        
        # ============ Signal Metrics ============
        
        self.signals_total = Counter(
            f'{p}_signals_total',
            'Total signals generated',
            ['option_type', 'status']  # CE/PE, generated/rejected/executed
        )
        
        self.signal_score = Gauge(
            f'{p}_signal_score',
            'Latest signal score',
            ['option_type']
        )
        
        self.signal_persistence = Gauge(
            f'{p}_signal_persistence_seconds',
            'Signal persistence duration',
            ['option_type']
        )
        
        # ============ Market Data Metrics ============
        
        self.tick_rate = Gauge(
            f'{p}_tick_rate_per_second',
            'Ticks received per second',
            ['symbol']
        )
        
        self.last_tick_timestamp = Gauge(
            f'{p}_last_tick_timestamp',
            'Timestamp of last tick received',
            ['symbol']
        )
        
        self.websocket_status = Gauge(
            f'{p}_websocket_connected',
            'WebSocket connection status (1=connected, 0=disconnected)',
            ['type']  # market_data, client
        )
        
        self.option_chain_age = Gauge(
            f'{p}_option_chain_age_seconds',
            'Age of option chain data in seconds'
        )
        
        # ============ System Health Metrics ============
        
        self.component_status = Gauge(
            f'{p}_component_status',
            'Component health status (1=healthy, 0=unhealthy)',
            ['component']
        )
        
        self.db_connection_pool = Gauge(
            f'{p}_db_pool_connections',
            'Database connection pool status',
            ['database', 'state']  # postgres/redis/questdb, active/idle
        )
        
        self.memory_usage_bytes = Gauge(
            f'{p}_memory_usage_bytes',
            'Memory usage in bytes',
            ['type']  # rss, vms
        )
        
        self.cpu_percent = Gauge(
            f'{p}_cpu_percent',
            'CPU usage percentage'
        )
        
        # ============ API Metrics ============
        
        self.http_requests_total = Counter(
            f'{p}_http_requests_total',
            'Total HTTP requests',
            ['method', 'endpoint', 'status']
        )
        
        self.http_request_duration = Histogram(
            f'{p}_http_request_duration_seconds',
            'HTTP request duration in seconds',
            ['method', 'endpoint'],
            buckets=self.config.histogram_buckets
        )
        
        self.websocket_messages = Counter(
            f'{p}_websocket_messages_total',
            'Total WebSocket messages',
            ['direction', 'event_type']  # in/out, tick/signal/etc
        )
        
        # ============ Strategy Metrics ============
        
        self.strategy_evaluations = Counter(
            f'{p}_strategy_evaluations_total',
            'Total strategy evaluations',
            ['option_type', 'result']  # CE/PE, signal/no_signal/error
        )
        
        self.indicator_values = Gauge(
            f'{p}_indicator_value',
            'Current indicator values',
            ['indicator', 'option_type']  # rsi/ema/atr, CE/PE
        )
        
        self.market_regime = Gauge(
            f'{p}_market_regime',
            'Current market regime (encoded)',
            []
        )
        
        # ============ Risk Metrics ============
        
        self.risk_utilization = Gauge(
            f'{p}_risk_utilization_percent',
            'Risk utilization percentage',
            ['type']  # daily_loss, position_size
        )
        
        self.trades_remaining = Gauge(
            f'{p}_trades_remaining_today',
            'Trades remaining for today',
            ['mode']
        )
        
        self.kill_switch_status = Gauge(
            f'{p}_kill_switch_active',
            'Kill switch status (1=active, 0=inactive)'
        )
        
        # ============ Enhanced Trading Metrics (v9.3) ============
        
        self.win_rate = Gauge(
            f'{p}_win_rate_percent',
            'Current win rate percentage',
            ['mode']  # paper/live
        )
        
        self.slippage_total = Counter(
            f'{p}_slippage_rupees_total',
            'Total slippage paid in rupees',
            ['mode']
        )
        
        self.drawdown_percent = Gauge(
            f'{p}_drawdown_percent',
            'Current drawdown from peak',
            ['mode']
        )
        
        self.peak_pnl = Gauge(
            f'{p}_peak_pnl_rupees',
            'Peak P&L achieved today',
            ['mode']
        )
        
        self.trade_duration_seconds = Histogram(
            f'{p}_trade_duration_seconds',
            'Trade duration in seconds',
            ['mode', 'result'],  # paper/live, win/loss
            buckets=[30, 60, 120, 300, 600, 1200, 1800, 3600]  # 30s to 1hr
        )
        
        self.signal_to_trade_latency = Histogram(
            f'{p}_signal_to_trade_latency_ms',
            'Time from signal generation to trade execution',
            ['mode'],
            buckets=[10, 25, 50, 100, 250, 500, 1000, 2000]  # 10ms to 2s
        )
        
        self.circuit_breaker_triggers = Counter(
            f'{p}_circuit_breaker_triggers_total',
            'Number of circuit breaker activations',
            ['reason']  # rapid_loss, daily_limit, manual
        )
        
        self.consecutive_losses = Gauge(
            f'{p}_consecutive_losses',
            'Current consecutive loss count',
            ['mode']
        )
        
        self.streak_count = Gauge(
            f'{p}_streak_count',
            'Current streak count (positive=wins, negative=losses)',
            ['mode']
        )
        
        # ============ Application Info ============
        
        self.app_info = Info(
            f'{p}_app',
            'Application information'
        )
    
    # ============ Recording Methods ============
    
    def record_trade(self, side: str, symbol: str, pnl: float, mode: str = "paper", status: str = "executed"):
        """Record a trade execution."""
        self.trades_total.labels(side=side, symbol=symbol, mode=mode, status=status).inc()
        self.trade_pnl.labels(mode=mode).set(pnl)
    
    def record_signal(self, option_type: str, score: float, status: str = "generated"):
        """Record a signal event."""
        self.signals_total.labels(option_type=option_type, status=status).inc()
        self.signal_score.labels(option_type=option_type).set(score)
    
    def record_tick(self, symbol: str, timestamp: float = None):
        """Record a market data tick."""
        if timestamp is None:
            timestamp = time.time()
        self.last_tick_timestamp.labels(symbol=symbol).set(timestamp)
    
    def set_tick_rate(self, symbol: str, rate: float):
        """Set the current tick rate."""
        self.tick_rate.labels(symbol=symbol).set(rate)
    
    def set_websocket_status(self, ws_type: str, connected: bool):
        """Set WebSocket connection status."""
        self.websocket_status.labels(type=ws_type).set(1 if connected else 0)
    
    def set_component_health(self, component: str, healthy: bool):
        """Set component health status."""
        self.component_status.labels(component=component).set(1 if healthy else 0)
    
    def record_http_request(self, method: str, endpoint: str, status: int, duration: float):
        """Record an HTTP request."""
        self.http_requests_total.labels(method=method, endpoint=endpoint, status=str(status)).inc()
        self.http_request_duration.labels(method=method, endpoint=endpoint).observe(duration)
    
    def set_daily_pnl(self, pnl: float, mode: str = "paper"):
        """Set daily P&L."""
        self.daily_pnl.labels(mode=mode).set(pnl)
    
    def set_open_positions(self, count: int, mode: str = "paper"):
        """Set number of open positions."""
        self.open_positions.labels(mode=mode).set(count)
    
    def set_indicator(self, indicator: str, option_type: str, value: float):
        """Set indicator value."""
        self.indicator_values.labels(indicator=indicator, option_type=option_type).set(value)
    
    def set_risk_utilization(self, risk_type: str, percent: float):
        """Set risk utilization percentage."""
        self.risk_utilization.labels(type=risk_type).set(percent)
    
    def set_app_info(self, version: str, environment: str, **extra):
        """Set application info."""
        info_dict = {"version": version, "environment": environment, **extra}
        self.app_info.info(info_dict)
    
    def update_system_metrics(self):
        """Update system resource metrics."""
        try:
            import psutil
            process = psutil.Process()
            
            mem_info = process.memory_info()
            self.memory_usage_bytes.labels(type="rss").set(mem_info.rss)
            self.memory_usage_bytes.labels(type="vms").set(mem_info.vms)
            
            self.cpu_percent.set(process.cpu_percent())
        except ImportError:
            pass

    # ============ Enhanced Recording Methods (v9.3) ============
    
    def set_win_rate(self, rate: float, mode: str = "paper"):
        """Set current win rate percentage."""
        self.win_rate.labels(mode=mode).set(rate)
    
    def record_slippage(self, amount: float, mode: str = "paper"):
        """Record slippage amount."""
        self.slippage_total.labels(mode=mode).inc(amount)
    
    def set_drawdown(self, percent: float, mode: str = "paper"):
        """Set current drawdown percentage."""
        self.drawdown_percent.labels(mode=mode).set(percent)
    
    def set_peak_pnl(self, pnl: float, mode: str = "paper"):
        """Set peak P&L achieved."""
        self.peak_pnl.labels(mode=mode).set(pnl)
    
    def record_trade_duration(self, duration_seconds: float, mode: str = "paper", result: str = "win"):
        """Record trade duration."""
        self.trade_duration_seconds.labels(mode=mode, result=result).observe(duration_seconds)
    
    def record_signal_latency(self, latency_ms: float, mode: str = "paper"):
        """Record signal to trade latency."""
        self.signal_to_trade_latency.labels(mode=mode).observe(latency_ms)
    
    def record_circuit_breaker(self, reason: str = "rapid_loss"):
        """Record circuit breaker trigger."""
        self.circuit_breaker_triggers.labels(reason=reason).inc()
    
    def set_consecutive_losses(self, count: int, mode: str = "paper"):
        """Set consecutive loss count."""
        self.consecutive_losses.labels(mode=mode).set(count)
    
    def set_streak(self, count: int, mode: str = "paper"):
        """Set current streak (positive=wins, negative=losses)."""
        self.streak_count.labels(mode=mode).set(count)


def get_metrics() -> TradingMetrics:
    """Get the global metrics instance."""
    return TradingMetrics.get_instance()


def metrics_middleware():
    """
    FastAPI middleware for automatic request metrics.
    
    Usage:
        from fastapi import FastAPI
        app = FastAPI()
        app.middleware("http")(metrics_middleware())
    """
    async def middleware(request, call_next):
        start_time = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - start_time
        
        metrics = get_metrics()
        endpoint = request.url.path
        # Normalize endpoint to avoid high cardinality
        if endpoint.startswith("/api/"):
            parts = endpoint.split("/")
            if len(parts) > 3:
                endpoint = "/".join(parts[:4]) + "/..."
        
        metrics.record_http_request(
            method=request.method,
            endpoint=endpoint,
            status=response.status_code,
            duration=duration
        )
        
        return response
    
    return middleware


def timed_metric(operation: str = None):
    """Decorator to record function execution time as a metric."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            op_name = operation or func.__name__
            start = time.perf_counter()
            try:
                return func(*args, **kwargs)
            finally:
                duration = time.perf_counter() - start
                # Could add a histogram here for operation timing
        return wrapper
    return decorator


def generate_metrics_response() -> tuple:
    """
    Generate Prometheus metrics response.
    
    Returns:
        Tuple of (content, content_type)
    """
    if not PROMETHEUS_AVAILABLE:
        return "# Prometheus client not installed\n", "text/plain"
    
    # Update system metrics before generating response
    get_metrics().update_system_metrics()
    
    return generate_latest(REGISTRY), CONTENT_TYPE_LATEST
