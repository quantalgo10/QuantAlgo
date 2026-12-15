# Dual Broker Plan — Angel One + Upstox Analytic

**Status:** Phase 1 map proven (dry-run). Architecture approved. No `--apply` / feed wiring yet.  
**Rule:** Paper first. Upstox analytic = read-only. Angel = execution path until explicitly changed.  
**Laws:** 0–9. Instrument fence stays sacred.

---

## Goal

Use **both** brokers safely:

| Role | Broker | Token |
|------|--------|--------|
| Execution / paper fills | Angel One | Daily session / access |
| Market data / history / OC backup / LTP failover | Upstox | Analytic (~1y, no trade) |

Same real contract → one **logical_id** → two broker IDs (`angel_token`, `upstox_instrument_key`).

---

## Already done

- [x] Analytic API smoke (LTP / quotes / day history; Chrome UA)
- [x] Confirmed tokens differ (never swap Angel ↔ Upstox IDs)
- [x] Phase 1 mapper script: `scripts/dual_instrument_map.py`
- [x] Dry-run join: **83,717** dual matches
- [x] Focus proof: CRUDE FUT/OPT, Nifty spot/OPT/FUT
- [x] LTP on mapped Upstox keys works
- [x] Hard-fail conflicting Upstox logical IDs
- [x] Reject OPT with zero/missing strike
- [x] DB connect via kwargs (no password-in-URL)

---

## Phase checklist (implement in order)

### Phase 1b — Persist map (gate before any feed)

- [ ] Review dry-run report again (`matched_dual_id`, `focus`, skips)
- [ ] Decide apply target: local DB and/or VPS `quantalgo-postgres`
- [ ] Run with `--apply` → create/upsert `broker_instrument_map`
- [ ] Smoke SQL: count dual rows; sample CRUDE + NIFTY logical_ids
- [ ] Add daily/ops note: refresh Angel instruments + Upstox `complete.json.gz`, then rebuild map

**Exit gate:** Dual rows exist in Postgres for CRUDE FUT + ATM CE/PE + Nifty spot/options.

---

### Phase 2 — Resolver (code API)

- [ ] Thin module/service: `resolve(logical_id)` → `{angel_token, upstox_instrument_key, …}`
- [ ] Optional: `find(exchange, underlying, expiry, strike, CE/PE)`
- [ ] Unit tests: known CRUDE/Nifty fixtures; unknown id raises; never return cross-broker ID in wrong field
- [ ] Wire only behind feature flag (e.g. `UPSTOX_MAP_ENABLED`)

**Exit gate:** Tests green; no production feed change yet.

---

### Phase 3 — Upstox analytic adapter (read-only)

- [ ] Client: Bearer analytic token + Chrome-like UA
- [ ] Methods: `ltp`, `quote`, `history`, `option_chain` — **Upstox keys only**
- [ ] No order / modify / cancel methods
- [ ] Config from `.env` (`UPSTOX_ANALYTIC_TOKEN`, base URLs); never log secrets
- [ ] Unit/integration smoke against mapped Nifty spot + CRUDE FUT

**Exit gate:** Adapter returns LTP for mapped keys; cannot place orders by design.

---

### Phase 4 — Quote merge (logical_id SSOT)

- [ ] Ingest Angel ticks + Upstox quotes under **same** `logical_id`
- [ ] Policy: Angel primary if fresh; Upstox backup if Angel stale/missing
- [ ] Mismatch alert if divergence > threshold (observe only — do not flip execution broker)
- [ ] Redis key shape: e.g. `quantalgo:market:{logical_id}` (or extend existing tick keys carefully)
- [ ] Respect instrument fence: session instrument must match payload

**Exit gate:** Paper session shows stable LTP when Angel blips; mismatch logged, not auto-traded.

---

### Phase 5 — Chart / SMA / history

- [ ] Chart/history path: prefer Angel bars; fill gaps from Upstox history via map
- [ ] SMA 18/50/200 use completed candles from merged/filled series
- [ ] Empty-history regression check (Nifty + Crude)
- [ ] No NIFTY bars into CRUDE session (fence)

**Exit gate:** Chart not empty after restart; SMA features present when market data exists.

---

### Phase 6 — Option chain backup

- [ ] Build/refresh OC snapshot using Upstox when Angel OC thin/stale
- [ ] Join strikes via logical_id / mapped CE+PE keys
- [ ] Publish with `instrument` field; socket/UI fence unchanged
- [ ] Paper-only first

**Exit gate:** OC title/rows match session instrument; ATM aligns with futures LTP.

---

### Phase 7 — Ops / VPS

- [ ] Whitelist Hetzner static IP in Upstox for profile/funds if needed later
- [ ] Cron or playbook: download Upstox instruments + rebuild map
- [ ] Document env vars in runbook (no secrets in git)
- [ ] Health check: map row counts + sample dual LTP

**Exit gate:** Rebuild runnable on VPS without manual CSV copy.

---

### Phase 8 — Explicit non-goals (do not build yet)

- [ ] ~~Upstox order placement~~ (needs ACCESS + static IP + product decision)
- [ ] ~~Replace Angel as primary execution~~
- [ ] ~~AMEC / ATSE Hybrid C~~ (separate approval)
- [ ] ~~Delete Performance / bias hard-gate~~ (separate track)

---

## Suggested implementation order (short)

1. Apply map to DB (1b)  
2. Resolver + tests (2)  
3. Analytic adapter (3)  
4. Merge LTP under logical_id (4)  
5. Chart/history fill (5)  
6. OC backup (6)  
7. VPS ops (7)  

Stop after any phase for review before the next.

---

## Risks / watchouts

| Risk | Mitigation |
|------|------------|
| Wrong join → wrong price | Focus LTP band check before wiring EQ/flip |
| Expiry timezone drift | Keep proven ISO dates; re-validate on map rebuild |
| Token mix in Redis | Only publish under `logical_id`; adapters use own IDs |
| Analytic used for orders | No order APIs in adapter; code review gate |
| Strike scale drift | `--angel-strike-scale 1` while loader keeps human scale |
| NCO vs MCX | Keep exchanges distinct in map |

---

## Commands (reference)

```bash
# Dry-run (no DB write)
python scripts/dual_instrument_map.py build \
  --angel-csv data/angel_instruments.csv \
  --upstox data/upstox/complete.json.gz \
  --angel-strike-scale 1

# Apply (only after review)
python scripts/dual_instrument_map.py build \
  --upstox data/upstox/complete.json.gz \
  --angel-strike-scale 1 \
  --apply

# Resolve one contract
python scripts/dual_instrument_map.py resolve \
  --logical-id "MCX|CRUDEOIL|FUT|2026-12-18|0|-"
```

Upstox instruments URL:  
`https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz`

---

## Decision log (fill as you go)

| Date | Decision | Notes |
|------|----------|-------|
| 2026-12-08 | Phase 1 architecture APPROVED | Sibling table; analytic-only |
| 2026-12-08 | Dry-run dual map OK | 83717 matches; focus LTP OK |
| | Apply to DB? | Pending your review |
| | Start Phase 2 resolver? | Pending |
| | Wire merge into live paper? | Pending |

---

## Your review prompts

Before coding Phase 2+:

1. Apply map to **VPS only**, **local only**, or **both**?  
2. First consumer: **chart history**, **LTP failover**, or **OC backup**?  
3. Mismatch threshold (e.g. 0.5%) — alert only, or also block new entries?  
4. Keep Angel-only mode default until flag on?

---

*File for thinking / sequencing. Do not treat unchecked boxes as committed work.*
