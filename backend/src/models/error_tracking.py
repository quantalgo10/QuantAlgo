"""
Error Tracking Database Models
Phase 2: PostgreSQL persistent storage for errors
"""

from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, DateTime, JSON, Boolean, 
    ForeignKey, Index, Enum as SQLEnum
)
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
import enum

Base = declarative_base()


class ErrorSeverity(str, enum.Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


class ErrorSource(str, enum.Enum):
    BACKEND = "backend"
    FRONTEND = "frontend"
    WEBSOCKET = "websocket"
    TRADING = "trading"


class ErrorIssue(Base):
    """
    Grouped issues - similar errors are grouped together
    Like Sentry's issue grouping
    """
    __tablename__ = "error_issues"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    fingerprint = Column(String(32), unique=True, nullable=False, index=True)
    
    # Issue metadata
    title = Column(String(500), nullable=False)
    culprit = Column(String(200))  # module.function
    level = Column(String(20), default="error")
    
    # Exception info
    exception_type = Column(String(100))
    exception_value = Column(Text)
    
    # Location
    filename = Column(String(300))
    function = Column(String(100))
    module = Column(String(200))
    
    # Counts
    event_count = Column(Integer, default=1)
    user_count = Column(Integer, default=0)
    
    # Timestamps
    first_seen = Column(DateTime, default=datetime.utcnow)
    last_seen = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Status
    status = Column(String(20), default="unresolved")  # unresolved, resolved, ignored
    resolved_at = Column(DateTime, nullable=True)
    
    # Source
    source = Column(String(20), default="backend")
    
    # Tags (JSON)
    tags = Column(JSON, default=dict)
    
    # Relationships
    events = relationship("ErrorEvent", back_populates="issue", lazy="dynamic")
    
    __table_args__ = (
        Index('ix_error_issues_last_seen', 'last_seen'),
        Index('ix_error_issues_level', 'level'),
        Index('ix_error_issues_status', 'status'),
    )
    
    def to_dict(self):
        return {
            "id": self.id,
            "fingerprint": self.fingerprint,
            "title": self.title,
            "culprit": self.culprit,
            "level": self.level,
            "exception_type": self.exception_type,
            "exception_value": self.exception_value,
            "filename": self.filename,
            "function": self.function,
            "module": self.module,
            "event_count": self.event_count,
            "user_count": self.user_count,
            "first_seen": self.first_seen.isoformat() if self.first_seen else None,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "status": self.status,
            "source": self.source,
            "tags": self.tags or {}
        }


class ErrorEvent(Base):
    """
    Individual error events with full context
    """
    __tablename__ = "error_events"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(36), unique=True, nullable=False, index=True)
    
    # Link to issue
    issue_id = Column(Integer, ForeignKey("error_issues.id"), nullable=True)
    issue = relationship("ErrorIssue", back_populates="events")
    
    # Event metadata
    timestamp = Column(DateTime, default=datetime.utcnow, index=True)
    level = Column(String(20), default="error")
    message = Column(Text, nullable=False)
    
    # Exception info
    exception_type = Column(String(100))
    exception_value = Column(Text)
    stacktrace = Column(JSON)  # List of frames
    
    # Context
    breadcrumbs = Column(JSON)  # List of breadcrumbs
    tags = Column(JSON, default=dict)
    extra = Column(JSON, default=dict)
    
    # Request context
    request_method = Column(String(10))
    request_url = Column(String(500))
    request_data = Column(JSON)
    
    # User context
    user_id = Column(String(100))
    user_data = Column(JSON)
    
    # Trading context
    trading_context = Column(JSON)
    
    # Source info
    source = Column(String(20), default="backend")
    filename = Column(String(300))
    function = Column(String(100))
    module = Column(String(200))
    lineno = Column(Integer)
    
    # Environment
    environment = Column(String(50))
    server_name = Column(String(100))
    
    __table_args__ = (
        Index('ix_error_events_timestamp', 'timestamp'),
        Index('ix_error_events_level', 'level'),
        Index('ix_error_events_issue_id', 'issue_id'),
    )
    
    def to_dict(self):
        return {
            "id": self.id,
            "event_id": self.event_id,
            "issue_id": self.issue_id,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "level": self.level,
            "message": self.message,
            "exception_type": self.exception_type,
            "exception_value": self.exception_value,
            "stacktrace": self.stacktrace,
            "breadcrumbs": self.breadcrumbs,
            "tags": self.tags or {},
            "extra": self.extra or {},
            "request": {
                "method": self.request_method,
                "url": self.request_url,
                "data": self.request_data
            } if self.request_method else None,
            "user": {
                "id": self.user_id,
                **(self.user_data or {})
            } if self.user_id else None,
            "trading_context": self.trading_context,
            "source": self.source,
            "filename": self.filename,
            "function": self.function,
            "module": self.module,
            "lineno": self.lineno
        }


class ErrorBreadcrumb(Base):
    """
    Breadcrumbs stored separately for efficient querying
    """
    __tablename__ = "error_breadcrumbs"
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(String(36), ForeignKey("error_events.event_id"), index=True)
    
    timestamp = Column(DateTime, default=datetime.utcnow)
    type = Column(String(20))  # http, websocket, database, trading, etc.
    category = Column(String(50))
    message = Column(Text)
    level = Column(String(20), default="info")
    data = Column(JSON)
    
    def to_dict(self):
        return {
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
            "type": self.type,
            "category": self.category,
            "message": self.message,
            "level": self.level,
            "data": self.data or {}
        }
