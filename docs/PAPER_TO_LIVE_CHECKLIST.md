# Paper → Live Promotion Checklist

**Law:** Learning proposes; humans approve. Never silent param deploy.  
**Prereq:** Near-term Monday ops live-complete; instrument fence smoke ×2 green.

---

## Gate 0 — Freeze

- [ ] Paper session instrument + mode documented (CRUDE / NIFTY)
- [ ] No open paper positions (or intentionally carried with note)
- [ ] `APPLY_LEARNED_WEIGHTS` is **false** unless a promoted proposal is active
- [ ] Kill switch / circuit breaker paths tested in paper within last 7 days

## Gate 1 — Reliability (paper evidence)

- [ ] ≥ 30 closed trades in last 14d on target instrument
- [ ] P(target\|decided) reviewed via `/api/analytics/p_target` or `target_before_sl_stats.py`
- [ ] Win rate / drawdown acceptable vs paper risk limits
- [ ] Signal Analysis journeys show Dual-BUY / warm / spread chips behaving honestly
- [ ] Trade Analytics lineage: EQ band, regime, exit_reason populated

## Gate 2 — Config & lineage

- [ ] Settings → Entry Quality saved once on VPS; reload OK
- [ ] `config_version` stamps on new closes (`GET /api/config/stats` → `latest_version`)
- [ ] Decision replay works: `/api/analytics/decision_replay/{id}`
- [ ] Telegram entry shows `EQ=…:BAND:C0.xx`

## Gate 3 — Learning (optional)

- [ ] `/api/learning/propose` only if samples ≥ gate
- [ ] Human `/api/learning/approve` → `/shadow` ≥ 1 session compare
- [ ] Human `/api/learning/promote` only after shadow agreement review
- [ ] Rollback rehearsed: `/api/learning/rollback`

## Gate 4 — Live cutover

- [ ] Start **explicit** live session (never auto after restart)
- [ ] Same instrument fence as paper (no ghost cross-instrument)
- [ ] Size / max trades / daily loss caps confirmed for live
- [ ] First 3 live fills watched on Telegram + Signal Analysis + Analytics
- [ ] Order-flow / depth gates remain soft until feed trusted

## Abort

Any unexplained block storm, fence bleed, or DB auth failure → stop live, `session/stop`, rollback learning if promoted, return to paper.
