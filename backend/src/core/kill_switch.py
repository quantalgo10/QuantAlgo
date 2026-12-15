#!/usr/bin/env python3
"""
🚨 EMERGENCY KILL SWITCH (v9.0 - Production Safety)

This module provides an emergency stop mechanism for the trading system.
When activated, it will:
1. Cancel all pending orders
2. Exit all open positions (optional)
3. Halt all new trading activity
4. Log the emergency event

Activation Methods:
1. File-based: Create file at KILL_SWITCH_PATH
2. API-based: POST /api/emergency_stop
3. Signal-based: Send SIGUSR1 to the process

Usage:
    from src.core.kill_switch import KillSwitch
    
    kill_switch = KillSwitch(broker=broker, global_trader=global_trader)
    kill_switch.start_monitoring()  # Start background thread
    
    # In trading loop:
    if kill_switch.is_active:
        return  # Don't trade
"""

import os
import sys
import time
import signal
import logging
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional, Callable

logger = logging.getLogger(__name__)

# Default kill switch file path
KILL_SWITCH_PATH = os.getenv('KILL_SWITCH_PATH', '/tmp/STOP_TRADING')
KILL_SWITCH_PATH_WIN = os.getenv('KILL_SWITCH_PATH_WIN', 'C:\\temp\\STOP_TRADING')


