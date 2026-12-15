#!/usr/bin/env python3
"""
🔐 ENVIRONMENT VALIDATOR v1.0
==============================

Validates all required environment variables on startup.
Standardizes naming conventions and provides clear error messages.

Usage:
    from src.core.env_validator import validate_environment, get_config
    
    # At startup
    config = validate_environment()  # Raises if critical vars missing
    
    # Access standardized config
    db_host = config.db.host
    telegram_token = config.telegram.token
"""

import logging
import os
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)


class EnvVarLevel(Enum):
    """Criticality level for environment variables"""
    CRITICAL = "critical"      # App won't start without this
    REQUIRED = "required"      # App starts but feature won't work
    OPTIONAL = "optional"      # Has sensible default


@dataclass
class EnvVarSpec:
    """Specification for an environment variable"""
    name: str
    aliases: List[str] = field(default_factory=list)  # Legacy/alternate names
    level: EnvVarLevel = EnvVarLevel.OPTIONAL
    default: Optional[str] = None
    description: str = ""
    sensitive: bool = False  # Don't log value if True


# =============================================================================
# STANDARDIZED CONFIG CLASSES
# =============================================================================

@dataclass
class DatabaseConfig:
    """Standardized database configuration"""
    host: str = "localhost"
    port: int = 5432
    name: str = "quantalgo_db"
    user: str = "postgres"
    password: str = "postgres"
    
    @property
    def url(self) -> str:
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"


@dataclass
class RedisConfig:
    """Redis configuration"""
    url: str = "redis://localhost:6379/0"
    host: str = "localhost"
    port: int = 6379
    db: int = 0


@dataclass
class QuestDBConfig:
    """QuestDB configuration"""
    host: str = "localhost"
    http_port: int = 9000
    ilp_port: int = 9009


@dataclass
class TelegramConfig:
    """Telegram bot configuration"""
    token: Optional[str] = None
    chat_id: Optional[str] = None
    enabled: bool = False


@dataclass
class BrokerConfig:
    """Broker API configuration (Angel One)"""
    api_key: Optional[str] = None
    client_id: Optional[str] = None
    password: Optional[str] = None
    totp_secret: Optional[str] = None
    enabled: bool = False


@dataclass
class TradingConfig:
    """Trading parameters"""
    default_balance: float = 500000.0
    max_risk_per_trade: float = 0.02
    max_lots: int = 10
    position_sizing_method: str = "half_kelly"


@dataclass
class AppConfig:
    """Complete application configuration"""
    environment: str = "development"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8000
    
    db: DatabaseConfig = field(default_factory=DatabaseConfig)
    redis: RedisConfig = field(default_factory=RedisConfig)
    questdb: QuestDBConfig = field(default_factory=QuestDBConfig)
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    broker: BrokerConfig = field(default_factory=BrokerConfig)
    trading: TradingConfig = field(default_factory=TradingConfig)
    
    # Validation results
    warnings: List[str] = field(default_factory=list)
    missing_optional: List[str] = field(default_factory=list)


# =============================================================================
# ENVIRONMENT VARIABLE SPECIFICATIONS
# =============================================================================

