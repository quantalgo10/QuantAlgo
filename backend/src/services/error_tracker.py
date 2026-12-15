"""
QuantAlgo Error Tracker - Custom Sentry-like error monitoring
Phase 1: Enhanced error capture with breadcrumbs
"""

import asyncio
import hashlib
import json
import logging
import os
import sys
import threading
import traceback
import uuid
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from enum import Enum
from typing import Optional, Dict, List, Any, Callable
from functools import wraps
import inspect

from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)


class BreadcrumbType(str, Enum):
    """Types of breadcrumbs"""
    HTTP = "http"
    WEBSOCKET = "websocket"
    DATABASE = "database"
    TRADING = "trading"
    USER = "user"
    NAVIGATION = "navigation"
    CONSOLE = "console"
    ERROR = "error"
    INFO = "info"
    DEBUG = "debug"


class Severity(str, Enum):
    """Error severity levels"""
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


@dataclass
class Breadcrumb:
    """A single breadcrumb - records what happened before an error"""
    timestamp: str
    type: BreadcrumbType
    category: str
    message: str
    data: Dict[str, Any] = field(default_factory=dict)
    level: str = "info"
    
    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "type": self.type.value if isinstance(self.type, BreadcrumbType) else self.type,
            "category": self.category,
            "message": self.message,
            "data": self.data,
            "level": self.level
        }


@dataclass
class ErrorEvent:
    """A captured error event with full context"""
    event_id: str
    timestamp: str
    level: Severity
    message: str
    
    # Exception info
    exception_type: Optional[str] = None
    exception_value: Optional[str] = None
    stacktrace: Optional[List[Dict]] = None
    
    # Context
    breadcrumbs: List[Breadcrumb] = field(default_factory=list)
    tags: Dict[str, str] = field(default_factory=dict)
    extra: Dict[str, Any] = field(default_factory=dict)
    
    # Request context (if from HTTP request)
    request: Optional[Dict] = None
    
    # User context
    user: Optional[Dict] = None
    
    # Trading context
    trading_context: Optional[Dict] = None
    
    # Fingerprint for grouping
    fingerprint: Optional[str] = None
    
    # Source
    source: str = "backend"
    module: Optional[str] = None
    function: Optional[str] = None
    lineno: Optional[int] = None
    filename: Optional[str] = None
    
    def to_dict(self) -> dict:
        return {
            "event_id": self.event_id,
            "timestamp": self.timestamp,
            "level": self.level.value if isinstance(self.level, Severity) else self.level,
            "message": self.message,
            "exception_type": self.exception_type,
            "exception_value": self.exception_value,
            "stacktrace": self.stacktrace,
            "breadcrumbs": [b.to_dict() if isinstance(b, Breadcrumb) else b for b in self.breadcrumbs],
            "tags": self.tags,
            "extra": self.extra,
            "request": self.request,
            "user": self.user,
            "trading_context": self.trading_context,
            "fingerprint": self.fingerprint,
            "source": self.source,
            "module": self.module,
            "function": self.function,
            "lineno": self.lineno,
            "filename": self.filename
        }