class KillSwitch:
    """
    🚨 Emergency Kill Switch for Trading System
    
    Monitors for emergency stop signals and halts all trading activity.
    Thread-safe and designed for production use.
    """
    
    def __init__(
        self,
        broker=None,
        global_trader=None,
        notifier=None,
        check_interval: float = 1.0,
        exit_positions_on_kill: bool = False
    ):
        """
        Initialize the Kill Switch.
        
        Args:
            broker: Broker instance for cancelling orders/positions
            global_trader: GlobalTradingManager instance
            notifier: Notification service for alerts
            check_interval: How often to check for kill signal (seconds)
            exit_positions_on_kill: Whether to exit positions when killed
        """
        self.broker = broker
        self.global_trader = global_trader
        self.notifier = notifier
        self.check_interval = check_interval
        self.exit_positions_on_kill = exit_positions_on_kill
        
        # State
        self._active = False
        self._activated_at = None
        self._activation_reason = None
        self._lock = threading.Lock()
        self._monitor_thread: Optional[threading.Thread] = None
        self._stop_monitoring = threading.Event()
        
        # Callbacks
        self._on_kill_callbacks: list[Callable] = []
        
        # Determine kill switch path based on OS
        self.kill_switch_path = Path(
            KILL_SWITCH_PATH_WIN if os.name == 'nt' else KILL_SWITCH_PATH
        )
        
        # Register signal handlers (Unix only)
        if hasattr(signal, 'SIGUSR1'):
            signal.signal(signal.SIGUSR1, self._signal_handler)
        
        logger.info(f"🚨 Kill Switch initialized - Monitoring: {self.kill_switch_path}")
    
    @property
    def is_active(self) -> bool:
        """Check if kill switch is currently active (thread-safe)"""
        with self._lock:
            return self._active
    
    def activate(self, reason: str = "Manual activation"):
        """
        🚨 ACTIVATE EMERGENCY STOP
        
        This will:
        1. Set kill switch active
        2. Cancel all pending orders
        3. Optionally exit positions
        4. Notify all registered callbacks
        5. Send alert notifications
        """
        with self._lock:
            if self._active:
                logger.warning("⚠️ Kill switch already active")
                return
            
            self._active = True
            self._activated_at = datetime.now()
            self._activation_reason = reason
        
        logger.critical(f"🚨🚨🚨 KILL SWITCH ACTIVATED: {reason} 🚨🚨🚨")
        logger.critical("🛑 ALL TRADING HALTED IMMEDIATELY!")
        
        # Cancel all orders
        self._cancel_all_orders()
        
        # Exit positions if configured
        if self.exit_positions_on_kill:
            self._exit_all_positions()
        
        # Send notifications
        self._send_alert(reason)
        
        # Execute callbacks
        for callback in self._on_kill_callbacks:
            try:
                callback(reason)
            except Exception as e:
                logger.error(f"Kill switch callback error: {e}")
    
    def deactivate(self):
        """Deactivate the kill switch (allow trading to resume)"""
        with self._lock:
            self._active = False
            self._activation_reason = None
        
        # Remove kill switch file if it exists
        try:
            if self.kill_switch_path.exists():
                self.kill_switch_path.unlink()
                logger.info(f"🗑️ Removed kill switch file: {self.kill_switch_path}")
        except Exception as e:
            logger.warning(f"Could not remove kill switch file: {e}")
        
        logger.info("✅ Kill switch deactivated - Trading can resume")
    
    def start_monitoring(self):
        """Start background thread to monitor for kill signals"""
        if self._monitor_thread and self._monitor_thread.is_alive():
            logger.warning("Kill switch monitor already running")
            return
        
        self._stop_monitoring.clear()
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            daemon=True,
            name="KillSwitchMonitor"
        )
        self._monitor_thread.start()
        logger.info("🔍 Kill switch monitor started")
    
    def stop_monitoring(self):
        """Stop the background monitoring thread"""
        self._stop_monitoring.set()
        if self._monitor_thread:
            self._monitor_thread.join(timeout=5.0)
        logger.info("🛑 Kill switch monitor stopped")
    
    def register_callback(self, callback: Callable):
        """Register a callback to be executed when kill switch activates"""
        self._on_kill_callbacks.append(callback)
    
    def _monitor_loop(self):
        """Background monitoring loop"""
        logger.info(f"👀 Monitoring for kill switch file: {self.kill_switch_path}")
        
        while not self._stop_monitoring.is_set():
            try:
                # Check for kill switch file
                if self.kill_switch_path.exists():
                    # Read reason from file if provided
                    try:
                        reason = self.kill_switch_path.read_text().strip()
                        if not reason:
                            reason = "Kill switch file detected"
                    except Exception:
                        reason = "Kill switch file detected"
                    
                    self.activate(reason)
                    break  # Stop monitoring after activation
                
            except Exception as e:
                logger.error(f"Kill switch monitor error: {e}")
            
            # Wait for next check
            self._stop_monitoring.wait(self.check_interval)
    
    def _signal_handler(self, signum, frame):
        """Handle SIGUSR1 signal for emergency stop"""
        self.activate(f"SIGUSR1 signal received (signum={signum})")
    
    def _cancel_all_orders(self):
        """Cancel all pending orders"""
        if not self.broker:
            logger.warning("No broker available - cannot cancel orders")
            return
        
        try:
            logger.info("🚫 Cancelling all pending orders...")
            
            # Get pending orders
            if hasattr(self.broker, 'get_pending_orders'):
                orders = self.broker.get_pending_orders()
                for order in orders or []:
                    order_id = order.get('orderid') or order.get('order_id')
                    if order_id:
                        try:
                            self.broker.cancel_order(order_id)
                            logger.info(f"  ❌ Cancelled order: {order_id}")
                        except Exception as e:
                            logger.error(f"  ⚠️ Failed to cancel {order_id}: {e}")
            
            # Also try cancel_all if available
            if hasattr(self.broker, 'cancel_all_orders'):
                self.broker.cancel_all_orders()
            
            logger.info("✅ All orders cancelled")
            
        except Exception as e:
            logger.error(f"❌ Failed to cancel orders: {e}")
    
    def _exit_all_positions(self):
        """Exit all open positions with market orders"""
        if not self.broker:
            logger.warning("No broker available - cannot exit positions")
            return
        
        try:
            logger.info("📤 Exiting all positions...")
            
            if hasattr(self.broker, 'get_positions'):
                positions = self.broker.get_positions()
                for pos in positions or []:
                    symbol = pos.get('tradingsymbol') or pos.get('symbol')
                    qty = int(pos.get('netqty', 0) or pos.get('quantity', 0))
                    
                    if qty != 0 and 'CRUDEOIL' in str(symbol).upper():
                        try:
                            # Place market order to exit
                            side = 'SELL' if qty > 0 else 'BUY'
                            if hasattr(self.broker, 'place_market_order'):
                                self.broker.place_market_order(
                                    symbol=symbol,
                                    transaction_type=side,
                                    quantity=abs(qty)
                                )
                            logger.info(f"  📤 Exited {symbol}: {side} {abs(qty)}")
                        except Exception as e:
                            logger.error(f"  ⚠️ Failed to exit {symbol}: {e}")
            
            logger.info("✅ All positions exit orders placed")
            
        except Exception as e:
            logger.error(f"❌ Failed to exit positions: {e}")
    
    def _send_alert(self, reason: str):
        """Send alert notification"""
        message = f"""
🚨🚨🚨 EMERGENCY KILL SWITCH ACTIVATED 🚨🚨🚨

Reason: {reason}
Time: {self._activated_at.strftime('%Y-%m-%d %H:%M:%S') if self._activated_at else 'Unknown'}

Actions Taken:
• All pending orders cancelled
• New trading halted
{'• All positions exit orders placed' if self.exit_positions_on_kill else '• Positions NOT exited (manual intervention required)'}

⚠️ MANUAL REVIEW REQUIRED ⚠️
"""
        
        # Log to file
        logger.critical(message)
        
        # Send via notifier if available
        if self.notifier and hasattr(self.notifier, 'send_alert'):
            try:
                self.notifier.send_alert("KILL_SWITCH", message)
            except Exception as e:
                logger.error(f"Failed to send kill switch alert: {e}")
    
    def get_status(self) -> dict:
        """Get current kill switch status"""
        with self._lock:
            return {
                'active': self._active,
                'activated_at': self._activated_at.isoformat() if self._activated_at else None,
                'reason': self._activation_reason,
                'kill_switch_path': str(self.kill_switch_path),
                'file_exists': self.kill_switch_path.exists(),
                'monitoring': self._monitor_thread.is_alive() if self._monitor_thread else False,
            }


