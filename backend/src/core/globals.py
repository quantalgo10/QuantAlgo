"""
🌐 GLOBAL STATE MANAGEMENT
==========================
Thread-safe global state for cross-module access.

Used to share instances like SignalMonitor across the application
without circular imports.
"""

import threading
from typing import Any, Optional

_lock = threading.Lock()
_state = {}


def set_global(key: str, value: Any) -> None:
    """Set a global value thread-safely"""
    with _lock:
        _state[key] = value


def get_global(key: str, default: Any = None) -> Any:
    """Get a global value thread-safely"""
    with _lock:
        return _state.get(key, default)


def delete_global(key: str) -> bool:
    """Delete a global value, returns True if existed"""
    with _lock:
        if key in _state:
            del _state[key]
            return True
        return False


# ============================================================================
# Convenience functions for common globals
# ============================================================================

def set_signal_monitor(monitor) -> None:
    """Store the SignalMonitor instance globally"""
    set_global('signal_monitor', monitor)


def get_signal_monitor():
    """Get the global SignalMonitor instance"""
    return get_global('signal_monitor')


def set_paper_trader(trader) -> None:
    """Store the PaperTrader instance globally"""
    set_global('paper_trader', trader)


def get_paper_trader():
    """Get the global PaperTrader instance"""
    return get_global('paper_trader')


def set_adaptive_learner(learner) -> None:
    """Store the AdaptiveWeightLearner instance globally"""
    set_global('adaptive_learner', learner)


def get_adaptive_learner():
    """Get the global AdaptiveWeightLearner instance"""
    return get_global('adaptive_learner')


__all__ = [
    'set_global', 'get_global', 'delete_global',
    'set_signal_monitor', 'get_signal_monitor',
    'set_paper_trader', 'get_paper_trader',
    'set_adaptive_learner', 'get_adaptive_learner',
]