ENV_SPECS: List[EnvVarSpec] = [
    # Database - STANDARDIZED to DB_* prefix
    EnvVarSpec("DB_HOST", aliases=["POSTGRES_HOST", "DATABASE_HOST"], 
               level=EnvVarLevel.REQUIRED, default="localhost",
               description="PostgreSQL host"),
    EnvVarSpec("DB_PORT", aliases=["POSTGRES_PORT", "DATABASE_PORT"],
               level=EnvVarLevel.OPTIONAL, default="5432",
               description="PostgreSQL port"),
    EnvVarSpec("DB_NAME", aliases=["POSTGRES_DB", "DATABASE_NAME"],
               level=EnvVarLevel.REQUIRED, default="quantalgo_db",
               description="PostgreSQL database name"),
    EnvVarSpec("DB_USER", aliases=["POSTGRES_USER", "DATABASE_USER"],
               level=EnvVarLevel.REQUIRED, default="postgres",
               description="PostgreSQL user"),
    EnvVarSpec("DB_PASSWORD", aliases=["POSTGRES_PASSWORD", "DATABASE_PASSWORD"],
               level=EnvVarLevel.REQUIRED, default="postgres", sensitive=True,
               description="PostgreSQL password"),
    
    # Redis
    EnvVarSpec("REDIS_URL", aliases=["REDIS_URI"],
               level=EnvVarLevel.REQUIRED, default="redis://localhost:6379/0",
               description="Redis connection URL"),
    
    # QuestDB
    EnvVarSpec("QUESTDB_HOST", aliases=["QUESTDB_HTTP_HOST"],
               level=EnvVarLevel.OPTIONAL, default="localhost",
               description="QuestDB host"),
    EnvVarSpec("QUESTDB_HTTP_PORT", level=EnvVarLevel.OPTIONAL, default="9000",
               description="QuestDB HTTP port"),
    EnvVarSpec("QUESTDB_ILP_PORT", level=EnvVarLevel.OPTIONAL, default="9009",
               description="QuestDB ILP port"),
    
    # Telegram - STANDARDIZED to TELEGRAM_* prefix
    EnvVarSpec("TELEGRAM_TOKEN", aliases=["TELEGRAM_BOT_TOKEN"],
               level=EnvVarLevel.OPTIONAL, sensitive=True,
               description="Telegram bot token"),
    EnvVarSpec("TELEGRAM_CHAT_ID", aliases=["TELEGRAM_ADMIN_CHAT_ID"],
               level=EnvVarLevel.OPTIONAL,
               description="Telegram chat ID for notifications"),
    
    # Broker (Angel One)
    EnvVarSpec("ANGEL_API_KEY", aliases=["SMARTAPI_KEY", "API_KEY"],
               level=EnvVarLevel.OPTIONAL, sensitive=True,
               description="Angel One API key"),
    EnvVarSpec("ANGEL_CLIENT_ID", aliases=["SMARTAPI_CLIENT_ID", "CLIENT_ID"],
               level=EnvVarLevel.OPTIONAL,
               description="Angel One client ID"),
    EnvVarSpec("ANGEL_PASSWORD", aliases=["SMARTAPI_PASSWORD"],
               level=EnvVarLevel.OPTIONAL, sensitive=True,
               description="Angel One password"),
    EnvVarSpec("ANGEL_TOTP_SECRET", aliases=["SMARTAPI_TOTP", "TOTP_SECRET"],
               level=EnvVarLevel.OPTIONAL, sensitive=True,
               description="Angel One TOTP secret"),
    
    # Trading
    EnvVarSpec("INITIAL_BALANCE", aliases=["DEFAULT_BALANCE", "PAPER_BALANCE"],
               level=EnvVarLevel.OPTIONAL, default="500000",
               description="Initial paper trading balance"),
    EnvVarSpec("MAX_RISK_PER_TRADE", level=EnvVarLevel.OPTIONAL, default="0.02",
               description="Maximum risk per trade (0.02 = 2%)"),
    EnvVarSpec("MAX_LOTS_PER_TRADE", level=EnvVarLevel.OPTIONAL, default="10",
               description="Maximum lots per trade"),
    EnvVarSpec("POSITION_SIZING_METHOD", level=EnvVarLevel.OPTIONAL, default="half_kelly",
               description="Position sizing method: fixed_lot, fixed_frac, kelly, half_kelly"),
    
    # App
    EnvVarSpec("ENVIRONMENT", aliases=["ENV", "NODE_ENV"],
               level=EnvVarLevel.OPTIONAL, default="development",
               description="Environment: development, staging, production"),
    EnvVarSpec("DEBUG", level=EnvVarLevel.OPTIONAL, default="false",
               description="Enable debug mode"),
    EnvVarSpec("HOST", level=EnvVarLevel.OPTIONAL, default="0.0.0.0",
               description="Server host"),
    EnvVarSpec("PORT", level=EnvVarLevel.OPTIONAL, default="8000",
               description="Server port"),
    
    # Security
    EnvVarSpec("JWT_SECRET", aliases=["SECRET_KEY"],
               level=EnvVarLevel.REQUIRED, sensitive=True,
               description="JWT signing secret (generate with: openssl rand -hex 32)"),
    EnvVarSpec("ADMIN_EMAIL", level=EnvVarLevel.OPTIONAL,
               description="Admin email for OTP delivery"),
]


def _get_env_value(spec: EnvVarSpec) -> Optional[str]:
    """Get value from env, checking primary name and aliases"""
    # Check primary name first
    value = os.getenv(spec.name)
    if value:
        return value
    
    # Check aliases
    for alias in spec.aliases:
        value = os.getenv(alias)
        if value:
            logger.debug(f"Using alias {alias} for {spec.name}")
            return value
    
    return spec.default