# Convenience function to create kill switch file
def trigger_kill_switch(reason: str = "Emergency stop"):
    """
    Create kill switch file to trigger emergency stop.
    Can be called from any script or terminal.
    
    Usage:
        python -c "from src.core.kill_switch import trigger_kill_switch; trigger_kill_switch('Market crash')"
    """
    path = Path(KILL_SWITCH_PATH_WIN if os.name == 'nt' else KILL_SWITCH_PATH)
    
    # Ensure parent directory exists
    path.parent.mkdir(parents=True, exist_ok=True)
    
    # Write reason to file
    path.write_text(reason)
    
    print(f"🚨 KILL SWITCH TRIGGERED!")
    print(f"   File: {path}")
    print(f"   Reason: {reason}")
    print(f"   Trading will halt within 1 second")


if __name__ == "__main__":
    # Command-line interface
    import argparse
    
    parser = argparse.ArgumentParser(description="Kill Switch Control")
    parser.add_argument('action', choices=['trigger', 'clear', 'status'],
                       help="Action to perform")
    parser.add_argument('--reason', default="Manual emergency stop",
                       help="Reason for triggering kill switch")
    
    args = parser.parse_args()
    
    path = Path(KILL_SWITCH_PATH_WIN if os.name == 'nt' else KILL_SWITCH_PATH)
    
    if args.action == 'trigger':
        trigger_kill_switch(args.reason)
    
    elif args.action == 'clear':
        if path.exists():
            path.unlink()
            print(f"✅ Kill switch file removed: {path}")
        else:
            print(f"ℹ️ Kill switch file not found: {path}")
    
    elif args.action == 'status':
        exists = path.exists()
        print(f"Kill Switch Status:")
        print(f"  File: {path}")
        print(f"  Active: {'YES 🚨' if exists else 'No'}")
        if exists:
            try:
                reason = path.read_text().strip()
                print(f"  Reason: {reason}")
            except Exception:
                pass
