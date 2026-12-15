#!/usr/bin/env python3
"""
🧵 THREAD MANAGER v1.0 - Graceful Thread Lifecycle Management
===============================================================

Manages daemon threads with proper cleanup on shutdown.
Prevents silent thread death and provides monitoring.

Features:
- Graceful shutdown with timeout
- Thread health monitoring
- Automatic restart of crashed threads
- Clean signal handling

Usage:
    from src.core.thread_manager import ThreadManager, get_thread_manager
    
    tm = get_thread_manager()
    
    # Register a thread
    tm.register_thread("QuestDB-Writer", target=my_worker_func, args=(arg1,))
    
    # At shutdown
    tm.shutdown_all(timeout=5.0)
"""

import atexit
import logging
import signal
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Any

logger = logging.getLogger(__name__)


class ThreadState(Enum):
    """Thread lifecycle states"""
    PENDING = "pending"
    RUNNING = "running"
    STOPPING = "stopping"
    STOPPED = "stopped"
    CRASHED = "crashed"


@dataclass
class ManagedThread:
    """Thread with lifecycle management"""
    name: str
    target: Callable
    args: tuple = field(default_factory=tuple)
    kwargs: dict = field(default_factory=dict)
    daemon: bool = True
    auto_restart: bool = False
    restart_delay: float = 5.0
    max_restarts: int = 3
    
    # Runtime state
    thread: Optional[threading.Thread] = None
    state: ThreadState = ThreadState.PENDING
    stop_event: threading.Event = field(default_factory=threading.Event)
    restart_count: int = 0
    started_at: Optional[float] = None
    stopped_at: Optional[float] = None
    error: Optional[str] = None


