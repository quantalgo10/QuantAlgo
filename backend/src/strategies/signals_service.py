"""Signal monitoring utilities.

This module keeps the signal history and derives useful diagnostics for the
frontend. The FastAPI routes are in src/api/routes/signals.py.
"""
from __future__ import annotations

import logging
import math
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
import time
from typing import Any, Deque, Dict, Optional

import pytz

from strategies.signals_analytics import evaluate_signal_health

logger = logging.getLogger(__name__)

# Cache for lazy-loaded Socket.IO instance (avoids circular imports)
_sio_cache = None

IST = pytz.timezone("Asia/Kolkata")


def _now_iso() -> str:
    """Return the current IST timestamp as ISO string."""
    return datetime.now(IST).isoformat()


def _is_gate_pass(value: Any) -> bool:
    if value is True:
        return True
    if value is False or value is None:
        return False
    text = str(value).strip().lower()
    return any(
        text.startswith(prefix)
        for prefix in ("pass", "ready", "executed", "trigger", "allow")
    )


def _safe_number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return number


def _sanitize_for_json(obj: Any) -> Any:
    """Recursively sanitize data structure for JSON serialization.
    
    Replaces NaN, Infinity, and -Infinity with None.
    """
    if obj is None:
        return None
    elif isinstance(obj, dict):
        return {key: _sanitize_for_json(value) for key, value in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [_sanitize_for_json(item) for item in obj]
    elif isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    else:
        return obj


@dataclass
class SignalEvent:
    option_type: str
    snapshot: Dict[str, Any]
    final_signal: Optional[str] = None
    blocked_reason: Optional[str] = None
    emitted_at: str = field(default_factory=_now_iso)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = {
            "type": self.option_type,
            "snapshot": self.snapshot,
            "final_signal": self.final_signal,
            "blocked_reason": self.blocked_reason,
            "emitted_at": self.emitted_at,
        }
        if self.metadata:
            data.update(self.metadata)
        return data


class SignalMonitor:
    """Keep running state of CE/PE snapshots plus futures price.
    
    Now also supports orchestrator signals for multi-strategy dashboard.
    """

    def __init__(
        self,
        history_limit: int = 200,
        emit_socketio: bool = False,
        emit_min_interval_s: float = 0.10,
    ):
        self._history: Dict[str, Deque[Dict[str, Any]]] = {
            "CE": deque(maxlen=history_limit),
            "PE": deque(maxlen=history_limit),
        }
        self._latest_event: Dict[str, Optional[Dict[str, Any]]] = {"CE": None, "PE": None}
        self._latest_price: Dict[str, Optional[Dict[str, Any]]] = {
            "CE": None,
            "PE": None,
        }
        self._underlying: Optional[Dict[str, Any]] = None
        self._global_status: Optional[Dict[str, Any]] = None
        self._last_greeks: Dict[str, Optional[Dict[str, Any]]] = {"CE": None, "PE": None}
        self._last_iv: Dict[str, Optional[float]] = {"CE": None, "PE": None}
        self._profit_report: Optional[Dict[str, Any]] = None

        # 🚀 Orchestrator signals (multi-strategy aggregated)
        self._orchestrator_history: Deque[Dict[str, Any]] = deque(maxlen=history_limit)
        self._orchestrator_latest: Optional[Dict[str, Any]] = None
        self._orchestrator_stats: Optional[Dict[str, Any]] = None

        # Optional: push true realtime snapshots via Socket.IO
        self.socketio_emit_enabled = bool(emit_socketio)
        self._emit_min_interval_s = max(0.0, float(emit_min_interval_s or 0.0))
        self._last_emit_ts: Dict[str, float] = {"CE": 0.0, "PE": 0.0, "ORCH": 0.0}
        self._last_emit_key: Dict[str, Optional[str]] = {"CE": None, "PE": None, "ORCH": None}

    # ------------------------------------------------------------------
    # Tick ingestion helpers
    # ------------------------------------------------------------------
    def update_option_price(self, option_type: str, price: Any, timestamp: Optional[datetime] = None) -> None:
        option_type = option_type.upper()
        info = {
            "price": _safe_number(price),
            "timestamp": (timestamp or datetime.now(IST)).isoformat(),
        }
        self._latest_price[option_type] = info

    def update_underlying(self, price: Any, timestamp: Optional[datetime] = None) -> None:
        self._underlying = {
            "underlying": _safe_number(price),
            "timestamp": (timestamp or datetime.now(IST)).isoformat(),
        }

    def update_global_trade_status(self, status: Optional[Dict[str, Any]]) -> None:
        self._global_status = status or None

    def update_profit_report(self, report: Optional[Dict[str, Any]]) -> None:
        """Store profit analyzer output for the monitoring payload."""
        if report:
            self._profit_report = dict(report)
        else:
            self._profit_report = None

    # ------------------------------------------------------------------
    # 🚀 Orchestrator signal ingestion
    # ------------------------------------------------------------------
    def record_orchestrator_signal(
        self,
        signal: Dict[str, Any],
        strategies_involved: Optional[list] = None,
        aggregated_confidence: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Record a signal from the multi-strategy orchestrator.
        
        Args:
            signal: Signal dict from orchestrator (must have id, symbol, signal_type, confidence)
            strategies_involved: List of strategy names that contributed
            aggregated_confidence: Combined confidence score
        
        Returns:
            The recorded event dict
        """
        event = {
            "id": signal.get("id"),
            "symbol": signal.get("symbol"),
            "exchange": signal.get("exchange"),
            "signal_type": signal.get("signal_type"),
            "confidence": _safe_number(signal.get("confidence")),
            "strategy": signal.get("strategy"),
            "entry_price": _safe_number(signal.get("entry_price")),
            "stop_loss": _safe_number(signal.get("stop_loss")),
            "target": _safe_number(signal.get("target")),
            "timestamp": signal.get("timestamp") or _now_iso(),
            "metadata": signal.get("metadata", {}),
            "strategies_involved": strategies_involved or [],
            "aggregated_confidence": _safe_number(aggregated_confidence),
            "source": "orchestrator",
        }
        
        # Sanitize for JSON
        event = _sanitize_for_json(event)
        
        self._orchestrator_history.appendleft(event)
        self._orchestrator_latest = event
        
        # Emit via Socket.IO
        if self.socketio_emit_enabled:
            self._emit_socketio_orchestrator(event)
        
        return event
    
    def update_orchestrator_stats(self, stats: Dict[str, Any]) -> None:
        """Update orchestrator statistics for dashboard display."""
        self._orchestrator_stats = _sanitize_for_json(stats) if stats else None
    
    def _emit_socketio_orchestrator(self, event: Dict[str, Any]) -> None:
        """Emit orchestrator signal to Socket.IO clients."""
        global _sio_cache
        try:
            now_ts = time.time()
            last_ts = self._last_emit_ts.get("ORCH", 0.0)
            if self._emit_min_interval_s and (now_ts - last_ts) < self._emit_min_interval_s:
                return
            
            event_id = event.get("id")
            if event_id and self._last_emit_key.get("ORCH") == event_id:
                return
            
            if _sio_cache is None:
                from src.core.socket_server import sio
                _sio_cache = sio
            
            if _sio_cache:
                _sio_cache.start_background_task(_sio_cache.emit, 'orchestrator_signal', event)
            
            self._last_emit_ts["ORCH"] = now_ts
            if event_id:
                self._last_emit_key["ORCH"] = str(event_id)
        except Exception as e:
            logger.debug(f"Socket.IO orchestrator emit failed: {e}")

    # ------------------------------------------------------------------
    # Snapshot ingestion
    # ------------------------------------------------------------------
    def record_snapshot(
        self,
        option_type: str,
        snapshot: Dict[str, Any],
        final_signal: Optional[str] = None,
        blocked_reason: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        option_type = option_type.upper()
        if option_type not in ("CE", "PE"):
            raise ValueError(f"Invalid option_type: {option_type}. Must be 'CE' or 'PE'.")
        snapshot = dict(snapshot or {})

        # Embed current option price into snapshot to keep front-end simple.
        latest_price = self._latest_price.get(option_type)
        if latest_price and latest_price.get("price") is not None:
            snapshot.setdefault("indicators", {})["ltp"] = latest_price["price"]
            snapshot.setdefault("market", {})["last_price_timestamp"] = latest_price["timestamp"]

        if self._underlying and self._underlying.get("underlying") is not None:
            market = snapshot.setdefault("market", {})
            market.setdefault("underlying", self._underlying["underlying"])
            market.setdefault("underlying_timestamp", self._underlying["timestamp"])

        current_greeks = snapshot.get("greeks") or {}
        if current_greeks:
            self._last_greeks[option_type] = dict(current_greeks)
            snapshot["greeks_stale"] = False
        elif self._last_greeks.get(option_type):
            snapshot["greeks"] = dict(self._last_greeks[option_type])
            snapshot["greeks_stale"] = True  # UI can show warning for stale data

        current_iv = snapshot.get("iv")
        if current_iv is not None:
            try:
                self._last_iv[option_type] = float(current_iv)
            except (TypeError, ValueError):
                pass
        elif self._last_iv.get(option_type) is not None:
            snapshot["iv"] = self._last_iv[option_type]

        strength = self._derive_strength(snapshot)
        health = evaluate_signal_health(snapshot, latest_price)
        diagnostics = {
            "strength": strength,
            "ltp": latest_price,
            "health": health,
        }
        event = SignalEvent(
            option_type=option_type,
            snapshot=snapshot,
            final_signal=final_signal,
            blocked_reason=blocked_reason,
            metadata={"diagnostics": diagnostics, "global_trade": self._global_status or {}},
        )
        if metadata:
            event.metadata.update(metadata)

        # Ensure JSON-safety (NaN/Inf) before storing/emitting.
        event_dict = _sanitize_for_json(event.to_dict())
        self._history[option_type].appendleft(event_dict)
        self._latest_event[option_type] = event_dict

        # True realtime: emit to Socket.IO (throttled; emit only on change)
        if self.socketio_emit_enabled:
            self._emit_socketio_snapshot(option_type, event_dict)
        return event_dict

    def _emit_socketio_snapshot(self, option_type: str, event_dict: Dict[str, Any]) -> None:
        """Best-effort Socket.IO emit; safe to call from tick threads."""
        global _sio_cache
        try:
            now_ts = time.time()
            last_ts = self._last_emit_ts.get(option_type, 0.0)
            if self._emit_min_interval_s and (now_ts - last_ts) < self._emit_min_interval_s:
                return

            # Only emit if this snapshot is new (avoid duplicate events)
            emitted_at = (event_dict or {}).get('emitted_at')
            if emitted_at and self._last_emit_key.get(option_type) == emitted_at:
                return

            # Lazy-load and cache sio to avoid circular imports
            if _sio_cache is None:
                from src.core.socket_server import sio
                _sio_cache = sio

            if _sio_cache:
                _sio_cache.start_background_task(_sio_cache.emit, 'signal_snapshot', event_dict)

            self._last_emit_ts[option_type] = now_ts
            if emitted_at:
                self._last_emit_key[option_type] = str(emitted_at)
        except Exception as e:
            # Never let monitoring/emit issues affect trading loop
            logger.debug(f"Socket.IO emit failed for {option_type}: {e}")
            return

    # ------------------------------------------------------------------
    # Public payload
    # ------------------------------------------------------------------
    def to_payload(self, limit: int = 60) -> Dict[str, Any]:
        limit = max(1, min(int(limit or 60), self._history["CE"].maxlen or 200))

        def build(option_type: str) -> Dict[str, Any]:
            history = list(self._history[option_type])[:limit]
            latest = history[0] if history else None
            return {
                "latest": latest,
                "history": history,
                "pricing": self._latest_price.get(option_type),
            }

        # 🚀 Build orchestrator section
        orchestrator_history = list(self._orchestrator_history)[:limit]
        orchestrator_section = {
            "latest": self._orchestrator_latest,
            "history": orchestrator_history,
            "stats": self._orchestrator_stats,
            "signal_count": len(orchestrator_history),
        }

        payload = {
            "ce": build("CE"),
            "pe": build("PE"),
            "underlying": _sanitize_for_json(self._underlying),  # External source, needs sanitization
            "global": _sanitize_for_json(self._global_status),   # External source, needs sanitization
            "profit": _sanitize_for_json(self._profit_report),   # External source, needs sanitization
            "orchestrator": orchestrator_section,                # 🚀 Multi-strategy signals
            "timestamp": _now_iso(),
        }
        
        # History events are already sanitized in record_snapshot, no need to re-sanitize
        return payload

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _derive_strength(self, snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """Produce a more robust strength summary used by the UI."""
        gates = snapshot.get("gates", {}) or {}
        scores = snapshot.get("scores", {}) or {}
        notes = snapshot.get("notes", []) or []

        gate_outcomes = {
            key: _is_gate_pass(value)
            for key, value in gates.items()
        }
        gate_passes = sum(gate_outcomes.values())
        gate_total = len(gate_outcomes)

        signal_score = _safe_number(scores.get("signal_score"))
        threshold = _safe_number(scores.get("threshold"))
        score_pass = False
        if signal_score is not None and threshold is not None:
            score_pass = signal_score >= threshold

        strength_components = [gate_passes, 1 if score_pass else 0]
        strength_total = gate_total + (1 if signal_score is not None and threshold is not None else 0)
        normalized = (sum(strength_components) / strength_total) if strength_total else 0

        return {
            "gate_passes": gate_passes,
            "gate_total": gate_total,
            "score_pass": score_pass,
            "score": signal_score,
            "threshold": threshold,
            "normalized": round(normalized, 3),
            "notes": notes[-3:],  # surface last few reasons
        }


__all__ = ["SignalMonitor"]
