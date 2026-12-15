# QuantAlgo — North Star 2.0

**Beyond Algorithmic Trading: A Self-Verifying Decision Intelligence System**

**Status:** AUTHORIZED AS NEXT PHASE — not started (implementation gated per phase).  
**Prerequisite:** North Star 1.0 = **COMPLETE** (`docs/NORTH_STAR_CHECKLIST.md`).  
**Rule:** Do **not** reopen completed architecture. Laws 0–9 stay frozen. Soft fusion only. Principle Zero binds.

---

## Governing objective

Maximum **decision reliability**, **capital preservation**, and **measurable trading edge** under uncertainty.

Make QuantAlgo increasingly reliable **without** making it unnecessarily complicated.

**Anti-goal of this phase:** Another 20 indicators or 10 ML models.  
**Goal of this phase:** Measurement and verification infrastructure that proves whether existing intelligence actually works.

---

## Maturity levels

| Level | Capability |
|-------|------------|
| **1 — Algorithmic** | Generates trading signals |
| **2 — Intelligent** | Evaluates signals with independent engines (NS 1.0) |
| **3 — Evidence-driven** | Measures uncertainty, validates decisions, protects capital, diagnoses failures (**NS 2.0 target**) |

Philosophy shift:

| Style | Question |
|-------|----------|
| Conventional | Should I buy CE or PE? |
| Intelligent | Which opportunity has better probability and quality? |
| Evidence-driven | Is the evidence trustworthy, is expected reward worth the risk, can execution be safe, and can we **prove** a genuine edge? |

---

## Frozen inheritance (do not reopen)

- Laws **0–9** from North Star 1.0 remain non-negotiable.
- Signal ≠ Quality ≠ Execution contracts stay physical.
- BUY-only CE/PE; learning proposes, humans approve (law 7).
- Soft fusion only — no single-indicator hard vetoes.
- Paper until `PAPER_TO_LIVE_CHECKLIST.md`.
- Thin evidence → **NO CHANGE** (Principle Zero).

---

## New non-negotiable laws (10–14)

| # | Law | Principle |
|---|-----|-----------|
| 10 | Evidence before confidence | Confidence must be calibrated against actual outcomes |
| 11 | Data integrity first | Untrusted data cannot become trusted evidence |
| 12 | Risk supremacy | No intelligence can override risk controls |
| 13 | Reproducibility | Every decision must be explainable and replayable |
| 14 | Robustness over optimization | Prefer stable performance over historical perfection |

These **complement** laws 0–9; they do not replace them.

**Extra rule (Capital Protection):** No intelligence, learning model, optimizer, or configuration change can disable the risk governor.

---

## 1. Statistical Evidence Intelligence

The system must know whether decisions have an edge.

| Capability | Purpose | Priority |
|------------|---------|----------|
| Win-rate confidence intervals | Uncertainty around observed WR | Critical |
| Expectancy engine | Expected P/L per trade | Critical |
| Profit factor monitoring | Gross profit vs gross loss | Critical |
| Maximum drawdown analysis | Capital deterioration | Critical |
| Risk-adjusted returns | Returns relative to risk | High |
| Consecutive loss analysis | Dangerous losing sequences | High |
| MAE/MFE analytics | Adverse / favourable excursion | High |
| Target-before-SL validation | Empirical P(target before SL) | Critical |
| Regime-specific performance | Where the strategy works | Critical |

**New principle:** A 70% win rate is meaningless without average reward, average loss, and sample uncertainty.

---

## 2. Market Regime Intelligence 2.0

Recognize changing conditions **before** trusting historical performance.

Add (soft influence on Quality only — never bypass Execution):

- Trending / sideways detection  
- High-vol / low-vol regimes  
- Volatility expansion & contraction  
- Trend exhaustion  
- Breakout failure detection  
- Sudden market transition detection  
- Session-specific behaviour  
- Event-driven volatility classification  

Every trade records **regime at entry and exit**.

---

## 3. Data Integrity Intelligence

Critical for Angel One SmartAPI + Redis/QuestDB pipeline.

| Capability | Required behaviour |
|------------|-------------------|
| Tick freshness | Identify stale market data |
| Missing tick detection | Detect gaps |
| Duplicate tick detection | Prevent duplicate processing |
| Out-of-order ticks | Timestamp inconsistencies |
| CE/PE synchronization | Both legs sufficiently warm |
| Underlying–option consistency | Abnormal price relationships |
| Feed health scoring | Quantify source reliability |
| Clock synchronization | Timestamp consistency |
| Candle integrity | Incomplete / malformed candles |
| Data-source fallback | Switch only under validated conditions |

**Important:** Missing or unreliable data must **never** silently become valid trading evidence.

---

## 4. Execution Intelligence 2.0

Excellent signal ≠ profitable fill.

Add:

- Expected vs actual fill price  
- Slippage distribution  
- Order ack latency / order-to-fill latency  
- Partial-fill monitoring  
- Rejected-order analysis  
- Cancel/replace monitoring  
- Spread & liquidity deterioration  
- Exit execution quality  
- Broker/API failure tracking  

Introduce **Execution Quality Score (EQS)** — independent of Entry Quality.

Never confuse a good trading signal with a good execution opportunity.

---

## 5. Capital Protection Intelligence

One of QuantAlgo’s most important capabilities.

