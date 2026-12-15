"""
Operations Dashboard API Routes - System health, trading metrics, and analytics
"""
import logging
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from typing import Optional

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/ops", tags=["Operations Dashboard"])


def _get_redis():
    """Get Redis client from app context"""
    try:
        from mcx import app
        return getattr(app, 'redis_client', None)
    except:
        return None


def _get_db():
    """Get database session from app context"""
    try:
        from mcx import app
        return getattr(app, 'db', None)
    except:
        return None


@router.get('/system-health')
async def get_system_health():
    """
    Get overall system health metrics
    
    **Returns:**
    - Order success rate
    - WebSocket uptime
    - Redis/DB latency
    - API response times
    - Broker status
    - Recent error counts
    
    **Use Case:** System Health panel in Ops Dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        
        redis_client = _get_redis()
        db_session = _get_db()
        
        metrics = OpsMetrics(db_session=db_session, redis_client=redis_client)
        health = metrics.get_system_health()
        
        return JSONResponse(content={
            'success': True,
            'data': health
        })
        
    except Exception as e:
        logger.error(f"Failed to get system health: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/trading-metrics')
async def get_trading_metrics():
    """
    Get current trading operations metrics
    
    **Returns:**
    - Active positions/strategies
    - Capital and margin usage
    - Today's P&L
    - Order statistics
    - Execution performance
    
    **Use Case:** Trading Metrics panel in Ops Dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        
        redis_client = _get_redis()
        db_session = _get_db()
        
        metrics = OpsMetrics(db_session=db_session, redis_client=redis_client)
        trading_metrics = metrics.get_trading_metrics()
        
        return JSONResponse(content={
            'success': True,
            'data': trading_metrics
        })
        
    except Exception as e:
        logger.error(f"Failed to get trading metrics: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/performance-metrics')
async def get_performance_metrics():
    """
    Get system performance metrics (CPU, Memory, Disk, Network)
    
    **Returns:**
    - CPU usage percentage
    - Memory usage (used/total)
    - Disk usage
    - Network I/O stats
    
    **Use Case:** Performance panel in Ops Dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        
        metrics = OpsMetrics()
        performance = metrics.get_performance_metrics()
        
        return JSONResponse(content={
            'success': True,
            'data': performance
        })
        
    except Exception as e:
        logger.error(f"Failed to get performance metrics: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/error-trends')
async def get_error_trends(
    hours: int = Query(24, ge=1, le=168, description="Hours to look back (max 7 days)")
):
    """
    Get hourly error counts for time series visualization
    
    **Parameters:**
    - hours: Number of hours to look back (1-168)
    
    **Returns:**
    Array of hourly data points:
    - hour: Timestamp
    - error_count: Number of ERROR level logs
    - critical_count: Number of CRITICAL level logs
    - total_count: Total errors
    
    **Use Case:** Error Rate Trend Chart in Ops Dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        
        redis_client = _get_redis()
        metrics = OpsMetrics(redis_client=redis_client)
        trends = metrics.get_error_trends(hours=hours)
        
        return JSONResponse(content={
            'success': True,
            'hours': hours,
            'data_points': len(trends),
            'data': trends
        })
        
    except Exception as e:
        logger.error(f"Failed to get error trends: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/top-error-sources')
async def get_top_error_sources(
    limit: int = Query(10, ge=1, le=50, description="Number of top sources to return")
):
    """
    Get modules/functions with most errors
    
    **Returns:**
    Array of error sources sorted by count:
    - module: Module name
    - function: Function name
    - error_count: Total errors
    - critical_count: Critical errors
    - last_occurrence: Most recent timestamp
    - sample_message: Example error message
    
    **Use Case:** Top Issues panel in Ops Dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        
        redis_client = _get_redis()
        metrics = OpsMetrics(redis_client=redis_client)
        sources = metrics.get_top_error_sources(limit=limit)
        
        return JSONResponse(content={
            'success': True,
            'count': len(sources),
            'data': sources
        })
        
    except Exception as e:
        logger.error(f"Failed to get top error sources: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/analytics')
async def get_analytics():
    """
    Get advanced analytics (patterns, anomalies, correlations)
    
    **Returns:**
    - patterns: Recurring error patterns detected
    - anomalies: Unusual error rates (spikes/drops)
    - correlations: Errors correlated with market conditions
    **Use Case:** Insights panel in Ops Dashboard
    """
    try:
        from src.analytics.error_analytics import ErrorAnalytics
        
        redis_client = _get_redis()
        analytics = ErrorAnalytics(redis_client=redis_client)
        summary = analytics.get_analytics_summary()
        
        return JSONResponse(content={
            'success': True,
            'data': summary
        })
        
    except Exception as e:
        logger.error(f"Failed to get analytics: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/patterns')
async def get_patterns(
    lookback_hours: int = Query(24, ge=1, le=168, description="Hours to analyze")
):
    """
    Get detected error patterns
    
    **Returns:**
    Array of patterns:
    - pattern_name: Error description
    - frequency: When it occurs (e.g., "Market open")
    - occurrence_count: Number of times seen
    - affected_modules: Modules involved
    - suggested_fix: Recommended action
    
    **Use Case:** Pattern detection insights
    """
    try:
        from src.analytics.error_analytics import ErrorAnalytics
        
        redis_client = _get_redis()
        analytics = ErrorAnalytics(redis_client=redis_client)
        patterns = analytics.detect_patterns(lookback_hours=lookback_hours)
        
        return JSONResponse(content={
            'success': True,
            'lookback_hours': lookback_hours,
            'patterns_found': len(patterns),
            'data': patterns
        })
        
    except Exception as e:
        logger.error(f"Failed to get patterns: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/anomalies')
async def get_anomalies(
    sensitivity: float = Query(3.0, ge=1.0, le=5.0, description="Sensitivity (std deviations)")
):
    """
    Get detected anomalies in error rates
    
    **Returns:**
    Array of anomalies:
    - anomaly_type: 'error_spike' or 'error_drop'
    - severity: 'high' or 'medium'
    - description: Human-readable description
    - normal_rate: Expected error rate
    - current_rate: Actual error rate
    - affected_modules: Modules involved
    
    **Use Case:** Anomaly alerts
    """
    try:
        from src.analytics.error_analytics import ErrorAnalytics
        
        redis_client = _get_redis()
        analytics = ErrorAnalytics(redis_client=redis_client)
        anomalies = analytics.detect_anomalies(sensitivity=sensitivity)
        
        return JSONResponse(content={
            'success': True,
            'sensitivity': sensitivity,
            'anomalies_found': len(anomalies),
            'data': anomalies
        })
        
    except Exception as e:
        logger.error(f"Failed to get anomalies: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )


@router.get('/correlations')
async def get_correlations():
    """
    Get correlations between errors and trading conditions
    
    **Returns:**
    Array of correlations:
    - error_type: Type of error
    - correlated_with: Market condition (e.g., "High VIX")
    - correlation_strength: 0-1 value
    - confidence: 'high', 'medium', 'low'
    - recommendation: Suggested action
    
    **Use Case:** Understanding error causes
    """
    try:
        from src.analytics.error_analytics import ErrorAnalytics
        
        redis_client = _get_redis()
        analytics = ErrorAnalytics(redis_client=redis_client)
        correlations = analytics.find_correlations()
        
        return JSONResponse(content={
            'success': True,
            'correlations_found': len(correlations),
            'data': correlations
        })
        
    except Exception as e:
        logger.error(f"Failed to get correlations: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )



@router.get('/dashboard')
async def get_dashboard_data():
    """
    Get all data needed for Ops Dashboard in one call
    
    **Returns:**
    Complete dashboard data:
    - system_health
    - trading_metrics
    - performance_metrics
    - error_trends (24h)
    - top_error_sources
    - analytics_summary
    
    **Use Case:** Single API call for full dashboard
    """
    try:
        from src.analytics.ops_metrics import OpsMetrics
        from src.analytics.error_analytics import ErrorAnalytics
        
        redis_client = _get_redis()
        db_session = _get_db()
        
        ops_metrics = OpsMetrics(db_session=db_session, redis_client=redis_client)
        error_analytics = ErrorAnalytics(redis_client=redis_client)
        
        dashboard_data = {
            'timestamp': ops_metrics.get_system_health().get('timestamp'),
            'system_health': ops_metrics.get_system_health(),
            'trading_metrics': ops_metrics.get_trading_metrics(),
            'performance_metrics': ops_metrics.get_performance_metrics(),
            'error_trends': ops_metrics.get_error_trends(hours=24),
            'top_error_sources': ops_metrics.get_top_error_sources(limit=10),
            'analytics': error_analytics.get_analytics_summary()
        }
        
        return JSONResponse(content={
            'success': True,
            'data': dashboard_data
        })
        
    except Exception as e:
        logger.error(f"Failed to get dashboard data: {e}", exc_info=True)
        return JSONResponse(
            content={'success': False, 'error': str(e)},
            status_code=500
        )
