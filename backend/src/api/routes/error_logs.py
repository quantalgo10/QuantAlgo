"""
Error Log API Routes - Admin endpoints for viewing application errors
"""
import logging
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from typing import Optional

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/admin", tags=["Admin - Error Logs"])


def _get_redis():
    """Get Redis client from app context"""
    try:
        from mcx import app
        return getattr(app, 'redis_client', None)
    except:
        return None


@router.get('/error-logs')
async def get_error_logs(
    limit: int = Query(100, ge=1, le=1000, description="Maximum number of errors to return"),
    level: Optional[str] = Query(None, description="Filter by level: ERROR or CRITICAL"),
    module: Optional[str] = Query(None, description="Filter by module name"),
    group_similar: bool = Query(True, description="Group similar errors by fingerprint"),
):
    """
    Get recent application error logs
    
    **Features:**
    - View last 100-1000 errors (configurable)
    - Filter by log level (ERROR, CRITICAL)
    - Filter by module name
    - Group similar errors to reduce noise
    - Includes stack traces for debugging
    - Shows occurrence count for grouped errors
    
    **Use Case:** Admin dashboard error viewer
    """
    try:
        from src.core.error_log_handler import get_error_logs
        
        redis_client = _get_redis()
        if not redis_client:
            return JSONResponse(
                content={
                    'success': False,
                    'message': 'Redis not available - error logs cannot be retrieved'
                },
                status_code=503
            )
        
        errors = get_error_logs(
            redis_client,
            limit=limit,
            level_filter=level,
            module_filter=module,
            group_similar=group_similar
        )
        
        return JSONResponse(content={
            'success': True,
            'count': len(errors),
            'errors': errors,
            'grouped': group_similar,
            'filters': {
                'level': level,
                'module': module,
                'limit': limit
            }
        })
        
    except Exception as e:
        logger.error(f"Failed to retrieve error logs: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.delete('/error-logs')
async def clear_error_logs():
    """
    Clear all stored error logs
    
    **Warning:** This action cannot be undone
    """
    try:
        from src.core.error_log_handler import clear_error_logs
        
        redis_client = _get_redis()
        if not redis_client:
            return JSONResponse(
                content={
                    'success': False,
                    'message': 'Redis not available'
                },
                status_code=503
            )
        
        success = clear_error_logs(redis_client)
        
        if success:
            return JSONResponse(content={
                'success': True,
                'message': 'Error logs cleared successfully'
            })
        else:
            return JSONResponse(
                content={'success': False, 'message': 'Failed to clear logs'},
                status_code=500
            )
        
    except Exception as e:
        logger.error(f"Failed to clear error logs: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/error-logs/stats')
async def get_error_stats():
    """
    Get error log statistics
    
    **Returns:**
    - Total errors stored
    - Breakdown by level (ERROR vs CRITICAL)
    - Most common error modules
    - Recent error rate
    """
    try:
        from src.core.error_log_handler import get_error_logs
        from collections import Counter
        from datetime import datetime, timedelta
        
        redis_client = _get_redis()
        if not redis_client:
            return JSONResponse(
                content={'success': False, 'message': 'Redis not available'},
                status_code=503
            )
        
        # Get all errors
        errors = get_error_logs(redis_client, limit=1000)
        
        if not errors:
            return JSONResponse(content={
                'success': True,
                'stats': {
                    'total': 0,
                    'by_level': {},
                    'by_module': {},
                    'recent_1h': 0,
                    'recent_24h': 0
                }
            })
        
        # Calculate stats
        now = datetime.now()
        one_hour_ago = now - timedelta(hours=1)
        one_day_ago = now - timedelta(days=1)
        
        level_counts = Counter(e['level'] for e in errors)
        module_counts = Counter(e['module'] for e in errors)
        
        recent_1h = sum(
            1 for e in errors
            if datetime.fromisoformat(e['timestamp']) > one_hour_ago
        )
        recent_24h = sum(
            1 for e in errors
            if datetime.fromisoformat(e['timestamp']) > one_day_ago
        )
        
        return JSONResponse(content={
            'success': True,
            'stats': {
                'total': len(errors),
                'by_level': dict(level_counts),
                'by_module': dict(module_counts.most_common(10)),
                'recent_1h': recent_1h,
                'recent_24h': recent_24h
            }
        })
        
    except Exception as e:
        logger.error(f"Failed to get error stats: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )
