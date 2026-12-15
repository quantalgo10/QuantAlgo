"""Compatibility shims for Angel SmartAPI SmartWebSocketV2 on Python 3.11+.

Older websocket-client (0.54) used Thread.isAlive and different callback arities.
Newer websocket-client may pass extra close/error args. Patch once per process.
"""
from __future__ import annotations

import threading


def _patch_thread_is_alive() -> None:
    if hasattr(threading.Thread, "isAlive"):
        return
    threading.Thread.isAlive = threading.Thread.is_alive  # type: ignore[attr-defined]


def apply_smartapi_ws_compat(SmartWebSocketV2) -> None:
    """Widen SmartWebSocketV2 library callbacks so arity mismatches cannot crash the WS thread."""
    _patch_thread_is_alive()
    if SmartWebSocketV2 is None:
        return
    if getattr(SmartWebSocketV2, "_qa_ws_compat_patched", False):
        return

    _orig_on_open = SmartWebSocketV2._on_open
    _orig_on_pong = SmartWebSocketV2._on_pong
    _orig_on_error = SmartWebSocketV2._on_error

    def _qa_on_open(self, *args, **kwargs):
        wsapp = args[0] if args else getattr(self, "wsapp", None)
        return _orig_on_open(self, wsapp)

    def _qa_on_pong(self, *args, **kwargs):
        wsapp = args[0] if len(args) > 0 else getattr(self, "wsapp", None)
        data = args[1] if len(args) > 1 else (kwargs.get("data") or b"")
        try:
            return _orig_on_pong(self, wsapp, data)
        except TypeError:
            return None

    def _qa_on_error(self, *args, **kwargs):
        wsapp = args[0] if len(args) > 0 else getattr(self, "wsapp", None)
        error = args[1] if len(args) > 1 else (kwargs.get("error") or "unknown")
        try:
            return _orig_on_error(self, wsapp, error)
        except TypeError:
            try:
                return _orig_on_error(self, error)
            except Exception:
                return None

    def _qa_on_close(self, *args, **kwargs):
        try:
            self.ws_connected = False
        except Exception:
            pass
        try:
            cb = getattr(self, "on_close", None)
            if callable(cb):
                try:
                    cb(*args, **kwargs)
                except TypeError:
                    if args:
                        cb(args[0])
                    else:
                        cb(None)
        except Exception:
            pass

    SmartWebSocketV2._on_open = _qa_on_open
    SmartWebSocketV2._on_pong = _qa_on_pong
    SmartWebSocketV2._on_error = _qa_on_error
    SmartWebSocketV2._on_close = _qa_on_close
    SmartWebSocketV2._qa_on_close_patched = True
    SmartWebSocketV2._qa_ws_compat_patched = True
