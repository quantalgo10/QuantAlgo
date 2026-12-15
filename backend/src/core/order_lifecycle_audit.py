"""
Order Lifecycle Audit V1 — append-only decision/execution history.

Separate from `trade` (positions / P&L). Strategy math is not modified here;
callers at EQ / risk / paper-live edges emit events.

Confirmed V1 decisions:
- Rich event enum (SIGNAL / QUALITY / RISK / ORDER / FILLED / REVERSAL_BLOCKED)
- correlation_id for flip chains (per-leg trade_id stays independent)
- Fail-soft PostgreSQL writes; hard-fail illegal in-process transitions
"""
from __future__ import annotations

import logging
import os
import threading
import uuid
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)

# ── Canonical event types (UI maps these to Event / Status columns) ──────────
SIGNAL_GENERATED = "SIGNAL_GENERATED"
QUALITY_ACCEPTED = "QUALITY_ACCEPTED"
QUALITY_REJECTED = "QUALITY_REJECTED"
RISK_APPROVED = "RISK_APPROVED"
RISK_BLOCKED = "RISK_BLOCKED"
ORDER_CREATED = "ORDER_CREATED"
ORDER_SUBMITTED = "ORDER_SUBMITTED"
ORDER_FAILED = "ORDER_FAILED"
FILLED = "FILLED"
REVERSAL_BLOCKED = "REVERSAL_BLOCKED"

ALL_EVENT_TYPES: Set[str] = {
    SIGNAL_GENERATED,
    QUALITY_ACCEPTED,
    QUALITY_REJECTED,
    RISK_APPROVED,
    RISK_BLOCKED,
    ORDER_CREATED,
    ORDER_SUBMITTED,
    ORDER_FAILED,
    FILLED,
    REVERSAL_BLOCKED,
}

# Allowed parent → child edges (hard invariant). None = chain start.
ALLOWED_TRANSITIONS: Dict[Optional[str], Set[str]] = {
    None: {SIGNAL_GENERATED, REVERSAL_BLOCKED},  # REVERSAL_BLOCKED may hang off EXIT fill via parent
    SIGNAL_GENERATED: {QUALITY_ACCEPTED, QUALITY_REJECTED, RISK_BLOCKED, REVERSAL_BLOCKED},
    QUALITY_ACCEPTED: {RISK_APPROVED, RISK_BLOCKED},
    QUALITY_REJECTED: {REVERSAL_BLOCKED},  # flip attempt ends here — never ORDER/FILLED
    RISK_APPROVED: {ORDER_CREATED, ORDER_FAILED},
    RISK_BLOCKED: set(),  # terminal
    ORDER_CREATED: {ORDER_SUBMITTED, ORDER_FAILED, FILLED},  # paper may skip SUBMITTED
    ORDER_SUBMITTED: {FILLED, ORDER_FAILED},
    ORDER_FAILED: set(),
    FILLED: {REVERSAL_BLOCKED},  # exit fill may parent a blocked opposite entry
    REVERSAL_BLOCKED: set(),
}

# Gate codes that must never be used as FILLED / ORDER execution reasons
EXECUTION_FORBIDDEN_REASONS: Set[str] = {
    "entry_quality_reject",
    "score_below_threshold",
    "persistence_building",
    "waiting_persistence",
    "startup_warmup",
    "insufficient_data",
    "direction_blocked",
    "trend_misaligned",
    "trend_misaligned_grace",
    "no_price_momentum",
    "none",
    "awaiting",
}

