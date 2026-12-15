# Observability Integration Guide

This guide shows how to integrate structured logging, Prometheus metrics, and health checks into the QuantAlgo trading system.

## Quick Start

Add this near the top of `mcx.py` after the FastAPI app is created:

```python
from src.core.observability import setup_observability

# After: app = FastAPI(...)
setup_observability(app, service_name="quantalgo", version="9.0.0")
```

That's it! This enables:
- ✅ Structured JSON logging (in production)
- ✅ Prometheus metrics at `/metrics`
- ✅ Health checks at `/api/v2/health`
- ✅ Request logging with correlation IDs

## Endpoints Added

| Endpoint | Description |
|----------|-------------|
| `GET /metrics` | Prometheus metrics (scrape target) |
| `GET /api/v2/health` | Detailed health check |
| `GET /api/v2/health/live` | Kubernetes liveness probe |
| `GET /api/v2/health/ready` | Kubernetes readiness probe |
| `GET /api/v2/status` | Quick status summary |

## Recording Trade Metrics

```python
from src.core.observability import record_trade_metrics

# After a trade is executed
record_trade_metrics(
    side="BUY",
    symbol="CRUDEOIL25JAN5400CE",
    pnl=1500.0,
    mode="paper",  # or "live"
    status="executed"
)
```

## Recording Signal Metrics

```python
from src.core.observability import record_signal_metrics

# When a signal is generated
record_signal_metrics(
    option_type="CE",
    score=0.85,
    status="generated",
    reason="EMA crossover + volume surge"
)
```

## Using Correlation IDs

Correlation IDs are automatically added to all requests. To use them in your code:

```python
from src.core.structured_logging import CorrelationContext, get_correlation_id

# In a background task or WebSocket handler
with CorrelationContext(correlation_id="trade-123") as ctx:
    logger.info("Processing trade")  # Will include correlation_id
    # ... do work ...
```

## Tracking Operation Performance

```python
from src.core.observability import track_operation, track_async_operation

@track_operation("calculate_greeks")
def calculate_greeks(option_data):
    # ... calculation ...
    return greeks

@track_async_operation("fetch_option_chain")
async def fetch_option_chain():
    # ... async fetch ...
    return chain
```

## Prometheus Configuration

Add to your `prometheus.yml`:

```yaml
scrape_configs:
  - job_name: 'quantalgo'
    scrape_interval: 15s
    static_configs:
      - targets: ['localhost:8000']
    metrics_path: '/metrics'
```

## Available Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `quantalgo_trades_total` | Counter | Total trades by side/symbol/mode/status |
| `quantalgo_signals_total` | Counter | Total signals by option_type/status |
| `quantalgo_daily_pnl_rupees` | Gauge | Daily P&L |
| `quantalgo_tick_rate_per_second` | Gauge | Market data tick rate |
| `quantalgo_http_requests_total` | Counter | API requests |
| `quantalgo_http_request_duration_seconds` | Histogram | Request latency |
| `quantalgo_component_status` | Gauge | Component health (1/0) |
| `quantalgo_memory_usage_bytes` | Gauge | Memory consumption |
| `quantalgo_cpu_percent` | Gauge | CPU utilization |

## Grafana Dashboard

Import the metrics into Grafana for visualization:

1. Add Prometheus as a data source
2. Create panels for:
   - Trade volume over time
   - P&L trends
   - Signal generation rate
   - System health status
   - API latency percentiles

## Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `LOG_LEVEL` | `INFO` | Logging level |
| `ENVIRONMENT` | `development` | `production` enables JSON logs |
| `APP_VERSION` | `9.0.0` | Version shown in metrics |

## Health Check Components

The health check system monitors:

- **postgresql**: Instrument database
- **redis**: Tick buffer and caching
- **questdb**: Time-series data
- **broker_api**: Angel One connectivity
- **websocket**: Market data feed
- **system_resources**: CPU/memory/disk
- **trading_engine**: Trading system status

## Kubernetes Integration

```yaml
# deployment.yaml
spec:
  containers:
    - name: quantalgo
      livenessProbe:
        httpGet:
          path: /api/v2/health/live
          port: 8000
        initialDelaySeconds: 10
        periodSeconds: 10
      readinessProbe:
        httpGet:
          path: /api/v2/health/ready
          port: 8000
        initialDelaySeconds: 5
        periodSeconds: 5
```
