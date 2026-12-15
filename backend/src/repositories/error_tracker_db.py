"""
Error Tracker Database Repository
Handles all database operations for error tracking
"""

import os
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from contextlib import contextmanager

from sqlalchemy import create_engine, func, desc, and_
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import SQLAlchemyError
from dotenv import load_dotenv

load_dotenv()

from src.models.error_tracking import Base, ErrorIssue, ErrorEvent, ErrorBreadcrumb

logger = logging.getLogger(__name__)


def resolve_error_tracker_database_url() -> str:
    """Prefer Docker DB_* over a host-only DATABASE_URL (often localhost in .env).

    Inside compose, DB_HOST=postgres while .env may still say localhost:5432 —
    that makes ErrorTrackerDB fail every boot while trading PG works fine.
    """
    user = os.getenv("DB_USER", "postgres")
    password = os.getenv("DB_PASSWORD", "postgres")
    host = os.getenv("DB_HOST", "localhost")
    port = os.getenv("DB_PORT", "5432")
    name = os.getenv("DB_NAME", "quantalgo_db")
    built = f"postgresql://{user}:{password}@{host}:{port}/{name}"

    explicit = (os.getenv("DATABASE_URL") or "").strip()
    if not explicit:
        return built

    # Host .env often ships DATABASE_URL=...@localhost...; Docker sets DB_HOST=postgres.
    # Prefer DB_* whenever DB_HOST is a non-local service name.
    if host and host not in ("localhost", "127.0.0.1") and (
        "@localhost:" in explicit or "@127.0.0.1:" in explicit
    ):
        return built
    return explicit


DATABASE_URL = resolve_error_tracker_database_url()