CREATE_LIFECYCLE_SQL = """
CREATE TABLE IF NOT EXISTS order_lifecycle_events (
    event_id           UUID PRIMARY KEY,
    trade_id           VARCHAR(64),
    correlation_id     VARCHAR(64),
    parent_event_id    UUID,
    event_type         VARCHAR(32) NOT NULL,
    instrument         VARCHAR(100),
    option_type        VARCHAR(8),
    action             VARCHAR(16),
    quantity           INTEGER,
    price              NUMERIC(14, 4),
    quality_score      NUMERIC(10, 4),
    quality_confidence NUMERIC(8, 4),
    reason_code        VARCHAR(64),
    strategy_version   VARCHAR(32),
    config_version     VARCHAR(32),
    mode               VARCHAR(16),
    timestamp          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    metadata           JSONB
);
CREATE INDEX IF NOT EXISTS idx_ole_ts ON order_lifecycle_events(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_ole_trade ON order_lifecycle_events(trade_id);
CREATE INDEX IF NOT EXISTS idx_ole_corr ON order_lifecycle_events(correlation_id);
CREATE INDEX IF NOT EXISTS idx_ole_type ON order_lifecycle_events(event_type);
CREATE INDEX IF NOT EXISTS idx_ole_parent ON order_lifecycle_events(parent_event_id);
"""

_TABLE_READY = False
_TABLE_LOCK = threading.Lock()


def _db_kwargs() -> Dict[str, Any]:
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
        "connect_timeout": 5,
    }


def ensure_lifecycle_table() -> bool:
    """Create order_lifecycle_events if missing. Fail-soft."""
    global _TABLE_READY
    if _TABLE_READY:
        return True
    # Unit tests: never block on PG connect timeouts
    if (
        "pytest" in __import__("sys").modules
        or bool(os.getenv("PYTEST_CURRENT_TEST"))
        or os.getenv("QUANTALGO_ENV", "").strip().lower() in ("test", "testing")
    ):
        return False
    with _TABLE_LOCK:
        if _TABLE_READY:
            return True
        try:
            import psycopg2
            conn = psycopg2.connect(**_db_kwargs())
            cur = conn.cursor()
            cur.execute(CREATE_LIFECYCLE_SQL)
            conn.commit()
            cur.close()
            conn.close()
            _TABLE_READY = True
            logger.info("✅ order_lifecycle_events table verified/created")
            return True
        except Exception as e:
            logger.warning(f"ensure_lifecycle_table failed: {e}")
            return False


def new_event_id() -> str:
    return str(uuid.uuid4())


def new_correlation_id(prefix: str = "corr") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def new_trade_id(prefix: str = "trd") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


@dataclass
class LifecycleEvent:
    event_id: str
    event_type: str
    timestamp: str
    trade_id: Optional[str] = None
    correlation_id: Optional[str] = None
    parent_event_id: Optional[str] = None
    instrument: Optional[str] = None
    option_type: Optional[str] = None
    action: Optional[str] = None
    quantity: Optional[int] = None
    price: Optional[float] = None
    quality_score: Optional[float] = None
    quality_confidence: Optional[float] = None
    reason_code: Optional[str] = None
    strategy_version: Optional[str] = None
    config_version: Optional[str] = None
    mode: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        return d


class LifecycleTransitionError(ValueError):
    """Illegal lifecycle edge — hard fail in-process (does not write)."""


def validate_transition(
    parent_type: Optional[str],
    child_type: str,
    *,
    reason_code: Optional[str] = None,
) -> None:
    """Hard invariants. Raises LifecycleTransitionError on violation."""
    if child_type not in ALL_EVENT_TYPES:
        raise LifecycleTransitionError(f"unknown_event_type:{child_type}")

    allowed = ALLOWED_TRANSITIONS.get(parent_type)
    if allowed is None:
        raise LifecycleTransitionError(f"unknown_parent_type:{parent_type}")
    if child_type not in allowed:
        raise LifecycleTransitionError(
            f"illegal_transition:{parent_type or 'ROOT'}->{child_type}"
        )

    # Non-negotiable: REJECTED / BLOCKED never become ORDER/FILLED (covered by graph),
    # plus gate codes never on execution events.
    if child_type in (ORDER_CREATED, ORDER_SUBMITTED, FILLED):
        rc = str(reason_code or "").strip().lower()
        if rc in EXECUTION_FORBIDDEN_REASONS:
            raise LifecycleTransitionError(
                f"gate_reason_on_execution:{reason_code}"
            )


