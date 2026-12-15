"""
Error Tracker API Routes - QuantAlgo's custom Sentry
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
import logging

from src.services.error_tracker import error_tracker, Severity

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/errors", tags=["Error Tracker"])


class FrontendError(BaseModel):
    """Frontend error report"""
    type: str
    message: str
    stack: Optional[str] = None
    url: Optional[str] = None
    user_agent: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None


class BreadcrumbInput(BaseModel):
    """Manual breadcrumb input"""
    message: str
    category: str = "manual"
    type: str = "info"
    data: Optional[Dict[str, Any]] = None


class TradingContext(BaseModel):
    """Trading context update"""
    symbol: Optional[str] = None
    position: Optional[str] = None
    order_id: Optional[str] = None
    strategy: Optional[str] = None
    extra: Optional[Dict[str, Any]] = None


# ==================== EVENTS ====================

@router.get("/events")
async def get_events(
    limit: int = Query(50, ge=1, le=500),
    level: Optional[str] = Query(None, description="Filter by level: debug, info, warning, error, critical"),
    source: Optional[str] = Query(None, description="Filter by source: backend, frontend"),
    use_db: bool = Query(True, description="Use database (True) or memory buffer (False)")
):
    """Get recent error events"""
    if use_db:
        try:
            from src.repositories.error_tracker_db import error_tracker_db
            events = error_tracker_db.get_events(limit=limit, level=level, source=source)
            return {
                "success": True,
                "events": events,
                "count": len(events),
                "source": "database"
            }
        except Exception as e:
            logger.warning(f"Database query failed, falling back to memory: {e}")
    
    # Fallback to memory buffer
    events = error_tracker.get_events(limit=limit, level=level)
    return {
        "success": True,
        "events": events,
        "count": len(events),
        "source": "memory"
    }


@router.get("/events/{event_id}")
async def get_event(event_id: str):
    """Get a specific event by ID"""
    # Try database first
    try:
        from src.repositories.error_tracker_db import error_tracker_db
        event = error_tracker_db.get_event(event_id)
        if event:
            return {"success": True, "event": event}
    except Exception as e:
        logger.warning(f"Database query failed: {e}")
    
    # Fallback to memory
    event = error_tracker.get_event(event_id)
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")
    return {"success": True, "event": event}


# ==================== ISSUES ====================

@router.get("/issues")
async def get_issues(
    limit: int = Query(50, ge=1, le=200),
    status: Optional[str] = Query(None, description="Filter by status: unresolved, resolved, ignored"),
    level: Optional[str] = Query(None),
    source: Optional[str] = Query(None)
):
    """Get grouped issues (deduplicated errors)"""
    try:
        from src.repositories.error_tracker_db import error_tracker_db
        issues = error_tracker_db.get_issues(limit=limit, status=status, level=level, source=source)
        return {
            "success": True,
            "issues": issues,
            "count": len(issues)
        }
    except Exception as e:
        logger.warning(f"Database query failed, using memory: {e}")
        issues = error_tracker.get_issues(limit=limit)
        return {
            "success": True,
            "issues": issues,
            "count": len(issues)
        }


@router.get("/issues/{issue_id}")
async def get_issue(issue_id: int):
    """Get a specific issue with its events"""
    try:
        from src.repositories.error_tracker_db import error_tracker_db
        issue = error_tracker_db.get_issue(issue_id)
        if not issue:
            raise HTTPException(status_code=404, detail="Issue not found")
        
        # Get recent events for this issue
        events = error_tracker_db.get_events(limit=10, issue_id=issue_id)
        issue["recent_events"] = events
        
        return {"success": True, "issue": issue}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/issues/{issue_id}/status")
async def update_issue_status(issue_id: int, status: str):
    """Update issue status (resolve, ignore, etc.)"""
    if status not in ["unresolved", "resolved", "ignored"]:
        raise HTTPException(status_code=400, detail="Invalid status")
    
    try:
        from src.repositories.error_tracker_db import error_tracker_db
        success = error_tracker_db.update_issue_status(issue_id, status)
        if not success:
            raise HTTPException(status_code=404, detail="Issue not found")
        return {"success": True, "status": status}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ==================== STATS ====================

@router.get("/stats")
async def get_stats():
    """Get error statistics"""
    try:
        from src.repositories.error_tracker_db import error_tracker_db
        stats = error_tracker_db.get_stats()
        return {"success": True, "stats": stats, "source": "database"}
    except Exception as e:
        logger.warning(f"Database stats failed: {e}")
        stats = error_tracker.get_stats()
        return {"success": True, "stats": stats, "source": "memory"}


# ==================== CAPTURE ====================

@router.post("/capture/frontend")
async def capture_frontend_error(error: FrontendError):
    """Capture a frontend error"""
    event_id = error_tracker.capture_frontend_error(
        error_type=error.type,
        message=error.message,
        stack=error.stack,
        url=error.url,
        user_agent=error.user_agent,
        extra=error.extra
    )
    return {
        "success": True,
        "event_id": event_id
    }


@router.post("/capture/message")
async def capture_message(
    message: str,
    level: str = "info",
    tags: Optional[Dict[str, str]] = None,
    extra: Optional[Dict[str, Any]] = None
):
    """Capture a message/log"""
    severity = getattr(Severity, level.upper(), Severity.INFO)
    event_id = error_tracker.capture_message(
        message=message,
        level=severity,
        tags=tags,
        extra=extra
    )
    return {
        "success": True,
        "event_id": event_id
    }


# ==================== BREADCRUMBS ====================

@router.post("/breadcrumb")
async def add_breadcrumb(breadcrumb: BreadcrumbInput):
    """Add a manual breadcrumb"""
    error_tracker.add_breadcrumb(
        message=breadcrumb.message,
        category=breadcrumb.category,
        data=breadcrumb.data
    )
    return {"success": True}


@router.get("/breadcrumbs")
async def get_breadcrumbs():
    """Get current breadcrumbs"""
    breadcrumbs = error_tracker.get_breadcrumbs()
    return {
        "success": True,
        "breadcrumbs": [b.to_dict() for b in breadcrumbs]
    }


# ==================== CONTEXT ====================

@router.post("/context/trading")
async def set_trading_context(context: TradingContext):
    """Set current trading context"""
    error_tracker.set_trading_context(
        symbol=context.symbol,
        position=context.position,
        order_id=context.order_id,
        strategy=context.strategy,
        **(context.extra or {})
    )
    return {"success": True}


@router.delete("/context/trading")
async def clear_trading_context():
    """Clear trading context"""
    error_tracker.clear_trading_context()
    return {"success": True}


# ==================== MANAGEMENT ====================

@router.delete("/clear")
async def clear_all():
    """Clear all events and issues"""
    error_tracker.clear()
    return {"success": True, "message": "All events cleared"}



# ==================== ALERTS ====================

@router.post("/alerts/test")
async def test_alert():
    """Send a test alert to Telegram + Email"""
    try:
        from src.services.error_alerter import error_alerter
        
        if not (error_alerter.telegram_enabled or error_alerter.email_enabled):
            return {
                "success": False,
                "message": "No alert channels configured (Telegram and/or GMAIL_USER/GMAIL_PASS)"
            }
        
        test_event = {
            "event_id": "test-" + datetime.now().strftime("%H%M%S"),
            "timestamp": datetime.now().isoformat(),
            "level": "error",
            "message": "This is a test alert from QuantAlgo Error Tracker (Telegram + Email)",
            "exception_type": "TestError",
            "source": "backend",
            "module": "error_tracker",
            "function": "test_alert",
            "lineno": 0,
            "fingerprint": "test-alert-" + datetime.now().strftime("%H%M%S"),
        }
        
        success = error_alerter._send_single_alert(test_event, immediate=True)
        channels = []
        if error_alerter.telegram_enabled:
            channels.append("Telegram")
        if error_alerter.email_enabled:
            channels.append("Email")
        
        return {
            "success": success,
            "channels": channels,
            "message": (
                f"Test alert sent via {' + '.join(channels)}!"
                if success
                else "Failed to send alert - check backend logs"
            ),
        }
        
    except Exception as e:
        logger.error(f"Test alert error: {e}")
        return {
            "success": False,
            "message": f"Error: {str(e)}"
        }


@router.post("/alerts/summary")
async def send_summary():
    """Send daily summary to Telegram"""
    try:
        from src.services.error_alerter import error_alerter
        
        if not error_alerter.telegram_enabled:
            return {
                "success": False,
                "message": "Telegram not configured (check TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)"
            }
        
        success = error_alerter.send_daily_summary()
        
        return {
            "success": success,
            "message": "Summary sent to Telegram!" if success else "Failed to send summary - check backend logs"
        }
        
    except Exception as e:
        logger.error(f"Summary endpoint error: {e}")
        return {
            "success": False,
            "message": f"Error: {str(e)}"
        }


@router.get("/alerts/config")
async def get_alert_config():
    """Get current alert configuration"""
    try:
        from src.services.error_alerter import error_alerter
        
        return {
            "success": True,
            "config": error_alerter.get_config(),
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
