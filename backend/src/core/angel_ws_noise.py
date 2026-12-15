"""Angel One WebSocket handshake / WAF noise control.

``wss://tns.angelone.in/smart-order-update`` (order fills) and occasionally
``smartapisocket.angelone.in`` can return HTTP 200 + HTML
"Request Rejected" (F5/ASM) instead of a WS upgrade. websocket-client then
logs ERROR via logger ``websocket``, which floods the Admin Error Log even
when market ticks are healthy.

These are infrastructure/IP policy failures — retrying does not help.
"""
from __future__ import annotations

import logging
from typing import Optional


def is_angel_waf_handshake_reject(message: object = "", exc: Optional[BaseException] = None) -> bool:
    """True when Angel (or CDN/WAF) rejected the WS handshake with an HTML page."""
    text = f"{type(exc).__name__ if exc else ''} {exc or ''} {message or ''}".lower()
    if not text.strip():
        return False
    if "request rejected" in text:
        return True
    if "support id is" in text and "handshake" in text:
        return True
    # websocket-client classic line: Handshake status 200 OK -+-+- {...text/html...} ... goodbye
    if "handshake status 200" in text and (
        "text/html" in text or "goodbye" in text or "content-type" in text
    ):
        return True
    return False


class AngelWafHandshakeFilter(logging.Filter):
    """Demote websocket-client WAF handshake ERROR → WARNING (skip Redis ERROR store)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:
            msg = str(getattr(record, "msg", ""))
        if record.levelno < logging.ERROR:
            return True
        if not is_angel_waf_handshake_reject(msg):
            return True
        # Keep a WARNING for console/debug; Error Log Viewer only stores ERROR+
        record.levelno = logging.WARNING
        record.levelname = "WARNING"
        if not getattr(record, "_qa_waf_annotated", False):
            record.msg = (
                "Angel WS WAF handshake rejected (not a QuantAlgo Socket.IO fault). "
                f"{record.msg}"
            )
            record.args = ()
            record._qa_waf_annotated = True  # type: ignore[attr-defined]
        return True


_FILTER_INSTALLED = False


def install_angel_waf_websocket_filter() -> None:
    """Attach filter to logger ``websocket`` once per process."""
    global _FILTER_INSTALLED
    if _FILTER_INSTALLED:
        return
    log = logging.getLogger("websocket")
    for f in log.filters:
        if isinstance(f, AngelWafHandshakeFilter):
            _FILTER_INSTALLED = True
            return
    log.addFilter(AngelWafHandshakeFilter())
    _FILTER_INSTALLED = True
    logging.getLogger(__name__).info(
        "Angel WAF handshake filter installed on logger 'websocket'"
    )
