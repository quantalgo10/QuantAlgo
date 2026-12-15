"""Order Lifecycle Audit V1 — transition invariants + flip chain (20:13 scenario)."""
from __future__ import annotations

import pytest

from src.core.order_lifecycle_audit import (
    FILLED,
    ORDER_CREATED,
    QUALITY_ACCEPTED,
    QUALITY_REJECTED,
    REVERSAL_BLOCKED,
    RISK_APPROVED,
    RISK_BLOCKED,
    SIGNAL_GENERATED,
    LifecycleTransitionError,
    OrderLifecycleAuditor,
    emit_filled,
    emit_order_created,
    emit_quality_result,
    emit_reversal_blocked,
    emit_risk_result,
    emit_signal_generated,
    get_lifecycle_auditor,
    ui_event_label,
    validate_transition,
)


@pytest.fixture
def aud(monkeypatch):
    """Isolated in-memory auditor (no PG)."""
    a = OrderLifecycleAuditor(memory_limit=100)
    monkeypatch.setattr(
        "src.core.order_lifecycle_audit._persist_fail_soft",
        lambda self, ev: None,
        raising=False,
    )
    a._persist_fail_soft = lambda ev: None  # type: ignore
    monkeypatch.setattr(
        "src.core.order_lifecycle_audit._auditor",
        a,
    )
    return a


class TestTransitionInvariants:
    def test_rejected_cannot_become_order(self):
        with pytest.raises(LifecycleTransitionError) as ei:
            validate_transition(QUALITY_REJECTED, ORDER_CREATED)
        assert "illegal_transition" in str(ei.value)

    def test_rejected_cannot_become_filled(self):
        with pytest.raises(LifecycleTransitionError):
            validate_transition(QUALITY_REJECTED, FILLED)

    def test_risk_blocked_cannot_become_order(self):
        with pytest.raises(LifecycleTransitionError):
            validate_transition(RISK_BLOCKED, ORDER_CREATED)

    def test_accepted_must_pass_risk_before_order(self):
        with pytest.raises(LifecycleTransitionError):
            validate_transition(QUALITY_ACCEPTED, ORDER_CREATED)
        validate_transition(QUALITY_ACCEPTED, RISK_APPROVED)
        validate_transition(RISK_APPROVED, ORDER_CREATED)

    def test_gate_reason_forbidden_on_filled(self):
        with pytest.raises(LifecycleTransitionError) as ei:
            validate_transition(ORDER_CREATED, FILLED, reason_code="entry_quality_reject")
        assert "gate_reason_on_execution" in str(ei.value)

    def test_happy_path_entry(self):
        validate_transition(None, SIGNAL_GENERATED)
        validate_transition(SIGNAL_GENERATED, QUALITY_ACCEPTED)
        validate_transition(QUALITY_ACCEPTED, RISK_APPROVED)
        validate_transition(RISK_APPROVED, ORDER_CREATED)
        validate_transition(ORDER_CREATED, FILLED, reason_code="EMA_TREND")


class TestAuditorRecord:
    def test_hard_fail_does_not_write(self, aud):
        sig = aud.record(
            SIGNAL_GENERATED,
            trade_id="t1",
            correlation_id="c1",
            instrument="CE",
            action="BUY",
        )
        q = aud.record(
            QUALITY_REJECTED,
            trade_id=sig.trade_id,
            correlation_id=sig.correlation_id,
            parent_event_id=sig.event_id,
            instrument=sig.instrument,
            action="BUY",
            reason_code="entry_quality_reject",
        )
        before = len(aud._memory)
        with pytest.raises(LifecycleTransitionError):
            aud.record(
                ORDER_CREATED,
                trade_id=q.trade_id,
                correlation_id=q.correlation_id,
                parent_event_id=q.event_id,
                instrument=q.instrument,
                action="BUY",
            )
        assert len(aud._memory) == before


