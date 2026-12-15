#!/usr/bin/env python3
"""
Offline empirical P(target before SL) from closed paper trades.

North-star Probability Intelligence (rules-first, no ML).
Reads Postgres `trade` rows with exit_reason + optional EQ lineage.

Usage (from backend/ or container):
  python scripts/target_before_sl_stats.py
  python scripts/target_before_sl_stats.py --days 14 --instrument CRUDEOIL
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import defaultdict
from datetime import datetime, timedelta

# Allow `python scripts/...` from backend/
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))


TARGET_REASONS = {
    "TARGET",
    "TARGET_HIT",
    "target_hit",
    "PARTIAL_TARGET",
    "TAKE_PROFIT",
}
SL_REASONS = {
    "STOP_LOSS",
    "TRAILING_SL",
    "stop_loss",
    "trailing_sl",
    "SL",
}


def _db_kwargs():
    return {
        "host": os.getenv("DB_HOST", "localhost"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "user": os.getenv("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", "postgres"),
        "dbname": os.getenv("DB_NAME", "quantalgo_db"),
        "connect_timeout": 8,
    }


def main():
    parser = argparse.ArgumentParser(description="Empirical P(target before SL)")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--instrument", type=str, default="")
    args = parser.parse_args()

    import psycopg2
    from psycopg2.extras import RealDictCursor

    cutoff = datetime.utcnow() - timedelta(days=max(1, args.days))
    conn = psycopg2.connect(**_db_kwargs())
    cur = conn.cursor(cursor_factory=RealDictCursor)
    cur.execute(
        """
        SELECT symbol, exit_reason, pnl, entry_quality_score, entry_quality_band,
               entry_quality_confidence, market_regime, entry_time, timestamp
        FROM trade
        WHERE COALESCE(entry_time, timestamp) >= %s
          AND exit_reason IS NOT NULL
        ORDER BY COALESCE(entry_time, timestamp) DESC
        """,
        (cutoff,),
    )
    rows = cur.fetchall()
    cur.close()
    conn.close()

    inst = (args.instrument or "").upper().strip()
    if inst:
        rows = [r for r in rows if inst in str(r.get("symbol") or "").upper()]

    buckets = defaultdict(lambda: {"target": 0, "sl": 0, "other": 0, "n": 0})

    def bump(key, reason):
        b = buckets[key]
        b["n"] += 1
        r = str(reason or "").upper()
        if reason in TARGET_REASONS or "TARGET" in r:
            b["target"] += 1
        elif reason in SL_REASONS or "STOP" in r or "TRAIL" in r:
            b["sl"] += 1
        else:
            b["other"] += 1

    for row in rows:
        reason = row.get("exit_reason")
        bump("ALL", reason)
        band = (row.get("entry_quality_band") or "unknown").lower()
        bump(f"band:{band}", reason)
        conf = row.get("entry_quality_confidence")
        if conf is not None:
            try:
                c = float(conf)
                bump("conf:low" if c < 0.55 else "conf:ok", reason)
            except (TypeError, ValueError):
                pass

    print(f"Closed trades since {cutoff.date()} (n={len(rows)}) instrument={inst or 'ALL'}")
    print("-" * 64)
    for key in sorted(buckets.keys()):
        b = buckets[key]
        decided = b["target"] + b["sl"]
        p = (b["target"] / decided) if decided else None
        p_str = f"{p:.1%}" if p is not None else "n/a"
        print(
            f"{key:20s}  n={b['n']:4d}  target={b['target']:3d}  sl={b['sl']:3d}  "
            f"other={b['other']:3d}  P(target|decided)={p_str}"
        )
    print("-" * 64)
    print("Note: Principle Zero — thin samples → do not change live bands/thresholds.")


if __name__ == "__main__":
    main()
