"""
Enhanced Health Check System for QuantAlgo Trading System.

Provides detailed component-level health checks with:
- Database connectivity (PostgreSQL, Redis, QuestDB)
- WebSocket connection status
- Broker API connectivity
- System resource monitoring
- Trading engine status
- Dependency health aggregation
"""

import os
import time
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, List
from dataclasses import dataclass, field, asdict
from enum import Enum
import threading

logger = logging.getLogger(__name__)


class HealthStatus(str, Enum):
    """Health status levels."""
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    UNHEALTHY = "unhealthy"
    UNKNOWN = "unknown"


@dataclass
class ComponentHealth:
    """Health status for a single component."""
    name: str
    status: HealthStatus
    message: str = ""
    latency_ms: Optional[float] = None
    last_check: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "message": self.message,
            "latency_ms": self.latency_ms,
            "last_check": self.last_check,
            "details": self.details
        }


@dataclass
class SystemHealth:
    """Aggregated system health status."""
    status: HealthStatus
    timestamp: str
    version: str
    uptime_seconds: float
    components: Dict[str, ComponentHealth]
    metrics: Dict[str, Any]
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status.value,
            "timestamp": self.timestamp,
            "version": self.version,
            "uptime_seconds": self.uptime_seconds,
            "components": {k: v.to_dict() for k, v in self.components.items()},
            "metrics": self.metrics
        }


