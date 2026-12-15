"""
Structured Logging with Correlation IDs for QuantAlgo Trading System.

Features:
- JSON-formatted logs for easy parsing (ELK, CloudWatch, etc.)
- Correlation IDs for request tracing across services
- Context-aware logging (trade_id, symbol, session_id)
- Performance timing decorators
- Log levels with environment-based configuration
"""

import logging
import json
import time
import uuid
import os
import sys
import threading
from datetime import datetime
from functools import wraps
from typing import Any, Optional, Dict
from contextvars import ContextVar

# Context variables for correlation tracking
correlation_id_var: ContextVar[str] = ContextVar('correlation_id', default='')
trade_id_var: ContextVar[str] = ContextVar('trade_id', default='')
session_id_var: ContextVar[str] = ContextVar('session_id', default='')


class CorrelationContext:
    """Context manager for setting correlation IDs."""
    
    def __init__(self, correlation_id: str = None, trade_id: str = None, session_id: str = None):
        self.correlation_id = correlation_id or str(uuid.uuid4())[:8]
        self.trade_id = trade_id
        self.session_id = session_id
        self._tokens = []
    
    def __enter__(self):
        self._tokens.append(correlation_id_var.set(self.correlation_id))
        if self.trade_id:
            self._tokens.append(trade_id_var.set(self.trade_id))
        if self.session_id:
            self._tokens.append(session_id_var.set(self.session_id))
        return self
    
    def __exit__(self, *args):
        for token in self._tokens:
            try:
                if hasattr(token, 'var'):
                    token.var.reset(token)
            except ValueError:
                pass


def generate_correlation_id() -> str:
    """Generate a short unique correlation ID."""
    return str(uuid.uuid4())[:8]


def get_correlation_id() -> str:
    """Get current correlation ID from context."""
    return correlation_id_var.get() or generate_correlation_id()


class StructuredFormatter(logging.Formatter):
    """JSON formatter for structured logging."""
    
    def __init__(self, service_name: str = "quantalgo"):
        super().__init__()
        self.service_name = service_name
    
    def format(self, record: logging.LogRecord) -> str:
        # Base log structure
        log_entry = {
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "level": record.levelname,
            "service": self.service_name,
            "logger": record.name,
            "message": record.getMessage(),
            "correlation_id": correlation_id_var.get() or "-",
        }
        
        # Add trade context if available
        trade_id = trade_id_var.get()
        if trade_id:
            log_entry["trade_id"] = trade_id
        
        session_id = session_id_var.get()
        if session_id:
            log_entry["session_id"] = session_id
        
        # Add source location
        log_entry["source"] = {
            "file": record.filename,
            "line": record.lineno,
            "function": record.funcName,
        }
        
        # Add thread info for debugging concurrency
        log_entry["thread"] = {
            "id": record.thread,
            "name": record.threadName,
        }
        
        # Add exception info if present
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        
        # Add any extra fields passed to the logger
        if hasattr(record, 'extra_fields'):
            log_entry["extra"] = record.extra_fields
        
        return json.dumps(log_entry, default=str)


class HumanReadableFormatter(logging.Formatter):
    """Human-readable formatter with correlation IDs for development."""
    
    COLORS = {
        'DEBUG': '\033[36m',     # Cyan
        'INFO': '\033[32m',      # Green
        'WARNING': '\033[33m',   # Yellow
        'ERROR': '\033[31m',     # Red
        'CRITICAL': '\033[35m',  # Magenta
        'RESET': '\033[0m',
    }
    
    def format(self, record: logging.LogRecord) -> str:
        color = self.COLORS.get(record.levelname, self.COLORS['RESET'])
        reset = self.COLORS['RESET']
        
        correlation_id = correlation_id_var.get() or "-"
        trade_id = trade_id_var.get()
        
        # Build context string
        ctx_parts = [f"cid={correlation_id}"]
        if trade_id:
            ctx_parts.append(f"tid={trade_id}")
        ctx_str = " ".join(ctx_parts)
        
        timestamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        
        return f"{timestamp} {color}{record.levelname:8}{reset} [{ctx_str}] {record.name}: {record.getMessage()}"


