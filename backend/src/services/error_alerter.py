"""
Error Alerter Service
=====================
Dual-channel alerts (Telegram + Email) for QuantAlgo Error Tracker.

Goals:
- You MUST know when the system is in ERROR / CRITICAL
- Immediate delivery for error+critical (no 60s batch delay)
- Deduped / noise-filtered so Angel WS signature spam does not flood you
- IST timestamps in every alert
"""

from __future__ import annotations

import html
import logging
import os
import re
import smtplib
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import requests
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")

# Known high-volume noise — still tracked in Error Tracker, but do not page you
_NOISE_PATTERNS = (
    re.compile(r"_on_close\(\)\s*takes\s+2\s+positional\s+arguments", re.I),
    re.compile(r"Connection Limit Exceeded", re.I),
    re.compile(r"HTTP ERROR 429", re.I),
    re.compile(r"Invalid Request\.?\s*Connection Limit", re.I),
    re.compile(r"SmartWebSocketV2\._on_close", re.I),
    # Warming / reconnect — expected during NIFTY↔CRUDE switch; must not email flood
    re.compile(r"Failed to get futures price", re.I),
    re.compile(r"No futures price available", re.I),
    re.compile(r"Cannot proceed without futures", re.I),
    re.compile(r"Profit analysis failed", re.I),
    re.compile(r"WebSocket STALE", re.I),
    re.compile(r"Daily user sending limit exceeded", re.I),
    re.compile(r"5\.4\.5\s+Daily user sending limit", re.I),
)


def _now_ist_str() -> str:
    return datetime.now(IST).strftime("%d %b %Y %H:%M:%S IST")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _is_noise(event: Dict[str, Any]) -> bool:
    blob = " ".join(
        str(x or "")
        for x in (
            event.get("message"),
            event.get("exception_type"),
            event.get("exception_value"),
            event.get("module"),
            event.get("function"),
        )
    )
    return any(p.search(blob) for p in _NOISE_PATTERNS)