class TestFlipChain2033:
    """Reproduce the recommended UI timeline — no CE BUY order."""

    def test_reversal_quality_reject_timeline(self, aud):
        # PE exit filled (simplified chain for exit)
        pe_sig = emit_signal_generated(
            instrument="CRUDEOIL16DEC267600PE",
            option_type="PE",
            action="SELL",
            price=198.94,
            quantity=100,
            mode="paper",
            reason_code="reversal_flip",
        )
        pe_q = emit_quality_result(pe_sig, accepted=True, reason_code="exit_ok")
        pe_r = emit_risk_result(pe_q, approved=True, reason_code="exit")
        pe_o = emit_order_created(pe_r, reason_code="reversal_flip")
        pe_fill = emit_filled(pe_o, price=198.94, quantity=100, reason_code="reversal_flip")

        corr = pe_fill.correlation_id
        # CE flip attempt shares correlation_id
        ce_sig = emit_signal_generated(
            instrument="CRUDEOIL16DEC267600CE",
            option_type="CE",
            action="BUY",
            price=184.05,
            quantity=100,
            mode="paper",
            correlation_id=corr,
            reason_code="reversal_candidate",
        )
        ce_q = emit_quality_result(
            ce_sig,
            accepted=False,
            reason_code="entry_quality_reject",
            quality_score=0.42,
            quality_confidence=0.55,
        )
        blocked = emit_reversal_blocked(
            instrument="CRUDEOIL16DEC267600CE",
            option_type="CE",
            reason_code="opposite_leg_quality_reject",
            price=184.05,
            quantity=100,
            correlation_id=corr,
            parent_event_id=ce_q.event_id,
            metadata={"exited_leg": "PE"},
        )

        chain = aud.get_by_correlation(corr)
        types = [e["event_type"] for e in chain]
        assert QUALITY_REJECTED in types
        assert REVERSAL_BLOCKED in types
        assert ORDER_CREATED not in [
            e["event_type"]
            for e in chain
            if e.get("option_type") == "CE" and e.get("action") == "BUY"
        ]
        assert FILLED not in [
            e["event_type"]
            for e in chain
            if e.get("option_type") == "CE" and e.get("action") == "BUY"
        ]

        ev, st = ui_event_label(ce_sig.event_type)
        assert ev == "ENTRY SIGNAL" and st == "GENERATED"
        ev, st = ui_event_label(ce_q.event_type)
        assert ev == "QUALITY" and st == "REJECTED"
        ev, st = ui_event_label(blocked.event_type)
        assert ev == "REVERSAL" and st == "BLOCKED"

    def test_exit_success_does_not_imply_reversal_entry(self, aud):
        pe_sig = emit_signal_generated(
            instrument="PE", option_type="PE", action="SELL", price=100.0, quantity=1
        )
        pe_q = emit_quality_result(pe_sig, accepted=True)
        pe_r = emit_risk_result(pe_q, approved=True)
        pe_o = emit_order_created(pe_r, reason_code="reversal_flip")
        pe_fill = emit_filled(pe_o, reason_code="reversal_flip")
        # Opposite blocked — legal
        emit_reversal_blocked(
            instrument="CE",
            option_type="CE",
            correlation_id=pe_fill.correlation_id,
            parent_event_id=pe_fill.event_id,
        )
        # Illegal: try to FILLED CE from QUALITY_REJECTED
        ce_sig = emit_signal_generated(
            instrument="CE", option_type="CE", action="BUY", price=90.0, quantity=1
        )
        ce_q = emit_quality_result(ce_sig, accepted=False, reason_code="entry_quality_reject")
        with pytest.raises(LifecycleTransitionError):
            aud.record(
                FILLED,
                trade_id=ce_q.trade_id,
                correlation_id=ce_q.correlation_id,
                parent_event_id=ce_q.event_id,
                instrument="CE",
                action="BUY",
                reason_code="entry_quality_reject",
            )
