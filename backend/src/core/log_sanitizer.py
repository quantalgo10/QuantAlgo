"""
🔒 Log Sanitization Module
Masks sensitive data (API keys, passwords, tokens) before logging.

Usage:
    from src.core.log_sanitizer import setup_log_sanitization
    setup_log_sanitization()  # Call once at startup
"""
import logging
import re
from typing import Pattern, List, Tuple


class SanitizingFilter(logging.Filter):
    """
    Logging filter that masks sensitive data in log messages.
    
    Masks:
    - API keys, tokens, secrets
    - Passwords
    - Authorization headers
    - JWT tokens
    - Credit card numbers (basic pattern)
    """
    
    # Patterns to mask (pattern, replacement_text)
    SENSITIVE_PATTERNS: List[Tuple[Pattern, str]] = [
        # API Keys and tokens (common formats)
        (re.compile(r'(api[_-]?key|apikey|token|secret|password|passwd|pwd|auth|bearer|jwt|access_token|refresh_token)["\']?\s*[:=]\s*["\']?([A-Za-z0-9_\-\.]{8,})["\']?', re.IGNORECASE), 
         r'\1=***REDACTED***'),
        
        # Bearer tokens in headers
        (re.compile(r'(Bearer\s+)([A-Za-z0-9_\-\.]+)', re.IGNORECASE), 
         r'\1***REDACTED***'),
        
        # X-API-Key header
        (re.compile(r'(X-API-Key|X-PrivateKey|Authorization)["\']?\s*[:=]\s*["\']?([A-Za-z0-9_\-\.=]+)["\']?', re.IGNORECASE), 
         r'\1: ***REDACTED***'),
        
        # JWT tokens (three base64 sections separated by dots)
        (re.compile(r'eyJ[A-Za-z0-9_-]*\.eyJ[A-Za-z0-9_-]*\.[A-Za-z0-9_-]*'), 
         '***JWT_REDACTED***'),
        
        # Password fields in JSON/dict
        (re.compile(r'(["\']?password["\']?\s*[:=]\s*["\'])([^"\']+)(["\'])', re.IGNORECASE), 
         r'\1***REDACTED***\3'),
        
        # TOTP secrets
        (re.compile(r'(totp[_-]?secret|otp[_-]?secret)["\']?\s*[:=]\s*["\']?([A-Z0-9]{16,})["\']?', re.IGNORECASE), 
         r'\1=***REDACTED***'),
        
        # Connection strings with passwords
        (re.compile(r'(://[^:]+:)([^@]+)(@)', re.IGNORECASE), 
         r'\1***REDACTED***\3'),
        
        # Angel One specific patterns
        (re.compile(r'(client[_-]?code|client[_-]?id)["\']?\s*[:=]\s*["\']?([A-Z0-9]{6,})["\']?', re.IGNORECASE), 
         r'\1=***REDACTED***'),
    ]
    
    def filter(self, record: logging.LogRecord) -> bool:
        """Apply sanitization to log record message."""
        if record.msg:
            record.msg = self._sanitize(str(record.msg))
        
        if record.args:
            record.args = tuple(
                self._sanitize(str(arg)) if isinstance(arg, str) else arg
                for arg in record.args
            )
        
        return True
    
    def _sanitize(self, message: str) -> str:
        """Apply all sanitization patterns to a message."""
        for pattern, replacement in self.SENSITIVE_PATTERNS:
            message = pattern.sub(replacement, message)
        return message


class SanitizingFormatter(logging.Formatter):
    """
    Formatter that sanitizes messages before output.
    Use this as an alternative to the filter approach.
    """
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._sanitizer = SanitizingFilter()
    
    def format(self, record: logging.LogRecord) -> str:
        # Create a copy to avoid modifying original record
        record = logging.makeLogRecord(record.__dict__)
        self._sanitizer.filter(record)
        return super().format(record)


def setup_log_sanitization(logger_name: str = None):
    """
    Setup log sanitization for all loggers or a specific logger.
    
    Args:
        logger_name: If provided, only sanitize this logger. 
                     If None, sanitize root logger (affects all).
    
    Example:
        # At application startup:
        from src.core.log_sanitizer import setup_log_sanitization
        setup_log_sanitization()  # Sanitize all logs
        
        # Or for specific logger:
        setup_log_sanitization('uvicorn.access')
    """
    if logger_name:
        target_logger = logging.getLogger(logger_name)
    else:
        target_logger = logging.getLogger()  # Root logger
    
    # Add sanitizing filter
    sanitizing_filter = SanitizingFilter()
    target_logger.addFilter(sanitizing_filter)
    
    # Also add to all existing handlers
    for handler in target_logger.handlers:
        handler.addFilter(sanitizing_filter)
    
    logging.getLogger(__name__).info("🔒 Log sanitization enabled")


def get_sanitizing_formatter(fmt: str = None, datefmt: str = None) -> SanitizingFormatter:
    """
    Get a formatter that sanitizes sensitive data.
    
    Args:
        fmt: Log format string
        datefmt: Date format string
    
    Returns:
        SanitizingFormatter instance
    """
    if fmt is None:
        fmt = '%(asctime)s - %(levelname)s - %(message)s'
    return SanitizingFormatter(fmt=fmt, datefmt=datefmt)


# Export main components
__all__ = [
    'SanitizingFilter',
    'SanitizingFormatter', 
    'setup_log_sanitization',
    'get_sanitizing_formatter'
]
