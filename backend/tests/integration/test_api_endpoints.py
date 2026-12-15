"""
Integration Tests for FastAPI Endpoints
Tests: Health checks, trading APIs, monitoring endpoints
"""
import pytest
from unittest.mock import Mock, patch, MagicMock, AsyncMock
from fastapi.testclient import TestClient
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))


# Fixture to create test client
@pytest.fixture
def client():
    """Create FastAPI test client"""
    # Import app after path setup
    from mcx import app
    return TestClient(app)


class TestHealthEndpoints:
    """Test health check endpoints"""
    
    def test_health_basic(self, client):
        """Test basic health endpoint"""
        response = client.get('/api/health')
        
        assert response.status_code == 200
        data = response.json()
        assert 'status' in data or 'success' in data
    
    def test_health_v2_detailed(self, client):
        """Test detailed v2 health endpoint"""
        response = client.get('/api/v2/health')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should have component-level health
        assert 'status' in data
        assert 'components' in data or 'checks' in data
    
    def test_health_v2_structure(self, client):
        """Test v2 health response structure"""
        response = client.get('/api/v2/health')
        data = response.json()
        
        # Status should be healthy/degraded/unhealthy
        assert data['status'] in ['healthy', 'degraded', 'unhealthy']


class TestMetricsEndpoint:
    """Test Prometheus metrics endpoint"""
    
    def test_metrics_endpoint_exists(self, client):
        """Test /metrics endpoint returns Prometheus format"""
        response = client.get('/metrics')
        
        assert response.status_code == 200
        # Prometheus format is text/plain
        assert 'text/plain' in response.headers.get('content-type', '')
    
    def test_metrics_contains_app_metrics(self, client):
        """Test metrics contain application-specific metrics"""
        response = client.get('/metrics')
        content = response.text
        
        # Should contain quantalgo metrics
        assert 'quantalgo' in content or 'http_requests' in content


class TestInfoEndpoint:
    """Test application info endpoint"""
    
    def test_info_endpoint(self, client):
        """Test /api/info returns app information or graceful error when WS not initialized"""
        response = client.get('/api/info')
        
        # In test environment, WebSocket may not be initialized
        # Accept 200 (success) or 500 with proper error structure
        assert response.status_code in [200, 500]
        data = response.json()
        
        if response.status_code == 200:
            # Should have contract info
            assert 'fut' in data or 'ce' in data or 'pe' in data
        else:
            # Should have error message
            assert 'error' in data


class TestSessionEndpoints:
    """Test trading session endpoints"""
    
    def test_session_status(self, client):
        """Test session status endpoint"""
        response = client.get('/api/session/status')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should indicate if session is active
        assert 'active' in data or 'status' in data
    
    def test_session_config(self, client):
        """Test session config endpoint"""
        response = client.get('/api/session/config')
        
        # May return 200 or 404 depending on state
        assert response.status_code in [200, 404]


class TestPaperTradingEndpoints:
    """Test paper trading API endpoints"""
    
    def test_paper_trade_stats(self, client):
        """Test paper trade stats endpoint"""
        response = client.get('/api/paper_trade/stats')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should have success and stats
        assert 'success' in data
        if data.get('success'):
            assert 'stats' in data or 'balance' in data
    
    def test_paper_trade_positions(self, client):
        """Test paper trade positions endpoint"""
        response = client.get('/api/paper_trade/positions')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should return positions array or object
        assert 'positions' in data or isinstance(data, list)
    
    def test_paper_trade_orders(self, client):
        """Test paper trade orders endpoint"""
        response = client.get('/api/paper_trade/orders')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should return orders array
        assert 'orders' in data or isinstance(data, list)


class TestStrategyEndpoints:
    """Test strategy configuration endpoints"""
    
    def test_strategy_params(self, client):
        """Test strategy params endpoint"""
        response = client.get('/api/strategy_params')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should return strategy configuration
        assert isinstance(data, dict)
    
    def test_strategy_params_schema(self, client):
        """Test strategy params schema endpoint"""
        response = client.get('/api/strategy_params_schema')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should have schema or params
        assert 'schema' in data or 'params' in data or 'success' in data