class ErrorTracker:
    """
    Main error tracking service - captures errors with full context
    Similar to Sentry SDK but built for QuantAlgo
    """
    
    _instance = None
    _lock = threading.Lock()
    
    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
            
        # Breadcrumb buffer (per-thread for async safety)
        self._breadcrumbs: deque = deque(maxlen=100)
        self._breadcrumb_lock = threading.Lock()
        
        # Event buffer
        self._events: deque = deque(maxlen=500)
        self._event_lock = threading.Lock()
        
        # Issue grouping (fingerprint -> issue)
        self._issues: Dict[str, Dict] = {}
        
        # 📊 Error Sampling (v9.4) - Reduce noise from high-volume errors
        self._sample_rates: Dict[str, float] = {}  # fingerprint -> sample rate (0.0-1.0)
        self._error_counts: Dict[str, int] = {}    # fingerprint -> count in last hour
        self._last_sample_reset = datetime.now()
        self._sampling_enabled = os.getenv("ERROR_SAMPLING_ENABLED", "true").lower() == "true"
        self._sample_threshold = int(os.getenv("ERROR_SAMPLE_THRESHOLD", "10"))  # After 10 same errors, start sampling
        self._min_sample_rate = float(os.getenv("ERROR_MIN_SAMPLE_RATE", "0.1"))  # Sample at least 10%
        
        # Global tags (added to all events)
        self._global_tags: Dict[str, str] = {
            "app": "quantalgo",
            "environment": os.getenv("ENVIRONMENT", "development"),
        }
        
        # Global extra context
        self._global_extra: Dict[str, Any] = {}
        
        # Current user context
        self._user_context: Optional[Dict] = None
        
        # Current trading context
        self._trading_context: Optional[Dict] = None
        
        # Callbacks for real-time notifications
        self._callbacks: List[Callable] = []
        
        # Redis client (lazy loaded)
        self._redis = None
        
        self._initialized = True
        logger.info("🔍 ErrorTracker initialized")
    
    # ==================== BREADCRUMBS ====================
    
    def add_breadcrumb(
        self,
        message: str,
        category: str = "default",
        type: BreadcrumbType = BreadcrumbType.INFO,
        data: Optional[Dict] = None,
        level: str = "info"
    ):
        """Add a breadcrumb to track what happened"""
        breadcrumb = Breadcrumb(
            timestamp=datetime.now().isoformat(),
            type=type,
            category=category,
            message=message,
            data=data or {},
            level=level
        )
        
        with self._breadcrumb_lock:
            self._breadcrumbs.append(breadcrumb)
    
    def add_http_breadcrumb(
        self,
        method: str,
        url: str,
        status_code: Optional[int] = None,
        duration_ms: Optional[float] = None
    ):
        """Add HTTP request breadcrumb"""
        self.add_breadcrumb(
            message=f"{method} {url}",
            category="http",
            type=BreadcrumbType.HTTP,
            data={
                "method": method,
                "url": url,
                "status_code": status_code,
                "duration_ms": duration_ms
            },
            level="info" if status_code and status_code < 400 else "error"
        )
    
    def add_websocket_breadcrumb(
        self,
        event: str,
        data: Optional[Dict] = None
    ):
        """Add WebSocket event breadcrumb"""
        self.add_breadcrumb(
            message=f"WebSocket: {event}",
            category="websocket",
            type=BreadcrumbType.WEBSOCKET,
            data=data or {}
        )
    
    def add_database_breadcrumb(
        self,
        operation: str,
        table: Optional[str] = None,
        duration_ms: Optional[float] = None
    ):
        """Add database operation breadcrumb"""
        self.add_breadcrumb(
            message=f"DB: {operation}" + (f" on {table}" if table else ""),
            category="database",
            type=BreadcrumbType.DATABASE,
            data={
                "operation": operation,
                "table": table,
                "duration_ms": duration_ms
            }
        )
    
    def add_trading_breadcrumb(
        self,
        action: str,
        symbol: Optional[str] = None,
        data: Optional[Dict] = None
    ):
        """Add trading action breadcrumb"""
        self.add_breadcrumb(
            message=f"Trading: {action}" + (f" {symbol}" if symbol else ""),
            category="trading",
            type=BreadcrumbType.TRADING,
            data={"action": action, "symbol": symbol, **(data or {})}
        )
    
    def clear_breadcrumbs(self):
        """Clear all breadcrumbs"""
        with self._breadcrumb_lock:
            self._breadcrumbs.clear()
    
    def get_breadcrumbs(self) -> List[Breadcrumb]:
        """Get current breadcrumbs"""
        with self._breadcrumb_lock:
            return list(self._breadcrumbs)
    
    # ==================== CONTEXT ====================
    
    def set_user(self, user_id: str, username: Optional[str] = None, extra: Optional[Dict] = None):
        """Set current user context"""
        self._user_context = {
            "id": user_id,
            "username": username,
            **(extra or {})
        }
    
    def clear_user(self):
        """Clear user context"""
        self._user_context = None
    
    def set_trading_context(
        self,
        symbol: Optional[str] = None,
        position: Optional[str] = None,
        order_id: Optional[str] = None,
        strategy: Optional[str] = None,
        **kwargs
    ):
        """Set current trading context"""
        self._trading_context = {
            "symbol": symbol,
            "position": position,
            "order_id": order_id,
            "strategy": strategy,
            **kwargs
        }
    
    def clear_trading_context(self):
        """Clear trading context"""
        self._trading_context = None
    
    def set_tag(self, key: str, value: str):
        """Set a global tag"""
        self._global_tags[key] = value
    
    def set_extra(self, key: str, value: Any):
        """Set global extra context"""
        self._global_extra[key] = value
    
    # ==================== ERROR CAPTURE ====================
    
    def _should_sample(self, fingerprint: str) -> bool:
        """
        📊 Determine if this error should be recorded based on sampling (v9.4)
        
        High-volume errors get sampled to reduce noise. Always records first N occurrences.
        """
        if not self._sampling_enabled:
            return True  # Sampling disabled, record everything
        
        # Reset counts every hour
        now = datetime.now()
        if (now - self._last_sample_reset).total_seconds() > 3600:
            self._error_counts.clear()
            self._sample_rates.clear()
            self._last_sample_reset = now
        
        # Increment count for this fingerprint
        self._error_counts[fingerprint] = self._error_counts.get(fingerprint, 0) + 1
        count = self._error_counts[fingerprint]
        
        # Always record first N occurrences
        if count <= self._sample_threshold:
            return True
        
        # Calculate sample rate based on volume (more errors = lower rate)
        # Formula: rate = max(min_rate, 1 / log2(count))
        import math
        sample_rate = max(self._min_sample_rate, 1.0 / math.log2(count + 1))
        self._sample_rates[fingerprint] = sample_rate
        
        # Probabilistic sampling
        import random
        should_record = random.random() < sample_rate
        
        if not should_record:
            logger.debug(f"📊 Sampled out error (fingerprint={fingerprint[:8]}, count={count}, rate={sample_rate:.2%})")
        
        return should_record
    
    def _generate_fingerprint(self, event: ErrorEvent) -> str:
        """
        Generate fingerprint for issue grouping (v9.4 - improved)
        
        Groups errors by: source + exception type + normalized message + location
        This prevents the same error from creating 50+ issues.
        """
        # Include source to separate frontend/backend errors
        parts = [
            event.source or "unknown",
            event.exception_type or "generic",
            event.module or "root",
            # Normalize function name (remove line-specific suffixes)
            (event.function or "").split(".<locals>")[0] if event.function else "",
            # Heavily normalize message for better grouping
            self._normalize_message(event.message)
        ]
        fingerprint = hashlib.md5("|".join(parts).encode()).hexdigest()[:16]
        return fingerprint
    
    def _normalize_message(self, message: str) -> str:
        """Normalize error message for grouping (v9.4 - improved)"""
        import re
        if not message:
            return ""
        # Remove UUIDs
        message = re.sub(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', '<UUID>', message)
        # Remove hex strings (memory addresses, tokens)
        message = re.sub(r'0x[0-9a-fA-F]+', '<HEX>', message)
        # Remove numbers (but keep error codes like HTTP 404)
        message = re.sub(r'(?<![A-Z])\b\d{5,}\b', '<N>', message)  # 5+ digit numbers
        message = re.sub(r'\b\d+\.\d+\.\d+', '<VERSION>', message)  # Version numbers
        # Remove timestamps
        message = re.sub(r'\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}[.\d]*[Z]?', '<TIMESTAMP>', message)
        # Remove IPs
        message = re.sub(r'\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}', '<IP>', message)
        # Remove file paths with line numbers
        message = re.sub(r'at line \d+', 'at line <N>', message)
        message = re.sub(r':\d+:\d+', ':<N>:<N>', message)  # file.js:10:5
        # Remove quoted strings (often contain variable data)
        message = re.sub(r"'[^']{20,}'", "'<STRING>'", message)
        message = re.sub(r'"[^"]{20,}"', '"<STRING>"', message)
        # Collapse whitespace
        message = re.sub(r'\s+', ' ', message).strip()
        return message[:200]
    
    def _extract_stacktrace(self, exc_info) -> List[Dict]:
        """Extract structured stacktrace from exception"""
        if not exc_info or not exc_info[2]:
            return []
        
        frames = []
        tb = exc_info[2]
        
        while tb is not None:
            frame = tb.tb_frame
            lineno = tb.tb_lineno
            filename = frame.f_code.co_filename
            function = frame.f_code.co_name
            
            # Get local variables (limited)
            local_vars = {}
            try:
                for key, value in frame.f_locals.items():
                    if not key.startswith('_'):
                        try:
                            local_vars[key] = repr(value)[:200]
                        except:
                            local_vars[key] = "<unrepresentable>"
            except:
                pass
            
            # Get source context
            context_lines = []
            try:
                import linecache
                for i in range(max(1, lineno - 2), lineno + 3):
                    line = linecache.getline(filename, i)
                    if line:
                        context_lines.append({
                            "lineno": i,
                            "code": line.rstrip(),
                            "current": i == lineno
                        })
            except:
                pass
            
            frames.append({
                "filename": filename,
                "function": function,
                "lineno": lineno,
                "locals": local_vars,
                "context": context_lines
            })
            
            tb = tb.tb_next
        
        return frames
    
    def capture_exception(
        self,
        exc_info=None,
        message: Optional[str] = None,
        level: Severity = Severity.ERROR,
        tags: Optional[Dict[str, str]] = None,
        extra: Optional[Dict[str, Any]] = None,
        request: Optional[Dict] = None
    ) -> str:
        """Capture an exception with full context"""
        if exc_info is None:
            exc_info = sys.exc_info()
        
        exc_type, exc_value, exc_tb = exc_info
        
        # Build event
        event = ErrorEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now().isoformat(),
            level=level,
            message=message or str(exc_value) or "Unknown error",
            exception_type=exc_type.__name__ if exc_type else None,
            exception_value=str(exc_value) if exc_value else None,
            stacktrace=self._extract_stacktrace(exc_info),
            breadcrumbs=self.get_breadcrumbs(),
            tags={**self._global_tags, **(tags or {})},
            extra={**self._global_extra, **(extra or {})},
            request=request,
            user=self._user_context,
            trading_context=self._trading_context,
            source="backend"
        )
        
        # Extract location from stacktrace
        if event.stacktrace:
            last_frame = event.stacktrace[-1]
            event.filename = last_frame.get("filename")
            event.function = last_frame.get("function")
            event.lineno = last_frame.get("lineno")
            event.module = self._extract_module(last_frame.get("filename", ""))
        
        # Generate fingerprint
        event.fingerprint = self._generate_fingerprint(event)
        
        # Store event
        self._store_event(event)
        
        # Clear breadcrumbs after capture
        self.clear_breadcrumbs()
        
        return event.event_id
    
    def capture_message(
        self,
        message: str,
        level: Severity = Severity.INFO,
        tags: Optional[Dict[str, str]] = None,
        extra: Optional[Dict[str, Any]] = None
    ) -> str:
        """Capture a message (not an exception)"""
        event = ErrorEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now().isoformat(),
            level=level,
            message=message,
            breadcrumbs=self.get_breadcrumbs(),
            tags={**self._global_tags, **(tags or {})},
            extra={**self._global_extra, **(extra or {})},
            user=self._user_context,
            trading_context=self._trading_context,
            source="backend"
        )
        
        event.fingerprint = self._generate_fingerprint(event)
        self._store_event(event)
        
        return event.event_id
    
    def capture_frontend_error(
        self,
        error_type: str,
        message: str,
        stack: Optional[str] = None,
        url: Optional[str] = None,
        user_agent: Optional[str] = None,
        extra: Optional[Dict] = None
    ) -> str:
        """Capture a frontend error"""
        # Ensure message is not empty
        if not message or message.strip() == '':
            message = error_type or "Unknown frontend error"
        
        event = ErrorEvent(
            event_id=str(uuid.uuid4()),
            timestamp=datetime.now().isoformat(),
            level=Severity.ERROR,
            message=message,
            exception_type=error_type,
            exception_value=message,
            tags={**self._global_tags, "source": "frontend"},
            extra={
                "url": url,
                "user_agent": user_agent,
                **(extra or {})
            },
            user=self._user_context,
            source="frontend"
        )
        
        # Parse stack trace if provided
        if stack:
            event.stacktrace = self._parse_js_stack(stack)
            
            # Extract location info from stacktrace (like backend errors do)
            if event.stacktrace and len(event.stacktrace) > 0:
                first_frame = event.stacktrace[0]  # First frame is the error location
                event.filename = first_frame.get("filename")
                event.function = first_frame.get("function", "anonymous")
                event.lineno = first_frame.get("lineno")
                event.module = self._extract_module(first_frame.get("filename", ""))
        
        # Fallback: extract from URL if no stacktrace
        if not event.module and url:
            event.module = url.split('/')[-1].split('?')[0] if url else "frontend"
        
        event.fingerprint = self._generate_fingerprint(event)
        self._store_event(event)
        
        return event.event_id
    
    def _parse_js_stack(self, stack: str) -> List[Dict]:
        """Parse JavaScript stack trace"""
        import re
        frames = []
        
        for line in stack.split('\n'):
            # Match patterns like "at functionName (file:line:col)"
            match = re.match(r'\s*at\s+(.+?)\s+\((.+?):(\d+):(\d+)\)', line)
            if match:
                frames.append({
                    "function": match.group(1),
                    "filename": match.group(2),
                    "lineno": int(match.group(3)),
                    "colno": int(match.group(4))
                })
            else:
                # Match "at file:line:col"
                match = re.match(r'\s*at\s+(.+?):(\d+):(\d+)', line)
                if match:
                    frames.append({
                        "filename": match.group(1),
                        "lineno": int(match.group(2)),
                        "colno": int(match.group(3))
                    })
        
        return frames
    
    def _extract_module(self, filename: str) -> str:
        """Extract module name from filename"""
        if not filename:
            return "unknown"
        
        # Remove common prefixes
        for prefix in ['/src/', '/backend/', '/frontend/', 'src/', 'backend/']:
            if prefix in filename:
                filename = filename.split(prefix)[-1]
                break
        
        # Remove extension
        if filename.endswith('.py'):
            filename = filename[:-3]
        elif filename.endswith('.js') or filename.endswith('.jsx'):
            filename = filename[:-3] if filename.endswith('.js') else filename[:-4]
        
        return filename.replace('/', '.').replace('\\', '.')
    
    def _store_event(self, event: ErrorEvent):
        """Store event and update issue grouping (v9.4 - with sampling)"""
        fingerprint = event.fingerprint
        
        # 📊 Check sampling - may skip storing high-volume duplicate errors
        if not self._should_sample(fingerprint):
            # Still update issue count even if not storing event
            if fingerprint in self._issues:
                self._issues[fingerprint]["last_seen"] = event.timestamp
                self._issues[fingerprint]["count"] += 1
                self._issues[fingerprint]["sampled_out"] = self._issues[fingerprint].get("sampled_out", 0) + 1
            # CRITICAL/ERROR must still page the alerter even when sampled out of storage
            level = event.level.value if isinstance(event.level, Severity) else str(event.level)
            if str(level).lower() in ("error", "critical"):
                self._notify_callbacks(event)
            return  # Skip storing this event
        
        # Store in memory buffer
        with self._event_lock:
            self._events.append(event)
        
        # Update in-memory issue grouping
        fingerprint = event.fingerprint
        if fingerprint not in self._issues:
            self._issues[fingerprint] = {
                "fingerprint": fingerprint,
                "first_seen": event.timestamp,
                "last_seen": event.timestamp,
                "count": 0,
                "level": event.level.value if isinstance(event.level, Severity) else event.level,
                "message": event.message,
                "exception_type": event.exception_type,
                "module": event.module,
                "events": deque(maxlen=10)  # Keep last 10 events per issue
            }
        
        issue = self._issues[fingerprint]
        issue["last_seen"] = event.timestamp
        issue["count"] += 1
        issue["events"].append(event.event_id)
        
        # Store in database (async-safe)
        try:
            from src.repositories.error_tracker_db import error_tracker_db
            event_dict = event.to_dict()
            
            # Get or create issue in DB
            issue_id = error_tracker_db.get_or_create_issue(fingerprint, event_dict)
            
            # Store event in DB
            error_tracker_db.store_event(event_dict, issue_id)
            
        except Exception as e:
            logger.warning(f"Failed to store event in database: {e}")
        
        # Notify callbacks
        self._notify_callbacks(event)
        
        # Log for debugging
        logger.debug(f"Captured event {event.event_id}: {event.message[:100]}")
    
    def _notify_callbacks(self, event: ErrorEvent):
        """Notify registered callbacks about new event"""
        for callback in self._callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    asyncio.create_task(callback(event))
                else:
                    callback(event)
            except Exception as e:
                logger.error(f"Error in callback: {e}")
    
    def register_callback(self, callback: Callable):
        """Register callback for new events"""
        self._callbacks.append(callback)
    
    # ==================== RETRIEVAL ====================
    
    def get_events(self, limit: int = 50, level: Optional[str] = None) -> List[Dict]:
        """Get recent events"""
        with self._event_lock:
            events = list(self._events)
        
        if level:
            events = [e for e in events if (e.level.value if isinstance(e.level, Severity) else e.level) == level]
        
        return [e.to_dict() for e in events[-limit:]]
    
    def get_issues(self, limit: int = 50) -> List[Dict]:
        """Get grouped issues"""
        issues = sorted(
            self._issues.values(),
            key=lambda x: x["last_seen"],
            reverse=True
        )[:limit]
        
        # Convert deque to list for JSON serialization
        for issue in issues:
            issue["events"] = list(issue["events"])
        
        return issues
    
    def get_event(self, event_id: str) -> Optional[Dict]:
        """Get a specific event by ID"""
        with self._event_lock:
            for event in self._events:
                if event.event_id == event_id:
                    return event.to_dict()
        return None
    
    def get_stats(self) -> Dict:
        """Get error statistics"""
        with self._event_lock:
            events = list(self._events)
        
        now = datetime.now()
        hour_ago = now - timedelta(hours=1)
        day_ago = now - timedelta(days=1)
        
        stats = {
            "total_events": len(events),
            "total_issues": len(self._issues),
            "events_last_hour": 0,
            "events_last_day": 0,
            "by_level": {},
            "by_source": {},
        }
        
        for event in events:
            # Count by level
            level = event.level.value if isinstance(event.level, Severity) else event.level
            stats["by_level"][level] = stats["by_level"].get(level, 0) + 1
            
            # Count by source
            stats["by_source"][event.source] = stats["by_source"].get(event.source, 0) + 1
            
            # Count recent
            try:
                event_time = datetime.fromisoformat(event.timestamp.replace('Z', '+00:00').replace('+00:00', ''))
                if event_time > hour_ago:
                    stats["events_last_hour"] += 1
                if event_time > day_ago:
                    stats["events_last_day"] += 1
            except:
                pass
        
        return stats
    
    def clear(self):
        """Clear all events and issues from memory and database"""
        # Clear in-memory data
        with self._event_lock:
            self._events.clear()
        self._issues.clear()
        self.clear_breadcrumbs()
        
        # Clear database
        try:
            from src.repositories.error_tracker_db import error_tracker_db
            counts = error_tracker_db.clear_all()
            logger.warning(f"🗑️ Cleared error tracker: {counts}")
        except Exception as e:
            logger.error(f"Failed to clear database: {e}")


# Global instance
error_tracker = ErrorTracker()


# ==================== DECORATORS ====================

def track_errors(func):
    """Decorator to automatically capture exceptions"""
    @wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            error_tracker.capture_exception(
                extra={"function": func.__name__, "args": str(args)[:200]}
            )
            raise
    return wrapper


def track_errors_async(func):
    """Async decorator to automatically capture exceptions"""
    @wraps(func)
    async def wrapper(*args, **kwargs):
        try:
            return await func(*args, **kwargs)
        except Exception as e:
            error_tracker.capture_exception(
                extra={"function": func.__name__, "args": str(args)[:200]}
            )
            raise
    return wrapper