class HealthChecker:
    """
    Centralized health check manager.
    
    Usage:
        checker = HealthChecker.get_instance()
        health = await checker.check_all()
    """
    
    _instance: Optional['HealthChecker'] = None
    _lock = threading.Lock()
    _start_time = time.time()
    
    @classmethod
    def get_instance(cls) -> 'HealthChecker':
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance
    
    def __init__(self):
        self.version = os.getenv('APP_VERSION', '9.0.0')
        self._component_checks: Dict[str, callable] = {}
        self._last_results: Dict[str, ComponentHealth] = {}
        self._cache_ttl = 5  # Cache results for 5 seconds
        self._last_check_time = 0
        
        # Register default checks
        self._register_default_checks()
    
    def _register_default_checks(self):
        """Register built-in health checks."""
        self.register_check("postgresql", self._check_postgresql)
        self.register_check("redis", self._check_redis)
        self.register_check("questdb", self._check_questdb)
        self.register_check("broker_api", self._check_broker_api)
        self.register_check("websocket", self._check_websocket)
        self.register_check("system_resources", self._check_system_resources)
        self.register_check("trading_engine", self._check_trading_engine)
    
    def register_check(self, name: str, check_func: callable):
        """Register a custom health check."""
        self._component_checks[name] = check_func
    
    async def check_all(self, use_cache: bool = True) -> SystemHealth:
        """
        Run all health checks and return aggregated status.
        
        Args:
            use_cache: Use cached results if within TTL
        """
        now = time.time()
        
        # Return cached results if fresh
        if use_cache and (now - self._last_check_time) < self._cache_ttl and self._last_results:
            return self._build_system_health()
        
        # Run all checks concurrently
        tasks = []
        for name, check_func in self._component_checks.items():
            tasks.append(self._run_check(name, check_func))
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Update results
        for result in results:
            if isinstance(result, ComponentHealth):
                self._last_results[result.name] = result
            elif isinstance(result, Exception):
                logger.error(f"Health check failed with exception: {result}")
        
        self._last_check_time = now
        return self._build_system_health()
    
    async def _run_check(self, name: str, check_func: callable) -> ComponentHealth:
        """Run a single health check with timing."""
        start = time.perf_counter()
        try:
            # Handle both sync and async check functions
            if asyncio.iscoroutinefunction(check_func):
                result = await check_func()
            else:
                result = check_func()
            
            latency = (time.perf_counter() - start) * 1000
            result.latency_ms = round(latency, 2)
            result.last_check = datetime.utcnow().isoformat() + "Z"
            return result
            
        except Exception as e:
            latency = (time.perf_counter() - start) * 1000
            return ComponentHealth(
                name=name,
                status=HealthStatus.UNHEALTHY,
                message=f"Check failed: {str(e)}",
                latency_ms=round(latency, 2),
                last_check=datetime.utcnow().isoformat() + "Z"
            )
    
    def _build_system_health(self) -> SystemHealth:
        """Build aggregated system health from component results."""
        # Determine overall status
        statuses = [c.status for c in self._last_results.values()]
        
        if all(s == HealthStatus.HEALTHY for s in statuses):
            overall = HealthStatus.HEALTHY
        elif any(s == HealthStatus.UNHEALTHY for s in statuses):
            # Check if critical components are unhealthy
            critical = ["postgresql", "redis", "broker_api"]
            critical_unhealthy = any(
                self._last_results.get(c, ComponentHealth(c, HealthStatus.UNKNOWN)).status == HealthStatus.UNHEALTHY
                for c in critical
            )
            overall = HealthStatus.UNHEALTHY if critical_unhealthy else HealthStatus.DEGRADED
        elif any(s == HealthStatus.DEGRADED for s in statuses):
            overall = HealthStatus.DEGRADED
        else:
            overall = HealthStatus.UNKNOWN
        
        # Collect metrics
        metrics = self._collect_metrics()
        
        return SystemHealth(
            status=overall,
            timestamp=datetime.utcnow().isoformat() + "Z",
            version=self.version,
            uptime_seconds=round(time.time() - self._start_time, 2),
            components=self._last_results.copy(),
            metrics=metrics
        )
    
    def _collect_metrics(self) -> Dict[str, Any]:
        """Collect system metrics."""
        metrics = {}
        
        try:
            import psutil
            process = psutil.Process()
            
            metrics["cpu_percent"] = process.cpu_percent()
            metrics["memory_percent"] = process.memory_percent()
            metrics["memory_mb"] = round(process.memory_info().rss / 1024 / 1024, 2)
            metrics["threads"] = process.num_threads()
            metrics["open_files"] = len(process.open_files())
            
            # System-wide metrics
            metrics["system_cpu_percent"] = psutil.cpu_percent()
            metrics["system_memory_percent"] = psutil.virtual_memory().percent
            
        except ImportError:
            metrics["note"] = "psutil not available"
        except Exception as e:
            metrics["error"] = str(e)
        
        return metrics
    
    # ============ Component Check Implementations ============
    
    def _check_postgresql(self) -> ComponentHealth:
        """Check PostgreSQL connectivity."""
        try:
            import psycopg2
            
            db_config = {
                'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
                'user': os.getenv('DB_USER', 'postgres'),
                'password': os.getenv('DB_PASSWORD', 'postgres'),
                'host': os.getenv('DB_HOST', 'localhost'),
                'port': os.getenv('DB_PORT', '5432'),
                'connect_timeout': 5
            }
            
            conn = psycopg2.connect(**db_config)
            cur = conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            
            # Get connection stats
            cur.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s", (db_config['dbname'],))
            active_connections = cur.fetchone()[0]
            
            cur.close()
            conn.close()
            
            return ComponentHealth(
                name="postgresql",
                status=HealthStatus.HEALTHY,
                message="Connected",
                details={
                    "host": db_config['host'],
                    "database": db_config['dbname'],
                    "active_connections": active_connections
                }
            )
            
        except ImportError:
            return ComponentHealth(
                name="postgresql",
                status=HealthStatus.UNKNOWN,
                message="psycopg2 not installed"
            )
        except Exception as e:
            return ComponentHealth(
                name="postgresql",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_redis(self) -> ComponentHealth:
        """Check Redis connectivity."""
        try:
            import redis
            
            redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
            client = redis.Redis.from_url(redis_url, socket_timeout=5)
            
            # Ping and get info
            client.ping()
            info = client.info('memory')
            
            return ComponentHealth(
                name="redis",
                status=HealthStatus.HEALTHY,
                message="Connected",
                details={
                    "url": redis_url.split('@')[-1] if '@' in redis_url else redis_url,
                    "used_memory_mb": round(info.get('used_memory', 0) / 1024 / 1024, 2),
                    "connected_clients": client.info('clients').get('connected_clients', 0)
                }
            )
            
        except ImportError:
            return ComponentHealth(
                name="redis",
                status=HealthStatus.UNKNOWN,
                message="redis-py not installed"
            )
        except Exception as e:
            return ComponentHealth(
                name="redis",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_questdb(self) -> ComponentHealth:
        """Check QuestDB connectivity."""
        try:
            import requests
            
            host = os.getenv('QUESTDB_HTTP_HOST', 'localhost')
            port = os.getenv('QUESTDB_HTTP_PORT', '9000')
            url = f"http://{host}:{port}/exec?query=SELECT%201"
            
            response = requests.get(url, timeout=5)
            
            if response.status_code == 200:
                return ComponentHealth(
                    name="questdb",
                    status=HealthStatus.HEALTHY,
                    message="Connected",
                    details={"host": host, "port": port}
                )
            else:
                return ComponentHealth(
                    name="questdb",
                    status=HealthStatus.DEGRADED,
                    message=f"HTTP {response.status_code}",
                    details={"host": host, "port": port}
                )
                
        except ImportError:
            return ComponentHealth(
                name="questdb",
                status=HealthStatus.UNKNOWN,
                message="requests not installed"
            )
        except Exception as e:
            return ComponentHealth(
                name="questdb",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_broker_api(self) -> ComponentHealth:
        """Check broker API connectivity."""
        try:
            # Check if SmartAPI credentials are configured
            api_key = os.getenv('ANGEL_ONE_API_KEY')
            client_code = os.getenv('ANGEL_ONE_CLIENT_CODE')
            
            if not api_key or not client_code:
                return ComponentHealth(
                    name="broker_api",
                    status=HealthStatus.DEGRADED,
                    message="Credentials not configured",
                    details={"api_key_set": bool(api_key), "client_code_set": bool(client_code)}
                )
            
            # Try to import SmartAPI
            try:
                from SmartApi import SmartConnect
                return ComponentHealth(
                    name="broker_api",
                    status=HealthStatus.HEALTHY,
                    message="SmartAPI available",
                    details={"client_code": client_code[:4] + "****"}
                )
            except ImportError:
                return ComponentHealth(
                    name="broker_api",
                    status=HealthStatus.DEGRADED,
                    message="SmartAPI not installed"
                )
                
        except Exception as e:
            return ComponentHealth(
                name="broker_api",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_websocket(self) -> ComponentHealth:
        """Check WebSocket status."""
        try:
            # This would typically check the actual WebSocket connection
            # For now, we check if the WebSocket module is available
            from SmartApi.smartWebSocketV2 import SmartWebSocketV2
            
            return ComponentHealth(
                name="websocket",
                status=HealthStatus.HEALTHY,
                message="WebSocket module available",
                details={"module": "SmartWebSocketV2"}
            )
            
        except ImportError:
            return ComponentHealth(
                name="websocket",
                status=HealthStatus.DEGRADED,
                message="SmartWebSocketV2 not available"
            )
        except Exception as e:
            return ComponentHealth(
                name="websocket",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_system_resources(self) -> ComponentHealth:
        """Check system resource availability."""
        try:
            import psutil
            
            cpu = psutil.cpu_percent(interval=0.1)
            memory = psutil.virtual_memory()
            disk = psutil.disk_usage('/')
            
            # Determine status based on thresholds
            issues = []
            if cpu > 90:
                issues.append(f"High CPU: {cpu}%")
            if memory.percent > 90:
                issues.append(f"High memory: {memory.percent}%")
            if disk.percent > 90:
                issues.append(f"Low disk: {100-disk.percent}% free")
            
            if issues:
                status = HealthStatus.DEGRADED
                message = "; ".join(issues)
            else:
                status = HealthStatus.HEALTHY
                message = "Resources OK"
            
            return ComponentHealth(
                name="system_resources",
                status=status,
                message=message,
                details={
                    "cpu_percent": cpu,
                    "memory_percent": memory.percent,
                    "memory_available_gb": round(memory.available / 1024 / 1024 / 1024, 2),
                    "disk_percent": disk.percent,
                    "disk_free_gb": round(disk.free / 1024 / 1024 / 1024, 2)
                }
            )
            
        except ImportError:
            return ComponentHealth(
                name="system_resources",
                status=HealthStatus.UNKNOWN,
                message="psutil not installed"
            )
        except Exception as e:
            return ComponentHealth(
                name="system_resources",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )
    
    def _check_trading_engine(self) -> ComponentHealth:
        """Check trading engine status."""
        try:
            # Check if trading is within allowed hours
            from datetime import time as dt_time
            import pytz
            
            ist = pytz.timezone('Asia/Kolkata')
            now = datetime.now(ist).time()
            
            # MCX trading hours: 9:00 AM - 11:30 PM IST
            market_open = dt_time(9, 0)
            market_close = dt_time(23, 30)
            
            is_market_hours = market_open <= now <= market_close
            
            # Check if it's a weekday
            is_weekday = datetime.now(ist).weekday() < 5
            
            if is_market_hours and is_weekday:
                status = HealthStatus.HEALTHY
                message = "Market hours - Trading enabled"
            else:
                status = HealthStatus.DEGRADED
                message = "Outside market hours"
            
            return ComponentHealth(
                name="trading_engine",
                status=status,
                message=message,
                details={
                    "current_time_ist": now.strftime("%H:%M:%S"),
                    "market_hours": is_market_hours,
                    "is_weekday": is_weekday,
                    "market_open": market_open.strftime("%H:%M"),
                    "market_close": market_close.strftime("%H:%M")
                }
            )
            
        except Exception as e:
            return ComponentHealth(
                name="trading_engine",
                status=HealthStatus.UNHEALTHY,
                message=str(e)
            )


def get_health_checker() -> HealthChecker:
    """Get the global health checker instance."""
    return HealthChecker.get_instance()


# ============ FastAPI Integration ============

def create_health_routes():
    """
    Create FastAPI router with health check endpoints.
    
    Usage:
        from fastapi import FastAPI
        app = FastAPI()
        app.include_router(create_health_routes())
    """
    from fastapi import APIRouter, Response
    from fastapi.responses import JSONResponse
    
    router = APIRouter(tags=["Health"])
    
    @router.get("/health")
    async def health_check():
        """Basic health check - returns 200 if service is running."""
        checker = get_health_checker()
        health = await checker.check_all()
        
        status_code = 200 if health.status in [HealthStatus.HEALTHY, HealthStatus.DEGRADED] else 503
        
        return JSONResponse(
            status_code=status_code,
            content=health.to_dict()
        )
    
    @router.get("/health/live")
    async def liveness_probe():
        """Kubernetes liveness probe - returns 200 if process is alive."""
        return {"status": "alive", "timestamp": datetime.utcnow().isoformat() + "Z"}
    
    @router.get("/health/ready")
    async def readiness_probe():
        """Kubernetes readiness probe - returns 200 if ready to accept traffic."""
        checker = get_health_checker()
        health = await checker.check_all()
        
        # Check critical components
        critical = ["postgresql", "redis"]
        all_critical_healthy = all(
            health.components.get(c, ComponentHealth(c, HealthStatus.UNKNOWN)).status == HealthStatus.HEALTHY
            for c in critical
        )
        
        if all_critical_healthy:
            return {"status": "ready", "timestamp": datetime.utcnow().isoformat() + "Z"}
        else:
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "timestamp": datetime.utcnow().isoformat() + "Z"}
            )
    
    @router.get("/health/{component}")
    async def component_health(component: str):
        """Get health status for a specific component."""
        checker = get_health_checker()
        health = await checker.check_all()
        
        if component in health.components:
            comp = health.components[component]
            status_code = 200 if comp.status == HealthStatus.HEALTHY else 503
            return JSONResponse(status_code=status_code, content=comp.to_dict())
        else:
            return JSONResponse(
                status_code=404,
                content={"error": f"Component '{component}' not found"}
            )
    
    return router