class ThreadManager:
    """
    🧵 THREAD MANAGER - Graceful Thread Lifecycle Management
    
    Replaces naked daemon=True threads with managed threads
    that can be gracefully shutdown and monitored.
    """
    
    def __init__(self, shutdown_timeout: float = 10.0):
        """
        Initialize thread manager.
        
        Args:
            shutdown_timeout: Default timeout for graceful shutdown
        """
        self._threads: Dict[str, ManagedThread] = {}
        self._lock = threading.RLock()
        self._shutdown_timeout = shutdown_timeout
        self._shutting_down = False
        
        # Register cleanup handlers
        atexit.register(self._atexit_cleanup)
        self._setup_signal_handlers()
        
        logger.info("🧵 ThreadManager initialized with graceful shutdown support")
    
    def _setup_signal_handlers(self):
        """Setup signal handlers for graceful shutdown"""
        try:
            signal.signal(signal.SIGTERM, self._signal_handler)
            signal.signal(signal.SIGINT, self._signal_handler)
        except (ValueError, OSError):
            # Can't set signal handlers in non-main thread
            logger.debug("Signal handlers not set (not main thread)")
    
    def _signal_handler(self, signum, frame):
        """Handle shutdown signals"""
        sig_name = signal.Signals(signum).name
        logger.info(f"🛑 Received {sig_name}, initiating graceful shutdown...")
        self.shutdown_all(timeout=self._shutdown_timeout)
    
    def _atexit_cleanup(self):
        """Cleanup on process exit"""
        if not self._shutting_down:
            self.shutdown_all(timeout=3.0)  # Quick cleanup at exit
    
    def register_thread(
        self,
        name: str,
        target: Callable,
        args: tuple = (),
        kwargs: dict = None,
        daemon: bool = True,
        auto_restart: bool = False,
        start: bool = True
    ) -> ManagedThread:
        """
        Register and optionally start a managed thread.
        
        Args:
            name: Unique thread name
            target: Thread target function
            args: Arguments for target
            kwargs: Keyword arguments for target
            daemon: Run as daemon (default True)
            auto_restart: Auto-restart if crashed
            start: Start immediately
        
        Returns:
            ManagedThread object
        """
        with self._lock:
            if name in self._threads:
                existing = self._threads[name]
                if existing.state == ThreadState.RUNNING:
                    logger.warning(f"Thread '{name}' already running")
                    return existing
            
            managed = ManagedThread(
                name=name,
                target=target,
                args=args,
                kwargs=kwargs or {},
                daemon=daemon,
                auto_restart=auto_restart,
            )
            
            self._threads[name] = managed
            
            if start:
                self._start_thread(managed)
            
            return managed
    
    def _start_thread(self, managed: ManagedThread):
        """Start a managed thread with wrapper"""
        def wrapped_target():
            managed.started_at = time.time()
            managed.state = ThreadState.RUNNING
            
            try:
                # Pass stop_event as first arg if function accepts it
                import inspect
                sig = inspect.signature(managed.target)
                params = list(sig.parameters.keys())
                
                if params and params[0] in ('stop_event', 'shutdown_event'):
                    managed.target(managed.stop_event, *managed.args, **managed.kwargs)
                else:
                    managed.target(*managed.args, **managed.kwargs)
                
                managed.state = ThreadState.STOPPED
                
            except Exception as e:
                managed.error = str(e)
                managed.state = ThreadState.CRASHED
                logger.error(f"❌ Thread '{managed.name}' crashed: {e}")
                
                # Auto-restart if enabled
                if managed.auto_restart and managed.restart_count < managed.max_restarts:
                    managed.restart_count += 1
                    logger.info(f"🔄 Restarting '{managed.name}' in {managed.restart_delay}s "
                               f"(attempt {managed.restart_count}/{managed.max_restarts})")
                    time.sleep(managed.restart_delay)
                    if not self._shutting_down:
                        self._start_thread(managed)
            finally:
                managed.stopped_at = time.time()
        
        managed.thread = threading.Thread(
            target=wrapped_target,
            name=managed.name,
            daemon=managed.daemon
        )
        managed.thread.start()
        logger.debug(f"🧵 Started thread: {managed.name}")
    
    def stop_thread(self, name: str, timeout: float = 5.0) -> bool:
        """
        Stop a specific thread gracefully.
        
        Args:
            name: Thread name
            timeout: Wait timeout in seconds
        
        Returns:
            True if stopped, False if still running
        """
        with self._lock:
            if name not in self._threads:
                logger.warning(f"Thread '{name}' not found")
                return True
            
            managed = self._threads[name]
        
        if managed.state != ThreadState.RUNNING:
            return True
        
        managed.state = ThreadState.STOPPING
        managed.stop_event.set()
        
        if managed.thread and managed.thread.is_alive():
            managed.thread.join(timeout=timeout)
            
            if managed.thread.is_alive():
                logger.warning(f"⚠️ Thread '{name}' did not stop within {timeout}s")
                return False
        
        managed.state = ThreadState.STOPPED
        logger.debug(f"🛑 Thread stopped: {name}")
        return True
    
    def shutdown_all(self, timeout: float = None):
        """
        Gracefully shutdown all managed threads.
        
        Args:
            timeout: Total timeout for all threads
        """
        if self._shutting_down:
            return
        
        self._shutting_down = True
        timeout = timeout or self._shutdown_timeout
        
        with self._lock:
            running_threads = [
                m for m in self._threads.values() 
                if m.state == ThreadState.RUNNING
            ]
        
        if not running_threads:
            logger.debug("No running threads to shutdown")
            return
        
        logger.info(f"🛑 Shutting down {len(running_threads)} threads...")
        
        # Signal all threads to stop
        for managed in running_threads:
            managed.state = ThreadState.STOPPING
            managed.stop_event.set()
        
        # Wait for all threads
        start_time = time.time()
        per_thread_timeout = timeout / len(running_threads)
        
        for managed in running_threads:
            remaining = timeout - (time.time() - start_time)
            if remaining <= 0:
                break
            
            if managed.thread and managed.thread.is_alive():
                managed.thread.join(timeout=min(per_thread_timeout, remaining))
                
                if managed.thread.is_alive():
                    logger.warning(f"⚠️ Thread '{managed.name}' did not stop gracefully")
                else:
                    managed.state = ThreadState.STOPPED
        
        stopped = sum(1 for m in running_threads if m.state == ThreadState.STOPPED)
        logger.info(f"✅ Shutdown complete: {stopped}/{len(running_threads)} threads stopped")
    
    def get_thread_status(self, name: str) -> Optional[Dict]:
        """Get status of a specific thread"""
        with self._lock:
            if name not in self._threads:
                return None
            
            m = self._threads[name]
            return {
                'name': m.name,
                'state': m.state.value,
                'daemon': m.daemon,
                'auto_restart': m.auto_restart,
                'restart_count': m.restart_count,
                'started_at': m.started_at,
                'stopped_at': m.stopped_at,
                'uptime': time.time() - m.started_at if m.started_at and m.state == ThreadState.RUNNING else None,
                'error': m.error,
                'is_alive': m.thread.is_alive() if m.thread else False,
            }
    
    def get_all_status(self) -> List[Dict]:
        """Get status of all managed threads"""
        with self._lock:
            return [self.get_thread_status(name) for name in self._threads]
    
    def health_check(self) -> Dict:
        """
        Perform health check on all threads.
        
        Returns:
            Dict with health summary
        """
        with self._lock:
            statuses = self.get_all_status()
        
        running = sum(1 for s in statuses if s and s['state'] == 'running')
        crashed = sum(1 for s in statuses if s and s['state'] == 'crashed')
        stopped = sum(1 for s in statuses if s and s['state'] == 'stopped')
        
        return {
            'healthy': crashed == 0,
            'total': len(statuses),
            'running': running,
            'crashed': crashed,
            'stopped': stopped,
            'threads': statuses
        }


