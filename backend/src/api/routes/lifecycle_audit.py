"""Order Lifecycle Audit V1 API — read-only timeline for Paper Trade / ops."""
from __future__ import annotations

import logging
from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v2/lifecycle", tags=["Order Lifecycle Audit"])


@router.get("/events")
async def list_lifecycle_events(
    limit: int = Query(50, ge=1, le=500),
    correlation_id: str | None = None,
    trade_id: str | None = None,
):
    """Recent lifecycle events (memory + PG). Includes UI labels."""
    try:
        from src.core.order_lifecycle_audit import (
            get_lifecycle_auditor,
            ui_event_label,
        )

        aud = get_lifecycle_auditor()
        if correlation_id:
            rows = aud.get_by_correlation(correlation_id)
            # Prefer DB if memory empty after restart
            if not rows:
                rows = [
                    r
                    for r in aud.fetch_recent_from_db(limit=limit)
                    if r.get("correlation_id") == correlation_id
                ]
                rows.sort(key=lambda r: r.get("timestamp") or "")
        elif trade_id:
            rows = aud.get_by_trade(trade_id)
        else:
            rows = aud.fetch_recent_from_db(limit=limit)

        enriched = []
        for r in rows[:limit]:
            event_col, status_col = ui_event_label(
                str(r.get("event_type") or ""),
                action=r.get("action"),
            )
            enriched.append(
                {
                    **r,
                    "ui_event": event_col,
                    "ui_status": status_col,
                }
            )
        return {"success": True, "events": enriched, "count": len(enriched)}
    except Exception as e:
        logger.error(f"lifecycle events failed: {e}", exc_info=True)
        return JSONResponse(
            content={"success": False, "error": str(e), "events": []},
            status_code=500,
        )
