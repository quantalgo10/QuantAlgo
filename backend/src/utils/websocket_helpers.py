"""
WebSocket Helper Functions
Utilities for safe Socket.IO emissions from threads
"""
import logging
import asyncio
import threading

logger = logging.getLogger(__name__)

# The uvicorn/FastAPI event loop that owns the Socket.IO AsyncServer transports.
# Bound once at application startup (see mcx.py on_startup).
_emit_loop = None
_emit_error_count = 0
_emit_error_lock = threading.Lock()


def bind_emit_loop(loop):
    """Register the server's main event loop so thread emits are scheduled onto it."""
    global _emit_loop
    _emit_loop = loop
    logger.info("[SOCKET.IO] Thread emits bound to main event loop")


def _on_emit_done(fut, event_name):
    """Log emit failures without flooding the log (first + every 500th)."""
    global _emit_error_count
    try:
        exc = fut.exception()
    except asyncio.CancelledError:
        return
    if exc is None:
        return
    with _emit_error_lock:
        _emit_error_count += 1
        count = _emit_error_count
    if count == 1 or count % 500 == 0:
        logger.error(f"Error emitting {event_name} (failures so far: {count}): {exc}")


def safe_emit_from_thread(sio_instance, event_name, data):
    """
    Emit a Socket.IO event from a non-async thread.

    Preferred path: schedule the emit on the server's own event loop with
    run_coroutine_threadsafe. This does not block the calling (tick) thread and
    never writes to the server's transports from a foreign loop.

    Fallback (no loop bound yet, e.g. scripts/tests): run the emit on a
    temporary loop, as before.
    """
    loop = _emit_loop
    if loop is not None and loop.is_running():
        try:
            fut = asyncio.run_coroutine_threadsafe(sio_instance.emit(event_name, data), loop)
            fut.add_done_callback(lambda f: _on_emit_done(f, event_name))
        except Exception as e:
            logger.error(f"Error scheduling {event_name} emit: {e}")
        return

    try:
        temp_loop = asyncio.new_event_loop()
        try:
            asyncio.set_event_loop(temp_loop)
            temp_loop.run_until_complete(sio_instance.emit(event_name, data))
        finally:
            asyncio.set_event_loop(None)
            temp_loop.close()
    except Exception as e:
        logger.error(f"Error emitting {event_name} from thread: {e}")


def batch_emit(sio_instance, event_data_pairs):
    """
    Emit multiple Socket.IO events in a batch.

    Args:
        sio_instance: SocketIO instance
        event_data_pairs: List of (event_name, data) tuples
    """
    for event_name, data in event_data_pairs:
        safe_emit_from_thread(sio_instance, event_name, data)