| Feature | Function |
|---------|----------|
| Daily loss governor | Enforce max daily loss |
| Consecutive loss governor | Control repeated losses |
| Drawdown governor | Respond to account drawdown |
| Exposure governor | Control total open risk |
| Instrument-level risk | CRUDE / NIFTY independently |
| Position reconciliation | Broker vs internal records |
| Emergency shutdown | Stop new entries on critical failure |
| Restart recovery | No duplicate orders / ghost positions |
| Risk-state persistence | Survive restarts |

Risk supremacy (law 12) is absolute.

---

## 6. Decision Intelligence Audit

Extend decision replay so every trade answers:

- Why did QuantAlgo buy this option at this moment?  
- Would the same decision be made with the same information and config?

Capture lineage:

Market snapshot · underlying engine · premium engine · signal strength · EQ score/confidence · directional · IV surface · probability · execution assessment · risk decision · config version · final decision · order response · trade outcome.

---

## 7. Intelligence Calibration

Confidence must be statistically meaningful.

- Confidence calibration · Brier score · log loss  
- Probability reliability diagrams  
- Prediction / feature / model drift  
- Out-of-sample + walk-forward validation  

ML remains **shadow → promote only** until independently validated and approved (law 7).

---

## 8. Autonomous System Diagnostics

Diagnose operational problems **without** autonomously changing trading rules.

Detect: unusual signal frequency · abnormal BUY rejection rates · missing analytics · Redis/PG sync failures · WS instability · abnormal execution latency · broker vs internal position mismatch · CE/PE data imbalance.

Generate incident reports and **recommend** corrective actions.

| Allowed | Forbidden |
|---------|-----------|
| Autonomous diagnosis | Autonomous change of frozen architecture, risk rules, or trading parameters |

---

## 9. Strategy Robustness Intelligence

Survive changing conditions — not chase best historical fit.

- Walk-forward / OOS testing  
- Monte Carlo trade-sequence simulation  
- Parameter sensitivity  
- Transaction-cost / slippage / missing-data stress  
- Regime-specific validation  
- Overfitting + performance-decay detection  

Prefer parameters that remain reasonably robust when conditions change (law 14).

---

## 10. Research Intelligence — future only

Not immediate implementation.

| Area | Potential contribution |
|------|------------------------|
| Bayesian inference | Update probabilities as evidence arrives |
| Change-point detection | Structural market changes |
| Hidden Markov Models | Latent regimes |
| Extreme Value Theory | Tail risk |
| Information Theory | Information content of signals |
| Causal inference | Beyond correlation |
| Online learning | Cautious adaptation |
| Portfolio risk modelling | Combined exposure |
| Quantum-inspired optimization | Experimental only |

Quantum/experimental work must beat classical baselines with measurable improvement before production.

---

## 11. Operational scorecard

Unified system-health dashboard dimensions:

| Dimension | Measurement |
|-----------|-------------|
| Signal health | Generation / rejection stats |
| Quality health | EQ score, confidence, calibration |
| Data health | Tick freshness, gaps, sync |
| Execution health | Slippage, latency, fill quality |
| Risk health | Daily loss, drawdown, exposure |
| Learning health | Proposed / validated / promoted |
| Model health | Drift, calibration, OOS |
| Infrastructure health | CPU, RAM, Redis, PostgreSQL |
| Audit health | Decision / trade lineage completeness |
| Strategy health | Expectancy, profit factor, drawdown |

**Overall status:**

- **GREEN** — within validated limits  
- **AMBER** — degraded or incomplete evidence  
- **RED** — critical operational or risk condition  

Overall status must **never** conceal a critical individual failure.

---

## 12. Implementation roadmap

One phase at a time. Each phase: tests → paper validation → VPS verification → then next.

| Phase | Focus | Completion criteria |
|-------|--------|---------------------|
| **1** | Statistical Evidence | Reliable trade-performance measurements |
| **2** | Data Integrity | Verified feed and candle integrity |
| **3** | Execution Intelligence | Actual execution-quality measurements |
| **4** | Capital Protection | Tested risk and recovery behaviour |
| **5** | Decision Audit | Complete reproducible trade lineage |
| **6** | Calibration | Statistically validated confidence |
| **7** | Autonomous Diagnostics | Reliable detection and reporting |
| **8** | Robustness Research | Independent OOS and stress-test evidence |

---

## Working rules (NS 2.0)

1. Do not reopen NS 1.0 boxes or rewrite frozen contracts.  
2. Prefer measurement over new signal logic.  
3. Soft Quality influence only; Execution + risk governors are hard.  
4. Thin samples → no adaptive change.  
5. Diagnose freely; modify architecture/risk/params only with human authorization.  
6. Tortoise: authorize one phase, prove it, then authorize the next.

---

## Next authorization

**Default first slice:** Phase 1 — Statistical Evidence Intelligence  
(win-rate CIs · expectancy · profit factor · drawdown · target-before-SL · regime-tagged performance)

---

## Evidence addendum — Premium SMA (soft EQ only)

| Status | Notes |
|--------|--------|
| **IMPLEMENTED (soft)** | `premium_sma_momentum` in Entry Quality — not frozen as law |
| Hierarchy | Premium engine → Signal → EQ soft fusion → Risk → Execution |
| Features | `premium_sma18_align`, `sma50/200_trend`, `alignment`, `choppiness` on **CE/PE premium** independently |
| Safeguards | Completed candles; neutral if thin; no hard gate; weight capped vs MACD/EMA double-count |

*Document created: 2026-12-08 — North Star 2.0 charter (implementation not started).*  
*SMA evidence layer soft-wired: 2026-12-08.*
