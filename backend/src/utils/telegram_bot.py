"""
📱 TELEGRAM BOT COMMAND HANDLER v1.0
====================================
Remote control your QuantAlgo trading app via Telegram commands.

Commands:
- /status - Get current system status
- /position - Show active trade details
- /pnl - Today's P&L summary
- /pause - Pause trading (no new entries)
- /resume - Resume trading
- /exit - Force exit current position
- /mode - Show PAPER/LIVE mode
- /stats - Show today's trade statistics
- /help - List all commands
"""

import os
import time
import threading
import logging
import requests
from datetime import datetime
from typing import Optional, Callable, Dict, Any
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


class TelegramBotHandler:
    """
    📱 Telegram Bot Command Handler
    
    Listens for commands and executes actions on the trading system.
    """
    
    def __init__(self, trading_engine=None, websocket_handler=None):
        self.token = os.getenv('TELEGRAM_BOT_TOKEN') or os.getenv('TELEGRAM_TOKEN')
        self.chat_id = os.getenv('TELEGRAM_CHAT_ID')
        self.enabled = bool(self.token and self.chat_id)
        
        # Trading system references
        self.trading_engine = trading_engine
        self.ws_handler = websocket_handler
        
        # Bot state
        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._last_update_id = 0
        self._poll_interval = 2  # seconds
        
        # Trading control state
        self.trading_paused = False
        self._force_exit_requested = None  # For force exit via Telegram
        
        # Auto-push notification state
        self._auto_push_thread: Optional[threading.Thread] = None
        self._last_position_update = 0
        self._last_hourly_update = 0
        self._last_pnl_alert = 0
        self._pnl_alert_thresholds = [500, 1000, 2000, 5000]  # Alert at these P&L levels
        self._alerted_thresholds: set = set()
        
        # Command handlers
        self._commands: Dict[str, Callable] = {
            '/start': self._cmd_start,
            '/help': self._cmd_help,
            '/status': self._cmd_status,
            '/position': self._cmd_position,
            '/pnl': self._cmd_pnl,
            '/pause': self._cmd_pause,
            '/resume': self._cmd_resume,
            '/exit': self._cmd_exit,
            '/mode': self._cmd_mode,
            '/stats': self._cmd_stats,
            '/health': self._cmd_health,
            '/dashboard': self._cmd_dashboard,
            '/app': self._cmd_dashboard,
            # 🧠 Brain commands
        }
        
        if self.enabled:
            logger.info("📱 Telegram Bot Handler initialized")
        else:
            logger.warning("📱 Telegram Bot Handler disabled - missing credentials")
    
    def set_trading_engine(self, engine):
        """Set reference to live trading engine"""
        self.trading_engine = engine
    
    def set_live_engine(self, engine):
        """Alias for set_trading_engine (compatibility)"""
        self.trading_engine = engine
        
    def set_websocket_handler(self, handler):
        """Set reference to websocket handler"""
        self.ws_handler = handler
    
    def is_trading_allowed(self) -> bool:
        """Check if trading is allowed (not paused via Telegram)"""
        return not self.trading_paused
    
    def check_force_exit(self) -> str | None:
        """Check if force exit was requested. Returns option_type ('CE'/'PE') or None."""
        if self._force_exit_requested:
            exit_type = self._force_exit_requested
            self._force_exit_requested = None  # Clear after reading
            return exit_type
        return None
    
    def request_force_exit(self, option_type: str):
        """Request force exit for a position"""
        self._force_exit_requested = option_type
    
    def start(self):
        """Start the bot polling thread"""
        if not self.enabled:
            logger.warning("Cannot start Telegram bot - not enabled")
            return False
            
        if self._running:
            logger.info("Telegram bot already running")
            return True
            
        self._running = True
        self._thread = threading.Thread(target=self._poll_loop, daemon=True)
        self._thread.start()
        logger.info("📱 Telegram Bot started - listening for commands")
        
        # Send startup message
        self._send_message(
            "🤖 <b>QuantAlgo Bot Online!</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "I'm ready to receive commands.\n"
            "Type /help to see available commands.\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        # Start auto-push notification thread
        self._auto_push_thread = threading.Thread(target=self._auto_push_loop, daemon=True)
        self._auto_push_thread.start()
        logger.info("📱 Auto-push notifications started")
        
        return True
    
    def stop(self):
        """Stop the bot polling thread"""
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        if self._auto_push_thread:
            self._auto_push_thread.join(timeout=5)
        logger.info("📱 Telegram Bot stopped")
    
    # ============================================
    # 🔔 AUTO-PUSH NOTIFICATIONS
    # ============================================
    
    def _auto_push_loop(self):
        """Background loop for automatic notifications"""
        logger.info("📱 Auto-push loop started")
        
        while self._running:
            try:
                now = time.time()
                current_hour = datetime.now().hour
                
                # Only send during market hours (9:00 - 15:30 IST)
                is_market_hours = 9 <= current_hour < 16
                
                if is_market_hours and self.trading_engine:
                    # Position update every 5 minutes if we have a position
                    if now - self._last_position_update > 300:  # 5 minutes
                        self._auto_position_update()
                        self._last_position_update = now
                    
                    # P&L threshold alerts
                    self._check_pnl_alerts()
                    
                    # Hourly summary
                    if now - self._last_hourly_update > 3600:  # 1 hour
                        self._auto_hourly_summary()
                        self._last_hourly_update = now
                
            except Exception as e:
                logger.debug(f"Auto-push error: {e}")
            
            time.sleep(30)  # Check every 30 seconds
    
    def _position_mark(self, gt) -> Dict[str, Any]:
        """Resolve live mark/qty/PnL without assuming gt.current_price exists."""
        entry = float(getattr(gt, 'entry_price', None) or getattr(gt, 'trade_entry_price', None) or 0)
        qty = int(getattr(gt, 'trade_quantity', None) or 0)
        symbol = getattr(gt, 'trade_symbol', None)
        mark = entry
        pnl = 0.0

        paper = None
        try:
            parent = getattr(gt, 'parent_mcx', None) or getattr(self.trading_engine, 'parent_mcx', None)
            if parent is not None:
                paper = getattr(parent, 'paper_trader', None)
            if paper is None and self.ws_handler is not None:
                app = getattr(self.ws_handler, 'app', None)
                paper = getattr(app, 'paper_trader', None) if app is not None else None
            if paper is None and self.trading_engine is not None:
                paper = getattr(self.trading_engine, 'paper_trader', None)
        except Exception:
            paper = None

        try:
            if paper and hasattr(paper, 'positions'):
                positions = paper.positions or {}
                pos = None
                if symbol and symbol in positions:
                    pos = positions[symbol]
                elif positions:
                    # Fall back to first open position matching CE/PE leg
                    leg = (getattr(gt, 'current_trade', None) or '').upper()
                    for sym, p in positions.items():
                        if leg and str(sym).upper().endswith(leg):
                            pos = p
                            symbol = sym
                            break
                    if pos is None:
                        sym, pos = next(iter(positions.items()))
                        symbol = sym
                if pos:
                    mark = float(pos.get('current_price') or pos.get('avg_price') or entry or 0)
                    entry = float(pos.get('avg_price') or entry or 0)
                    qty = int(pos.get('qty') or qty or 0)
                    if pos.get('pnl') is not None:
                        pnl = float(pos.get('pnl') or 0)
                    elif entry and qty:
                        pnl = (mark - entry) * qty
        except Exception as e:
            logger.debug(f"position mark from paper failed: {e}")

        if pnl == 0.0 and entry and qty and mark:
            pnl = (mark - entry) * qty
        pnl_pct = ((mark - entry) / entry * 100.0) if entry else 0.0
        return {
            'symbol': symbol,
            'entry': entry,
            'mark': mark,
            'qty': qty,
            'pnl': pnl,
            'pnl_pct': pnl_pct,
        }

    def _auto_position_update(self):
        """Send automatic position update if we have an open position"""
        if not self.trading_engine or not hasattr(self.trading_engine, 'global_trader'):
            return
            
        gt = self.trading_engine.global_trader
        if not gt.current_trade:
            return  # No position, skip
        
        emoji = "📈" if gt.current_trade == "CE" else "📉"
        m = self._position_mark(gt)
        entry_price = m['entry']
        current_price = m['mark']
        pnl = m['pnl']
        pnl_pct = m['pnl_pct']
        
        duration = ""
        if gt.trade_entry_time:
            dur_sec = time.time() - gt.trade_entry_time
            mins, secs = divmod(int(dur_sec), 60)
            duration = f"{mins}m {secs}s"
        
        pnl_emoji = "🟢" if pnl >= 0 else "🔴"
        pnl_str = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"
        
        self._send_message(
            f"📊 <b>POSITION UPDATE</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Type:</b> {gt.current_trade}\n"
            f"<b>Entry:</b> ₹{entry_price:,.2f}\n"
            f"<b>Current:</b> ₹{current_price:,.2f}\n"
            f"<b>P&L:</b> {pnl_emoji} {pnl_str} ({pnl_pct:+.2f}%)\n"
            f"<b>Duration:</b> {duration}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
    
    def _check_pnl_alerts(self):
        """Check and send P&L threshold alerts"""
        if not self.trading_engine or not hasattr(self.trading_engine, 'global_trader'):
            return
            
        gt = self.trading_engine.global_trader
        if not gt.current_trade or not gt.entry_price:
            return
        
        m = self._position_mark(gt)
        pnl = m['pnl']
        
        for threshold in self._pnl_alert_thresholds:
            # Profit alert
            if pnl >= threshold and f"+{threshold}" not in self._alerted_thresholds:
                self._alerted_thresholds.add(f"+{threshold}")
                self._send_message(
                    f"💰 <b>PROFIT ALERT!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"P&L crossed <b>+₹{threshold:,}</b>!\n"
                    f"Current P&L: <b>+₹{pnl:,.2f}</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"Consider booking profits 📈\n"
                    f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
                )
            
            # Loss alert
            if pnl <= -threshold and f"-{threshold}" not in self._alerted_thresholds:
                self._alerted_thresholds.add(f"-{threshold}")
                self._send_message(
                    f"⚠️ <b>LOSS ALERT!</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"P&L crossed <b>-₹{threshold:,}</b>!\n"
                    f"Current P&L: <b>-₹{abs(pnl):,.2f}</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"Review position! Use /exit to close.\n"
                    f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
                )
    
    def _auto_hourly_summary(self):
        """Send hourly trading summary"""
        now = datetime.now()
        
        # Get stats
        mode = "UNKNOWN"
        position = "None"
        daily_pnl = 0
        
        if self.trading_engine:
            mode = "LIVE" if getattr(self.trading_engine, 'is_live_trading', False) else "PAPER"
            if hasattr(self.trading_engine, 'global_trader'):
                gt = self.trading_engine.global_trader
                if gt.current_trade:
                    position = gt.current_trade
        
        try:
            from utils.notifier import NotificationManager
            notifier = NotificationManager()
            daily_pnl = notifier._daily_pnl
        except (AttributeError, ImportError, RuntimeError) as e:
            logger.debug(f"Could not get daily P&L from NotificationManager: {e}")
        
        pnl_emoji = "🟢" if daily_pnl >= 0 else "🔴"
        pnl_str = f"+₹{daily_pnl:,.2f}" if daily_pnl >= 0 else f"-₹{abs(daily_pnl):,.2f}"
        
        self._send_message(
            f"⏰ <b>HOURLY UPDATE</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Time:</b> {now.strftime('%H:%M')}\n"
            f"<b>Mode:</b> {mode}\n"
            f"<b>Position:</b> {position}\n"
            f"<b>Day P&L:</b> {pnl_emoji} {pnl_str}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Trading {'⏸️ PAUSED' if self.trading_paused else '▶️ ACTIVE'}"
        )
    
    def reset_pnl_alerts(self):
        """Reset P&L alert thresholds (call when position closes)"""
        self._alerted_thresholds.clear()
    
    def _poll_loop(self):
        """Main polling loop for updates"""
        logger.info("📱 Telegram bot poll loop started")
        poll_count = 0
        while self._running:
            try:
                updates = self._get_updates()
                poll_count += 1
                if updates:
                    logger.info(f"📱 Received {len(updates)} update(s)")
                for update in updates:
                    self._handle_update(update)
                # Log every 30 polls (about 1 minute) to confirm bot is alive
                if poll_count % 30 == 0:
                    logger.debug(f"📱 Telegram bot alive - {poll_count} polls completed")
            except Exception as e:
                logger.error(f"Telegram poll error: {e}")
            
            time.sleep(self._poll_interval)
        logger.info("📱 Telegram bot poll loop stopped")
    
    def _get_updates(self) -> list:
        """Get new updates from Telegram"""
        url = f"https://api.telegram.org/bot{self.token}/getUpdates"
        params = {
            'offset': self._last_update_id + 1,
            'timeout': 10,
            'allowed_updates': ['message']
        }
        
        try:
            response = requests.get(url, params=params, timeout=15)
            data = response.json()
            
            if data.get('ok'):
                updates = data.get('result', [])
                if updates:
                    self._last_update_id = updates[-1]['update_id']
                return updates
        except Exception as e:
            logger.debug(f"Get updates error: {e}")
        
        return []
    
    def _handle_update(self, update: dict):
        """Handle a single update"""
        message = update.get('message', {})
        chat_id = str(message.get('chat', {}).get('id', ''))
        text = message.get('text', '').strip()
        
        logger.info(f"📱 Received message from chat {chat_id}: {text[:50]}")
        
        # Security: Only respond to authorized chat
        if chat_id != str(self.chat_id):
            logger.warning(f"Unauthorized chat attempt from: {chat_id} (expected: {self.chat_id})")
            return
        
        if not text:
            return
            
        # Parse command
        cmd = text.split()[0].lower()
        args = text.split()[1:] if len(text.split()) > 1 else []
        
        logger.info(f"📱 Processing command: {cmd}")
        
        # Execute command
        if cmd in self._commands:
            try:
                logger.info(f"📱 Executing command handler for: {cmd}")
                self._commands[cmd](args)
            except Exception as e:
                logger.error(f"Command error {cmd}: {e}")
                self._send_message(f"❌ Error executing {cmd}: {str(e)}")
        elif text.startswith('/'):
            self._send_message(f"❓ Unknown command: {cmd}\nType /help for available commands.")
    
    def _send_message(self, text: str) -> bool:
        """Send a message to the authorized chat"""
        if not self.enabled:
            return False
            
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {
            'chat_id': self.chat_id,
            'text': text,
            'parse_mode': 'HTML',
            'disable_web_page_preview': True
        }
        
        try:
            response = requests.post(url, json=payload, timeout=10)
            return response.json().get('ok', False)
        except Exception as e:
            logger.error(f"Send message error: {e}")
            return False
    
    # ============================================
    # 📱 COMMAND HANDLERS
    # ============================================
    
    def _cmd_start(self, args):
        """Handle /start command"""
        self._send_message(
            "🤖 <b>Welcome to QuantAlgo Bot!</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Control your trading system remotely.\n\n"
            "Type /help to see all commands."
        )
    
    def _cmd_help(self, args):
        """Handle /help command"""
        self._send_message(
            "📱 <b>AVAILABLE COMMANDS</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>📊 Information:</b>\n"
            "/status - System status\n"
            "/position - Active trade details\n"
            "/pnl - Today's P&L\n"
            "/stats - Trade statistics\n"
            "/mode - Current trading mode\n"
            "/health - System health check\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>🧠 AI Brain:</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>⚙️ Control:</b>\n"
            "/pause - Pause trading\n"
            "/resume - Resume trading\n"
            "/exit - Force exit position\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "<b>📱 Mini App:</b>\n"
            "/dashboard - Open trading dashboard\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "/help - Show this message"
        )
    
    def _cmd_status(self, args):
        """Handle /status command"""
        status_parts = ["📊 <b>SYSTEM STATUS</b>\n━━━━━━━━━━━━━━━━━━"]
        
        # Trading state
        if self.trading_paused:
            status_parts.append("⏸️ <b>Trading:</b> PAUSED")
        else:
            status_parts.append("▶️ <b>Trading:</b> ACTIVE")
        
        # Mode
        mode = "UNKNOWN"
        if self.trading_engine:
            mode = "LIVE" if getattr(self.trading_engine, 'is_live_trading', False) else "PAPER"
        status_parts.append(f"📋 <b>Mode:</b> {mode}")
        
        # Current position
        position = "None"
        entry_price = None
        current_pnl = 0
        
        if self.trading_engine and hasattr(self.trading_engine, 'global_trader'):
            gt = self.trading_engine.global_trader
            if gt.current_trade:
                m = self._position_mark(gt)
                position = f"{gt.current_trade} ({m.get('symbol') or gt.trade_symbol or 'N/A'})"
                entry_price = m['entry']
                current_pnl = m['pnl']
        
        status_parts.append(f"📈 <b>Position:</b> {position}")
        
        if entry_price:
            pnl_emoji = "🟢" if current_pnl >= 0 else "🔴"
            pnl_str = f"+₹{current_pnl:,.2f}" if current_pnl >= 0 else f"-₹{abs(current_pnl):,.2f}"
            status_parts.append(f"💰 <b>Unrealized P&L:</b> {pnl_emoji} {pnl_str}")
        
        status_parts.append(f"━━━━━━━━━━━━━━━━━━\n⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>")
        
        self._send_message("\n".join(status_parts))
    
    def _cmd_position(self, args):
        """Handle /position command"""
        if not self.trading_engine or not hasattr(self.trading_engine, 'global_trader'):
            self._send_message("❌ Trading engine not available")
            return
            
        gt = self.trading_engine.global_trader
        
        if not gt.current_trade:
            self._send_message(
                "📊 <b>POSITION</b>\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "No active position\n"
                f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
            )
            return
        
        emoji = "📈" if gt.current_trade == "CE" else "📉"
        m = self._position_mark(gt)
        entry_price = m['entry']
        current_price = m['mark']
        pnl = m['pnl']
        pnl_pct = m['pnl_pct']
        
        duration = ""
        if gt.trade_entry_time:
            dur_sec = time.time() - gt.trade_entry_time
            mins, secs = divmod(int(dur_sec), 60)
            duration = f"{mins}m {secs}s"
        
        pnl_emoji = "🟢" if pnl >= 0 else "🔴"
        pnl_str = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"
        
        self._send_message(
            f"{emoji} <b>ACTIVE POSITION</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Type:</b> {gt.current_trade}\n"
            f"<b>Symbol:</b> <code>{m.get('symbol') or gt.trade_symbol or 'N/A'}</code>\n"
            f"<b>Qty:</b> {m.get('qty') or getattr(gt, 'trade_quantity', '-')}\n"
            f"<b>Entry:</b> ₹{entry_price:,.2f}\n"
            f"<b>Current:</b> ₹{current_price:,.2f}\n"
            f"<b>P&L:</b> {pnl_emoji} {pnl_str} ({pnl_pct:+.2f}%)\n"
            f"<b>Duration:</b> {duration}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
    
    def _cmd_pnl(self, args):
        """Handle /pnl command"""
        # Get from notifier's daily tracking
        try:
            from utils.notifier import NotificationManager
            notifier = NotificationManager()
            
            daily_pnl = notifier._daily_pnl
            trades = list(notifier._daily_trades)
            
            total_trades = len([t for t in trades if t.get('action') == 'EXIT'])
            wins = len([t for t in trades if t.get('action') == 'EXIT' and t.get('pnl', 0) > 0])
            
            pnl_emoji = "💰" if daily_pnl >= 0 else "💸"
            pnl_str = f"+₹{daily_pnl:,.2f}" if daily_pnl >= 0 else f"-₹{abs(daily_pnl):,.2f}"
            
            self._send_message(
                f"💰 <b>TODAY'S P&L</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Net P&L:</b> {pnl_emoji} <b>{pnl_str}</b>\n"
                f"<b>Trades:</b> {total_trades}\n"
                f"<b>Wins:</b> {wins} 🟢\n"
                f"<b>Losses:</b> {total_trades - wins} 🔴\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
            )
        except Exception as e:
            self._send_message(f"❌ Error getting P&L: {e}")
    
    def _cmd_pause(self, args):
        """Handle /pause command"""
        self.trading_paused = True
        
        # Set pause flag on trading engine if available
        if self.trading_engine:
            self.trading_engine.trading_paused = True
        
        self._send_message(
            "⏸️ <b>TRADING PAUSED</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "No new trades will be opened.\n"
            "Existing positions will be managed.\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Type /resume to continue trading.\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
    
    def _cmd_resume(self, args):
        """Handle /resume command"""
        self.trading_paused = False
        
        # Clear pause flag on trading engine if available
        if self.trading_engine:
            self.trading_engine.trading_paused = False
        
        self._send_message(
            "▶️ <b>TRADING RESUMED</b>\n"
            "━━━━━━━━━━━━━━━━━━\n"
            "Trading is now active.\n"
            "New signals will be processed.\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
    
    def _cmd_exit(self, args):
        """Handle /exit command - Force exit current position"""
        if not self.trading_engine or not hasattr(self.trading_engine, 'global_trader'):
            self._send_message("❌ Trading engine not available")
            return
            
        gt = self.trading_engine.global_trader
        
        if not gt.current_trade:
            self._send_message(
                "ℹ️ <b>NO POSITION TO EXIT</b>\n"
                "There is no active position.\n"
                f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
            )
            return
        
        option_type = gt.current_trade
        symbol = gt.trade_symbol or f"NIFTY_{option_type}"
        
        self._send_message(
            f"⚠️ <b>FORCE EXIT INITIATED</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Exiting:</b> {option_type} ({symbol})\n"
            f"<b>Reason:</b> Manual Telegram command\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"Processing...\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        # Trigger exit through websocket handler
        try:
            if self.ws_handler and hasattr(self.ws_handler, '_handle_signal'):
                m = self._position_mark(gt)
                current_price = m['mark'] or gt.entry_price
                self.ws_handler._handle_signal(option_type, 'EXIT', tick_price=current_price)
                
                self._send_message(
                    f"✅ <b>EXIT SIGNAL SENT</b>\n"
                    f"Position exit initiated for {option_type}.\n"
                    f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
                )
            else:
                self._send_message("❌ Cannot trigger exit - handler not available")
        except Exception as e:
            self._send_message(f"❌ Exit failed: {e}")
    
    def _cmd_mode(self, args):
        """Handle /mode command"""
        mode = "UNKNOWN"
        if self.trading_engine:
            mode = "🔴 LIVE" if getattr(self.trading_engine, 'is_live_trading', False) else "🟡 PAPER"
        
        self._send_message(
            f"📋 <b>TRADING MODE</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Current Mode:</b> {mode}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
    
    def _cmd_stats(self, args):
        """Handle /stats command"""
        try:
            from utils.notifier import NotificationManager
            notifier = NotificationManager()
            
            trades = list(notifier._daily_trades)
            signals = list(notifier._daily_signals)
            
            total_trades = len([t for t in trades if t.get('action') == 'EXIT'])
            wins = len([t for t in trades if t.get('action') == 'EXIT' and t.get('pnl', 0) > 0])
            losses = total_trades - wins
            win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
            
            # Calculate average win/loss
            win_pnls = [t.get('pnl', 0) for t in trades if t.get('action') == 'EXIT' and t.get('pnl', 0) > 0]
            loss_pnls = [t.get('pnl', 0) for t in trades if t.get('action') == 'EXIT' and t.get('pnl', 0) < 0]
            
            avg_win = sum(win_pnls) / len(win_pnls) if win_pnls else 0
            avg_loss = sum(loss_pnls) / len(loss_pnls) if loss_pnls else 0
            
            self._send_message(
                f"📊 <b>TODAY'S STATISTICS</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Signals Generated:</b> {len(signals)}\n"
                f"<b>Trades Executed:</b> {total_trades}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Wins:</b> {wins} 🟢\n"
                f"<b>Losses:</b> {losses} 🔴\n"
                f"<b>Win Rate:</b> {win_rate:.1f}%\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Avg Win:</b> +₹{avg_win:,.2f}\n"
                f"<b>Avg Loss:</b> -₹{abs(avg_loss):,.2f}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
            )
        except Exception as e:
            self._send_message(f"❌ Error getting stats: {e}")
    
    def _cmd_health(self, args):
        """Handle /health command"""
        health_parts = ["🏥 <b>SYSTEM HEALTH</b>\n━━━━━━━━━━━━━━━━━━"]
        
        # Check trading engine
        if self.trading_engine:
            health_parts.append("✅ Trading Engine: OK")
        else:
            health_parts.append("❌ Trading Engine: Not connected")
        
        # Check websocket handler
        if self.ws_handler:
            health_parts.append("✅ WebSocket Handler: OK")
        else:
            health_parts.append("❌ WebSocket Handler: Not connected")
        
        # Check Redis (if available)
        try:
            import redis
            redis_url = os.getenv('REDIS_URL')
            if redis_url:
                r = redis.Redis.from_url(redis_url, socket_connect_timeout=2)
            else:
                r = redis.Redis(
                    host=os.getenv('REDIS_HOST', 'localhost'),
                    port=int(os.getenv('REDIS_PORT', '6379')),
                    password=os.getenv('REDIS_PASSWORD') or None,
                    db=0,
                    socket_connect_timeout=2,
                )
            r.ping()
            health_parts.append("✅ Redis: OK")
        except (redis.ConnectionError, redis.TimeoutError, OSError) as e:
            logger.debug(f"Redis health check failed: {e}")
            health_parts.append("⚠️ Redis: Not available")
        
        # Trading state
        if self.trading_paused:
            health_parts.append("⏸️ Trading: PAUSED")
        else:
            health_parts.append("▶️ Trading: ACTIVE")
        
        health_parts.append(f"━━━━━━━━━━━━━━━━━━\n⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>")
        
        self._send_message("\n".join(health_parts))
    

    # Brain/AI Telegram commands removed.

    def _app_base_url(self) -> str:
        """Live frontend URL (never hardcode expired quantalgo.info)."""
        raw = (
            os.getenv('QUANTALGO_APP_URL')
            or os.getenv('FRONTEND_URL')
            or os.getenv('PUBLIC_APP_URL')
            or 'https://quantalgo.rudrapriyam.in'
        ).strip().rstrip('/')
        if 'quantalgo.info' in raw.lower():
            logger.warning("Ignoring expired quantalgo.info app URL; using rudrapriyam.in")
            return 'https://quantalgo.rudrapriyam.in'
        return raw or 'https://quantalgo.rudrapriyam.in'

    def _cmd_dashboard(self, args):
        """Handle /dashboard — open live app (browser links; Mini App needs BotFather domain)."""
        base = self._app_base_url()
        # Prefer url (opens in browser) over web_app so an expired/parked Mini App
        # domain in BotFather cannot strand the user on GoDaddy parking.
        api = f"https://api.telegram.org/bot{self.token}/sendMessage"
        payload = {
            'chat_id': self.chat_id,
            'text': (
                '📊 <b>QuantAlgo Dashboard</b>\n'
                '━━━━━━━━━━━━━━━━━━\n'
                f'App: <code>{base}</code>\n'
                'Tap a button to open.'
            ),
            'parse_mode': 'HTML',
            'reply_markup': {
                'inline_keyboard': [[
                    {'text': '📊 Open Dashboard', 'url': base},
                ], [
                    {'text': '📈 Strategy', 'url': f'{base}/strategy'},
                    {'text': '📄 Paper Trade', 'url': f'{base}/paper-trade'},
                ], [
                    {'text': '📡 Signal Analysis', 'url': f'{base}/signal-analysis'},
                    {'text': '📉 Trade Analytics', 'url': f'{base}/trade-analytics'},
                ]]
            }
        }

        try:
            response = requests.post(api, json=payload, timeout=10)
            if not response.json().get('ok'):
                self._send_message(f"❌ Failed to send dashboard buttons\nOpen: {base}")
        except Exception as e:
            logger.error(f"Dashboard command error: {e}")
            self._send_message(f"❌ Error: {e}\nOpen: {base}")


# Global instance
_bot_instance: Optional[TelegramBotHandler] = None


def get_telegram_bot() -> TelegramBotHandler:
    """Get or create the global Telegram bot instance"""
    global _bot_instance
    if _bot_instance is None:
        _bot_instance = TelegramBotHandler()
    return _bot_instance


def start_telegram_bot(trading_engine=None, websocket_handler=None) -> TelegramBotHandler:
    """Start the Telegram bot with trading system references"""
    bot = get_telegram_bot()
    if trading_engine:
        bot.set_trading_engine(trading_engine)
    if websocket_handler:
        bot.set_websocket_handler(websocket_handler)
    bot.start()
    return bot
