"""
Trade Execution Logger - Structured audit trail for all trades
Logs to both console and rotating JSON files for compliance and debugging
"""
import json
import logging
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import Optional, Dict, Any


def _is_test_runtime() -> bool:
    """Return True when executing inside pytest or QUANTALGO_ENV=test."""
    return (
        "pytest" in sys.modules
        or bool(os.getenv("PYTEST_CURRENT_TEST"))
        or os.getenv("QUANTALGO_ENV", "").strip().lower() in ("test", "testing")
    )


class TradeLogger:
    """
    Dedicated logger for trade executions with structured JSON output.
    Creates daily rotating log files for easy auditing.
    """
    
    def __init__(self, log_dir: str = None):
        """
        Initialize trade logger.
        
        Args:
            log_dir: Directory for log files. Defaults to backend/logs/trades/ in production,
                     or an isolated temp directory during pytest runs so tests never pollute
                     production audit logs.
        """
        if log_dir is None:
            test_override = os.getenv("QUANTALGO_TEST_LOG_DIR")
            if test_override:
                log_dir = Path(test_override) / "trades"
            elif _is_test_runtime():
                log_dir = Path(tempfile.gettempdir()) / "quantalgo_pytest_logs" / "trades"
            else:
                # Default to backend/logs/trades/
                base_dir = Path(__file__).resolve().parent.parent.parent
                log_dir = base_dir / "logs" / "trades"
        
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        # Setup dedicated logger
        self.logger = logging.getLogger("trade_execution")
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False  # Don't propagate to root logger
        
        # Clear existing handlers
        self.logger.handlers.clear()
        
        # Console handler for immediate visibility
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_format = logging.Formatter(
            '%(asctime)s | TRADE | %(message)s',
            datefmt='%Y-%m-%d %H:%M:%S'
        )
        console_handler.setFormatter(console_format)
        self.logger.addHandler(console_handler)
        
        # File handler with rotation (10MB max, keep 30 files)
        log_file = self.log_dir / "trade_executions.jsonl"
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,  # 10MB
            backupCount=30,
            encoding='utf-8'
        )
        file_handler.setLevel(logging.INFO)
        # Use raw format for JSON lines
        file_handler.setFormatter(logging.Formatter('%(message)s'))
        self.logger.addHandler(file_handler)
        
        self.logger.info(f"Trade logger initialized - logs at {log_file}")
    
    def _create_log_entry(
        self,
        event_type: str,
        symbol: str,
        side: str,
        quantity: int,
        price: float,
        mode: str,
        **kwargs
    ) -> Dict[str, Any]:
        """Create structured log entry."""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "event_type": event_type,
            "symbol": symbol,
            "side": side,
            "quantity": quantity,
            "price": price,
            "value": round(price * quantity, 2),
            "mode": mode,  # LIVE or PAPER
            "metadata": kwargs
        }
        return entry
    
    def log_order_placed(
        self,
        symbol: str,
        side: str,
        quantity: int,
        price: float,
        mode: str = "PAPER",
        order_id: str = None,
        signal_source: str = None,
        **kwargs
    ):
        """Log when an order is placed."""
        entry = self._create_log_entry(
            event_type="ORDER_PLACED",
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            mode=mode,
            order_id=order_id,
            signal_source=signal_source,
            **kwargs
        )
        
        # Console-friendly message
        emoji = "🟢" if side == "BUY" else "🔴"
        mode_tag = "🔴 LIVE" if mode == "LIVE" else "📄 PAPER"
        self.logger.info(
            f"{emoji} {mode_tag} | {side} {quantity} {symbol} @ ₹{price:.2f} | "
            f"Value: ₹{entry['value']:,.2f} | Order: {order_id or 'N/A'}"
        )
        
        # JSON line to file
        self._write_json_line(entry)
        return entry
    
    def log_order_filled(
        self,
        symbol: str,
        side: str,
        quantity: int,
        fill_price: float,
        mode: str = "PAPER",
        order_id: str = None,
        **kwargs
    ):
        """Log when an order is filled/executed."""
        entry = self._create_log_entry(
            event_type="ORDER_FILLED",
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=fill_price,
            mode=mode,
            order_id=order_id,
            **kwargs
        )
        
        emoji = "✅" if side == "BUY" else "💰"
        self.logger.info(
            f"{emoji} FILLED | {side} {quantity} {symbol} @ ₹{fill_price:.2f} | "
            f"Order: {order_id or 'N/A'}"
        )
        
        self._write_json_line(entry)
        return entry
    
    def log_order_rejected(
        self,
        symbol: str,
        side: str,
        quantity: int,
        price: float,
        reason: str,
        mode: str = "PAPER",
        order_id: str = None,
        **kwargs
    ):
        """Log when an order is rejected."""
        entry = self._create_log_entry(
            event_type="ORDER_REJECTED",
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=price,
            mode=mode,
            order_id=order_id,
            rejection_reason=reason,
            **kwargs
        )
        
        self.logger.warning(
            f"❌ REJECTED | {side} {quantity} {symbol} @ ₹{price:.2f} | "
            f"Reason: {reason}"
        )
        
        self._write_json_line(entry)
        return entry
    
    def log_position_opened(
        self,
        symbol: str,
        side: str,
        quantity: int,
        entry_price: float,
        mode: str = "PAPER",
        stop_loss: float = None,
        target: float = None,
        **kwargs
    ):
        """Log when a new position is opened."""
        entry = self._create_log_entry(
            event_type="POSITION_OPENED",
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=entry_price,
            mode=mode,
            stop_loss=stop_loss,
            target=target,
            **kwargs
        )
        
        sl_str = f"SL: ₹{stop_loss:.2f}" if stop_loss else "SL: N/A"
        tp_str = f"TP: ₹{target:.2f}" if target else "TP: N/A"
        self.logger.info(
            f"📈 POSITION OPENED | {side} {quantity} {symbol} @ ₹{entry_price:.2f} | "
            f"{sl_str} | {tp_str}"
        )
        
        self._write_json_line(entry)
        return entry
    
    def log_position_closed(
        self,
        symbol: str,
        side: str,
        quantity: int,
        entry_price: float,
        exit_price: float,
        pnl: float,
        pnl_percent: float,
        mode: str = "PAPER",
        exit_reason: str = None,
        duration_seconds: float = None,
        **kwargs
    ):
        """Log when a position is closed."""
        entry = self._create_log_entry(
            event_type="POSITION_CLOSED",
            symbol=symbol,
            side=side,
            quantity=quantity,
            price=exit_price,
            mode=mode,
            entry_price=entry_price,
            pnl=round(pnl, 2),
            pnl_percent=round(pnl_percent, 2),
            exit_reason=exit_reason,
            duration_seconds=duration_seconds,
            **kwargs
        )
        
        pnl_emoji = "🎯" if pnl > 0 else "🛑"
        pnl_color = "profit" if pnl > 0 else "loss"
        duration_str = self._format_duration(duration_seconds) if duration_seconds else "N/A"
        
        self.logger.info(
            f"{pnl_emoji} POSITION CLOSED | {symbol} | "
            f"Entry: ₹{entry_price:.2f} → Exit: ₹{exit_price:.2f} | "
            f"P&L: ₹{pnl:+,.2f} ({pnl_percent:+.2f}%) | "
            f"Duration: {duration_str} | Reason: {exit_reason or 'N/A'}"
        )
        
        self._write_json_line(entry)
        return entry
    
    def log_signal_generated(
        self,
        symbol: str,
        signal: str,
        price: float,
        indicators: Dict[str, Any] = None,
        accepted: bool = True,
        rejection_reason: str = None,
        **kwargs
    ):
        """Log when a trading signal is generated."""
        entry = {
            "timestamp": datetime.now().isoformat(),
            "event_type": "SIGNAL_GENERATED",
            "symbol": symbol,
            "signal": signal,
            "price": price,
            "accepted": accepted,
            "rejection_reason": rejection_reason,
            "indicators": indicators or {},
            "metadata": kwargs
        }
        
        if accepted:
            self.logger.info(
                f"📊 SIGNAL | {signal} {symbol} @ ₹{price:.2f} | ✅ Accepted"
            )
        else:
            self.logger.info(
                f"📊 SIGNAL | {signal} {symbol} @ ₹{price:.2f} | ❌ Rejected: {rejection_reason}"
            )
        
        self._write_json_line(entry)
        return entry
    
    def log_daily_summary(
        self,
        date: str,
        total_trades: int,
        winning_trades: int,
        total_pnl: float,
        mode: str = "PAPER",
        **kwargs
    ):
        """Log daily trading summary."""
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0
        
        entry = {
            "timestamp": datetime.now().isoformat(),
            "event_type": "DAILY_SUMMARY",
            "date": date,
            "total_trades": total_trades,
            "winning_trades": winning_trades,
            "losing_trades": total_trades - winning_trades,
            "win_rate": round(win_rate, 2),
            "total_pnl": round(total_pnl, 2),
            "mode": mode,
            "metadata": kwargs
        }
        
        pnl_emoji = "🎉" if total_pnl > 0 else "📉"
        self.logger.info(
            f"{pnl_emoji} DAILY SUMMARY | {date} | "
            f"Trades: {total_trades} | Win Rate: {win_rate:.1f}% | "
            f"P&L: ₹{total_pnl:+,.2f}"
        )
        
        self._write_json_line(entry)
        return entry
    
    def _write_json_line(self, entry: Dict[str, Any]):
        """Write entry as JSON line to the log file."""
        try:
            # Get the file handler and write directly
            for handler in self.logger.handlers:
                if isinstance(handler, RotatingFileHandler):
                    handler.stream.write(json.dumps(entry, default=str) + "\n")
                    handler.stream.flush()
                    break
        except Exception as e:
            # Fallback: write to daily file
            try:
                today = datetime.now().strftime("%Y%m%d")
                daily_file = self.log_dir / f"trades_{today}.jsonl"
                with open(daily_file, "a", encoding="utf-8") as f:
                    f.write(json.dumps(entry, default=str) + "\n")
            except Exception as e2:
                # 🛡️ v9.2: Log failure instead of silent swallow
                # Don't use self.logger here to avoid recursion
                logging.getLogger(__name__).error(
                    f"⚠️ Trade log write failed: primary={e}, fallback={e2}"
                )
    
    def _format_duration(self, seconds: float) -> str:
        """Format duration in human-readable format."""
        if seconds is None:
            return "N/A"
        
        hours = int(seconds // 3600)
        minutes = int((seconds % 3600) // 60)
        secs = int(seconds % 60)
        
        if hours > 0:
            return f"{hours}h {minutes}m"
        elif minutes > 0:
            return f"{minutes}m {secs}s"
        else:
            return f"{secs}s"

    def export_trades(
        self,
        start_date: str = None,
        end_date: str = None,
        event_types: list = None,
        mode: str = None,
        format: str = "json"
    ) -> dict:
        """
        📊 TRADE JOURNAL EXPORT (v9.1)
        
        Export trade history with filtering options.
        
        Args:
            start_date: Filter from date (YYYY-MM-DD)
            end_date: Filter to date (YYYY-MM-DD)
            event_types: Filter by event types (e.g., ['POSITION_CLOSED', 'ORDER_PLACED'])
            mode: Filter by mode ('LIVE' or 'PAPER')
            format: Output format ('json' or 'csv')
        
        Returns:
            dict with 'trades' list and 'summary' stats
        """
        trades = []
        
        # Read from all JSONL files in log directory
        try:
            for log_file in sorted(self.log_dir.glob("*.jsonl")):
                with open(log_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        try:
                            entry = json.loads(line.strip())
                            
                            # Apply filters
                            if start_date:
                                entry_date = entry.get('timestamp', '')[:10]
                                if entry_date < start_date:
                                    continue
                            
                            if end_date:
                                entry_date = entry.get('timestamp', '')[:10]
                                if entry_date > end_date:
                                    continue
                            
                            if event_types and entry.get('event_type') not in event_types:
                                continue
                            
                            if mode and entry.get('mode') != mode:
                                continue
                            
                            trades.append(entry)
                        except json.JSONDecodeError:
                            continue
        except Exception as e:
            self.logger.error(f"Error reading trade logs: {e}")
        
        # Calculate summary statistics
        summary = self._calculate_export_summary(trades)
        
        if format == "csv":
            return {
                "csv": self._trades_to_csv(trades),
                "summary": summary,
                "count": len(trades)
            }
        
        return {
            "trades": trades,
            "summary": summary,
            "count": len(trades)
        }

    def _calculate_export_summary(self, trades: list) -> dict:
        """Calculate summary statistics for exported trades."""
        closed_positions = [t for t in trades if t.get('event_type') == 'POSITION_CLOSED']
        
        if not closed_positions:
            return {
                "total_trades": 0,
                "winning_trades": 0,
                "losing_trades": 0,
                "win_rate": 0,
                "total_pnl": 0,
                "avg_pnl": 0,
                "max_win": 0,
                "max_loss": 0,
                "avg_duration_seconds": 0
            }
        
        pnls = [t.get('metadata', {}).get('pnl', 0) or t.get('pnl', 0) for t in closed_positions]
        durations = [t.get('metadata', {}).get('duration_seconds', 0) for t in closed_positions if t.get('metadata', {}).get('duration_seconds')]
        
        winning = [p for p in pnls if p > 0]
        losing = [p for p in pnls if p <= 0]
        
        return {
            "total_trades": len(closed_positions),
            "winning_trades": len(winning),
            "losing_trades": len(losing),
            "win_rate": round(len(winning) / len(closed_positions) * 100, 2) if closed_positions else 0,
            "total_pnl": round(sum(pnls), 2),
            "avg_pnl": round(sum(pnls) / len(pnls), 2) if pnls else 0,
            "max_win": round(max(pnls), 2) if pnls else 0,
            "max_loss": round(min(pnls), 2) if pnls else 0,
            "avg_duration_seconds": round(sum(durations) / len(durations), 2) if durations else 0
        }

    def _trades_to_csv(self, trades: list) -> str:
        """Convert trades to CSV format."""
        if not trades:
            return "timestamp,event_type,symbol,side,quantity,price,value,mode,pnl\n"
        
        lines = ["timestamp,event_type,symbol,side,quantity,price,value,mode,pnl"]
        
        for t in trades:
            pnl = t.get('metadata', {}).get('pnl', '') or t.get('pnl', '')
            line = f"{t.get('timestamp', '')},{t.get('event_type', '')},{t.get('symbol', '')}," \
                   f"{t.get('side', '')},{t.get('quantity', '')},{t.get('price', '')}," \
                   f"{t.get('value', '')},{t.get('mode', '')},{pnl}"
            lines.append(line)
        
        return "\n".join(lines)


# Global singleton instance
_trade_logger: Optional[TradeLogger] = None


def get_trade_logger() -> TradeLogger:
    """Get or create the global trade logger instance."""
    global _trade_logger
    if _trade_logger is None:
        _trade_logger = TradeLogger()
    return _trade_logger
