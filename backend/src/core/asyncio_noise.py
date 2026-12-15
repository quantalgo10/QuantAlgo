"""
Windows asyncio ProactorEventLoop noise control.

Browser / Socket.IO / proxy disconnects often surface as:
  ConnectionResetError: [WinError 10054] An existing connection was forcibly closed...
inside `_ProactorBasePipeTransport._call_connection_lost`.

That is a normal client hang-up, not an application fault. Without a custom
handler, asyncio's default_exception_handler logs it at ERROR and our Redis
error viewer treats it as a real incident.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

logger = logging.getLogger(__name__)

_BENIGN_EXC_TYPES = (
    ConnectionResetError,
    ConnectionAbortedError,
    BrokenPipeError,
)

_BENIGN_MARKERS = (
    "10054",
    "10053",
    "10038",  # socket operation on non-socket after close
    "_call_connection_lost",
    "proactorbasepipetransport",
    "connection reset",
    "forcibly closed",
    "broken pipe",
)


def is_benign_disconnect(exc: Optional[BaseException], message: str = "") -> bool:
    """Return True when the failure is a normal remote hang-up on Windows/asyncio."""
    if isinstance(exc, _BENIGN_EXC_TYPES):
        return True

    text = f"{type(exc).__name__ if exc else ''} {exc or ''} {message}".lower()
    return any(marker in text for marker in _BENIGN_MARKERS)


def _extract_exception(context: dict) -> Optional[BaseException]:
    exc = context.get("exception")
    if isinstance(exc, BaseException):
        return exc
    return None


def install_asyncio_silence(loop: Optional[asyncio.AbstractEventLoop] = None) -> None:
    """Install a loop exception handler that ignores benign transport disconnects."""
    loop = loop or asyncio.get_running_loop()
    previous = loop.get_exception_handler()

    def _handler(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        message = str(context.get("message") or "")
        exc = _extract_exception(context)
        if is_benign_disconnect(exc, message):
            logger.debug("Ignored benign asyncio disconnect: %s", message or exc)
            return
        if previous is not None:
            previous(loop, context)
            return
        loop.default_exception_handler(context)

    loop.set_exception_handler(_handler)
    logger.info("Asyncio disconnect noise handler installed")
