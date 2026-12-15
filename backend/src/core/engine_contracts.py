"""
Immutable Signal / Quality / Execution contracts (North Star mid-term).

Intelligence feeds engines — it does not bypass Execution or risk.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class SignalCandidate:
    """Signal engine output — candidate only, never an order."""

    direction: str  # BUY | NONE | EXIT
    option_type: str  # CE | PE
    strength: float
    threshold: float
    evidence: tuple = ()
    regime: Optional[str] = None
    raw: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "direction": self.direction,
            "option_type": self.option_type,
            "strength": self.strength,
            "threshold": self.threshold,
            "evidence": list(self.evidence),
            "regime": self.regime,
            "raw": dict(self.raw or {}),
        }


@dataclass(frozen=True)
class QualityAssessment:
    """Quality engine output — soft gate modifiers only."""

    quality: float
    confidence: float
    band: str
    reject: bool
    threshold_boost: float = 0.0
    persistence_mult: float = 1.0
    label: str = ""
    factors: Dict[str, float] = field(default_factory=dict)
    engines: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "quality": self.quality,
            "confidence": self.confidence,
            "band": self.band,
            "reject": self.reject,
            "threshold_boost": self.threshold_boost,
            "persistence_mult": self.persistence_mult,
            "label": self.label,
            "factors": dict(self.factors or {}),
            "engines": dict(self.engines or {}),
        }

    @classmethod
    def from_eq_dict(cls, eq: Optional[Dict[str, Any]]) -> "QualityAssessment":
        d = eq or {}
        return cls(
            quality=float(d.get("quality") or 0.0),
            confidence=float(d.get("confidence") or 0.0),
            band=str(d.get("band") or "unknown"),
            reject=bool(d.get("reject")),
            threshold_boost=float(d.get("threshold_boost") or 0.0),
            persistence_mult=float(d.get("persistence_mult") or 1.0),
            label=str(d.get("label") or ""),
            factors=dict(d.get("factors") or {}),
            engines=dict(d.get("engines") or {}),
        )


@dataclass(frozen=True)
class ExecutionDecision:
    """Execution engine output — approve/reject + risk applied. ML never rewrites this."""

    approved: bool
    action: str  # BUY | SELL | EXIT | NONE
    reason: str
    risk: Dict[str, Any] = field(default_factory=dict)
    order_instructions: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "approved": self.approved,
            "action": self.action,
            "reason": self.reason,
            "risk": dict(self.risk or {}),
            "order_instructions": dict(self.order_instructions or {}),
        }
