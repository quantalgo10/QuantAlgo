"""Exit levels for a long option position (hybrid stop model).

Pure module: no I/O, no clock, no logging. Every input arrives as an argument
and every decision leaves as a return value, so the same rule can be called
from the strategy, the paper trader and the order path and tested alone.

Stop rule (hybrid):

    distance = clamp(ATR * atr_multiplier, floor, cap)
        floor = entry * min_stop_distance_percentage   the stop is never tighter
        cap   = entry * stop_loss_percentage           the stop is never looser

The clamp is applied in the direction the names say. Earlier code applied the
floor with max() on a long stop, which turned it into a ceiling and kept the
stop within the minimum distance, so the cap could never bind.

Only long positions are modelled, because this platform buys options (CE/PE)
and exits by selling them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ExitLevels:
    """Exit prices for one long position, all in the same currency as entry."""

    entry_price: float
    stop_price: float
    stop_distance: float
    target_price: float
    partial_price: float
    trail_distance: float
    partial_exit_pct: float = 0.50


def infer_option_leg(symbol: str | None) -> str | None:
    """Return 'CE' or 'PE' strictly from symbol suffix (never substring match).

    Prevents substring bugs where `'PE' in 'COPPER26DEC850FUT'` evaluated True.
    """
    if not symbol:
        return None
    s = str(symbol).strip().upper()
    if s.endswith("CE"):
        return "CE"
    if s.endswith("PE"):
        return "PE"
    return None


def _positive(name: str, value) -> float:
    """Return value as a float, or raise if it is missing, NaN or not positive."""
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive number, got {value!r}") from exc
    if number != number or number <= 0:
        raise ValueError(f"{name} must be a positive number, got {value!r}")
    return number


def _fraction(name: str, value) -> float:
    """Return a percentage expressed as a fraction (0.25 means 25%), in (0, 1)."""
    number = _positive(name, value)
    if number >= 1:
        raise ValueError(f"{name} must be a fraction below 1, got {value!r}")
    return number


def stop_distance(
    entry_price,
    atr,
    atr_multiplier,
    min_stop_pct,
    max_stop_pct,
) -> float:
    """Distance in price units between entry and the stop, clamped to [floor, cap].

    Raises ValueError when ATR is missing or not positive. There is deliberately
    no fallback: a stop built from a guessed volatility is the kind of silent
    default this rule exists to remove.
    """
    entry = _positive("entry_price", entry_price)
    atr_value = _positive("atr", atr)
    multiplier = _positive("atr_multiplier", atr_multiplier)
    floor = entry * _fraction("min_stop_pct", min_stop_pct)
    cap = entry * _fraction("max_stop_pct", max_stop_pct)
    if floor > cap:
        raise ValueError("min_stop_pct must not exceed max_stop_pct")
    return min(max(atr_value * multiplier, floor), cap)


def resolve_dynamic_reward_R(
    cfg: dict | None,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
) -> tuple[float, float]:
    """Return (reward_R, partial_R) for targets as multiples of stop_distance.

    Automated: scales with regime / IV / score strength — not a fixed target %.
    """
    dyn = (cfg or {}).get("dynamic_exits") or {}
    try:
        reward_r = float(dyn.get("reward_R", 1.5))
    except (TypeError, ValueError):
        reward_r = 1.5
    try:
        partial_r = float(dyn.get("partial_R", 0.75))
    except (TypeError, ValueError):
        partial_r = 0.75
    if reward_r <= 0:
        reward_r = 1.5
    if partial_r <= 0:
        partial_r = 0.75

    regime_key = _normalize_regime(regime)
    # Prefer dynamic_exits regime table; fall back to trail_arm-style keys
    regime_mults = dyn.get("regime_reward_mult") or {}
    if regime_key and regime_key in regime_mults:
        try:
            m = float(regime_mults[regime_key])
            reward_r *= m
            partial_r *= m
        except (TypeError, ValueError):
            pass

    iv_mults = dyn.get("iv_reward_mult") or {}
    bucket = classify_iv_bucket(iv, cfg)
    if bucket in iv_mults:
        try:
            m = float(iv_mults[bucket])
            reward_r *= m
            partial_r *= m
        except (TypeError, ValueError):
            pass

    strength = dyn.get("score_strength") or {}
    if strength.get("enabled", True) and signal_score is not None and threshold is not None:
        try:
            score_f = float(signal_score)
            thr_f = float(threshold)
            if thr_f > 0 and score_f == score_f and thr_f == thr_f:
                edge = score_f / thr_f
                if edge >= float(strength.get("strong_edge_ratio", 1.15)):
                    m = float(strength.get("strong_R_mult", 1.2))
                    reward_r *= m
                    partial_r *= m
                elif edge < float(strength.get("weak_edge_ratio", 1.0)):
                    m = float(strength.get("weak_R_mult", 0.85))
                    reward_r *= m
                    partial_r *= m
        except (TypeError, ValueError):
            pass

    # Partial must stay below full target
    partial_r = min(partial_r, reward_r * 0.85)
    return max(0.5, reward_r), max(0.25, partial_r)


def _targets_from_stop_distance(
    entry: float,
    distance: float,
    cfg: dict,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
) -> tuple[float, float]:
    """Target / partial prices: dynamic R×stop when enabled, else fixed % legacy."""
    dyn = cfg.get("dynamic_exits") or {}
    # Explicit opt-in (strategy_params sets enabled:true). Absent key → legacy fixed %.
    if dyn.get("enabled") is True and distance > 0:
        reward_r, partial_r = resolve_dynamic_reward_R(
            cfg, regime=regime, iv=iv, signal_score=signal_score, threshold=threshold
        )
        try:
            min_tgt = float(dyn.get("min_target_pct", 0.08))
            max_tgt = float(dyn.get("max_target_pct", 0.35))
            min_part = float(dyn.get("min_partial_pct", 0.05))
            max_part = float(dyn.get("max_partial_pct", 0.18))
        except (TypeError, ValueError):
            min_tgt, max_tgt, min_part, max_part = 0.08, 0.35, 0.05, 0.18
        if not (0 < min_tgt < max_tgt < 1):
            min_tgt, max_tgt = 0.08, 0.35
        if not (0 < min_part < max_part < 1):
            min_part, max_part = 0.05, 0.18

        raw_tgt = reward_r * distance
        raw_part = partial_r * distance
        tgt_dist = min(max(raw_tgt, entry * min_tgt), entry * max_tgt)
        part_dist = min(max(raw_part, entry * min_part), entry * max_part)
        # Keep partial strictly below target
        part_dist = min(part_dist, tgt_dist * 0.85)
        return entry + tgt_dist, entry + part_dist

    target_pct = _positive("target_percentage", cfg.get("target_percentage", 0.40))
    partial_pct = _positive("partial_exit_target", cfg.get("partial_exit_target", 0.15))
    return entry * (1.0 + target_pct), entry * (1.0 + partial_pct)


def build_levels(
    entry_price,
    atr,
    atr_multiplier,
    cfg,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
) -> ExitLevels:
    """Compute every exit level for a long entry from the risk configuration.

    ``cfg`` is the ``risk_management`` section of strategy_params.json. The
    caller picks ``atr_multiplier`` for the current regime. Targets are
    automated as R×stop_distance when ``dynamic_exits.enabled`` (default).
    """
    entry = _positive("entry_price", entry_price)
    distance = stop_distance(
        entry,
        atr,
        atr_multiplier,
        cfg["min_stop_distance_percentage"],
        cfg["stop_loss_percentage"],
    )
    target_price, partial_price = _targets_from_stop_distance(
        entry,
        distance,
        cfg,
        regime=regime,
        iv=iv,
        signal_score=signal_score,
        threshold=threshold,
    )
    partial_qty_pct = _fraction("partial_exit_percentage", cfg.get("partial_exit_percentage", 0.50))
    return ExitLevels(
        entry_price=entry,
        stop_price=max(0.01, entry - distance),
        stop_distance=distance,
        target_price=target_price,
        partial_price=partial_price,
        trail_distance=_fraction("trailing_sl_distance", cfg["trailing_sl_distance"]),
        partial_exit_pct=partial_qty_pct,
    )


def resolve_stop_and_targets(
    entry_price,
    cfg: dict,
    atr=None,
    atr_multiplier: float = 1.0,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
) -> ExitLevels:
    """Resolve exit levels using Hybrid ATR clamp when ATR > 0, or capped percentage stop otherwise.

    Targets/partials are dynamic (R × stop_distance, regime/IV/score scaled) when
    ``dynamic_exits`` is enabled — avoids fixed +40% targets against tight ATR stops.
    """
    entry = _positive("entry_price", entry_price)
    max_stop_pct = _fraction("stop_loss_percentage", cfg.get("stop_loss_percentage", 0.20))
    min_stop_pct = _fraction("min_stop_distance_percentage", cfg.get("min_stop_distance_percentage", 0.01))
    effective_min_pct = min(min_stop_pct, max_stop_pct)

    # Allow regime/iv/score from explicit kwargs or embedded in cfg (paper path)
    regime = regime or cfg.get("market_regime")
    iv = iv if iv is not None else cfg.get("iv")
    signal_score = signal_score if signal_score is not None else cfg.get("signal_score")
    threshold = threshold if threshold is not None else cfg.get("threshold")

    has_valid_atr = False
    if atr is not None:
        try:
            atr_f = float(atr)
            has_valid_atr = (atr_f == atr_f) and atr_f > 0
        except (TypeError, ValueError):
            has_valid_atr = False

    if has_valid_atr:
        merged_cfg = {
            **cfg,
            "min_stop_distance_percentage": effective_min_pct,
            "stop_loss_percentage": max_stop_pct,
            "target_percentage": cfg.get("target_percentage", 0.40),
            "partial_exit_target": cfg.get("partial_exit_target", 0.20),
            "trailing_sl_distance": cfg.get("trailing_sl_distance", 0.10),
            "partial_exit_percentage": cfg.get("partial_exit_percentage", 0.50),
        }
        return build_levels(
            entry,
            float(atr),
            float(atr_multiplier or 1.0),
            merged_cfg,
            regime=regime,
            iv=iv,
            signal_score=signal_score,
            threshold=threshold,
        )

    distance = entry * max_stop_pct
    target_price, partial_price = _targets_from_stop_distance(
        entry,
        distance,
        cfg,
        regime=regime,
        iv=iv,
        signal_score=signal_score,
        threshold=threshold,
    )
    trail_dist = _fraction("trailing_sl_distance", cfg.get("trailing_sl_distance", 0.10))
    partial_qty_pct = _fraction("partial_exit_percentage", cfg.get("partial_exit_percentage", 0.50))
    return ExitLevels(
        entry_price=entry,
        stop_price=max(0.01, entry - distance),
        stop_distance=distance,
        target_price=target_price,
        partial_price=partial_price,
        trail_distance=trail_dist,
        partial_exit_pct=partial_qty_pct,
    )


def _normalize_regime(regime: str | None) -> str | None:
    if not regime:
        return None
    key = str(regime).strip().upper()
    if key in ("UPTREND", "DOWNTREND", "TRENDING"):
        return "trending"
    if key == "VOLATILE":
        return "volatile"
    if key == "RANGING":
        return "ranging"
    return str(regime).strip().lower() or None


def classify_iv_bucket(iv, cfg: dict | None) -> str:
    """Map IV to high_iv / medium_iv / low_iv using iv_auto_adjust thresholds."""
    if iv is None or not cfg:
        return "medium_iv"
    try:
        iv_f = float(iv)
    except (TypeError, ValueError):
        return "medium_iv"
    if iv_f != iv_f or iv_f < 0:
        return "medium_iv"
    iv_adj = cfg.get("iv_auto_adjust") or {}
    high = float(iv_adj.get("high_iv_threshold", 0.45))
    low = float(iv_adj.get("low_iv_threshold", 0.20))
    if iv_f >= high:
        return "high_iv"
    if iv_f <= low:
        return "low_iv"
    return "medium_iv"


def resolve_trail_arm_R(
    cfg: dict | None,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
) -> float:
    """Dynamic R multiple for arming trail: profit >= R * stop_distance.

    Scaled by regime, IV bucket, and optional score-vs-threshold strength.
    Not a fixed profit percentage.
    """
    if not cfg:
        return 0.5
    arm = cfg.get("trail_arm") or {}
    if arm.get("enabled", True) is False:
        # Caller may fall back to legacy trailing_sl_percentage
        return 0.0
    try:
        r_mult = float(arm.get("R_multiple", 0.5))
    except (TypeError, ValueError):
        r_mult = 0.5
    if r_mult <= 0:
        r_mult = 0.5

    regime_key = _normalize_regime(regime)
    regime_mults = arm.get("regime_multipliers") or {}
    if regime_key and regime_key in regime_mults:
        try:
            r_mult *= float(regime_mults[regime_key])
        except (TypeError, ValueError):
            pass

    iv_mults = arm.get("iv_multipliers") or {}
    bucket = classify_iv_bucket(iv, cfg)
    if bucket in iv_mults:
        try:
            r_mult *= float(iv_mults[bucket])
        except (TypeError, ValueError):
            pass

    strength = arm.get("score_strength") or {}
    if strength.get("enabled", False) and signal_score is not None and threshold is not None:
        try:
            score_f = float(signal_score)
            thr_f = float(threshold)
            if thr_f > 0 and score_f == score_f and thr_f == thr_f:
                edge = score_f / thr_f
                strong_edge = float(strength.get("strong_edge_ratio", 1.15))
                weak_edge = float(strength.get("weak_edge_ratio", 1.0))
                if edge >= strong_edge:
                    r_mult *= float(strength.get("strong_R_mult", 1.15))
                elif edge < weak_edge:
                    r_mult *= float(strength.get("weak_R_mult", 0.85))
        except (TypeError, ValueError):
            pass

    return max(0.05, r_mult)


def should_arm_trail(
    entry_price,
    current_price,
    stop_distance,
    cfg: dict | None,
    *,
    regime: str | None = None,
    iv=None,
    signal_score=None,
    threshold=None,
    partial_price=None,
) -> bool:
    """Whether trailing should activate for a long option.

    Primary rule: unrealized >= resolve_trail_arm_R(...) * stop_distance.
    Also arms at partial_price when provided (existing partial semantics).
    If trail_arm disabled or stop_distance missing: legacy trailing_sl_percentage.
    """
    try:
        entry = _positive("entry_price", entry_price)
        current = _positive("current_price", current_price)
    except ValueError:
        return False
    if current <= entry:
        return False

    if partial_price is not None:
        try:
            if current >= float(partial_price) > 0:
                return True
        except (TypeError, ValueError):
            pass

    arm = (cfg or {}).get("trail_arm") or {}
    arm_enabled = arm.get("enabled", True) is not False

    stop_dist = None
    if stop_distance is not None:
        try:
            stop_dist = float(stop_distance)
            if stop_dist != stop_dist or stop_dist <= 0:
                stop_dist = None
        except (TypeError, ValueError):
            stop_dist = None

    if arm_enabled and stop_dist is not None:
        r_mult = resolve_trail_arm_R(
            cfg,
            regime=regime,
            iv=iv,
            signal_score=signal_score,
            threshold=threshold,
        )
        if r_mult > 0 and (current - entry) >= (r_mult * stop_dist):
            return True
        return False

    # Legacy fallback: fixed fraction of entry
    try:
        pct = float((cfg or {}).get("trailing_sl_percentage", (cfg or {}).get("partial_exit_target", 0.15)))
    except (TypeError, ValueError):
        pct = 0.15
    if pct <= 0 or pct >= 1:
        pct = 0.15
    return current >= entry * (1.0 + pct)


def profit_ladder_trail_distance(entry_price, peak_price, cfg: dict | None, default_distance: float = 0.10) -> float:
    """Resolve trailing distance from advanced_trailing.profit_ladder when enabled."""
    base_dist = _fraction("default_distance", cfg.get("trailing_sl_distance", default_distance) if cfg else default_distance)
    if not cfg:
        return base_dist
    adv = cfg.get("advanced_trailing") or {}
    if not adv.get("enabled", False):
        return base_dist
    ladder = adv.get("profit_ladder") or {}
    if not ladder.get("enabled", False):
        return base_dist
    levels = ladder.get("levels") or {}
    entry = _positive("entry_price", entry_price)
    peak = _positive("peak_price", peak_price)
    gain_pct = ((peak - entry) / entry) * 100.0
    if gain_pct < 0:
        return base_dist
    if gain_pct >= 100.0 and "100_plus_percent" in levels:
        raw = levels["100_plus_percent"].get("trailing_distance", base_dist)
    elif gain_pct >= 50.0 and "50_100_percent" in levels:
        raw = levels["50_100_percent"].get("trailing_distance", base_dist)
    elif gain_pct >= 20.0 and "20_50_percent" in levels:
        raw = levels["20_50_percent"].get("trailing_distance", base_dist)
    elif "0_20_percent" in levels:
        raw = levels["0_20_percent"].get("trailing_distance", base_dist)
    else:
        return base_dist
    return _fraction("ladder_trailing_distance", raw)


def partial_exit_quantity(qty, lot_size, partial_pct) -> int:
    """Units to sell for a partial exit, always a whole number of lots.

    Exchanges accept only whole-lot orders, so a partial exit must be rounded to
    lots, never to units. Returns 0 when a partial exit is not possible: unknown
    lot size, quantity not a multiple of the lot size, or the split would leave
    no lot to sell (one lot cannot be partly exited).
    """
    try:
        units = int(qty)
        lot = int(lot_size)
        pct = _fraction("partial_exit_percentage", partial_pct)
    except (TypeError, ValueError):
        return 0
    if lot <= 0 or units <= 0 or units % lot != 0:
        return 0
    total_lots = units // lot
    sell_lots = int(total_lots * pct)  # floor: never sell more than the fraction asks for
    if sell_lots < 1 or sell_lots >= total_lots:
        return 0
    return sell_lots * lot


def trailing_stop(
    entry_price,
    peak_price,
    current_stop,
    trail_distance,
    trail_active: bool,
    partial_done: bool,
) -> float:
    """Return the stop after applying the trailing rule. It only ever moves up.

    Once the partial exit has been taken the trail never drops below entry, so a
    winner that is partly booked cannot turn into a loser through the trail.
    """
    if not trail_active:
        return current_stop
    peak = _positive("peak_price", peak_price)
    dist = _fraction("trail_distance", trail_distance)
    candidate = peak * (1.0 - dist)
    if partial_done:
        candidate = max(candidate, _positive("entry_price", entry_price))
    return max(current_stop, candidate)


# Reasons that mean the opposite leg is not a live entry-quality signal.
_FLIP_OPPOSITE_REJECT_REASONS = frozenset(
    {
        "score_below_threshold",
        "no_price_momentum",
        "trend_misaligned",
        "signal_cooldown",
        "outside_trading_hours",
        "startup_warmup",
        "insufficient_data",
        "missing_tick_data",
        "indicator_unavailable",
        "underlying_unavailable",
        "iv_calculation_failed",
        "greeks_failed",
        "value_score_reject",
        "moneyness_reject",
        "time_value_too_low",
        "negative_intrinsic",
        "price_out_of_bounds",
        "invalid_symbol",
        "invalid_symbol_format",
        "placeholder_symbol",
        "invalid_symbol_month",
        "symbol_parse_failed",
        "symbol_parse_error",
        "direction_blocked",
        "position_already_open",
        # EQ reject must match normal entry bar — was missing; fallthrough
        # score_clears_dynamic_thr marked flip-ready on rejected opposite legs (H-A).
        "entry_quality_reject",
    }
)


@dataclass(frozen=True)
class FlipDecision:
    """Outcome of a dynamic reversal-flip evaluation."""

    should_flip: bool
    detail: str
    opposite_score: float | None = None
    opposite_threshold: float | None = None
    loss_R: float | None = None
    min_loss_R: float | None = None


def resolve_flip_min_loss_R(flip_cfg: dict | None) -> float:
    """R multiple of stop_distance required as adverse move before flip.

    Signal/risk scaled — not a fixed −10% premium loss.
    """
    cfg = flip_cfg or {}
    try:
        r = float(cfg.get("min_loss_R", 0.5))
    except (TypeError, ValueError):
        r = 0.5
    if r < 0:
        r = 0.0
    return r


def opposite_signal_ready(
    *,
    opposite_signal: str | None,
    opposite_reason: str | None,
    opposite_score: float | None,
    opposite_threshold: float | None,
    persistence_elapsed: float | None,
    persistence_required: float | None,
    opposite_eq_reject: bool | None = None,
) -> tuple[bool, str]:
    """True when the opposite leg is entry-quality using live signal state."""
    reason = (opposite_reason or "").strip()

    # Reject gates FIRST — never let a stale BUY short-circuit past EQ/score vetoes.
    # Race we hit in paper: PE EXIT_AND_FLIP while CE reason was still BUY, then
    # CE entry stamped entry_quality_reject (orphan flip loss).
    if reason in _FLIP_OPPOSITE_REJECT_REASONS:
        return False, f"opposite_rejected:{reason}"
    if opposite_eq_reject:
        return False, "opposite_rejected:entry_quality_reject"

    # BUY reasons are often composite ("EMA_TREND | VWAP+ | ...")
    if str(opposite_signal or "").upper() == "BUY":
        return True, "opposite_buy"

    if opposite_score is None or opposite_threshold is None:
        return False, "missing_opposite_score_or_threshold"

    try:
        score = float(opposite_score)
        thr = float(opposite_threshold)
    except (TypeError, ValueError):
        return False, "invalid_opposite_score_or_threshold"

    if thr != thr or score != score:  # NaN
        return False, "nan_opposite_score_or_threshold"

    if score < thr:
        return False, f"score_below_dynamic_thr:{score:.3f}<{thr:.3f}"

    # Persistence from opposite adaptive window (not a fixed 30s)
    if persistence_required is not None:
        try:
            req = float(persistence_required)
            elapsed = float(persistence_elapsed or 0.0)
        except (TypeError, ValueError):
            return False, "invalid_persistence"
        if req > 0 and elapsed < req:
            return False, f"persistence_building:{elapsed:.0f}/{req:.0f}s"

    if reason == "persistence_building":
        # Elapsed already cleared above; treat as ready
        return True, "persistence_complete"

    if reason == "score_above_threshold" or reason.startswith("EMA") or "|" in reason:
        return True, "opposite_signal_ready"

    # Score cleared dynamic THR and not in reject set
    return True, "score_clears_dynamic_thr"


def should_reversal_flip(
    *,
    flip_cfg: dict | None,
    flips_today: int,
    hold_seconds: float | None,
    entry_price: float | None,
    current_price: float | None,
    stop_distance: float | None,
    opposite_signal: str | None = None,
    opposite_reason: str | None = None,
    opposite_score: float | None = None,
    opposite_threshold: float | None = None,
    persistence_elapsed: float | None = None,
    persistence_required: float | None = None,
    opposite_eq_reject: bool | None = None,
) -> FlipDecision:
    """Dynamic signal-based flip: exit current leg when opposite is entry-ready.

    Market gates use live opposite dynamic_THR + adaptive persistence and an
    R×stop adverse move — not fixed 0.70 / −10% / 30s. Risk caps only:
    enabled, max_flips_per_day, optional min_hold chop guard.
    """
    cfg = flip_cfg or {}
    if not cfg.get("enabled", False):
        return FlipDecision(False, "disabled")

    try:
        max_flips = int(cfg.get("max_flips_per_day", 3))
    except (TypeError, ValueError):
        max_flips = 3
    if max_flips >= 0 and int(flips_today or 0) >= max_flips:
        return FlipDecision(False, "max_flips_reached")

    try:
        min_hold = float(cfg.get("min_hold_before_flip_seconds", 60))
    except (TypeError, ValueError):
        min_hold = 60.0
    if min_hold > 0:
        if hold_seconds is None:
            return FlipDecision(False, "missing_hold_time")
        if float(hold_seconds) < min_hold:
            return FlipDecision(False, f"min_hold:{hold_seconds:.0f}/{min_hold:.0f}s")

    if entry_price is None or current_price is None:
        return FlipDecision(False, "missing_prices")
    try:
        entry = float(entry_price)
        px = float(current_price)
    except (TypeError, ValueError):
        return FlipDecision(False, "invalid_prices")
    if entry <= 0:
        return FlipDecision(False, "invalid_entry")

    pnl = px - entry
    only_when_losing = bool(cfg.get("only_when_losing", True))
    if only_when_losing and pnl >= 0:
        return FlipDecision(False, "position_not_losing")

    min_loss_r = resolve_flip_min_loss_R(cfg)
    loss_r = None
    adverse = entry - px  # long options: loss when price falls
    dist = 0.0
    if stop_distance is not None:
        try:
            dist = float(stop_distance)
        except (TypeError, ValueError):
            dist = 0.0
        if dist != dist or dist <= 0:
            dist = 0.0

    # R gate needs a real stop unit; do not silently bypass min_loss_R
    if min_loss_r > 0 and dist <= 0:
        return FlipDecision(False, "missing_stop_distance")

    if dist > 0:
        loss_r = adverse / dist
        if loss_r < min_loss_r:
            return FlipDecision(
                False,
                f"loss_R_low:{loss_r:.2f}<{min_loss_r:.2f}",
                opposite_score=_as_float_or_none(opposite_score),
                opposite_threshold=_as_float_or_none(opposite_threshold),
                loss_R=loss_r,
                min_loss_R=min_loss_r,
            )

    ready, ready_detail = opposite_signal_ready(
        opposite_signal=opposite_signal,
        opposite_reason=opposite_reason,
        opposite_score=opposite_score,
        opposite_threshold=opposite_threshold,
        persistence_elapsed=persistence_elapsed,
        persistence_required=persistence_required,
        opposite_eq_reject=opposite_eq_reject,
    )
    if not ready:
        return FlipDecision(
            False,
            ready_detail,
            opposite_score=_as_float_or_none(opposite_score),
            opposite_threshold=_as_float_or_none(opposite_threshold),
            loss_R=loss_r,
            min_loss_R=min_loss_r,
        )

    return FlipDecision(
        True,
        f"flip:{ready_detail}",
        opposite_score=_as_float_or_none(opposite_score),
        opposite_threshold=_as_float_or_none(opposite_threshold),
        loss_R=loss_r,
        min_loss_R=min_loss_r,
    )


def _as_float_or_none(value) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number
