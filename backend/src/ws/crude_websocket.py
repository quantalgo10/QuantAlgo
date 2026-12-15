"""WebSocket entrypoint module.

This module simply re-exports the main CrudeATMWebSocket implementation
so callers can import it from ws.crude_websocket instead of mcx.
"""

from mcx import CrudeATMWebSocket  # type: ignore

__all__ = ["CrudeATMWebSocket"]
