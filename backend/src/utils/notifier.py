"""
🔔 NOTIFICATION MANAGER v2.0
============================
Advanced notification system for QuantAlgo Trading Platform

Features:
- Telegram notifications with rich formatting
- Email alerts
- Signal confirmation alerts
- Reversal flip notifications
- Daily summary reports
- Rate limiting to prevent spam
- Message queue for reliability
"""

import requests
import logging
import time
import threading
from queue import Queue, Empty
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from dotenv import load_dotenv
from collections import deque
import json

load_dotenv()

class NotificationManager:
    """
    🔔 Advanced Notification Manager v2.0
    
    Supports:
    - Telegram (with rate limiting)
    - Email
    - Message queue for reliability
    - Daily summaries
    - Trade alerts with P&L tracking
    """
    
    def __init__(self):
        # Telegram settings - check both possible env var names
        self.telegram_token = os.getenv('TELEGRAM_TOKEN') or os.getenv('TELEGRAM_BOT_TOKEN')
        self.telegram_chat_id = os.getenv('TELEGRAM_CHAT_ID')
        self.telegram_enabled = bool(self.telegram_token and self.telegram_chat_id)
        
        # Email settings
        self.email_user = os.getenv('GMAIL_USER')
        self.email_pass = os.getenv('GMAIL_PASS')
        self.email_enabled = bool(self.email_user and self.email_pass)
        
        # Rate limiting
        self._last_telegram_time = 0
        self._telegram_rate_limit = 1.0  # seconds between messages
        self._message_queue = Queue()
        self._queue_thread = None
        self._running = False
        
        # Daily tracking - 🛡️ v9.3: Use bounded deques to prevent memory leaks
        # Max 500 trades/signals per day should be more than enough
        from collections import deque
        self._daily_trades: deque = deque(maxlen=500)
        self._daily_signals: deque = deque(maxlen=500)
        self._daily_pnl = 0.0
        self._session_start = datetime.now()
        
        # Notification preferences
        self.notify_on_signal_building = False  # Too spammy
        self.notify_on_signal_confirmed = True
        self.notify_on_trade_entry = True
        self.notify_on_trade_exit = True
        self.notify_on_flip = True
        self.notify_on_error = True
        self.notify_daily_summary = True
        
        self.setup_logging()
        self._start_queue_processor()
        
        # Debug environment variables (without exposing actual values)
        self.logger.debug(f"Telegram token present: {bool(self.telegram_token)}")
        self.logger.debug(f"Telegram chat ID present: {bool(self.telegram_chat_id)}")
        self.logger.debug(f"Email user present: {bool(self.email_user)}")
        self.logger.debug(f"Email pass present: {bool(self.email_pass)}")
        self.logger.debug(f"Telegram enabled: {self.telegram_enabled}")
        self.logger.debug(f"Email enabled: {self.email_enabled}")

    def setup_logging(self):
        self.logger = logging.getLogger(__name__)

    def _start_queue_processor(self):
        """Start background thread for message queue processing"""
        if self._queue_thread is None or not self._queue_thread.is_alive():
            self._running = True
            self._queue_thread = threading.Thread(target=self._process_queue, daemon=True)
            self._queue_thread.start()
            self.logger.debug("Notification queue processor started")

    def _process_queue(self):
        """Process messages from queue with rate limiting"""
        while self._running:
            try:
                msg_data = self._message_queue.get(timeout=1.0)
                if msg_data is None:
                    continue
                    
                msg_type = msg_data.get('type', 'telegram')
                
                if msg_type == 'telegram':
                    # Rate limit
                    elapsed = time.time() - self._last_telegram_time
                    if elapsed < self._telegram_rate_limit:
                        time.sleep(self._telegram_rate_limit - elapsed)
                    
                    self._send_telegram_direct(msg_data['message'])
                    self._last_telegram_time = time.time()
                    
                elif msg_type == 'email':
                    self._send_email_direct(msg_data['subject'], msg_data['body'], msg_data['to'])
                    
            except Empty:
                continue
            except Exception as e:
                self.logger.error(f"Queue processor error: {e}")

    def _send_telegram_direct(self, message: str) -> bool:
        """Direct telegram send (internal use)"""
        if not self.telegram_enabled:
            return False

        url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
        
        payload = {
            'chat_id': self.telegram_chat_id, 
            'text': message,
            'parse_mode': 'HTML',
            'disable_web_page_preview': True
        }

        try:
            response = requests.post(url, json=payload, timeout=10)
            result = response.json()
            
            if result.get('ok'):
                return True
            else:
                # Retry without HTML
                payload['parse_mode'] = None
                response = requests.post(url, json=payload, timeout=10)
                return response.json().get('ok', False)
                    
        except Exception as e:
            self.logger.error(f"Telegram error: {e}")
            return False

    def _send_email_direct(self, subject: str, body: str, to_email: str) -> bool:
        """Direct email send (internal use)"""
        if not self.email_enabled or not to_email:
            return False
        # Gmail 550 daily cap — pause email for rest of day (avoid Error Log flood)
        paused_until = float(getattr(self, '_email_paused_until', 0) or 0)
        if paused_until and time.time() < paused_until:
            self.logger.debug("Email paused (daily send limit); skipping")
            return False

        msg = MIMEMultipart()
        msg['From'] = self.email_user
        msg['To'] = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'html'))

        try:
            with smtplib.SMTP('smtp.gmail.com', 587) as server:
                server.starttls()
                server.login(self.email_user, self.email_pass)
                server.send_message(msg)
            return True
        except Exception as e:
            err = str(e)
            if '550' in err and ('Daily user sending limit' in err or '5.4.5' in err):
                # Pause until next IST midnight-ish (+26h safety)
                self._email_paused_until = time.time() + 26 * 3600
                self.logger.warning(
                    "Gmail daily send limit hit — email alerts paused ~26h (Telegram still OK)"
                )
            else:
                self.logger.error(f"Email error: {e}")
            return False

    def send_telegram(self, message: str, priority: bool = False) -> bool:
        """Queue telegram message (or send immediately if priority)"""
        if not self.telegram_enabled:
            self.logger.debug("Telegram notifications disabled - missing credentials")
            return False
            
        if priority:
            return self._send_telegram_direct(message)
        else:
            self._message_queue.put({'type': 'telegram', 'message': message})
            return True

    def send_email(self, subject: str, body: str, to_email: str = None) -> bool:
        """Queue email message"""
        to = to_email or self.email_user
        if not self.email_enabled or not to:
            self.logger.debug("Email notifications disabled - missing credentials")
            return False
            
        self._message_queue.put({'type': 'email', 'subject': subject, 'body': body, 'to': to})
        return True

    # ============================================
    # 🚀 NEW: SIGNAL NOTIFICATIONS
    # ============================================
    
    def notify_signal_building(self, option_type: str, symbol: str, score: float, 
                                threshold: float, elapsed: float, required: float):
        """Notify when signal is building (rate limited - only if enabled)"""
        if not self.notify_on_signal_building:
            return
            
        pct = (elapsed / required) * 100 if required > 0 else 0
        progress = self._make_progress_bar(pct)
        
        msg = (
            f"⏳ <b>Signal Building</b>\n"
            f"<b>Option:</b> {option_type} ({symbol})\n"
            f"<b>Score:</b> {score:.3f} / {threshold:.3f}\n"
            f"<b>Progress:</b> {progress} {elapsed:.0f}s/{required:.0f}s\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg)

    def notify_signal_confirmed(self, option_type: str, symbol: str, signal: str,
                                 score: float, threshold: float, persistence: float,
                                 price: float):
        """🚀 Notify when signal is CONFIRMED and ready to trade"""
        if not self.notify_on_signal_confirmed:
            return
            
        emoji = "📈" if option_type == "CE" else "📉"
        signal_emoji = "🟢" if signal == "BUY" else "🔴"
        
        msg = (
            f"{signal_emoji} <b>SIGNAL CONFIRMED!</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Signal:</b> {signal}_{option_type}\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Price:</b> ₹{price:,.2f}\n"
            f"<b>Score:</b> {score:.3f} (threshold: {threshold:.3f})\n"
            f"<b>Persisted:</b> {persistence:.0f} seconds ✅\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self._daily_signals.append({
            'time': datetime.now(),
            'type': option_type,
            'signal': signal,
            'score': score,
            'price': price
        })
        
        self.send_telegram(msg, priority=True)

    def notify_reversal_flip(self, from_type: str, to_type: str, from_symbol: str,
                              to_symbol: str, loss: float, opposite_score: float,
                              flip_number: int, max_flips: int):
        """🔄 Notify reversal flip"""
        if not self.notify_on_flip:
            return
            
        from_emoji = "📈" if from_type == "CE" else "📉"
        to_emoji = "📉" if to_type == "PE" else "📈"
        
        msg = (
            f"🔄 <b>REVERSAL FLIP!</b> 🔄\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Exit:</b> {from_emoji} {from_symbol}\n"
            f"<b>Enter:</b> {to_emoji} {to_symbol}\n"
            f"<b>Loss Cut:</b> ₹{abs(loss):,.2f}\n"
            f"<b>New Signal Score:</b> {opposite_score:.3f}\n"
            f"<b>Flips Today:</b> {flip_number}/{max_flips}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)

    def notify_stop_loss_hit(self, option_type: str, symbol: str, entry: float,
                              exit_price: float, loss: float):
        """🛑 Notify stop loss hit"""
        emoji = "📈" if option_type == "CE" else "📉"
        
        msg = (
            f"🛑 <b>STOP LOSS HIT!</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Entry:</b> ₹{entry:,.2f}\n"
            f"<b>Exit:</b> ₹{exit_price:,.2f}\n"
            f"<b>Loss:</b> 💸 -₹{abs(loss):,.2f}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)

    def notify_target_hit(self, option_type: str, symbol: str, entry: float,
                           exit_price: float, profit: float):
        """🎯 Notify target hit"""
        emoji = "📈" if option_type == "CE" else "📉"
        
        msg = (
            f"🎯 <b>TARGET HIT!</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Entry:</b> ₹{entry:,.2f}\n"
            f"<b>Exit:</b> ₹{exit_price:,.2f}\n"
            f"<b>Profit:</b> 💰 +₹{profit:,.2f}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)

    def notify_trailing_stop(self, option_type: str, symbol: str, entry: float,
                              exit_price: float, profit: float, peak_price: float):
        """📈 Notify trailing stop exit"""
        emoji = "📈" if option_type == "CE" else "📉"
        
        msg = (
            f"📉 <b>TRAILING STOP EXIT</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Entry:</b> ₹{entry:,.2f}\n"
            f"<b>Peak:</b> ₹{peak_price:,.2f}\n"
            f"<b>Exit:</b> ₹{exit_price:,.2f}\n"
            f"<b>Profit:</b> 💰 +₹{profit:,.2f}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)

    def notify_daily_summary(self):
        """📊 Send end-of-day summary"""
        if not self.notify_daily_summary:
            return
            
        total_trades = len([t for t in self._daily_trades if t.get('action') == 'EXIT'])
        wins = len([t for t in self._daily_trades if t.get('action') == 'EXIT' and t.get('pnl', 0) > 0])
        losses = total_trades - wins
        win_rate = (wins / total_trades * 100) if total_trades > 0 else 0
        
        pnl_emoji = "💰" if self._daily_pnl >= 0 else "💸"
        pnl_str = f"+₹{self._daily_pnl:,.2f}" if self._daily_pnl >= 0 else f"-₹{abs(self._daily_pnl):,.2f}"
        
        session_duration = datetime.now() - self._session_start
        hours, remainder = divmod(session_duration.seconds, 3600)
        minutes, _ = divmod(remainder, 60)
        
        msg = (
            f"📊 <b>DAILY TRADING SUMMARY</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Date:</b> {datetime.now().strftime('%d %b %Y')}\n"
            f"<b>Session:</b> {hours}h {minutes}m\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Total Trades:</b> {total_trades}\n"
            f"<b>Wins:</b> {wins} 🟢\n"
            f"<b>Losses:</b> {losses} 🔴\n"
            f"<b>Win Rate:</b> {win_rate:.1f}%\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Net P&L:</b> {pnl_emoji} <b>{pnl_str}</b>\n"
            f"<b>Signals Generated:</b> {len(self._daily_signals)}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)
        self.send_email(f"Trading Summary - {datetime.now().strftime('%d %b %Y')}", msg)

    def notify_position_update(self, option_type: str, symbol: str, entry: float,
                                current: float, pnl: float, duration: float):
        """📊 Periodic position update (call sparingly)"""
        emoji = "📈" if option_type == "CE" else "📉"
        pnl_emoji = "🟢" if pnl >= 0 else "🔴"
        pnl_str = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"
        
        msg = (
            f"📊 <b>Position Update</b> {emoji}\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Entry:</b> ₹{entry:,.2f}\n"
            f"<b>Current:</b> ₹{current:,.2f}\n"
            f"<b>P&L:</b> {pnl_emoji} {pnl_str}\n"
            f"<b>Duration:</b> {self._format_duration_seconds(duration)}\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg)

    def notify_drawdown_warning(self, current_pnl: float, max_drawdown: float, 
                                 drawdown_pct: float):
        """⚠️ Notify when approaching drawdown limit"""
        msg = (
            f"⚠️ <b>DRAWDOWN WARNING!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Current P&L:</b> ₹{current_pnl:,.2f}\n"
            f"<b>Max Drawdown:</b> ₹{max_drawdown:,.2f}\n"
            f"<b>Drawdown Level:</b> {drawdown_pct:.1f}%\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ Consider reducing position size\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)

    # ============================================
    # 🚨 CRITICAL EVENT ALERTS (v9.3)
    # ============================================

    def notify_circuit_breaker_triggered(self, threshold: int, window_seconds: int, 
                                          cooldown_seconds: int, recent_losses: int = 0):
        """
        🚨 CRITICAL: Notify when circuit breaker is triggered
        
        Called when rapid consecutive losses trigger trading pause.
        """
        msg = (
            f"🚨 <b>CIRCUIT BREAKER TRIGGERED!</b> 🚨\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Reason:</b> {threshold} losses in {window_seconds}s\n"
            f"<b>Action:</b> Trading PAUSED\n"
            f"<b>Cooldown:</b> {cooldown_seconds // 60} minutes\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⚠️ System will auto-resume after cooldown\n"
            f"💡 Manual reset available via admin API\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)
        self.send_email("🚨 CIRCUIT BREAKER TRIGGERED", msg)

    def notify_daily_loss_limit_hit(self, current_pnl: float, limit: float):
        """
        🚨 CRITICAL: Notify when daily loss limit is exceeded
        
        Called when daily P&L breaches the configured loss limit.
        All new trades are blocked for the rest of the day.
        """
        msg = (
            f"🛑 <b>DAILY LOSS LIMIT EXCEEDED!</b> 🛑\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Current P&L:</b> ₹{current_pnl:,.2f}\n"
            f"<b>Loss Limit:</b> -₹{limit:,.2f}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"🚫 <b>ALL NEW TRADES BLOCKED</b>\n"
            f"⚠️ Trading will resume tomorrow\n"
            f"💡 Review strategy performance\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)
        self.send_email("🛑 DAILY LOSS LIMIT EXCEEDED", msg)

    def notify_ghost_position_detected(self, option_type: str, symbol: str = None):
        """
        ⚠️ CRITICAL: Notify when reconciliation finds ghost position
        
        Ghost position = We track a position locally but broker shows no position.
        This indicates a sync issue that has been auto-corrected.
        """
        symbol_str = f" ({symbol})" if symbol else ""
        
        msg = (
            f"👻 <b>GHOST POSITION DETECTED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Type:</b> {option_type}{symbol_str}\n"
            f"<b>Issue:</b> Local tracking showed position,\n"
            f"but broker has NO position\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>Auto-corrected:</b> Local state cleared\n"
            f"⚠️ Check for missed exit orders\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)
        self.send_email("👻 Ghost Position Detected", msg)

    def notify_orphaned_position_detected(self, option_type: str, qty: int, 
                                           avg_price: float, symbol: str = None):
        """
        ⚠️ CRITICAL: Notify when reconciliation finds orphaned position
        
        Orphaned position = Broker has position but we don't track it locally.
        This can happen after restart or if entry was missed.
        """
        symbol_str = f" ({symbol})" if symbol else ""
        
        msg = (
            f"🔗 <b>ORPHANED POSITION DETECTED!</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Type:</b> {option_type}{symbol_str}\n"
            f"<b>Quantity:</b> {qty}\n"
            f"<b>Avg Price:</b> ₹{avg_price:,.2f}\n"
            f"<b>Issue:</b> Broker has position,\n"
            f"but local tracking was empty\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"✅ <b>Auto-corrected:</b> Position imported\n"
            f"⚠️ Position now being tracked\n"
            f"⏰ <i>{datetime.now().strftime('%H:%M:%S')}</i>"
        )
        
        self.send_telegram(msg, priority=True)
        self.send_email("🔗 Orphaned Position Detected", msg)

    # ============================================
    # EXISTING METHODS (Enhanced)
    # ============================================

    def notify_startup(self, instrument: str, expiry: str, spot_price: float, atm_strike: float, 
                      monitored: list = None, strategy: str = "HighWinRate", ce_price: Optional[float] = None, 
                      pe_price: Optional[float] = None, mode: str = "PAPER"):
        """🤖 Notify when the trading bot starts"""
        now = datetime.now().strftime('%H:%M:%S')
        mode_emoji = "🔴" if mode == "LIVE" else "🟡"
        
        # Handle different expiry formats (both '17JUL2025' and '2025-07-17')
        try:
            expiry_str = str(expiry)
            if '-' in expiry_str and len(expiry_str) == 10:
                expiry_dt = datetime.strptime(expiry_str, '%Y-%m-%d')
                expiry_formatted = expiry_dt.strftime('%d%b%Y').upper()
            else:
                expiry_formatted = expiry_str
                
            if len(expiry_formatted) >= 7:
                expiry_no_year = expiry_formatted[:5]
                year_full = expiry_formatted[-4:]
                year_short = year_full[-2:]
                symbol_expiry = f"{expiry_no_year}{year_short}"
            else:
                symbol_expiry = expiry_formatted
        except Exception as e:
            logging.warning(f"Error formatting expiry {expiry}: {e}")
            symbol_expiry = str(expiry)
        
        # Construct full symbols
        fut_symbol = f"{instrument}{symbol_expiry}FUT"
        ce_symbol = f"{instrument}{symbol_expiry}{atm_strike:.0f}CE"
        pe_symbol = f"{instrument}{symbol_expiry}{atm_strike:.0f}PE"
        
        ce_price_str = f" (ATM - LTP: ₹{ce_price:,.2f})" if ce_price is not None else " (ATM)"
        pe_price_str = f" (ATM - LTP: ₹{pe_price:,.2f})" if pe_price is not None else " (ATM)"
        
        msg = (
            f"🤖 <b>QUANTALGO STARTED</b>\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Mode:</b> {mode_emoji} {mode}\n"
            f"<b>Instrument:</b> {instrument}\n"
            f"<b>Expiry:</b> {expiry}\n"
            f"<b>Spot:</b> ₹{spot_price:,.2f}\n"
            f"<b>ATM Strike:</b> {atm_strike:,.0f}\n"
            f"<b>Strategy:</b> {strategy}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Monitoring:</b>\n"
            f"• {fut_symbol} (₹{spot_price:,.2f})\n"
            f"• {ce_symbol}{ce_price_str}\n"
            f"• {pe_symbol}{pe_price_str}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Features:</b>\n"
            f"• Adaptive Threshold ✅\n"
            f"• Adaptive Persistence ✅\n"
            f"• Reversal Flip ✅\n"
            f"• Position Awareness ✅\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{now}</i>"
        )
        
        # Reset daily stats
        self._session_start = datetime.now()
        self._daily_trades.clear()  # 🛡️ v9.3: Use clear() for deques
        self._daily_signals.clear()
        self._daily_pnl = 0.0
        
        self.send_telegram(msg, priority=True)
        self.send_email("Trading Bot Started", msg)

    def notify_trade_entry(self, trade: Dict[str, Any] = None, strategy: str = None,
                           signal_details: str = None, option_type: str = None,
                           symbol: str = None, price: float = None, quantity: int = None,
                           stop_loss: float = None, target: float = None, score: float = None,
                           entry_quality: Dict[str, Any] = None):
        """🟢 Notify when a new trade is entered (supports both old and new API)"""
        if not self.notify_on_trade_entry:
            return

        now = datetime.now().strftime('%H:%M:%S')

        # Support both old dict-based and new param-based API
        if trade is not None:
            option_type = trade.get('option_type', 'CE')
            symbol = trade.get('symbol', 'UNKNOWN')
            price = trade.get('entry_price', 0)
            quantity = trade.get('quantity', 0)
            stop_loss = trade.get('stop_loss', 0)
            target = trade.get('target', 0)
            if entry_quality is None:
                entry_quality = trade.get('entry_quality')

        emoji = "📈" if option_type == "CE" else "📉"

        msg = (
            f"🟢 <b>TRADE OPENED</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Type:</b> {'CALL' if option_type == 'CE' else 'PUT'}\n"
            f"<b>Entry:</b> ₹{price:,.2f}\n"
            f"<b>Qty:</b> {quantity}\n"
            f"<b>Stop Loss:</b> ₹{stop_loss:,.2f}\n"
            f"<b>Target:</b> ₹{target:,.2f}\n"
        )
        
        if strategy:
            msg += f"<b>Strategy:</b> {strategy}\n"
        if signal_details:
            msg += f"<b>Signal:</b> {signal_details}\n"
        if score:
            msg += f"<b>Score:</b> {score:.3f}\n"
        eq_line = self._format_eq_line(entry_quality)
        if eq_line:
            msg += f"<b>EQ:</b> {eq_line}\n"
            
        msg += (
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{now}</i>"
        )
        
        self._daily_trades.append({
            'time': datetime.now(),
            'type': option_type,
            'symbol': symbol,
            'action': 'ENTRY',
            'price': price,
            'quantity': quantity
        })
        
        self.send_telegram(msg, priority=True)
        self.send_email("Trade Entry Alert", msg)

    @staticmethod
    def _format_eq_line(entry_quality: Dict[str, Any] = None) -> str:
        """Compact EQ band + confidence for Telegram (empty if unknown)."""
        if not isinstance(entry_quality, dict) or not entry_quality:
            return ""
        q = entry_quality.get("quality")
        band = entry_quality.get("band")
        conf = entry_quality.get("confidence")
        label = entry_quality.get("label")
        if label:
            s = str(label)
            return s if s.startswith("EQ=") else f"EQ={s}"
        parts = []
        if q is not None:
            try:
                parts.append(f"{float(q):.0f}")
            except (TypeError, ValueError):
                parts.append(str(q))
        if band:
            parts.append(str(band).upper())
        if conf is not None:
            try:
                parts.append(f"C{float(conf):.2f}")
            except (TypeError, ValueError):
                pass
        return f"EQ={':'.join(parts)}" if parts else ""

    def notify_trade_exit(self, trade: Dict[str, Any] = None, strategy: str = None,
                          reason: str = None, signal_details: str = None,
                          option_type: str = None, symbol: str = None,
                          entry_price: float = None, exit_price: float = None,
                          quantity: int = None, pnl: float = None,
                          duration_seconds: float = None,
                          entry_quality: Dict[str, Any] = None):
        """🔴 Notify when a trade is exited (supports both old and new API)"""
        if not self.notify_on_trade_exit:
            return

        now = datetime.now().strftime('%H:%M:%S')

        # Support both old dict-based and new param-based API
        if trade is not None:
            option_type = trade.get('option_type', 'CE')
            symbol = trade.get('symbol', 'UNKNOWN')
            entry_price = trade.get('entry_price', 0)
            exit_price = trade.get('exit_price', 0)
            pnl = trade.get('pnl', 0)
            duration_seconds = trade.get('duration_seconds')
            if entry_quality is None:
                entry_quality = trade.get('entry_quality')
            if reason is None:
                reason = trade.get('exit_reason') or trade.get('reason')
            if duration_seconds is None:
                entry_time = trade.get('entry_time')
                exit_time = trade.get('exit_time')
                if entry_time and exit_time:
                    if isinstance(entry_time, str):
                        entry_time = datetime.fromisoformat(entry_time)
                    if isinstance(exit_time, str):
                        exit_time = datetime.fromisoformat(exit_time)
                    duration_seconds = (exit_time - entry_time).total_seconds()
        
        emoji = "📈" if option_type == "CE" else "📉"
        pnl_emoji = "💰" if pnl >= 0 else "💸"
        pnl_str = f"+₹{pnl:,.2f}" if pnl >= 0 else f"-₹{abs(pnl):,.2f}"
        pnl_pct = ((exit_price - entry_price) / entry_price * 100) if entry_price else 0
        
        duration_str = self._format_duration_seconds(duration_seconds) if duration_seconds else "N/A"
        
        msg = (
            f"🔴 <b>TRADE CLOSED</b> {emoji}\n"
            f"━━━━━━━━━━━━━━━━━━\n"
            f"<b>Symbol:</b> <code>{symbol}</code>\n"
            f"<b>Entry:</b> ₹{entry_price:,.2f}\n"
            f"<b>Exit:</b> ₹{exit_price:,.2f}\n"
            f"<b>P&L:</b> {pnl_emoji} <b>{pnl_str}</b> ({pnl_pct:+.2f}%)\n"
            f"<b>Duration:</b> {duration_str}\n"
            f"<b>Reason:</b> {reason or 'N/A'}\n"
        )
        
        if strategy:
            msg += f"<b>Strategy:</b> {strategy}\n"
        if signal_details:
            msg += f"<b>Signal:</b> {signal_details}\n"
        eq_line = self._format_eq_line(entry_quality)
        if eq_line:
            msg += f"<b>EQ:</b> {eq_line}\n"
            
        msg += (
            f"━━━━━━━━━━━━━━━━━━\n"
            f"⏰ <i>{now}</i>"
        )
        
        self._daily_pnl += pnl or 0
        self._daily_trades.append({
            'time': datetime.now(),
            'type': option_type,
            'symbol': symbol,
            'action': 'EXIT',
            'entry_price': entry_price,
            'exit_price': exit_price,
            'pnl': pnl,
            'reason': reason
        })
        
        self.send_telegram(msg, priority=True)
        self.send_email("Trade Exit Alert", msg)

    def notify_error(self, context: str, message: str, severity: str = "WARNING"):
        """⚠️ Notify when an error occurs"""
        if not self.notify_on_error:
            return
            
        now = datetime.now().strftime('%H:%M:%S')
        emoji = "🔴" if severity == "CRITICAL" else "⚠️"
        
        msg = (
            f"{emoji} <b>ALERT - {severity}</b>\n"
            f"<b>Context:</b> {context}\n"
            f"<b>Message:</b> {message}\n"
            f"⏰ <i>{now}</i>"
        )
        
        self.send_telegram(msg, priority=(severity == "CRITICAL"))
        if severity == "CRITICAL":
            self.send_email(f"CRITICAL Error - {context}", msg)

    def notify_strategy_update(self, strategy: str, indicators: Dict[str, Any], regime: str):
        """📊 Notify when strategy indicators update significantly"""
        now = datetime.now().strftime('%H:%M:%S')
        msg = (
            f"📊 <b>Strategy Update</b>\n"
            f"<b>Strategy:</b> {strategy}\n"
            f"<b>Market Regime:</b> {regime}\n"
            f"<b>Indicators:</b>\n"
        )
        for name, value in indicators.items():
            if isinstance(value, float):
                msg += f"• {name}: {value:.2f}\n"
            else:
                msg += f"• {name}: {value}\n"
        msg += f"⏰ <i>{now}</i>"
        
        self.send_telegram(msg)

    def notify_market_alert(self, alert_type: str, message: str, data: Dict[str, Any]):
        """🚨 Notify for important market events"""
        now = datetime.now().strftime('%H:%M:%S')
        msg = (
            f"🚨 <b>Market Alert - {alert_type}</b>\n"
            f"<b>Message:</b> {message}\n"
        )
        for key, value in data.items():
            msg += f"<b>{key}:</b> {value}\n"
        msg += f"⏰ <i>{now}</i>"
        
        self.send_telegram(msg, priority=True)
        self.send_email(f"Market Alert - {alert_type}", msg)

    # ============================================
    # HELPER METHODS
    # ============================================
    
    def _make_progress_bar(self, percentage: float, width: int = 10) -> str:
        """Create text progress bar"""
        filled = int(width * percentage / 100)
        empty = width - filled
        return f"[{'█' * filled}{'░' * empty}]"

    def _format_duration_seconds(self, seconds: float) -> str:
        """Format seconds to human readable"""
        if seconds is None:
            return "N/A"
        if seconds < 60:
            return f"{seconds:.0f}s"
        elif seconds < 3600:
            mins = seconds // 60
            secs = seconds % 60
            return f"{mins:.0f}m {secs:.0f}s"
        else:
            hours = seconds // 3600
            mins = (seconds % 3600) // 60
            return f"{hours:.0f}h {mins:.0f}m"

    @staticmethod
    def _format_duration(start: Optional[datetime], end: Optional[datetime]) -> str:
        """Format time duration between two timestamps"""
        if not start or not end:
            return "-"
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
        if isinstance(end, str):
            end = datetime.fromisoformat(end)
        delta = end - start
        return str(delta).split('.')[0]

    def update_settings(self, settings: Dict[str, Any]):
        """Update notification settings"""
        if 'telegram' in settings:
            self.telegram_enabled = settings['telegram'].get('enabled', self.telegram_enabled)
            self.telegram_token = settings['telegram'].get('token', self.telegram_token)
            self.telegram_chat_id = settings['telegram'].get('chat_id', self.telegram_chat_id)
        
        if 'email' in settings:
            self.email_enabled = settings['email'].get('enabled', self.email_enabled)
            self.email_user = settings['email'].get('user', self.email_user)
            self.email_pass = settings['email'].get('pass', self.email_pass)
            
        if 'preferences' in settings:
            prefs = settings['preferences']
            self.notify_on_signal_building = prefs.get('signal_building', self.notify_on_signal_building)
            self.notify_on_signal_confirmed = prefs.get('signal_confirmed', self.notify_on_signal_confirmed)
            self.notify_on_trade_entry = prefs.get('trade_entry', self.notify_on_trade_entry)
            self.notify_on_trade_exit = prefs.get('trade_exit', self.notify_on_trade_exit)
            self.notify_on_flip = prefs.get('flip', self.notify_on_flip)
            self.notify_on_error = prefs.get('error', self.notify_on_error)
            self.notify_daily_summary = prefs.get('daily_summary', self.notify_daily_summary)

    def test_notifications(self) -> Dict[str, bool]:
        """Test both notification channels"""
        self.telegram_enabled = bool(self.telegram_token and self.telegram_chat_id)
        self.email_enabled = bool(self.email_user and self.email_pass)
        
        test_msg = (
            f"🧪 <b>Test Notification</b>\n"
            f"QuantAlgo v2.0 notification system working!\n"
            f"⏰ {datetime.now().strftime('%H:%M:%S')}"
        )
        
        telegram_success = self._send_telegram_direct(test_msg)
        email_success = self._send_email_direct("Test Notification", test_msg, self.email_user)
        
        return {
            'telegram': telegram_success,
            'email': email_success,
            'telegram_enabled': self.telegram_enabled,
            'email_enabled': self.email_enabled
        }

    def validate_telegram_credentials(self) -> Dict[str, Any]:
        """Validate Telegram bot credentials"""
        if not self.telegram_token:
            return {'valid': False, 'error': 'TELEGRAM_TOKEN not set'}
        
        if not self.telegram_chat_id:
            return {'valid': False, 'error': 'TELEGRAM_CHAT_ID not set'}
            
        url = f"https://api.telegram.org/bot{self.telegram_token}/getMe"
        try:
            response = requests.get(url, timeout=10)
            result = response.json()
            
            if not result.get('ok'):
                return {'valid': False, 'error': result.get('description', 'Unknown')}
                
            bot_info = result.get('result', {})
            return {
                'valid': True, 
                'bot_username': bot_info.get('username'),
                'bot_name': bot_info.get('first_name'),
                'chat_id': self.telegram_chat_id
            }
            
        except Exception as e:
            return {'valid': False, 'error': str(e)}

    def get_daily_stats(self) -> Dict[str, Any]:
        """Get current daily trading stats"""
        total_trades = len([t for t in self._daily_trades if t.get('action') == 'EXIT'])
        wins = len([t for t in self._daily_trades if t.get('action') == 'EXIT' and t.get('pnl', 0) > 0])
        
        return {
            'session_start': self._session_start.isoformat(),
            'total_signals': len(self._daily_signals),
            'total_trades': total_trades,
            'wins': wins,
            'losses': total_trades - wins,
            'win_rate': (wins / total_trades * 100) if total_trades > 0 else 0,
            'daily_pnl': self._daily_pnl
        }

    def shutdown(self):
        """Cleanup on shutdown"""
        self._running = False
        if self._queue_thread:
            self._queue_thread.join(timeout=2.0)
        self.logger.info("Notification manager shut down")


# ============================================
# 📱 TELEGRAM BOT - Import from telegram_bot.py
# ============================================
# TelegramBotController has been consolidated into telegram_bot.py
# Import TelegramBotHandler and alias it for backward compatibility

from src.utils.telegram_bot import TelegramBotHandler, get_telegram_bot, start_telegram_bot as _start_bot

# Alias for backward compatibility
TelegramBotController = TelegramBotHandler


# Global singleton instances
_notifier_instance = None
_bot_controller_instance = None

def get_notifier() -> NotificationManager:
    """Get global notifier instance"""
    global _notifier_instance
    if _notifier_instance is None:
        _notifier_instance = NotificationManager()
    return _notifier_instance

def get_bot_controller():
    """Get global bot controller instance (uses TelegramBotHandler from telegram_bot.py)"""
    return get_telegram_bot()

def start_telegram_bot(trading_engine=None, ws_handler=None):
    """Start the Telegram bot with trading system references"""
    bot = get_telegram_bot()
    if trading_engine:
        bot.set_trading_engine(trading_engine)
    if ws_handler:
        bot.set_websocket_handler(ws_handler)
    bot.start()
    return bot