# =============================================================================
# ASYNC SLEEP HELPER (Replace time.sleep in async contexts)
# =============================================================================

async def async_sleep(seconds: float):
    """
    Non-blocking sleep for async contexts.
    Use this instead of time.sleep() in async functions.
    """
    import asyncio
    await asyncio.sleep(seconds)


def is_async_context() -> bool:
    """Check if we're in an async context"""
    try:
        import asyncio
        loop = asyncio.get_running_loop()
        return loop is not None
    except RuntimeError:
        return False


def smart_sleep(seconds: float):
    """
    Smart sleep that uses asyncio.sleep in async context,
    falls back to time.sleep otherwise.
    
    Usage:
        from src.core.thread_manager import smart_sleep
        
        # In async function - use await
        await smart_sleep(1.0)  
        
        # In sync function - blocks
        smart_sleep(1.0)
    """
    if is_async_context():
        import asyncio
        return asyncio.sleep(seconds)
    else:
        time.sleep(seconds)
        return None


# =============================================================================
# SINGLETON
# =============================================================================

_thread_manager: Optional[ThreadManager] = None


def get_thread_manager() -> ThreadManager:
    """Get or create the global thread manager"""
    global _thread_manager
    if _thread_manager is None:
        _thread_manager = ThreadManager()
    return _thread_manager


# =============================================================================
# CLI TEST
# =============================================================================

if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    
    tm = get_thread_manager()
    
    def sample_worker(stop_event: threading.Event, name: str):
        """Sample worker that respects stop_event"""
        logger.info(f"Worker {name} started")
        while not stop_event.is_set():
            logger.debug(f"Worker {name} working...")
            stop_event.wait(timeout=1.0)
        logger.info(f"Worker {name} stopping gracefully")
    
    # Register threads
    tm.register_thread("Worker-1", target=sample_worker, args=("Alpha",))
    tm.register_thread("Worker-2", target=sample_worker, args=("Beta",))
    
    print("\n" + "="*60)
    print("THREAD MANAGER TEST")
    print("="*60)
    
    time.sleep(3)
    
    # Check health
    health = tm.health_check()
    print(f"\nHealth: {health}")
    
    # Shutdown
    print("\nInitiating shutdown...")
    tm.shutdown_all(timeout=5.0)
    
    print("\n" + "="*60)
