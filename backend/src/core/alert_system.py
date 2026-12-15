"""
Alert System - Internal error alerting via Telegram and Email
Replaces external Sentry dependency with self-hosted alerting
"""
import logging
import os
import requests
from typing import Optional
from datetime import datetime

logger = logging.getLogger(__name__)


class AlertSystem:
    """
    Internal alerting system for critical errors
    Sends alerts via Telegram and/or Email
    Settings are stored in PostgreSQL for persistence
    """
    
    def __init__(self):
        # Load credentials from environment (read-only)
        self.telegram_bot_token = os.getenv('TELEGRAM_BOT_TOKEN', '')
        self.telegram_chat_id = os.getenv('TELEGRAM_CHAT_ID', '')
        
        # Load enabled/disabled state from database with fallback to env
        try:
            from src.core.app_settings import settings_manager
            self.telegram_enabled = settings_manager.get_bool('TELEGRAM_ALERTS_ENABLED', 
                os.getenv('TELEGRAM_ALERTS_ENABLED', 'false').lower() == 'true')
            self.email_enabled = settings_manager.get_bool('EMAIL_ALERTS_ENABLED',
                os.getenv('EMAIL_ALERTS_ENABLED', 'false').lower() == 'true')
        except Exception as e:
            logger.warning(f"Failed to load alert settings from database, using environment: {e}")
            self.telegram_enabled = os.getenv('TELEGRAM_ALERTS_ENABLED', 'false').lower() == 'true'
            self.email_enabled = os.getenv('EMAIL_ALERTS_ENABLED', 'false').lower() == 'true'
        
    def send_telegram(self, message: str, parse_mode: str = 'Markdown') -> bool:
        """Send alert via Telegram bot"""
        if not self.telegram_enabled or not self.telegram_bot_token or not self.telegram_chat_id:
            return False
        
        try:
            url = f'https://api.telegram.org/bot{self.telegram_bot_token}/sendMessage'
            payload = {
                'chat_id': self.telegram_chat_id,
                'text': message,
                'parse_mode': parse_mode,
                'disable_web_page_preview': True
            }
            
            response = requests.post(url, json=payload, timeout=5)
            response.raise_for_status()
            return True
        except Exception as e:
            logger.warning(f"Failed to send Telegram alert: {e}")
            return False
    
    def send_email(self, subject: str, body: str) -> bool:
        """Send alert via Email (SMTP)"""
        if not self.email_enabled:
            return False
        
        try:
            import smtplib
            from email.mime.text import MIMEText
            from email.mime.multipart import MIMEMultipart
            
            smtp_host = os.getenv('SMTP_HOST', 'smtp.gmail.com')
            smtp_port = int(os.getenv('SMTP_PORT', '587'))
            smtp_user = os.getenv('GMAIL_USER', '')
            smtp_password = os.getenv('GMAIL_PASS', '')
            alert_email = os.getenv('ALERT_EMAIL', smtp_user)  # Default to sender if not specified
            
            if not all([smtp_user, smtp_password]):
                return False
            
            msg = MIMEMultipart()
            msg['From'] = smtp_user
            msg['To'] = alert_email
            msg['Subject'] = subject
            msg.attach(MIMEText(body, 'html'))
            
            with smtplib.SMTP(smtp_host, smtp_port, timeout=5) as server:
                server.starttls()
                server.login(smtp_user, smtp_password)
                server.send_message(msg)
            
            return True
        except Exception as e:
            logger.warning(f"Failed to send email alert: {e}")
            return False
    
    def alert_critical_error(self, error_message: str, module: str, traceback: Optional[str] = None):
        """
        Send critical error alert via all enabled channels
        
        Args:
            error_message: Error description
            module: Module where error occurred
            traceback: Full stack trace (optional)
        """
        timestamp = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        
        # Telegram message (Markdown format)
        telegram_msg = (
            f"🚨 *CRITICAL ERROR*\n\n"
            f"*Time:* {timestamp}\n"
            f"*Module:* `{module}`\n"
            f"*Error:* {error_message}\n"
        )
        
        if traceback:
            # Truncate traceback for Telegram (max 4096 chars)
            tb_short = traceback[:500] if len(traceback) > 500 else traceback
            telegram_msg += f"\n*Traceback:*\n```\n{tb_short}\n```"
        
        # Email message (HTML format)
        email_subject = f"🚨 Critical Error in {module}"
        email_body = f"""
        <html>
            <body style="font-family: monospace; background: #1a1a1a; color: #fff; padding: 20px;">
                <h2 style="color: #ef4444;">🚨 CRITICAL ERROR</h2>
                <p><strong>Time:</strong> {timestamp}</p>
                <p><strong>Module:</strong> <code>{module}</code></p>
                <p><strong>Error:</strong> {error_message}</p>
                {f'<h3>Stack Trace:</h3><pre style="background: #000; padding: 10px; border-radius: 5px; overflow-x: auto;">{traceback}</pre>' if traceback else ''}
                <hr>
                <p style="color: #888;">QuantAlgo Trading System Alert</p>
            </body>
        </html>
        """
        
        # Send via all enabled channels
        telegram_sent = self.send_telegram(telegram_msg)
        email_sent = self.send_email(email_subject, email_body)
        
        if telegram_sent:
            logger.info(f"✅ Critical error alert sent via Telegram")
        if email_sent:
            logger.info(f"✅ Critical error alert sent via Email")
        
        if not telegram_sent and not email_sent:
            logger.warning("⚠️ Critical error alert failed - no alerts sent (check config)")
    
    def alert_error_spike(self, error_count: int, window_minutes: int):
        """Alert when error rate exceeds threshold"""
        message = (
            f"⚠️ *ERROR SPIKE DETECTED*\n\n"
            f"*Count:* {error_count} errors\n"
            f"*Window:* {window_minutes} minutes\n"
            f"*Action:* Check Error Log Viewer in Admin panel"
        )
        self.send_telegram(message)
    
    def alert_system_recovery(self, component: str):
        """Alert when system component recovers from error"""
        message = (
            f"✅ *SYSTEM RECOVERY*\n\n"
            f"*Component:* {component}\n"
            f"*Status:* Operational\n"
            f"*Time:* {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
        )
        self.send_telegram(message)


# Global alert system instance
alert_system = AlertSystem()


def send_critical_alert(error_message: str, module: str, traceback: Optional[str] = None):
    """
    Convenience function to send critical error alert
    Use this instead of sentry_sdk.capture_exception()
    """
    alert_system.alert_critical_error(error_message, module, traceback)