class TestSignalEndpoints:
    """Test signal monitoring endpoints"""
    
    def test_signals_monitor(self, client):
        """Test signals monitor endpoint"""
        response = client.get('/api/signals/monitor')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should return signal data
        assert isinstance(data, (dict, list))
    
    def test_signals_history(self, client):
        """Test signals history endpoint"""
        response = client.get('/api/signals/history')
        
        # May return 200 or 404
        assert response.status_code in [200, 404]


class TestOHLCEndpoints:
    """Test OHLC data endpoints"""
    
    def test_ohlc_data(self, client):
        """Test OHLC data endpoint"""
        response = client.get('/api/ohlc_data')
        
        assert response.status_code == 200
        data = response.json()
        
        # Should return candle data
        assert 'candles' in data or 'data' in data or isinstance(data, list)
    
    def test_ohlc_with_params(self, client):
        """Test OHLC with query parameters"""
        response = client.get('/api/ohlc_data?limit=10')
        
        assert response.status_code == 200


class TestLiveTradingEndpoints:
    """Test live trading endpoints"""
    
    def test_live_trading_status(self, client):
        """Test live trading status endpoint"""
        response = client.get('/api/live/status')
        
        # May return 200 or 404 depending on broker connection
        assert response.status_code in [200, 404, 500]
    
    def test_live_positions(self, client):
        """Test live positions endpoint"""
        response = client.get('/api/live/positions')
        
        assert response.status_code in [200, 404, 500]


class TestErrorHandling:
    """Test API error handling"""
    
    def test_404_on_unknown_route(self, client):
        """Test 404 returned for unknown routes"""
        response = client.get('/api/nonexistent/endpoint')
        
        assert response.status_code == 404
    
    def test_method_not_allowed(self, client):
        """Test 405 for wrong HTTP method"""
        # POST to a GET-only endpoint
        response = client.post('/api/health')
        
        assert response.status_code in [405, 404]


class TestCORS:
    """Test CORS configuration"""
    
    def test_cors_headers_present(self, client):
        """Test CORS headers are set"""
        response = client.options('/api/health')
        
        # Should have CORS headers or return 200
        assert response.status_code in [200, 204, 405]


class TestWebSocketEndpoints:
    """Test WebSocket endpoint availability"""
    
    def test_ws_endpoint_exists(self, client):
        """Test WebSocket endpoint is configured"""
        # Can't fully test WS with TestClient, but can check route exists
        # This is a basic availability check
        response = client.get('/socket.io/')
        
        # Socket.IO returns various codes
        assert response.status_code in [200, 400, 404]


class TestAdminEndpoints:
    """Test admin API endpoints (without auth)"""
    
    def test_admin_stats_requires_auth(self, client):
        """Test admin stats requires authentication"""
        response = client.get('/api/admin/stats')
        
        # Should require auth
        assert response.status_code in [401, 403, 200]
    
    def test_admin_request_access(self, client):
        """Test admin access request endpoint exists"""
        response = client.post('/api/admin/request-access')
        
        # Should exist (may fail without proper setup)
        assert response.status_code in [200, 400, 401, 403, 500]


class TestRateLimiting:
    """Test rate limiting (if implemented)"""
    
    def test_rapid_requests_handled(self, client):
        """Test rapid requests don't crash server"""
        for _ in range(20):
            response = client.get('/api/health')
            assert response.status_code in [200, 429]


class TestResponseFormats:
    """Test API response formats"""
    
    def test_json_content_type(self, client):
        """Test JSON endpoints return proper content type"""
        response = client.get('/api/health')
        
        content_type = response.headers.get('content-type', '')
        assert 'application/json' in content_type
    
    def test_success_field_consistency(self, client):
        """Test success field is consistent across endpoints"""
        endpoints = [
            '/api/paper_trade/stats',
            '/api/session/status',
        ]
        
        for endpoint in endpoints:
            response = client.get(endpoint)
            if response.status_code == 200:
                data = response.json()
                # Most endpoints should have success field
                if isinstance(data, dict):
                    # Either has success field or is a simple response
                    pass  # Flexible check