class ErrorTrackerDB:
    """Database operations for error tracking"""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        try:
            self.engine = create_engine(
                resolve_error_tracker_database_url(),
                pool_size=5,
                max_overflow=10,
                pool_pre_ping=True,
                echo=False
            )
            self.SessionLocal = sessionmaker(bind=self.engine, autocommit=False, autoflush=False)
            
            # Create tables if they don't exist
            self._ensure_tables_exist()
            
            self._initialized = True
            logger.info("✅ ErrorTrackerDB initialized")
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize ErrorTrackerDB: {e}")
            self._initialized = False
    
    @contextmanager
    def get_session(self):
        """Get a database session with automatic cleanup"""
        if not self._initialized:
            raise Exception("ErrorTrackerDB not initialized")
        
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception as e:
            session.rollback()
            raise
        finally:
            session.close()
    
    def is_ready(self) -> bool:
        """Check if database is ready"""
        return self._initialized
    
    def _ensure_tables_exist(self):
        """Verify and create error tracking tables if needed."""
        from sqlalchemy import inspect
        
        inspector = inspect(self.engine)
        existing_tables = inspector.get_table_names()
        required_tables = ['error_issues', 'error_events', 'error_breadcrumbs']
        
        missing = [t for t in required_tables if t not in existing_tables]
        
        if not missing:
            logger.info("✅ Error tracking tables already exist")
            return
        
        logger.info(f"📦 Creating missing error tracking tables: {missing}")
        try:
            # Use raw DDL to avoid index conflicts
            import psycopg2
            from urllib.parse import urlparse
            
            parsed = urlparse(DATABASE_URL.replace('+psycopg2', ''))
            conn = psycopg2.connect(
                host=parsed.hostname or 'localhost',
                port=parsed.port or 5432,
                dbname=parsed.path.lstrip('/'),
                user=parsed.username or 'postgres',
                password=parsed.password or 'postgres'
            )
            conn.autocommit = True
            cur = conn.cursor()
            
            # Create tables using raw SQL
            if 'error_issues' in missing:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS error_issues (
                        id SERIAL PRIMARY KEY,
                        fingerprint VARCHAR(32) UNIQUE NOT NULL,
                        title VARCHAR(500) NOT NULL,
                        culprit VARCHAR(200),
                        level VARCHAR(20) DEFAULT 'error',
                        exception_type VARCHAR(100),
                        exception_value TEXT,
                        filename VARCHAR(300),
                        function VARCHAR(100),
                        module VARCHAR(200),
                        event_count INTEGER DEFAULT 1,
                        user_count INTEGER DEFAULT 0,
                        first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        status VARCHAR(20) DEFAULT 'unresolved',
                        resolved_at TIMESTAMP,
                        source VARCHAR(20) DEFAULT 'backend',
                        tags JSONB DEFAULT '{}'
                    )
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_fingerprint ON error_issues(fingerprint)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_last_seen ON error_issues(last_seen)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_level ON error_issues(level)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_status ON error_issues(status)")
            
            if 'error_events' in missing:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS error_events (
                        id SERIAL PRIMARY KEY,
                        event_id VARCHAR(36) UNIQUE NOT NULL,
                        issue_id INTEGER REFERENCES error_issues(id),
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        level VARCHAR(20) DEFAULT 'error',
                        message TEXT NOT NULL,
                        exception_type VARCHAR(100),
                        exception_value TEXT,
                        stacktrace JSONB,
                        breadcrumbs JSONB,
                        tags JSONB DEFAULT '{}',
                        extra JSONB DEFAULT '{}',
                        request_method VARCHAR(10),
                        request_url VARCHAR(500),
                        request_data JSONB,
                        user_id VARCHAR(100),
                        user_data JSONB,
                        trading_context JSONB,
                        source VARCHAR(20) DEFAULT 'backend',
                        filename VARCHAR(300),
                        function VARCHAR(100),
                        module VARCHAR(200),
                        lineno INTEGER,
                        environment VARCHAR(50),
                        server_name VARCHAR(100)
                    )
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_event_id ON error_events(event_id)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_timestamp ON error_events(timestamp)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_level ON error_events(level)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_issue_id ON error_events(issue_id)")
            
            if 'error_breadcrumbs' in missing:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS error_breadcrumbs (
                        id SERIAL PRIMARY KEY,
                        event_id VARCHAR(36),
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        type VARCHAR(50),
                        category VARCHAR(100),
                        message TEXT,
                        level VARCHAR(20),
                        data JSONB
                    )
                """)
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_breadcrumbs_event_id ON error_breadcrumbs(event_id)")
                cur.execute("CREATE INDEX IF NOT EXISTS ix_error_breadcrumbs_timestamp ON error_breadcrumbs(timestamp)")
            
            cur.close()
            conn.close()
            logger.info("✅ Error tracking tables created successfully")
        except Exception as e:
            logger.error(f"❌ Failed to create error tracking tables: {e}")
            raise

    # ==================== ISSUES ====================
    
    def get_or_create_issue(self, fingerprint: str, event_data: Dict) -> ErrorIssue:
        """Get existing issue or create new one"""
        with self.get_session() as session:
            issue = session.query(ErrorIssue).filter_by(fingerprint=fingerprint).first()
            
            if issue:
                # Update existing issue
                issue.event_count += 1
                issue.last_seen = datetime.utcnow()
                if issue.status == "resolved":
                    issue.status = "regression"
            else:
                # Extract title - use message, fallback to exception_type
                title = event_data.get("message", "") or event_data.get("exception_value", "") or event_data.get("exception_type", "") or "Unknown error"
                
                # Extract culprit - module.function or filename
                module = event_data.get("module", "") or ""
                function = event_data.get("function", "") or ""
                filename = event_data.get("filename", "") or ""
                
                if module and function:
                    culprit = f"{module}.{function}"
                elif module:
                    culprit = module
                elif filename:
                    culprit = filename
                else:
                    culprit = event_data.get("source", "unknown")
                
                # Create new issue
                issue = ErrorIssue(
                    fingerprint=fingerprint,
                    title=title[:500],
                    culprit=culprit[:200] if culprit else None,
                    level=event_data.get("level", "error"),
                    exception_type=event_data.get("exception_type"),
                    exception_value=str(event_data.get("exception_value", ""))[:2000] if event_data.get("exception_value") else None,
                    filename=filename[:300] if filename else None,
                    function=function[:100] if function else None,
                    module=module[:200] if module else None,
                    source=event_data.get("source", "backend"),
                    tags=event_data.get("tags", {}),
                    event_count=1,
                    first_seen=datetime.utcnow(),
                    last_seen=datetime.utcnow()
                )
                session.add(issue)
                session.flush()
            
            return issue.id
    
    def get_issues(
        self,
        limit: int = 50,
        offset: int = 0,
        status: Optional[str] = None,
        level: Optional[str] = None,
        source: Optional[str] = None
    ) -> List[Dict]:
        """Get issues with filtering"""
        with self.get_session() as session:
            query = session.query(ErrorIssue)
            
            if status:
                query = query.filter(ErrorIssue.status == status)
            if level:
                query = query.filter(ErrorIssue.level == level)
            if source:
                query = query.filter(ErrorIssue.source == source)
            
            issues = query.order_by(desc(ErrorIssue.last_seen)).offset(offset).limit(limit).all()
            return [issue.to_dict() for issue in issues]
    
    def get_issue(self, issue_id: int) -> Optional[Dict]:
        """Get a single issue by ID"""
        with self.get_session() as session:
            issue = session.query(ErrorIssue).filter_by(id=issue_id).first()
            return issue.to_dict() if issue else None
    
    def update_issue_status(self, issue_id: int, status: str) -> bool:
        """Update issue status (resolve, ignore, etc.)"""
        with self.get_session() as session:
            issue = session.query(ErrorIssue).filter_by(id=issue_id).first()
            if issue:
                issue.status = status
                if status == "resolved":
                    issue.resolved_at = datetime.utcnow()
                return True
            return False
    
    # ==================== EVENTS ====================
    
    def store_event(self, event_data: Dict, issue_id: Optional[int] = None) -> str:
        """Store an error event"""
        with self.get_session() as session:
            # Extract request data
            request = event_data.get("request", {}) or {}
            user = event_data.get("user", {}) or {}
            
            event = ErrorEvent(
                event_id=event_data["event_id"],
                issue_id=issue_id,
                timestamp=datetime.fromisoformat(event_data["timestamp"].replace('Z', '+00:00')) if event_data.get("timestamp") else datetime.utcnow(),
                level=event_data.get("level", "error"),
                message=event_data.get("message", "")[:5000],
                exception_type=event_data.get("exception_type"),
                exception_value=str(event_data.get("exception_value", ""))[:2000] if event_data.get("exception_value") else None,
                stacktrace=event_data.get("stacktrace"),
                breadcrumbs=event_data.get("breadcrumbs"),
                tags=event_data.get("tags", {}),
                extra=event_data.get("extra", {}),
                request_method=request.get("method"),
                request_url=request.get("url", "")[:500] if request.get("url") else None,
                request_data=request.get("data"),
                user_id=user.get("id"),
                user_data=user,
                trading_context=event_data.get("trading_context"),
                source=event_data.get("source", "backend"),
                filename=event_data.get("filename"),
                function=event_data.get("function"),
                module=event_data.get("module"),
                lineno=event_data.get("lineno"),
                environment=os.getenv("ENVIRONMENT", "development")
            )
            
            session.add(event)
            
            # Store breadcrumbs separately for efficient querying
            breadcrumbs = event_data.get("breadcrumbs", [])
            for bc in breadcrumbs[-50:]:  # Keep last 50 breadcrumbs
                breadcrumb = ErrorBreadcrumb(
                    event_id=event_data["event_id"],
                    timestamp=datetime.fromisoformat(bc["timestamp"].replace('Z', '+00:00')) if bc.get("timestamp") else datetime.utcnow(),
                    type=bc.get("type"),
                    category=bc.get("category"),
                    message=bc.get("message", "")[:500],
                    level=bc.get("level", "info"),
                    data=bc.get("data")
                )
                session.add(breadcrumb)
            
            return event_data["event_id"]
    
    def get_events(
        self,
        limit: int = 50,
        offset: int = 0,
        issue_id: Optional[int] = None,
        level: Optional[str] = None,
        source: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None
    ) -> List[Dict]:
        """Get events with filtering"""
        with self.get_session() as session:
            query = session.query(ErrorEvent)
            
            if issue_id:
                query = query.filter(ErrorEvent.issue_id == issue_id)
            if level:
                query = query.filter(ErrorEvent.level == level)
            if source:
                query = query.filter(ErrorEvent.source == source)
            if start_date:
                query = query.filter(ErrorEvent.timestamp >= start_date)
            if end_date:
                query = query.filter(ErrorEvent.timestamp <= end_date)
            
            events = query.order_by(desc(ErrorEvent.timestamp)).offset(offset).limit(limit).all()
            return [event.to_dict() for event in events]
    
    def get_event(self, event_id: str) -> Optional[Dict]:
        """Get a single event by ID"""
        with self.get_session() as session:
            event = session.query(ErrorEvent).filter_by(event_id=event_id).first()
            if event:
                result = event.to_dict()
                # Get breadcrumbs
                breadcrumbs = session.query(ErrorBreadcrumb).filter_by(event_id=event_id).order_by(ErrorBreadcrumb.timestamp).all()
                result["breadcrumbs"] = [bc.to_dict() for bc in breadcrumbs]
                return result
            return None
    
    # ==================== STATS ====================
    
    def get_stats(self) -> Dict:
        """Get error statistics"""
        with self.get_session() as session:
            now = datetime.utcnow()
            hour_ago = now - timedelta(hours=1)
            day_ago = now - timedelta(days=1)
            week_ago = now - timedelta(weeks=1)
            
            # Total counts
            total_issues = session.query(func.count(ErrorIssue.id)).scalar()
            total_events = session.query(func.count(ErrorEvent.id)).scalar()
            
            # Unresolved issues
            unresolved = session.query(func.count(ErrorIssue.id)).filter(
                ErrorIssue.status == "unresolved"
            ).scalar()
            
            # Events by time period
            events_1h = session.query(func.count(ErrorEvent.id)).filter(
                ErrorEvent.timestamp >= hour_ago
            ).scalar()
            
            events_24h = session.query(func.count(ErrorEvent.id)).filter(
                ErrorEvent.timestamp >= day_ago
            ).scalar()
            
            events_7d = session.query(func.count(ErrorEvent.id)).filter(
                ErrorEvent.timestamp >= week_ago
            ).scalar()
            
            # By level
            by_level = dict(
                session.query(ErrorEvent.level, func.count(ErrorEvent.id))
                .filter(ErrorEvent.timestamp >= day_ago)
                .group_by(ErrorEvent.level)
                .all()
            )
            
            # By source
            by_source = dict(
                session.query(ErrorEvent.source, func.count(ErrorEvent.id))
                .filter(ErrorEvent.timestamp >= day_ago)
                .group_by(ErrorEvent.source)
                .all()
            )
            
            # Top issues (most events in last 24h)
            top_issues = (
                session.query(ErrorIssue)
                .filter(ErrorIssue.last_seen >= day_ago)
                .order_by(desc(ErrorIssue.event_count))
                .limit(5)
                .all()
            )
            
            return {
                "total_issues": total_issues,
                "total_events": total_events,
                "unresolved_issues": unresolved,
                "events_last_hour": events_1h,
                "events_last_24h": events_24h,
                "events_last_7d": events_7d,
                "by_level": by_level,
                "by_source": by_source,
                "top_issues": [
                    {"id": i.id, "title": i.title[:100], "count": i.event_count, "level": i.level}
                    for i in top_issues
                ]
            }
    
    # ==================== CLEANUP ====================
    
    def cleanup_old_events(self, days: int = 30) -> int:
        """Delete events older than specified days"""
        with self.get_session() as session:
            cutoff = datetime.utcnow() - timedelta(days=days)
            
            # Delete old breadcrumbs first (foreign key)
            old_event_ids = session.query(ErrorEvent.event_id).filter(
                ErrorEvent.timestamp < cutoff
            ).subquery()
            
            deleted_breadcrumbs = session.query(ErrorBreadcrumb).filter(
                ErrorBreadcrumb.event_id.in_(old_event_ids)
            ).delete(synchronize_session=False)
            
            # Delete old events
            deleted_events = session.query(ErrorEvent).filter(
                ErrorEvent.timestamp < cutoff
            ).delete(synchronize_session=False)
            
            logger.info(f"Cleaned up {deleted_events} old events and {deleted_breadcrumbs} breadcrumbs")
            return deleted_events

    def clear_all(self) -> Dict[str, int]:
        """Clear all error tracking data from database"""
        with self.get_session() as session:
            # Count before deletion
            breadcrumb_count = session.query(ErrorBreadcrumb).count()
            event_count = session.query(ErrorEvent).count()
            issue_count = session.query(ErrorIssue).count()
            
            # Delete all (cascade will handle breadcrumbs)
            session.query(ErrorBreadcrumb).delete()
            session.query(ErrorEvent).delete()
            session.query(ErrorIssue).delete()
            
            logger.warning(f"🗑️ Cleared all error data: {issue_count} issues, {event_count} events, {breadcrumb_count} breadcrumbs")
            return {
                "issues": issue_count,
                "events": event_count,
                "breadcrumbs": breadcrumb_count
            }


# Global instance
error_tracker_db = ErrorTrackerDB()
