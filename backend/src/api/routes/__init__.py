"""API route modules for organized endpoint management."""

from . import (
    auth,
    paper_trading,
    system,
    session,
    brokers,
    admin,
    monitoring,
    strategy,
    ohlc,
    signals,
    lifecycle_audit,
)

__all__ = [
    "auth",
    "paper_trading",
    "system",
    "session",
    "brokers",
    "admin",
    "monitoring",
    "strategy",
    "ohlc",
    "signals",
    "lifecycle_audit",
]