class ErrorAlerter:
    """Sends Telegram + Email alerts for system errors."""

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        # Telegram
        self.telegram_token = os.getenv("TELEGRAM_BOT_TOKEN") or os.getenv("TELEGRAM_TOKEN")
        self.telegram_chat_id = os.getenv("TELEGRAM_CHAT_ID")
        self.telegram_creds = bool(self.telegram_token and self.telegram_chat_id)
        self.telegram_enabled = self.telegram_creds and _env_bool(
            "ERROR_ALERTS_TELEGRAM", True
        )

        # Email (Gmail SMTP)
        self.email_user = os.getenv("GMAIL_USER") or os.getenv("SMTP_USER")
        self.email_pass = os.getenv("GMAIL_PASS") or os.getenv("SMTP_PASSWORD")
        self.alert_email = os.getenv("ALERT_EMAIL") or self.email_user
        self.smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.smtp_port = int(os.getenv("SMTP_PORT", "587"))
        self.email_creds = bool(self.email_user and self.email_pass and self.alert_email)
        self.email_enabled = self.email_creds and _env_bool("ERROR_ALERTS_EMAIL", True)

        # Master switch
        self.alerts_enabled = _env_bool("ERROR_ALERTS_ENABLED", True)

        # Dedup / limits — critical is shorter so you still get repeats if it persists
        self._alert_history: Dict[str, datetime] = {}
        self._alert_cooldown = timedelta(
            minutes=float(os.getenv("ERROR_ALERT_COOLDOWN_MIN", "10"))
        )
        self._critical_cooldown = timedelta(
            minutes=float(os.getenv("ERROR_ALERT_CRITICAL_COOLDOWN_MIN", "5"))
        )
        self._daily_alert_count = 0
        self._daily_alert_limit = int(os.getenv("ERROR_ALERT_DAILY_LIMIT", "80"))
        self._last_reset = datetime.now(IST).date()

        # Spike detection (system-in-error banner)
        self._recent_error_times: deque = deque(maxlen=200)
        self._spike_window_sec = int(os.getenv("ERROR_SPIKE_WINDOW_SEC", "300"))
        self._spike_threshold = int(os.getenv("ERROR_SPIKE_THRESHOLD", "8"))
        self._last_spike_alert: Optional[datetime] = None
        self._spike_cooldown = timedelta(minutes=15)

        # Optional batch queue (warnings / deferred) — errors go immediate
        self._alert_queue: deque = deque(maxlen=100)
        self._batch_interval = 60
        self._batch_thread: Optional[threading.Thread] = None
        self._running = False

        self._initialized = True
        channels = []
        if self.telegram_enabled:
            channels.append("Telegram")
        if self.email_enabled:
            channels.append("Email")
        if channels:
            logger.info("🔔 ErrorAlerter ready: %s", " + ".join(channels))
        else:
            logger.warning(
                "🔔 ErrorAlerter: no channels enabled "
                "(need TELEGRAM_* and/or GMAIL_USER/GMAIL_PASS)"
            )

    def start(self):
        if self._running:
            return
        self._running = True
        self._batch_thread = threading.Thread(target=self._batch_loop, daemon=True)
        self._batch_thread.start()
        logger.info("🔔 ErrorAlerter batch thread started")

    def stop(self):
        self._running = False
        if self._batch_thread:
            self._batch_thread.join(timeout=5)

    def _batch_loop(self):
        while self._running:
            try:
                time.sleep(self._batch_interval)
                self._process_batch()
            except Exception as e:
                logger.error(f"Error in batch loop: {e}")

    def _process_batch(self):
        if not self._alert_queue:
            return
        grouped: Dict[str, List[Dict]] = {}
        while self._alert_queue:
            try:
                event = self._alert_queue.popleft()
                fp = event.get("fingerprint", "unknown")
                grouped.setdefault(fp, []).append(event)
            except Exception:
                break
        for fingerprint, events in grouped.items():
            if len(events) == 1:
                self._dispatch_alert(events[0], immediate=False)
            else:
                self._send_batch_alert(fingerprint, events)

    def _reset_daily_if_needed(self):
        today = datetime.now(IST).date()
        if today != self._last_reset:
            self._daily_alert_count = 0
            self._last_reset = today

    def should_alert(self, event: Dict) -> bool:
        if not self.alerts_enabled:
            return False
        if not (self.telegram_enabled or self.email_enabled):
            return False

        self._reset_daily_if_needed()
        if self._daily_alert_count >= self._daily_alert_limit:
            logger.warning("ErrorAlerter daily limit reached (%s)", self._daily_alert_limit)
            return False

        level = str(event.get("level", "info")).lower()
        if level not in ("error", "critical"):
            return False

        if _is_noise(event):
            logger.debug("ErrorAlerter suppressed noise: %s", (event.get("message") or "")[:120])
            return False

        fingerprint = event.get("fingerprint") or event.get("message") or "unknown"
        cooldown = self._critical_cooldown if level == "critical" else self._alert_cooldown
        last = self._alert_history.get(fingerprint)
        if last and datetime.now() - last < cooldown:
            return False
        return True

    def queue_alert(self, event: Dict):
        """Deferred path (warnings / batch). Errors use send_immediate_alert."""
        if not self.should_alert(event):
            return
        fingerprint = event.get("fingerprint")
        if fingerprint:
            self._alert_history[fingerprint] = datetime.now()
        self._daily_alert_count += 1
        self._alert_queue.append(event)

    def send_immediate_alert(self, event: Dict) -> bool:
        """Primary path from Error Tracker callback — pages you now."""
        level = str(event.get("level", "error")).lower()

        # Track for spike even if this single event is noise / cooldown
        if level in ("error", "critical") and not _is_noise(event):
            self._note_error_for_spike()

        if level not in ("error", "critical"):
            return False

        if not self.should_alert(event):
            return False

        fingerprint = event.get("fingerprint")
        if fingerprint:
            self._alert_history[fingerprint] = datetime.now()
        self._daily_alert_count += 1

        ok = self._dispatch_alert(event, immediate=True)
        self._maybe_send_spike_alert()
        return ok

    def _note_error_for_spike(self):
        now = time.time()
        self._recent_error_times.append(now)
        cutoff = now - self._spike_window_sec
        while self._recent_error_times and self._recent_error_times[0] < cutoff:
            self._recent_error_times.popleft()

    def _maybe_send_spike_alert(self):
        count = len(self._recent_error_times)
        if count < self._spike_threshold:
            return
        now = datetime.now()
        if self._last_spike_alert and now - self._last_spike_alert < self._spike_cooldown:
            return
        self._last_spike_alert = now
        window_min = max(1, self._spike_window_sec // 60)
        title = "SYSTEM IN ERROR — spike detected"
        tg = (
            f"🚨 <b>SYSTEM IN ERROR</b>\n\n"
            f"<b>{count}</b> errors in the last <b>{window_min}m</b>\n"
            f"⏰ {_now_ist_str()}\n\n"
            f"Open Error Tracker and fix immediately."
        )
        email_body = f"""
        <html><body style="font-family:Segoe UI,Arial,sans-serif;background:#111;color:#eee;padding:20px;">
          <h2 style="color:#ef4444;">🚨 SYSTEM IN ERROR</h2>
          <p><b>{count}</b> errors in the last <b>{window_min}</b> minutes.</p>
          <p>Time: {_now_ist_str()}</p>
          <p>Open the QuantAlgo Error Tracker dashboard and investigate.</p>
        </body></html>
        """
        self._send_telegram(tg)
        self._send_email(f"🚨 QuantAlgo — {title}", email_body)
        self._daily_alert_count += 1

    def _dispatch_alert(self, event: Dict, immediate: bool = False) -> bool:
        tg_ok = self._send_telegram(self._format_telegram(event)) if self.telegram_enabled else False
        em_ok = (
            self._send_email(
                self._format_email_subject(event),
                self._format_email_body(event),
            )
            if self.email_enabled
            else False
        )
        if tg_ok or em_ok:
            logger.info(
                "🔔 Error alert sent (tg=%s email=%s level=%s)",
                tg_ok,
                em_ok,
                event.get("level"),
            )
            return True
        logger.warning("🔔 Error alert failed on all channels")
        return False

    def _format_telegram(self, event: Dict) -> str:
        level = str(event.get("level", "error")).upper()
        emoji = "🚨" if level == "CRITICAL" else "⚠️"
        msg = html.escape(str(event.get("message", "Unknown error"))[:500])
        etype = html.escape(str(event.get("exception_type", "Error")))
        source = html.escape(str(event.get("source", "backend")))
        module = html.escape(str(event.get("module") or "?"))
        func = html.escape(str(event.get("function") or "?"))
        lineno = event.get("lineno", "?")
        eid = html.escape(str(event.get("event_id", "N/A"))[:8])

        text = (
            f"{emoji} <b>QuantAlgo SYSTEM ERROR</b>\n\n"
            f"<b>Level:</b> {level}\n"
            f"<b>Type:</b> <code>{etype}</code>\n"
            f"<b>Source:</b> {source}\n"
            f"<b>Where:</b> <code>{module}.{func}</code> (L{lineno})\n"
            f"<b>Time:</b> {_now_ist_str()}\n"
            f"<b>Event:</b> <code>{eid}</code>\n\n"
            f"<b>Message:</b>\n<code>{msg}</code>"
        )
        trading_ctx = event.get("trading_context") or {}
        if trading_ctx:
            text += (
                f"\n\n<b>Trading:</b> "
                f"{html.escape(str(trading_ctx.get('symbol', 'N/A')))} | "
                f"{html.escape(str(trading_ctx.get('position', 'N/A')))} | "
                f"{html.escape(str(trading_ctx.get('strategy', 'N/A')))}"
            )
        text += "\n\n<i>Check Error Tracker for full stack + breadcrumbs.</i>"
        return text

    def _format_email_subject(self, event: Dict) -> str:
        level = str(event.get("level", "error")).upper()
        etype = event.get("exception_type") or "Error"
        return f"🚨 QuantAlgo {level}: {etype}"

    def _format_email_body(self, event: Dict) -> str:
        level = str(event.get("level", "error")).upper()
        msg = html.escape(str(event.get("message", "Unknown error"))[:2000])
        etype = html.escape(str(event.get("exception_type", "Error")))
        source = html.escape(str(event.get("source", "backend")))
        module = html.escape(str(event.get("module") or "?"))
        func = html.escape(str(event.get("function") or "?"))
        lineno = event.get("lineno", "?")
        eid = html.escape(str(event.get("event_id", "N/A")))
        color = "#ef4444" if level == "CRITICAL" else "#f59e0b"
        return f"""
        <html><body style="font-family:Segoe UI,Arial,sans-serif;background:#0f0f0f;color:#f3f3f3;padding:24px;">
          <h2 style="color:{color};margin:0 0 12px;">🚨 QuantAlgo SYSTEM ERROR</h2>
          <p style="margin:4px 0;"><b>Level:</b> {level}</p>
          <p style="margin:4px 0;"><b>Type:</b> <code>{etype}</code></p>
          <p style="margin:4px 0;"><b>Source:</b> {source}</p>
          <p style="margin:4px 0;"><b>Where:</b> <code>{module}.{func}</code> (line {lineno})</p>
          <p style="margin:4px 0;"><b>Time:</b> {_now_ist_str()}</p>
          <p style="margin:4px 0;"><b>Event ID:</b> <code>{eid}</code></p>
          <h3 style="margin:18px 0 8px;">Message</h3>
          <pre style="background:#1a1a1a;padding:12px;border-radius:8px;white-space:pre-wrap;">{msg}</pre>
          <p style="color:#888;margin-top:20px;">QuantAlgo Error Tracker — open the Admin Error Tracker for stacktrace.</p>
        </body></html>
        """

    def _send_single_alert(self, event: Dict, immediate: bool = False) -> bool:
        """Back-compat for /alerts/test endpoint."""
        # Bypass cooldown for explicit tests
        if str(event.get("fingerprint", "")).startswith("test"):
            return self._dispatch_alert(event, immediate=True)
        return self.send_immediate_alert(event)

    def _send_batch_alert(self, fingerprint: str, events: List[Dict]) -> bool:
        first = events[0]
        count = len(events)
        msg = (
            f"⚠️ <b>QuantAlgo Error (Batch)</b>\n\n"
            f"Occurred <b>{count}</b> times recently\n"
            f"<b>Type:</b> <code>{html.escape(str(first.get('exception_type', 'Error')))}</code>\n"
            f"<b>Message:</b>\n<code>{html.escape(str(first.get('message', ''))[:300])}</code>\n"
            f"⏰ {_now_ist_str()}"
        )
        subject = f"⚠️ QuantAlgo batch error ×{count}"
        body = self._format_email_body({**first, "message": f"[{count}×] {first.get('message', '')}"})
        tg_ok = self._send_telegram(msg) if self.telegram_enabled else False
        em_ok = self._send_email(subject, body) if self.email_enabled else False
        return tg_ok or em_ok

    def _send_telegram(self, message: str) -> bool:
        if not self.telegram_enabled:
            return False
        try:
            url = f"https://api.telegram.org/bot{self.telegram_token}/sendMessage"
            payload = {
                "chat_id": self.telegram_chat_id,
                "text": message[:4000],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            }
            response = requests.post(url, json=payload, timeout=10)
            if response.status_code == 200 and response.json().get("ok"):
                return True
            # Retry plain text if HTML rejected
            payload["parse_mode"] = None
            response = requests.post(url, json=payload, timeout=10)
            ok = response.status_code == 200 and response.json().get("ok", False)
            if not ok:
                logger.warning("Telegram alert failed: %s", response.text[:300])
            return ok
        except Exception as e:
            logger.error(f"Failed to send Telegram alert: {e}")
            return False

    def _send_email(self, subject: str, body: str) -> bool:
        if not self.email_enabled:
            return False
        paused_until = float(getattr(self, "_email_paused_until", 0) or 0)
        if paused_until and time.time() < paused_until:
            logger.debug("ErrorAlerter email paused (Gmail daily limit)")
            return False
        try:
            msg = MIMEMultipart()
            msg["From"] = self.email_user
            msg["To"] = self.alert_email
            msg["Subject"] = subject
            msg.attach(MIMEText(body, "html"))
            with smtplib.SMTP(self.smtp_host, self.smtp_port, timeout=15) as server:
                server.starttls()
                server.login(self.email_user, self.email_pass)
                server.send_message(msg)
            return True
        except Exception as e:
            err = str(e)
            if "550" in err and ("Daily user sending limit" in err or "5.4.5" in err):
                self._email_paused_until = time.time() + 26 * 3600
                logger.warning(
                    "Gmail daily send limit — ErrorAlerter email paused ~26h (Telegram still OK)"
                )
            else:
                logger.error(f"Failed to send email alert: {e}")
            return False

    def send_daily_summary(self) -> bool:
        if not (self.telegram_enabled or self.email_enabled):
            return False

        stats = None
        try:
            from src.repositories.error_tracker_db import error_tracker_db

            stats = error_tracker_db.get_stats()
        except Exception as e:
            logger.warning(f"Database stats failed: {e}")

        if not stats:
            try:
                from src.services.error_tracker import error_tracker

                stats = error_tracker.get_stats()
            except Exception:
                stats = {
                    "events_last_24h": 0,
                    "unresolved_issues": 0,
                    "by_level": {},
                    "by_source": {},
                    "top_issues": [],
                }

        events_24h = stats.get("events_last_24h", stats.get("events_last_day", 0))
        unresolved = stats.get("unresolved_issues", stats.get("total_issues", 0))
        critical = stats.get("by_level", {}).get("critical", 0)
        errors = stats.get("by_level", {}).get("error", 0)

        tg = (
            f"📊 <b>QuantAlgo Daily Error Summary</b>\n\n"
            f"⏰ {_now_ist_str()}\n"
            f"• Events 24h: <b>{events_24h}</b>\n"
            f"• Unresolved: <b>{unresolved}</b>\n"
            f"• Critical: <b>{critical}</b>\n"
            f"• Errors: <b>{errors}</b>\n"
        )
        top_issues = stats.get("top_issues", [])
        if top_issues:
            tg += "\n<b>Top Issues:</b>\n"
            for issue in top_issues[:3]:
                title = html.escape(str(issue.get("title", "Unknown"))[:50])
                count = issue.get("count", issue.get("event_count", 0))
                tg += f"• <code>{title}</code> ({count})\n"
        else:
            tg += "\n✅ No major issues\n"

        email_body = f"""
        <html><body style="font-family:Segoe UI,Arial,sans-serif;background:#111;color:#eee;padding:20px;">
          <h2>📊 QuantAlgo Daily Error Summary</h2>
          <p>Time: {_now_ist_str()}</p>
          <ul>
            <li>Events 24h: <b>{events_24h}</b></li>
            <li>Unresolved: <b>{unresolved}</b></li>
            <li>Critical: <b>{critical}</b></li>
            <li>Errors: <b>{errors}</b></li>
          </ul>
        </body></html>
        """
        tg_ok = self._send_telegram(tg) if self.telegram_enabled else False
        em_ok = (
            self._send_email("📊 QuantAlgo Daily Error Summary", email_body)
            if self.email_enabled
            else False
        )
        return tg_ok or em_ok

    def get_config(self) -> Dict[str, Any]:
        return {
            "alerts_enabled": self.alerts_enabled,
            "telegram_enabled": self.telegram_enabled,
            "email_enabled": self.email_enabled,
            "alert_email": self.alert_email if self.email_enabled else None,
            "daily_alert_limit": self._daily_alert_limit,
            "daily_alerts_sent": self._daily_alert_count,
            "cooldown_minutes": self._alert_cooldown.total_seconds() / 60,
            "critical_cooldown_minutes": self._critical_cooldown.total_seconds() / 60,
            "spike_threshold": self._spike_threshold,
            "spike_window_sec": self._spike_window_sec,
        }


# Global instance
error_alerter = ErrorAlerter()


def setup_error_alerter():
    """Setup and start the error alerter; hook Error Tracker callbacks."""
    error_alerter.start()

    try:
        from src.services.error_tracker import error_tracker

        def on_error(event):
            event_dict = event.to_dict() if hasattr(event, "to_dict") else event
            error_alerter.send_immediate_alert(event_dict)

        # Avoid duplicate callbacks on reload
        if not getattr(error_tracker, "_qa_alerter_hooked", False):
            error_tracker.register_callback(on_error)
            error_tracker._qa_alerter_hooked = True
            logger.info("🔔 Error alerter connected to error tracker (Telegram + Email)")
    except Exception as e:
        logger.warning(f"Failed to connect alerter to tracker: {e}")

    return error_alerter
