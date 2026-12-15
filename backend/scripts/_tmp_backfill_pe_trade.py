"""Backfill today's known paper PE STOP_LOSS into trade table for Analytics."""
from datetime import datetime, timezone, timedelta

from src.core.trade_store import insert_trade_sync, ensure_trade_table, fetch_trades_since

IST = timezone(timedelta(hours=5, minutes=30))

ensure_trade_table()

# From VPS logs 2026-12-07 ~06:52–06:59 GMT
entry_time = datetime(2026, 12, 7, 12, 22, 55, tzinfo=IST)
exit_time = datetime(2026, 12, 7, 12, 29, 11, tzinfo=IST)

ok = insert_trade_sync(
    {
        "timestamp": exit_time,
        "symbol": "NIFTY08DEC2625750PE",
        "contract_type": "PE",
        "action": "SELL",
        "quantity": 65,
        "price": 93.86,
        "order_id": "BACKFILL-PE-SL-20261207",
        "strategy_id": "paper_trade",
        "pnl": -1407.08,
        "entry_price": 114.59,
        "exit_price": 93.86,
        "exit_reason": "STOP_LOSS",
        "entry_time": entry_time,
        "signal_snapshot": {
            "backfill": True,
            "note": "Recovered from VPS logs after async pool insert failed",
        },
    }
)
print("insert_ok", ok)
cutoff = datetime.now(timezone.utc) - timedelta(days=7)
rows = fetch_trades_since(cutoff)
print("trades_now", len(rows))
for t in rows[:5]:
    print(t.get("symbol"), t.get("pnl"), t.get("exit_reason"), t.get("entry_time"))
