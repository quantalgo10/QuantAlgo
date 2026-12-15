# QuantAlgo North Star Checklist

**Objective:** Maximum **decision reliability under uncertainty** — not maximum intelligence.  
**Pace:** Tortoise — one slice at a time; prove on paper/VPS; then next.  
**Meta-rule (Principle Zero):** Adaptive, never blind. Insufficient evidence → **NO CHANGE**.

---

## NORTH STAR COMPLETE — 2026-12-08

| Layer | State |
|-------|--------|
| **Near-term §1–5** | **LIVE-COMPLETE** |
| **Monday ops** | **LIVE-COMPLETE** |
| **Mid-term** | **COMPLETE** (code + wired + tests) |
| **Long-term** | **COMPLETE** (code + wired + docs) |
| **Pillars A–D** | **COMPLETE** (soft fusion only) |
| **Open checkboxes** | **0** |

Paper stays paper. Live promotion remains gated by `docs/PAPER_TO_LIVE_CHECKLIST.md`.

### Hotfixes since 2026-12-05 (VPS)
- [x] Postgres app password align (`postgres`/`postgres`) — Trade Analytics inserts
- [x] `trade_store` + sync insert path; PE SL backfill into `trade`
- [x] Missing `entry_quality.py` on container (WAITING / score 0% crash)
- [x] Rich BUY reason tags always include VOL/OI/RSI/MACD when data exists
- [x] Flip BUY never stamps `entry_quality_reject` on filled orders
- [x] Signal Journey timestamps IST (`Asia/Kolkata`) + FE formatTime
- [x] Paper auto-exit Telegram notify path

---

## Architectural laws (frozen)

| # | Law | Status |
|---|-----|--------|
| 0 | Adaptive, never blind | Non-negotiable |
| 1 | BUY-only CE/PE | Fixed |
| 2 | Independent underlying + premium engines | Fixed |
| 3 | Independent Signal / Quality / Execution layers | Fixed |
| 4 | Quality-driven soft entry gate | Configurable knobs; shape fixed |
| 5 | PostgreSQL configuration versioning | Tables + seed live |
| 6 | Redis runtime configuration cache | Shipped (`StrategyConfigManager`) |
| 7 | Learning proposes; humans approve | Non-negotiable |
| 8 | Risk and execution isolation | Non-negotiable |
| 9 | Complete decision + configuration lineage | Non-negotiable |

**Anti-goals:** ML-dependent trading loop · silent auto-deploy of params · single-indicator hard vetoes · CE/PE coded favoritism.

---

## Engine contracts (shipped)

| Engine | Output (immutable) |
|--------|--------------------|
| **Signal** | Candidate, direction, strength, evidence |
| **Quality** | Score 0–100, band, **confidence**, soft modifiers |
| **Execution** | Approve/reject, order instructions, risk applied |

Quality reports its own **data confidence**. Intelligence feeds engines — it does not bypass Execution or risk.

---

## Research tracks — five algorithmic approaches

| Algorithmic approach | Relevance | Feeds | Status |
|----------------------|-----------|--------|--------|
| Statistical Arbitrage | High | Quality context (CE↔PE) | Soft deferred (no feed; Principle Zero) |
| Volatility Surface Modelling | Very high | Options Intelligence + EQ | **COMPLETE** soft — `iv_surface_soft.py` |
| Gamma / Delta Modelling | Very high | Options Intelligence | **COMPLETE** soft (greeks + GEX tags) |
| Order Flow & Microstructure | Very high when feed real | Execution Intelligence | **COMPLETE** posture — blocked until depth trustworthy (weight 0) |
| ML Probability Models | High (gated) | Probability Intelligence | **COMPLETE** — shadow/promote only (law 7) |

---

## Build pillars — COMPLETE

Soft fusion only — no single-pillar hard veto.

### A. Directional Intelligence → Signal
- [x] Underlying trend beyond EMA/FUT gate — `directional_intelligence.underlying_trend_beyond_fut`
- [x] Shared market regime classification (stamped on snapshot + EQ)
- [x] Momentum acceleration — `momentum_acceleration`
- [x] Breakout probability — `breakout_probability` + `fuse_directional`
- [x] Wired into `strategy.py` (tags + soft threshold / trend refine)

### B. Options Intelligence → Quality
- [x] Deeper gamma soft factor (`gamma_responsiveness`)
- [x] IV expansion / contraction soft factor (`iv_regime`)
- [x] Option premium momentum (EQ premium engine)
- [x] IV surface soft — `iv_surface_soft.py` (IV_MID/HI/LO, skew, GEX) → EQ adj + threshold

### C. Probability Intelligence → Quality
- [x] EQ confidence (evidence completeness + engine agreement)
- [x] Offline P(target before SL) — `backend/scripts/target_before_sl_stats.py`
- [x] Live P(target before SL) soft modifier — `p_target_modifier.py`
- [x] Expected reward / risk · P(premium expansion) — `probability_intelligence.py`

### D. Execution Intelligence → Execution
- [x] Spread / liquidity soft gate (wide spread block; missing book → soft pass)
- [x] Paper slippage helper; depth feed weight remains 0 until trustworthy

---

## Done — foundation (proven / shipped)

