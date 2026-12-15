"""
Tests for the observability stack (logging, metrics, health checks).

Run with: pytest tests/test_observability.py -v
"""

import pytest
import asyncio
from unittest.mock import MagicMock, patch
import os


class TestStructuredLogging:
    """Tests for structured logging module."""
    
    def test_correlation_context(self):
        """Test correlation ID context management."""
        from src.core.structured_logging import CorrelationContext, get_correlation_id
        
        # Outside context, should generate new ID
        id1 = get_correlation_id()
        assert len(id1) == 8
        
        # Inside context, should use provided ID
        with CorrelationContext(correlation_id="test1234") as ctx:
            assert ctx.correlation_id == "test1234"
    
    def test_generate_correlation_id(self):
        """Test correlation ID generation."""
        from src.core.structured_logging import generate_correlation_id
        
        id1 = generate_correlation_id()
        id2 = generate_correlation_id()
        
        assert len(id1) == 8
        assert len(id2) == 8
        assert id1 != id2  # Should be unique
    
    def test_structured_formatter(self):
        """Test JSON log formatting."""
        import json
        import logging
        from src.core.structured_logging import StructuredFormatter
        
        formatter = StructuredFormatter(service_name="test")
        
        record = logging.LogRecord(
            name="test.logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Test message",
            args=(),
            exc_info=None
        )
        
        output = formatter.format(record)
        parsed = json.loads(output)
        
        assert parsed["service"] == "test"
        assert parsed["level"] == "INFO"
        assert parsed["message"] == "Test message"
        assert "timestamp" in parsed
        assert "correlation_id" in parsed
    
    def test_setup_structured_logging(self):
        """Test logging setup."""
        from src.core.structured_logging import setup_structured_logging
        
        logger = setup_structured_logging(
            service_name="test",
            log_level="DEBUG",
            json_format=False
        )
        
        assert logger is not None


class TestMetrics:
    """Tests for Prometheus metrics module."""
    
    def test_metrics_singleton(self):
        """Test metrics singleton pattern."""
        from src.core.metrics import TradingMetrics, get_metrics
        
        m1 = get_metrics()
        m2 = get_metrics()
        
        assert m1 is m2  # Same instance
    
    def test_record_trade(self):
        """Test trade recording."""
        from src.core.metrics import get_metrics
        
        metrics = get_metrics()
        
        # Should not raise
        metrics.record_trade(
            side="BUY",
            symbol="CRUDEOIL",
            pnl=100.0,
            mode="paper",
            status="executed"
        )
    
    def test_record_signal(self):
        """Test signal recording."""
        from src.core.metrics import get_metrics
        
        metrics = get_metrics()
        
        # Should not raise
        metrics.record_signal(
            option_type="CE",
            score=0.85,
            status="generated"
        )
    
    def test_generate_metrics_response(self):
        """Test Prometheus metrics generation."""
        from src.core.metrics import generate_metrics_response, PROMETHEUS_AVAILABLE
        
        content, content_type = generate_metrics_response()
        
        assert content is not None
        if PROMETHEUS_AVAILABLE:
            assert "quantalgo" in content.decode() if isinstance(content, bytes) else content


class TestHealthCheck:
    """Tests for health check module."""
    
    def test_health_checker_singleton(self):
        """Test health checker singleton pattern."""
        from src.core.health_check import HealthChecker, get_health_checker
        
        h1 = get_health_checker()
        h2 = get_health_checker()
        
        assert h1 is h2  # Same instance
    
    def test_health_status_enum(self):
        """Test health status values."""
        from src.core.health_check import HealthStatus
        
        assert HealthStatus.HEALTHY.value == "healthy"
        assert HealthStatus.DEGRADED.value == "degraded"
        assert HealthStatus.UNHEALTHY.value == "unhealthy"
    
    def test_component_health_to_dict(self):
        """Test component health serialization."""
        from src.core.health_check import ComponentHealth, HealthStatus
        
        comp = ComponentHealth(
            name="test",
            status=HealthStatus.HEALTHY,
            message="OK",
            latency_ms=5.0
        )
        
        d = comp.to_dict()
        
        assert d["name"] == "test"
        assert d["status"] == "healthy"
        assert d["message"] == "OK"
        assert d["latency_ms"] == 5.0
    
    @pytest.mark.asyncio
    async def test_check_all(self):
        """Test running all health checks."""
        from src.core.health_check import get_health_checker
        
        checker = get_health_checker()
        health = await checker.check_all(use_cache=False)
        
        assert health is not None
        assert health.status is not None
        assert health.version is not None
        assert health.uptime_seconds >= 0


class TestObservability:
    """Tests for observability integration module."""
    
    def test_record_trade_metrics(self):
        """Test trade metrics recording helper."""
        from src.core.observability import record_trade_metrics
        
        # Should not raise
        record_trade_metrics(
            side="BUY",
            symbol="CRUDEOIL",
            pnl=100.0,
            mode="paper"
        )
    
    def test_record_signal_metrics(self):
        """Test signal metrics recording helper."""
        from src.core.observability import record_signal_metrics
        
        # Should not raise
        record_signal_metrics(
            option_type="CE",
            score=0.85,
            status="generated"
        )
    
    def test_track_operation_decorator(self):
        """Test operation tracking decorator."""
        from src.core.observability import track_operation
        
        @track_operation("test_op")
        def my_function():
            return 42
        
        result = my_function()
        assert result == 42
    
    @pytest.mark.asyncio
    async def test_track_async_operation_decorator(self):
        """Test async operation tracking decorator."""
        from src.core.observability import track_async_operation
        
        @track_async_operation("test_async_op")
        async def my_async_function():
            return 42
        
        result = await my_async_function()
        assert result == 42


class TestMiddleware:
    """Tests for request middleware."""
    
    def test_normalize_endpoint(self):
        """Test endpoint normalization for metrics."""
        from src.core.middleware import RequestLoggingMiddleware
        
        middleware = RequestLoggingMiddleware(app=MagicMock())
        
        # Test numeric ID replacement
        assert middleware._normalize_endpoint("/api/orders/12345") == "/api/orders/{id}"
        
        # Test option type replacement
        assert middleware._normalize_endpoint("/api/signals/CE") == "/api/signals/{option_type}"
        
        # Test normal path
        assert middleware._normalize_endpoint("/api/health") == "/api/health"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
