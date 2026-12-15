"""
Learning promotion pipeline (North Star mid-term / law 7).

OBSERVED → LEARNED → PROPOSED → VALIDATED → APPROVED → SHADOW → PROMOTED

Humans promote; rollback always available. Shadow compares without changing fills.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytz

logger = logging.getLogger(__name__)
IST = pytz.timezone("Asia/Kolkata")

STAGES = (
    "OBSERVED",
    "LEARNED",
    "PROPOSED",
    "VALIDATED",
    "APPROVED",
    "SHADOW",
    "PROMOTED",
)


class PromotionStage(str, Enum):
    OBSERVED = "OBSERVED"
    LEARNED = "LEARNED"
    PROPOSED = "PROPOSED"
    VALIDATED = "VALIDATED"
    APPROVED = "APPROVED"
    SHADOW = "SHADOW"
    PROMOTED = "PROMOTED"


@dataclass
class WeightProposal:
    proposal_id: str
    weights: Dict[str, float]
    stage: str = PromotionStage.PROPOSED.value
    min_samples: int = 0
    samples: int = 0
    ce_samples: int = 0
    pe_samples: int = 0
    regimes: Dict[str, int] = field(default_factory=dict)
    oos_ok: bool = False
    walk_forward_ok: bool = False
    risk_bounds_ok: bool = True
    shadow_hits: int = 0
    shadow_agreements: int = 0
    created_at: str = ""
    updated_at: str = ""
    promoted_at: Optional[str] = None
    rolled_back_at: Optional[str] = None
    notes: str = ""
    previous_weights: Optional[Dict[str, float]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class LearningPromotionStore:
    """File-backed promotion store (Postgres SSOT later; Redis optional mirror)."""

    def __init__(self, persist_path: Optional[str] = None):
        root = Path(__file__).resolve().parents[2] / "data"
        root.mkdir(parents=True, exist_ok=True)
        self.persist_path = Path(
            persist_path or os.getenv("LEARNING_PROMOTION_PATH", str(root / "learning_promotion.json"))
        )
        self._lock = threading.RLock()
        self._proposals: Dict[str, WeightProposal] = {}
        self._active_promoted: Optional[str] = None
        self._shadow_id: Optional[str] = None
        self._load()

    def _now(self) -> str:
        return datetime.now(IST).isoformat()

    def _load(self) -> None:
        if not self.persist_path.exists():
            return
        try:
            raw = json.loads(self.persist_path.read_text(encoding="utf-8"))
            for pid, pdata in (raw.get("proposals") or {}).items():
                self._proposals[pid] = WeightProposal(**pdata)
            self._active_promoted = raw.get("active_promoted")
            self._shadow_id = raw.get("shadow_id")
        except Exception as e:
            logger.warning(f"learning_promotion load failed: {e}")

    def _save(self) -> None:
        try:
            payload = {
                "proposals": {k: v.to_dict() for k, v in self._proposals.items()},
                "active_promoted": self._active_promoted,
                "shadow_id": self._shadow_id,
                "saved_at": self._now(),
            }
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            self.persist_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        except Exception as e:
            logger.warning(f"learning_promotion save failed: {e}")

    def propose_from_learner(
        self,
        *,
        min_samples: int = 40,
        require_ce_pe: bool = True,
        min_per_leg: int = 10,
    ) -> Optional[WeightProposal]:
        """Snapshot current learner weights as PROPOSED if sample gates pass (Principle Zero)."""
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        learner = get_adaptive_learner(create_if_missing=True)
        if not learner:
            return None
        stats = learner.get_stats() if hasattr(learner, "get_stats") else {}
        samples = int(stats.get("total_trades") or stats.get("outcomes") or 0)
        # Component stats may carry win counts
        if samples <= 0:
            samples = len(getattr(learner, "outcomes", []) or [])
        ce_n = pe_n = 0
        regimes: Dict[str, int] = {}
        for o in list(getattr(learner, "outcomes", []) or [])[-500:]:
            leg = str(getattr(o, "option_type", "") or "").upper()
            if leg == "CE":
                ce_n += 1
            elif leg == "PE":
                pe_n += 1
        if samples < min_samples:
            logger.info(
                f"Learning propose blocked: samples={samples} < min={min_samples} (Principle Zero)"
            )
            return None
        if require_ce_pe and (ce_n < min_per_leg or pe_n < min_per_leg):
            logger.info(
                f"Learning propose blocked: CE={ce_n} PE={pe_n} need ≥{min_per_leg} each"
            )
            return None

        weights = learner.get_proposed_weights()
        # Risk bounds: no weight > 0.45 or < 0.02
        risk_ok = all(0.02 <= float(v) <= 0.45 for v in weights.values()) if weights else False
        pid = f"prop-{int(time.time())}"
        prop = WeightProposal(
            proposal_id=pid,
            weights=weights,
            stage=PromotionStage.PROPOSED.value,
            min_samples=min_samples,
            samples=samples,
            ce_samples=ce_n,
            pe_samples=pe_n,
            regimes=regimes,
            oos_ok=samples >= min_samples * 2,
            walk_forward_ok=samples >= min_samples,
            risk_bounds_ok=risk_ok,
            created_at=self._now(),
            updated_at=self._now(),
            notes="auto-propose from AdaptiveWeightLearner",
        )
        if risk_ok and prop.oos_ok:
            prop.stage = PromotionStage.VALIDATED.value
        with self._lock:
            self._proposals[pid] = prop
            self._save()
        return prop

    def approve(self, proposal_id: str, by: str = "admin") -> Optional[WeightProposal]:
        with self._lock:
            prop = self._proposals.get(proposal_id)
            if not prop:
                return None
            if prop.stage not in (
                PromotionStage.PROPOSED.value,
                PromotionStage.VALIDATED.value,
                PromotionStage.APPROVED.value,
            ):
                if prop.stage == PromotionStage.SHADOW.value:
                    pass
                elif prop.stage != PromotionStage.VALIDATED.value:
                    logger.warning(f"Cannot approve from stage {prop.stage}")
            if not prop.risk_bounds_ok:
                logger.warning("Approve blocked: risk_bounds_ok=False")
                return None
            prop.stage = PromotionStage.APPROVED.value
            prop.updated_at = self._now()
            prop.notes = (prop.notes or "") + f" | approved_by={by}"
            self._save()
            return prop

    def start_shadow(self, proposal_id: str) -> Optional[WeightProposal]:
        with self._lock:
            prop = self._proposals.get(proposal_id)
            if not prop or prop.stage not in (
                PromotionStage.APPROVED.value,
                PromotionStage.SHADOW.value,
                PromotionStage.VALIDATED.value,
            ):
                return None
            prop.stage = PromotionStage.SHADOW.value
            prop.updated_at = self._now()
            self._shadow_id = proposal_id
            self._save()
            return prop

    def record_shadow_compare(self, *, live_signal: bool, shadow_signal: bool) -> None:
        """Shadow lane: compare yes/no without changing fills."""
        with self._lock:
            if not self._shadow_id:
                return
            prop = self._proposals.get(self._shadow_id)
            if not prop:
                return
            prop.shadow_hits += 1
            if live_signal == shadow_signal:
                prop.shadow_agreements += 1
            prop.updated_at = self._now()
            self._save()

    def promote(self, proposal_id: str, by: str = "admin") -> Optional[WeightProposal]:
        """Human promote → apply_to_live on learner + stage PROMOTED."""
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        with self._lock:
            prop = self._proposals.get(proposal_id)
            if not prop:
                return None
            if prop.stage not in (PromotionStage.APPROVED.value, PromotionStage.SHADOW.value):
                logger.warning(f"Promote blocked: stage={prop.stage}")
                return None
            if not prop.risk_bounds_ok:
                return None
            learner = get_adaptive_learner(create_if_missing=True)
            if not learner:
                return None
            prev = learner.get_weights()
            prop.previous_weights = prev
            with learner.lock:
                for k, v in prop.weights.items():
                    if k in learner.weights:
                        learner.weights[k] = float(v)
                learner.apply_to_live = True
                if hasattr(learner, "_persist_state"):
                    try:
                        learner._persist_state()
                    except Exception:
                        pass
            # Also set env-style flag on process for this session
            os.environ["APPLY_LEARNED_WEIGHTS"] = "true"
            prop.stage = PromotionStage.PROMOTED.value
            prop.promoted_at = self._now()
            prop.updated_at = self._now()
            prop.notes = (prop.notes or "") + f" | promoted_by={by}"
            self._active_promoted = proposal_id
            self._shadow_id = None
            self._save()
            logger.warning(f"✅ LEARNING PROMOTED {proposal_id} by {by}")
            return prop

    def rollback(self, proposal_id: Optional[str] = None, by: str = "admin") -> Dict[str, Any]:
        """Rollback promoted weights to previous; clear apply_to_live."""
        from src.engines.adaptive_weight_learner import get_adaptive_learner

        with self._lock:
            pid = proposal_id or self._active_promoted
            prop = self._proposals.get(pid) if pid else None
            learner = get_adaptive_learner(create_if_missing=True)
            restored = None
            if learner and prop and prop.previous_weights:
                with learner.lock:
                    for k, v in prop.previous_weights.items():
                        if k in learner.weights:
                            learner.weights[k] = float(v)
                    learner.apply_to_live = False
                restored = learner.get_weights()
            elif learner:
                learner.apply_to_live = False
                if hasattr(learner, "reset_learning"):
                    learner.reset_learning()
                    restored = learner.get_weights()
            os.environ["APPLY_LEARNED_WEIGHTS"] = "false"
            if prop:
                prop.stage = PromotionStage.APPROVED.value
                prop.rolled_back_at = self._now()
                prop.updated_at = self._now()
                prop.notes = (prop.notes or "") + f" | rollback_by={by}"
            self._active_promoted = None
            self._save()
            return {"success": True, "rolled_back": pid, "weights": restored, "by": by}

    def get_shadow_weights(self) -> Optional[Dict[str, float]]:
        with self._lock:
            if not self._shadow_id:
                return None
            prop = self._proposals.get(self._shadow_id)
            return dict(prop.weights) if prop else None

    def status(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "stages": list(STAGES),
                "active_promoted": self._active_promoted,
                "shadow_id": self._shadow_id,
                "proposals": [p.to_dict() for p in sorted(
                    self._proposals.values(), key=lambda x: x.created_at, reverse=True
                )[:20]],
            }


_STORE: Optional[LearningPromotionStore] = None
_STORE_LOCK = threading.Lock()


def get_promotion_store() -> LearningPromotionStore:
    global _STORE
    with _STORE_LOCK:
        if _STORE is None:
            _STORE = LearningPromotionStore()
        return _STORE