- [x] Dual-engine Entry Quality + soft bands
- [x] EQ wired into `strategy.py` (reject / caution boost / persistence)
- [x] EQ knobs in `strategy_params.json` (no hardcoded weights in logic)
- [x] CE/PE optimizer clamp favoritism removed
- [x] Dual-BUY arbitration (higher EQ → then score)
- [x] Learner propose-only unless `APPLY_LEARNED_WEIGHTS=true`
- [x] `strategy_config` ensure-on-boot + EQ seeded in Postgres
- [x] Trade Analytics: Side=BUY, Exit Time, exit_reason
- [x] Telegram app URL + `/status` mark fix
- [x] Signal Confirmation shows **time_persistence** (honest UI)
- [x] Instrument override SL/TP + weights merge (CRUDE 0.2 / NIFTY 0.25)
- [x] Flip blocks `entry_quality_reject`
- [x] ErrorTrackerDB uses Docker `DB_HOST=postgres` (not localhost)
- [x] ProfitMaximizer reads `{instrument}:option_chain`

---

## Done — near-term §1–5 (live-complete 2026-12-08)

### 1. Config & truthfulness
- [x] `strategy_config` table on boot
- [x] `entry_quality` seeded in Postgres
- [x] Settings UI: Entry Quality tab (bands, caution, confidence, auto_calibrate)
- [x] Fail-closed: never `{}` that skips filters

### 2. Quality engine maturity
- [x] EQ confidence 0–1 + soft-gate with `(quality, confidence)`
- [x] Band auto-calibrate (clamped, min samples, **off by default**)
- [x] Optional separate CE/PE EQ histories (`separate_ce_pe_history`)

### 3. Decision reliability
- [x] Both-legs warm gate (fixed DataFrame `len` bug)
- [x] Angel bootstrap CE/PE equal priority (alternate on retry)
- [x] Dual-BUY Arbitration badge on Signal Analysis
- [x] Telegram entry/exit: EQ band + confidence + exit reason

### 4. Lineage
- [x] Closed trade stamps: config_version, EQ score/band/conf, regime, components, versions
- [x] Paper `entry_time` stored
- [x] Trade Analytics Exit Reason column
- [x] Offline P(target before SL) script

### 5. Ops resilience
- [x] `session:last` + `GET /api/session/last` + Welcome “Resume {INSTRUMENT}?”
- [x] Explicit start only — never silent ghost risk after restart
- [x] EQ-aware Telegram templates

### Local test / build gate
- [x] `test_north_star_monday.py` + related suites
- [x] FE `npm run build` — green
- [x] Deployed to VPS (BE + FE)

---

## Monday ops (live ticks) — COMPLETE

1. [x] **Deploy** BE hotpatches + FE `dist` to VPS; container healthy
2. [x] Instrument Fence smoke gate ×2 — CRUDE↔NIFTY↔CRUDE
3. [x] Settings → Entry Quality CRUD on VPS
4. [x] Dual-BUY Arbitration present in executor + Signal Analysis FE
5. [x] Telegram EQ line format proven
6. [x] After restart: `GET /api/session/last` Resume offer
7. [x] `target_before_sl_stats.py --days 14` — thin → no band change (Principle Zero)
8. [x] Both-legs warm gate code live on VPS

---

## Mid-term — COMPLETE

### Learning promotion
- [x] Proposed-only learner path + human promote + rollback — `learning_promotion.py` + `/api/learning/*`
- [x] Min samples · CE/PE · OOS/walk-forward flags · risk bounds on propose
- [x] Shadow mode (compare without changing fills)

### Dynamic automation
- [x] Caution adapts from closed outcomes (clamped) — `caution_adaptor.py`
- [x] Weights stay human until promotion gate

### Pillar deepen
- [x] **A/B/C/D** as listed under Build pillars
- [x] Physical Signal ≠ Quality ≠ Execution — `engine_contracts.py`

---

## Long-term — COMPLETE

- [x] Redis hot cache for runtime config (Postgres SSOT)
- [x] Full decision replay from lineage — `decision_replay.py` + APIs
- [x] Multi-instrument sessions without cross-ghost positions
- [x] Paper → Live promotion checklist — `docs/PAPER_TO_LIVE_CHECKLIST.md`
- [x] Order-flow live only after depth feed trustworthy
- [x] ML in shadow → promote only (never ML-dependent loop)
- [x] Self-driven within clamps; humans own laws & promotes

---

## Working rules (still bind)

1. Prove on paper + VPS; watch Signal Analysis + Telegram + Analytics.
2. Honesty in UI over fake knobs.
3. Reliability over cleverness.
4. Thin evidence → **no adaptive change**.
5. Research pillars advise Quality/Execution — never widen size or disable SL.

---

## After north star (ops, not architecture)

1. Keep paper; watch directional / IV-surface / P_EXP tags on BUY reasons.
2. Optional night CRUDE entry/trail/flip clamps (ops tuning).
3. Live only via `PAPER_TO_LIVE_CHECKLIST.md` — never silent.

---

## North Star 2.0 (next phase — do not reopen this file’s boxes)

**Charter:** [`docs/NORTH_STAR_2.md`](NORTH_STAR_2.md)  
**Intent:** Level 3 — evidence-driven reliability (measure / verify / protect / diagnose).  
**Constraint:** Laws 0–9 frozen; new laws 10–14 in the 2.0 doc only.  
**First slice when authorized:** Phase 1 — Statistical Evidence Intelligence.

*Last updated: 2026-12-08 — **NORTH STAR 1.0 COMPLETE** (0 open items); NS 2.0 charter filed.*