def validate_environment(exit_on_critical: bool = True) -> AppConfig:
    """
    Validate all environment variables on startup.
    
    Args:
        exit_on_critical: If True, exit process if critical vars missing
    
    Returns:
        AppConfig with all configuration loaded
    
    Raises:
        SystemExit if critical variables missing and exit_on_critical=True
    """
    config = AppConfig()
    critical_missing: List[str] = []
    required_missing: List[str] = []
    
    logger.info("🔐 Validating environment configuration...")
    
    # Process all specs
    env_values: Dict[str, Any] = {}
    for spec in ENV_SPECS:
        value = _get_env_value(spec)
        env_values[spec.name] = value
        
        if value is None and spec.level == EnvVarLevel.CRITICAL:
            critical_missing.append(f"{spec.name}: {spec.description}")
        elif value is None and spec.level == EnvVarLevel.REQUIRED:
            required_missing.append(f"{spec.name}: {spec.description}")
        elif value is None:
            config.missing_optional.append(spec.name)
        
        # Log (mask sensitive values)
        if value and not spec.sensitive:
            logger.debug(f"  ✓ {spec.name} = {value}")
        elif value and spec.sensitive:
            logger.debug(f"  ✓ {spec.name} = ***")
    
    # Report critical errors
    if critical_missing:
        logger.critical("❌ CRITICAL: Missing required environment variables:")
        for var in critical_missing:
            logger.critical(f"   - {var}")
        logger.critical("\nPlease set these variables in .env or environment")
        
        if exit_on_critical:
            sys.exit(1)
    
    # Report required warnings
    if required_missing:
        logger.warning("⚠️ WARNING: Missing recommended environment variables:")
        for var in required_missing:
            logger.warning(f"   - {var}")
        config.warnings.extend(required_missing)
    
    # Build config objects
    config.db = DatabaseConfig(
        host=env_values.get("DB_HOST", "localhost"),
        port=int(env_values.get("DB_PORT", 5432)),
        name=env_values.get("DB_NAME", "quantalgo_db"),
        user=env_values.get("DB_USER", "postgres"),
        password=env_values.get("DB_PASSWORD", "postgres"),
    )
    
    config.redis = RedisConfig(
        url=env_values.get("REDIS_URL", "redis://localhost:6379/0"),
    )
    
    config.questdb = QuestDBConfig(
        host=env_values.get("QUESTDB_HOST", "localhost"),
        http_port=int(env_values.get("QUESTDB_HTTP_PORT", 9000)),
        ilp_port=int(env_values.get("QUESTDB_ILP_PORT", 9009)),
    )
    
    telegram_token = env_values.get("TELEGRAM_TOKEN")
    telegram_chat = env_values.get("TELEGRAM_CHAT_ID")
    config.telegram = TelegramConfig(
        token=telegram_token,
        chat_id=telegram_chat,
        enabled=bool(telegram_token and telegram_chat),
    )
    
    api_key = env_values.get("ANGEL_API_KEY")
    config.broker = BrokerConfig(
        api_key=api_key,
        client_id=env_values.get("ANGEL_CLIENT_ID"),
        password=env_values.get("ANGEL_PASSWORD"),
        totp_secret=env_values.get("ANGEL_TOTP_SECRET"),
        enabled=bool(api_key),
    )
    
    config.trading = TradingConfig(
        default_balance=float(env_values.get("INITIAL_BALANCE", 500000)),
        max_risk_per_trade=float(env_values.get("MAX_RISK_PER_TRADE", 0.02)),
        max_lots=int(env_values.get("MAX_LOTS_PER_TRADE", 10)),
        position_sizing_method=env_values.get("POSITION_SIZING_METHOD", "half_kelly"),
    )
    
    config.environment = env_values.get("ENVIRONMENT", "development")
    config.debug = env_values.get("DEBUG", "false").lower() == "true"
    config.host = env_values.get("HOST", "0.0.0.0")
    config.port = int(env_values.get("PORT", 8000))
    
    logger.info(f"✅ Environment validated: {config.environment} mode")
    if config.warnings:
        logger.info(f"   ⚠️ {len(config.warnings)} warnings")
    
    return config


# =============================================================================
# SINGLETON
# =============================================================================

_app_config: Optional[AppConfig] = None


def get_config() -> AppConfig:
    """Get validated app configuration (singleton)"""
    global _app_config
    if _app_config is None:
        _app_config = validate_environment(exit_on_critical=False)
    return _app_config


def require_config() -> AppConfig:
    """Get config, exit if critical vars missing"""
    global _app_config
    if _app_config is None:
        _app_config = validate_environment(exit_on_critical=True)
    return _app_config


# =============================================================================
# CLI TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    config = validate_environment(exit_on_critical=False)
    
    print("\n" + "="*60)
    print("CONFIGURATION SUMMARY")
    print("="*60)
    print(f"Environment: {config.environment}")
    print(f"Debug: {config.debug}")
    print(f"\nDatabase: {config.db.host}:{config.db.port}/{config.db.name}")
    print(f"Redis: {config.redis.url}")
    print(f"QuestDB: {config.questdb.host}:{config.questdb.http_port}")
    print(f"\nTelegram enabled: {config.telegram.enabled}")
    print(f"Broker enabled: {config.broker.enabled}")
    print(f"\nTrading balance: ₹{config.trading.default_balance:,.0f}")
    print(f"Position sizing: {config.trading.position_sizing_method}")
    
    if config.warnings:
        print(f"\n⚠️ Warnings: {len(config.warnings)}")
    if config.missing_optional:
        print(f"📝 Missing optional: {len(config.missing_optional)}")
    print("="*60)