class OrderLifecycleAuditor:
    """
    Central append-only recorder.

    - validate_transition: hard fail (no write)
    - persist: fail-soft (memory ring + best-effort PG)
    """

    def __init__(self, memory_limit: int = 500):
        self._lock = threading.RLock()
        self._memory: List[LifecycleEvent] = []
        self._by_id: Dict[str, LifecycleEvent] = {}
        self._memory_limit = memory_limit
        self._strategy_version = os.getenv("STRATEGY_VERSION", "1.0.0")
        self._config_version = os.getenv("CONFIG_VERSION", "runtime")

    def record(
        self,
        event_type: str,
        *,
        trade_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        parent_event_id: Optional[str] = None,
        instrument: Optional[str] = None,
        option_type: Optional[str] = None,
        action: Optional[str] = None,
        quantity: Optional[int] = None,
        price: Optional[float] = None,
        quality_score: Optional[float] = None,
        quality_confidence: Optional[float] = None,
        reason_code: Optional[str] = None,
        mode: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        strategy_version: Optional[str] = None,
        config_version: Optional[str] = None,
        event_id: Optional[str] = None,
        skip_transition_check: bool = False,
    ) -> LifecycleEvent:
        parent_type: Optional[str] = None
        with self._lock:
            if parent_event_id:
                parent = self._by_id.get(parent_event_id)
                if parent is None:
                    # Parent may only exist in PG (restart). Allow edge if type unknown
                    # only when skip; otherwise require in-memory parent for hard rules.
                    if not skip_transition_check:
                        raise LifecycleTransitionError(
                            f"missing_parent_event:{parent_event_id}"
                        )
                else:
                    parent_type = parent.event_type

            if not skip_transition_check:
                validate_transition(parent_type, event_type, reason_code=reason_code)

            ev = LifecycleEvent(
                event_id=event_id or new_event_id(),
                event_type=event_type,
                timestamp=datetime.now(timezone.utc).isoformat(),
                trade_id=trade_id,
                correlation_id=correlation_id,
                parent_event_id=parent_event_id,
                instrument=instrument,
                option_type=option_type,
                action=action,
                quantity=quantity,
                price=float(price) if price is not None else None,
                quality_score=float(quality_score) if quality_score is not None else None,
                quality_confidence=(
                    float(quality_confidence) if quality_confidence is not None else None
                ),
                reason_code=reason_code,
                strategy_version=strategy_version or self._strategy_version,
                config_version=config_version or self._config_version,
                mode=mode,
                metadata=dict(metadata or {}),
            )
            self._memory.append(ev)
            self._by_id[ev.event_id] = ev
            if len(self._memory) > self._memory_limit:
                old = self._memory.pop(0)
                self._by_id.pop(old.event_id, None)

        self._persist_fail_soft(ev)
        return ev

    def _persist_fail_soft(self, ev: LifecycleEvent) -> None:
        try:
            if not ensure_lifecycle_table():
                return
            import psycopg2
            from psycopg2.extras import Json

            conn = psycopg2.connect(**_db_kwargs())
            cur = conn.cursor()
            cur.execute(
                """
                INSERT INTO order_lifecycle_events (
                    event_id, trade_id, correlation_id, parent_event_id, event_type,
                    instrument, option_type, action, quantity, price,
                    quality_score, quality_confidence, reason_code,
                    strategy_version, config_version, mode, timestamp, metadata
                ) VALUES (
                    %s,%s,%s,%s,%s,
                    %s,%s,%s,%s,%s,
                    %s,%s,%s,
                    %s,%s,%s,%s,%s
                )
                ON CONFLICT (event_id) DO NOTHING
                """,
                (
                    ev.event_id,
                    ev.trade_id,
                    ev.correlation_id,
                    ev.parent_event_id,
                    ev.event_type,
                    ev.instrument,
                    ev.option_type,
                    ev.action,
                    ev.quantity,
                    ev.price,
                    ev.quality_score,
                    ev.quality_confidence,
                    ev.reason_code,
                    ev.strategy_version,
                    ev.config_version,
                    ev.mode,
                    ev.timestamp,
                    Json(ev.metadata or {}),
                ),
            )
            conn.commit()
            cur.close()
            conn.close()
        except Exception as e:
            logger.debug(f"lifecycle persist fail-soft: {e}")

    def get_recent(self, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            rows = list(reversed(self._memory[-limit:]))
        return [r.to_dict() for r in rows]

    def get_by_correlation(self, correlation_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [e for e in self._memory if e.correlation_id == correlation_id]
        rows.sort(key=lambda e: e.timestamp)
        return [r.to_dict() for r in rows]

    def get_by_trade(self, trade_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = [e for e in self._memory if e.trade_id == trade_id]
        rows.sort(key=lambda e: e.timestamp)
        return [r.to_dict() for r in rows]

    def fetch_recent_from_db(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Best-effort PG read for UI; falls back to memory."""
        try:
            if not ensure_lifecycle_table():
                return self.get_recent(limit)
            import psycopg2
            from psycopg2.extras import RealDictCursor

            conn = psycopg2.connect(**_db_kwargs())
            cur = conn.cursor(cursor_factory=RealDictCursor)
            cur.execute(
                """
                SELECT event_id::text, trade_id, correlation_id, parent_event_id::text,
                       event_type, instrument, option_type, action, quantity,
                       price::float, quality_score::float, quality_confidence::float,
                       reason_code, strategy_version, config_version, mode,
                       timestamp, metadata
                FROM order_lifecycle_events
                ORDER BY timestamp DESC
                LIMIT %s
                """,
                (int(limit),),
            )
            rows = cur.fetchall()
            cur.close()
            conn.close()
            out = []
            for r in rows:
                d = dict(r)
                ts = d.get("timestamp")
                if hasattr(ts, "isoformat"):
                    d["timestamp"] = ts.isoformat()
                out.append(d)
            return out
        except Exception as e:
            logger.debug(f"lifecycle DB read failed: {e}")
            return self.get_recent(limit)


# Process singleton
_auditor: Optional[OrderLifecycleAuditor] = None
_auditor_lock = threading.Lock()


def get_lifecycle_auditor() -> OrderLifecycleAuditor:
    global _auditor
    if _auditor is None:
        with _auditor_lock:
            if _auditor is None:
                _auditor = OrderLifecycleAuditor()
                ensure_lifecycle_table()
    return _auditor


# ── Convenience helpers for edge instrumentation (no strategy math) ─────────

def emit_signal_generated(
    *,
    instrument: str,
    option_type: str,
    action: str,
    price: float | None = None,
    quantity: int | None = None,
    mode: str = "paper",
    correlation_id: str | None = None,
    trade_id: str | None = None,
    reason_code: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    aud = get_lifecycle_auditor()
    return aud.record(
        SIGNAL_GENERATED,
        trade_id=trade_id or new_trade_id(),
        correlation_id=correlation_id or new_correlation_id(),
        instrument=instrument,
        option_type=option_type,
        action=action,
        price=price,
        quantity=quantity,
        reason_code=reason_code,
        mode=mode,
        metadata=metadata,
    )


def emit_quality_result(
    parent: LifecycleEvent | str,
    *,
    accepted: bool,
    reason_code: str | None = None,
    quality_score: float | None = None,
    quality_confidence: float | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    aud = get_lifecycle_auditor()
    parent_ev = parent if isinstance(parent, LifecycleEvent) else aud._by_id.get(str(parent))
    if parent_ev is None and isinstance(parent, str):
        raise LifecycleTransitionError(f"missing_parent_event:{parent}")
    assert parent_ev is not None
    return aud.record(
        QUALITY_ACCEPTED if accepted else QUALITY_REJECTED,
        trade_id=parent_ev.trade_id,
        correlation_id=parent_ev.correlation_id,
        parent_event_id=parent_ev.event_id,
        instrument=parent_ev.instrument,
        option_type=parent_ev.option_type,
        action=parent_ev.action,
        quantity=parent_ev.quantity,
        price=parent_ev.price,
        quality_score=quality_score,
        quality_confidence=quality_confidence,
        reason_code=reason_code,
        mode=parent_ev.mode,
        metadata=metadata,
    )


def emit_risk_result(
    parent: LifecycleEvent,
    *,
    approved: bool,
    reason_code: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    aud = get_lifecycle_auditor()
    return aud.record(
        RISK_APPROVED if approved else RISK_BLOCKED,
        trade_id=parent.trade_id,
        correlation_id=parent.correlation_id,
        parent_event_id=parent.event_id,
        instrument=parent.instrument,
        option_type=parent.option_type,
        action=parent.action,
        quantity=parent.quantity,
        price=parent.price,
        quality_score=parent.quality_score,
        quality_confidence=parent.quality_confidence,
        reason_code=reason_code,
        mode=parent.mode,
        metadata=metadata,
    )


def emit_order_created(
    parent: LifecycleEvent,
    *,
    reason_code: str | None = None,
    order_id: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    aud = get_lifecycle_auditor()
    meta = dict(metadata or {})
    if order_id:
        meta["order_id"] = order_id
    return aud.record(
        ORDER_CREATED,
        trade_id=parent.trade_id,
        correlation_id=parent.correlation_id,
        parent_event_id=parent.event_id,
        instrument=parent.instrument,
        option_type=parent.option_type,
        action=parent.action,
        quantity=parent.quantity,
        price=parent.price,
        reason_code=reason_code,
        mode=parent.mode,
        metadata=meta,
    )


def emit_filled(
    parent: LifecycleEvent,
    *,
    price: float | None = None,
    quantity: int | None = None,
    reason_code: str | None = None,
    order_id: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    aud = get_lifecycle_auditor()
    meta = dict(metadata or {})
    if order_id:
        meta["order_id"] = order_id
    return aud.record(
        FILLED,
        trade_id=parent.trade_id,
        correlation_id=parent.correlation_id,
        parent_event_id=parent.event_id,
        instrument=parent.instrument,
        option_type=parent.option_type,
        action=parent.action,
        quantity=quantity if quantity is not None else parent.quantity,
        price=price if price is not None else parent.price,
        reason_code=reason_code,
        mode=parent.mode,
        metadata=meta,
    )


def emit_reversal_blocked(
    *,
    instrument: str,
    option_type: str,
    reason_code: str = "opposite_leg_quality_reject",
    price: float | None = None,
    quantity: int | None = None,
    mode: str = "paper",
    correlation_id: str | None = None,
    parent_event_id: str | None = None,
    trade_id: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent:
    """Opposite-leg flip entry blocked — no ORDER/FILLED child allowed."""
    aud = get_lifecycle_auditor()
    parent_type = None
    if parent_event_id:
        parent = aud._by_id.get(parent_event_id)
        parent_type = parent.event_type if parent else None
        # Allow hanging off FILLED exit or SIGNAL_GENERATED entry attempt
        if parent_type not in (None, FILLED, SIGNAL_GENERATED, QUALITY_REJECTED):
            # Still record under SIGNAL path if parent missing after restart
            pass
    return aud.record(
        REVERSAL_BLOCKED,
        trade_id=trade_id or new_trade_id("flip"),
        correlation_id=correlation_id or new_correlation_id("flip"),
        parent_event_id=parent_event_id,
        instrument=instrument,
        option_type=option_type,
        action="BUY",
        price=price,
        quantity=quantity,
        reason_code=reason_code,
        mode=mode,
        metadata=metadata,
        skip_transition_check=parent_event_id is not None and parent_event_id not in aud._by_id,
    )


def ui_event_label(event_type: str, action: str | None = None) -> Tuple[str, str]:
    """Map canonical type → (Event column, Status column) for Paper Trade timeline."""
    act = str(action or "").upper()
    if event_type == SIGNAL_GENERATED:
        return ("EXIT SIGNAL", "GENERATED") if act == "SELL" else ("ENTRY SIGNAL", "GENERATED")
    if event_type == FILLED:
        return ("EXIT", "FILLED") if act == "SELL" else ("ENTRY", "FILLED")
    mapping = {
        QUALITY_ACCEPTED: ("QUALITY", "ACCEPTED"),
        QUALITY_REJECTED: ("QUALITY", "REJECTED"),
        RISK_APPROVED: ("RISK", "APPROVED"),
        RISK_BLOCKED: ("RISK", "BLOCKED"),
        ORDER_CREATED: ("ORDER", "CREATED"),
        ORDER_SUBMITTED: ("ORDER", "SUBMITTED"),
        ORDER_FAILED: ("ORDER", "FAILED"),
        REVERSAL_BLOCKED: ("REVERSAL", "BLOCKED"),
    }
    return mapping.get(event_type, (event_type, "—"))


def _option_type_from_symbol(symbol: str | None, fallback: str | None = None) -> str | None:
    s = str(symbol or "").upper()
    if s.endswith("CE") or "CE" in s[-4:]:
        return "CE"
    if s.endswith("PE") or "PE" in s[-4:]:
        return "PE"
    return fallback


def emit_paper_fill_chain(
    *,
    symbol: str,
    action: str,
    price: float,
    quantity: int,
    reason_code: str | None = None,
    order_id: str | None = None,
    correlation_id: str | None = None,
    mode: str = "paper",
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent | None:
    """
    Condensed happy-path chain for paper FILLED rows (instrumentation only).
    Gate codes as reason_code are refused (returns None).
    """
    try:
        rc = str(reason_code or "").strip()
        if rc.lower() in EXECUTION_FORBIDDEN_REASONS:
            logger.warning(f"lifecycle: refuse fill chain for gate reason={rc}")
            return None
        opt = _option_type_from_symbol(symbol)
        sig = emit_signal_generated(
            instrument=symbol,
            option_type=opt or "?",
            action=action,
            price=price,
            quantity=quantity,
            mode=mode,
            correlation_id=correlation_id,
            reason_code=rc or action,
            metadata=metadata,
        )
        # Exits skip EQ narrative — treat as accepted for audit continuity
        q = emit_quality_result(sig, accepted=True, reason_code=rc or "pass")
        r = emit_risk_result(q, approved=True, reason_code="approved")
        o = emit_order_created(r, reason_code=rc or action, order_id=order_id)
        return emit_filled(
            o, price=price, quantity=quantity, reason_code=rc or action, order_id=order_id
        )
    except Exception as e:
        logger.debug(f"emit_paper_fill_chain skipped: {e}")
        return None


def emit_paper_entry_rejected_chain(
    *,
    symbol: str,
    price: float | None = None,
    quantity: int | None = None,
    reason_code: str = "entry_quality_reject",
    correlation_id: str | None = None,
    mode: str = "paper",
    is_flip: bool = False,
    detail: str | None = None,
    metadata: Dict[str, Any] | None = None,
) -> LifecycleEvent | None:
    """SIGNAL → QUALITY_REJECTED [→ REVERSAL_BLOCKED]. Never ORDER/FILLED."""
    try:
        meta = dict(metadata or {})
        if detail:
            meta["detail"] = detail
        opt = _option_type_from_symbol(symbol, "CE")
        sig = emit_signal_generated(
            instrument=symbol,
            option_type=opt or "CE",
            action="BUY",
            price=price,
            quantity=quantity,
            mode=mode,
            correlation_id=correlation_id,
            reason_code="reversal_candidate" if is_flip else "entry_candidate",
            metadata=meta,
        )
        q = emit_quality_result(
            sig,
            accepted=False,
            reason_code=reason_code or "entry_quality_reject",
            metadata=meta,
        )
        if is_flip or (detail and "flip" in str(detail).lower()):
            return emit_reversal_blocked(
                instrument=symbol,
                option_type=opt or "CE",
                reason_code="opposite_leg_quality_reject",
                price=price,
                quantity=quantity,
                mode=mode,
                correlation_id=sig.correlation_id,
                parent_event_id=q.event_id,
                trade_id=sig.trade_id,
                metadata=meta,
            )
        return q
    except Exception as e:
        logger.debug(f"emit_paper_entry_rejected_chain skipped: {e}")
        return None