class StructuredLogger(logging.Logger):
    """Extended logger with structured logging support."""
    
    def _log_with_extra(self, level: int, msg: str, extra_fields: Dict[str, Any] = None, *args, **kwargs):
        if extra_fields:
            kwargs.setdefault('extra', {})['extra_fields'] = extra_fields
        super()._log(level, msg, args, **kwargs)
    
    def info_with_context(self, msg: str, **extra_fields):
        self._log_with_extra(logging.INFO, msg, extra_fields)
    
    def error_with_context(self, msg: str, **extra_fields):
        self._log_with_extra(logging.ERROR, msg, extra_fields)
    
    def trade_event(self, event_type: str, symbol: str, **details):
        """Log a trade-related event with structured data."""
        self._log_with_extra(
            logging.INFO,
            f"TRADE_{event_type.upper()}: {symbol}",
            extra_fields={"event_type": event_type, "symbol": symbol, **details}
        )
    
    def signal_event(self, signal_type: str, option_type: str, score: float, **details):
        """Log a signal event with structured data."""
        self._log_with_extra(
            logging.INFO,
            f"SIGNAL_{signal_type.upper()}: {option_type} (score={score:.2f})",
            extra_fields={"signal_type": signal_type, "option_type": option_type, "score": score, **details}
        )
    
    def performance_metric(self, operation: str, duration_ms: float, **details):
        """Log a performance metric."""
        self._log_with_extra(
            logging.DEBUG,
            f"PERF: {operation} took {duration_ms:.2f}ms",
            extra_fields={"operation": operation, "duration_ms": duration_ms, **details}
        )


# Register custom logger class
logging.setLoggerClass(StructuredLogger)


def setup_structured_logging(
    service_name: str = "quantalgo",
    log_level: str = None,
    json_format: bool = None,
    log_file: str = None
) -> logging.Logger:
    """
    Configure structured logging for the application.
    
    Args:
        service_name: Name of the service for log identification
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR)
        json_format: Use JSON format (True) or human-readable (False)
        log_file: Optional file path for logging
    
    Returns:
        Configured root logger
    """
    # Determine settings from environment if not provided
    if log_level is None:
        log_level = os.getenv('LOG_LEVEL', 'INFO').upper()
    
    if json_format is None:
        # Use JSON in production, human-readable in development
        env = os.getenv('ENVIRONMENT', 'development').lower()
        json_format = env == 'production'
    
    # Get root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(getattr(logging, log_level, logging.INFO))
    
    # Clear existing handlers
    root_logger.handlers.clear()
    
    # Choose formatter
    if json_format:
        formatter = StructuredFormatter(service_name=service_name)
    else:
        formatter = HumanReadableFormatter()
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)
    
    # File handler (optional)
    if log_file:
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(StructuredFormatter(service_name=service_name))
        root_logger.addHandler(file_handler)
    
    # Reduce noise from third-party libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('websocket').setLevel(logging.WARNING)
    try:
        from src.core.angel_ws_noise import install_angel_waf_websocket_filter
        install_angel_waf_websocket_filter()
    except Exception:
        pass
    logging.getLogger('engineio').setLevel(logging.WARNING)
    logging.getLogger('socketio').setLevel(logging.WARNING)
    
    root_logger.info(f"Structured logging initialized: level={log_level}, json={json_format}")
    
    return root_logger


def get_logger(name: str) -> StructuredLogger:
    """Get a structured logger instance."""
    return logging.getLogger(name)


def timed(logger: logging.Logger = None, operation: str = None):
    """Decorator to log function execution time."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            nonlocal logger, operation
            if logger is None:
                logger = logging.getLogger(func.__module__)
            if operation is None:
                operation = func.__name__
            
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
                duration_ms = (time.perf_counter() - start) * 1000
                if hasattr(logger, 'performance_metric'):
                    logger.performance_metric(operation, duration_ms, status="success")
                else:
                    logger.debug(f"PERF: {operation} took {duration_ms:.2f}ms")
                return result
            except Exception as e:
                duration_ms = (time.perf_counter() - start) * 1000
                if hasattr(logger, 'performance_metric'):
                    logger.performance_metric(operation, duration_ms, status="error", error=str(e))
                raise
        return wrapper
    return decorator


async def timed_async(logger: logging.Logger = None, operation: str = None):
    """Async decorator to log function execution time."""
    def decorator(func):
        @wraps(func)
        async def wrapper(*args, **kwargs):
            nonlocal logger, operation
            if logger is None:
                logger = logging.getLogger(func.__module__)
            if operation is None:
                operation = func.__name__
            
            start = time.perf_counter()
            try:
                result = await func(*args, **kwargs)
                duration_ms = (time.perf_counter() - start) * 1000
                logger.debug(f"PERF: {operation} took {duration_ms:.2f}ms")
                return result
            except Exception as e:
                duration_ms = (time.perf_counter() - start) * 1000
                logger.debug(f"PERF: {operation} failed after {duration_ms:.2f}ms - {e}")
                raise
        return wrapper
    return decorator
