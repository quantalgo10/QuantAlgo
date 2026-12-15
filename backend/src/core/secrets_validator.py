"""
Secrets Validation Module
=========================
Validates all required secrets/credentials at startup.
Prevents running with insecure or missing configuration.

Usage:
    from src.core.secrets_validator import validate_all_secrets
    validate_all_secrets()  # Call at app startup
"""

import os
import re
import logging
from typing import List, Tuple, Optional
from dataclasses import dataclass
from enum import Enum

# Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv()

logger = logging.getLogger(__name__)


class SecretSeverity(Enum):
    """Severity levels for missing secrets"""
    CRITICAL = "critical"  # App won't start
    WARNING = "warning"    # App starts but feature disabled
    INFO = "info"          # Optional feature


@dataclass
class SecretCheck:
    """Definition of a secret to validate"""
    name: str
    severity: SecretSeverity
    min_length: int = 8
    pattern: Optional[str] = None  # Regex pattern to match
    description: str = ""
    feature: str = ""  # Feature that requires this secret


# Define all secrets to validate
SECRET_DEFINITIONS: List[SecretCheck] = [
    # Critical - App won't start without these
    SecretCheck(
        name="SECRET_KEY",
        severity=SecretSeverity.CRITICAL,
        min_length=32,
        description="JWT/session signing key",
        pattern=r"^[A-Za-z0-9_\-]{32,}$"
    ),
    SecretCheck(
        name="DATABASE_URL",
        severity=SecretSeverity.CRITICAL,
        min_length=20,
        description="PostgreSQL connection string",
        pattern=r"^postgresql"
    ),
    
    # Warning - Features disabled without these
    SecretCheck(
        name="ANGELONE_API_KEY",
        severity=SecretSeverity.WARNING,
        min_length=6,
        description="Angel One API key",
        feature="live_trading"
    ),
    SecretCheck(
        name="ANGELONE_TOTP_SECRET",
        severity=SecretSeverity.WARNING,
        min_length=16,
        description="Angel One TOTP secret",
        feature="live_trading"
    ),
    SecretCheck(
        name="TELEGRAM_BOT_TOKEN",
        severity=SecretSeverity.WARNING,
        min_length=40,
        description="Telegram bot token",
        feature="notifications",
        pattern=r"^\d+:[A-Za-z0-9_-]+$"
    ),
    # Info - Optional features
    SecretCheck(
        name="SENTRY_DSN",
        severity=SecretSeverity.INFO,
        min_length=10,
        description="Sentry error tracking DSN",
        feature="error_tracking"
    ),
    SecretCheck(
        name="GMAIL_PASS",
        severity=SecretSeverity.INFO,
        min_length=10,
        description="Gmail app password",
        feature="email_notifications"
    ),
]

# Weak/placeholder values that should be rejected
WEAK_VALUES = {
    "change_me",
    "changeme",
    "your_secret",
    "your-secret",
    "password",
    "secret",
    "12345678",
    "test",
    "example",
    "placeholder",
    "generate_a_strong",
    "CHANGE_ME",
}


def is_weak_value(value: str) -> bool:
    """Check if a value is a weak placeholder"""
    if not value:
        return True
    
    value_lower = value.lower()
    
    # Check against known weak values
    for weak in WEAK_VALUES:
        if weak in value_lower:
            return True
    
    # Check for sequential patterns
    if re.match(r'^(.)\1+$', value):  # All same character
        return True
    
    return False


def validate_secret(check: SecretCheck) -> Tuple[bool, str]:
    """
    Validate a single secret.
    
    Returns:
        (is_valid, message)
    """
    value = os.getenv(check.name, "")
    
    # Check if set
    if not value:
        return False, f"❌ {check.name}: Not set ({check.description})"
    
    # Check minimum length
    if len(value) < check.min_length:
        return False, f"❌ {check.name}: Too short (min {check.min_length} chars)"
    
    # Check for weak/placeholder values
    if is_weak_value(value):
        return False, f"❌ {check.name}: Weak/placeholder value detected"
    
    # Check regex pattern if specified
    if check.pattern and not re.match(check.pattern, value):
        return False, f"❌ {check.name}: Invalid format"
    
    return True, f"✅ {check.name}: Valid"


def validate_all_secrets(raise_on_critical: bool = True) -> dict:
    """
    Validate all defined secrets.
    
    Args:
        raise_on_critical: If True, raise ValueError for critical failures
        
    Returns:
        Dict with validation results and disabled features
    """
    environment = os.getenv("ENVIRONMENT", "development")
    is_production = environment.lower() == "production"
    
    results = {
        "valid": [],
        "invalid": [],
        "disabled_features": [],
        "critical_failures": [],
        "is_production": is_production,
    }
    
    logger.info("=" * 60)
    logger.info("🔐 SECRETS VALIDATION")
    logger.info(f"   Environment: {environment}")
    logger.info("=" * 60)
    
    for check in SECRET_DEFINITIONS:
        is_valid, message = validate_secret(check)
        
        if is_valid:
            results["valid"].append(check.name)
            logger.info(message)
        else:
            results["invalid"].append(check.name)
            
            if check.severity == SecretSeverity.CRITICAL:
                results["critical_failures"].append(check.name)
                logger.error(message)
            elif check.severity == SecretSeverity.WARNING:
                if check.feature:
                    results["disabled_features"].append(check.feature)
                logger.warning(message)
            else:
                logger.info(message)
    
    # Summary
    logger.info("=" * 60)
    logger.info(f"   Valid: {len(results['valid'])}/{len(SECRET_DEFINITIONS)}")
    
    if results["disabled_features"]:
        logger.warning(f"   Disabled features: {', '.join(results['disabled_features'])}")
    
    if results["critical_failures"]:
        logger.error(f"   CRITICAL FAILURES: {', '.join(results['critical_failures'])}")
        
        if raise_on_critical and is_production:
            raise ValueError(
                f"🚨 CRITICAL: Missing required secrets in production: "
                f"{', '.join(results['critical_failures'])}"
            )
    
    logger.info("=" * 60)
    
    return results


def get_safe_env_summary() -> dict:
    """
    Get a safe summary of environment variables (masked secrets).
    Useful for debugging without exposing actual values.
    """
    summary = {}
    
    for check in SECRET_DEFINITIONS:
        value = os.getenv(check.name, "")
        if value:
            # Mask all but first 4 and last 4 characters
            if len(value) > 12:
                masked = f"{value[:4]}{'*' * (len(value) - 8)}{value[-4:]}"
            else:
                masked = "*" * len(value)
            summary[check.name] = {
                "set": True,
                "length": len(value),
                "masked": masked,
                "severity": check.severity.value,
            }
        else:
            summary[check.name] = {
                "set": False,
                "length": 0,
                "masked": "(not set)",
                "severity": check.severity.value,
            }
    
    return summary


# Auto-validate on import in production
if os.getenv("ENVIRONMENT", "").lower() == "production":
    try:
        validate_all_secrets(raise_on_critical=True)
    except ValueError as e:
        logger.critical(str(e))
        raise
