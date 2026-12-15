"""
Analytics API Routes
Provides endpoints for trade analytics, streaming status, and historical data
"""
import asyncio
import logging
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
import os

from fastapi import APIRouter, Query, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["analytics"])


# ML Observer APIs removed.

# ============================================================================
# STREAMING STATUS
# ============================================================================

class StreamingStatus(BaseModel):
    """WebSocket streaming status"""
    connected: bool = False
    symbols_subscribed: List[str] = []
    ticks_per_second: float = 0
    total_ticks: int = 0
    last_tick_time: Optional[str] = None
    uptime_seconds: int = 0
    errors_count: int = 0
    reconnect_count: int = 0


# Global streaming metrics
_streaming_metrics = {
    "connected": False,
    "symbols": [],
    "tick_count": 0,
    "tick_times": [],
    "start_time": None,
    "errors": 0,
    "reconnects": 0,
    "last_tick": None,
}


def update_streaming_metrics(connected: bool = None, symbols: list = None, tick: bool = False, error: bool = False, reconnect: bool = False):
    """Called by WebSocket streamer to update metrics"""
    global _streaming_metrics
    if connected is not None:
        _streaming_metrics["connected"] = connected
        if connected and _streaming_metrics["start_time"] is None:
            _streaming_metrics["start_time"] = datetime.now()
    if symbols is not None:
        _streaming_metrics["symbols"] = symbols
    if tick:
        _streaming_metrics["tick_count"] += 1
        _streaming_metrics["last_tick"] = datetime.now()
        _streaming_metrics["tick_times"].append(datetime.now())
        # Keep last 60 seconds of tick times
        cutoff = datetime.now() - timedelta(seconds=60)
        _streaming_metrics["tick_times"] = [t for t in _streaming_metrics["tick_times"] if t > cutoff]
    if error:
        _streaming_metrics["errors"] += 1
    if reconnect:
        _streaming_metrics["reconnects"] += 1


@router.get("/api/streaming/status", response_model=StreamingStatus)
async def get_streaming_status():
    """Get WebSocket streaming status"""
    try:
        # Refresh symbol labels from live session (Phase-2 CE/PE + OC), not Phase-1 SPOT-only snapshot
        try:
            from mcx import app as mcx_app
            ws = getattr(mcx_app, 'ws', None)
            if ws is not None and hasattr(ws, '_publish_streaming_subscription_metrics'):
                ws._publish_streaming_subscription_metrics()
        except Exception:
            pass

        tps = 0
        if len(_streaming_metrics["tick_times"]) > 1:
            elapsed = (datetime.now() - _streaming_metrics["tick_times"][0]).total_seconds()
            if elapsed > 0:
                tps = len(_streaming_metrics["tick_times"]) / elapsed
        
        uptime = 0
        if _streaming_metrics["start_time"]:
            uptime = int((datetime.now() - _streaming_metrics["start_time"]).total_seconds())
        
        return StreamingStatus(
            connected=_streaming_metrics["connected"],
            symbols_subscribed=_streaming_metrics["symbols"],
            ticks_per_second=round(tps, 2),
            total_ticks=_streaming_metrics["tick_count"],
            last_tick_time=_streaming_metrics["last_tick"].isoformat() if _streaming_metrics["last_tick"] else None,
            uptime_seconds=uptime,
            errors_count=_streaming_metrics["errors"],
            reconnect_count=_streaming_metrics["reconnects"]
        )
    except Exception as e:
        logger.error(f"Error getting streaming status: {e}")
        return StreamingStatus()


# ============================================================================
# TRADE ANALYTICS
# ============================================================================

class TradeAnalytics(BaseModel):
    """Trade analytics response"""
    total_trades: int = 0
    winning_trades: int = 0
    losing_trades: int = 0
    win_rate: float = 0
    total_pnl: float = 0
    avg_win: float = 0
    avg_loss: float = 0
    profit_factor: float = 0
    max_drawdown: float = 0
    best_trade: float = 0
    worst_trade: float = 0
    avg_hold_time_minutes: float = 0
    pnl_by_hour: Dict[str, float] = {}
    pnl_by_day: Dict[str, float] = {}
    pnl_by_instrument: Dict[str, float] = {}
    pnl_curve: List[Dict[str, Any]] = []
    trades_by_hour: Dict[str, int] = {}
    recent_trades: List[Dict[str, Any]] = []


@router.get("/api/analytics/trades", response_model=TradeAnalytics)
async def get_trade_analytics(
    days: int = Query(30, ge=1, le=365, description="Number of days to analyze")
):
    """Get comprehensive trade analytics"""
    try:
        from src.core.trade_store import fetch_trades_since, ensure_trade_table

        ensure_trade_table()
        cutoff_date = datetime.now() - timedelta(days=days)
        trades = fetch_trades_since(cutoff_date)

        if not trades:
            return TradeAnalytics()
        
        # Calculate metrics
        total_trades = len(trades)
        pnls = [float(t['pnl'] or 0) for t in trades]
        winning = [p for p in pnls if p > 0]
        losing = [p for p in pnls if p < 0]
        
        total_pnl = sum(pnls)
        win_rate = len(winning) / total_trades * 100 if total_trades > 0 else 0
        avg_win = sum(winning) / len(winning) if winning else 0
        avg_loss = sum(losing) / len(losing) if losing else 0
        profit_factor = abs(sum(winning) / sum(losing)) if losing and sum(losing) != 0 else 0
        best_trade = max(pnls) if pnls else 0
        worst_trade = min(pnls) if pnls else 0
        
        # Calculate drawdown
        cumulative = []
        running = 0
        peak = 0
        max_dd = 0
        for pnl in pnls[::-1]:  # Chronological order
            running += pnl
            cumulative.append(running)
            peak = max(peak, running)
            dd = peak - running
            max_dd = max(max_dd, dd)
        
        # P&L by hour
        pnl_by_hour = {}
        trades_by_hour = {}
        for t in trades:
            if t['entry_time']:
                hour = t['entry_time'].strftime('%H:00')
                pnl_by_hour[hour] = pnl_by_hour.get(hour, 0) + float(t['pnl'] or 0)
                trades_by_hour[hour] = trades_by_hour.get(hour, 0) + 1
        
        # P&L by day
        pnl_by_day = {}
        for t in trades:
            if t['entry_time']:
                day = t['entry_time'].strftime('%Y-%m-%d')
                pnl_by_day[day] = pnl_by_day.get(day, 0) + float(t['pnl'] or 0)
        
        # P&L by instrument
        pnl_by_instrument = {}
        for t in trades:
            symbol = t['symbol'] or 'UNKNOWN'
            # Extract base instrument
            base = symbol.split(' ')[0] if ' ' in symbol else symbol[:10]
            pnl_by_instrument[base] = pnl_by_instrument.get(base, 0) + float(t['pnl'] or 0)
        
        # P&L curve
        pnl_curve = []
        running = 0
        for t in trades[::-1]:  # Chronological
            running += float(t['pnl'] or 0)
            pnl_curve.append({
                "time": t['entry_time'].isoformat() if t['entry_time'] else None,
                "pnl": round(running, 2)
            })
        
        # Average hold time
        hold_times = []
        for t in trades:
            if t['entry_time'] and t['exit_time']:
                delta = t['exit_time'] - t['entry_time']
                hold_times.append(delta.total_seconds() / 60)
        avg_hold = sum(hold_times) / len(hold_times) if hold_times else 0
        
        # Recent trades (last 20)
        recent = []
        for t in trades[:20]:
            recent.append({
                "id": t['id'],
                "symbol": t['symbol'],
                "side": t['side'],
                "pnl": float(t['pnl'] or 0),
                "entry_time": t['entry_time'].isoformat() if t['entry_time'] else None,
                "exit_time": t['exit_time'].isoformat() if t['exit_time'] else None,
                "exit_reason": t.get('exit_reason'),
            })
        
        return TradeAnalytics(
            total_trades=total_trades,
            winning_trades=len(winning),
            losing_trades=len(losing),
            win_rate=round(win_rate, 1),
            total_pnl=round(total_pnl, 2),
            avg_win=round(avg_win, 2),
            avg_loss=round(avg_loss, 2),
            profit_factor=round(profit_factor, 2),
            max_drawdown=round(max_dd, 2),
            best_trade=round(best_trade, 2),
            worst_trade=round(worst_trade, 2),
            avg_hold_time_minutes=round(avg_hold, 1),
            pnl_by_hour=pnl_by_hour,
            pnl_by_day=pnl_by_day,
            pnl_by_instrument=pnl_by_instrument,
            pnl_curve=pnl_curve,
            trades_by_hour=trades_by_hour,
            recent_trades=recent
        )
        
    except Exception as e:
        logger.error(f"Error getting trade analytics: {e}")
        return TradeAnalytics()


# ============================================================================
# HISTORICAL DATA EXPLORER
# ============================================================================

class OHLCVData(BaseModel):
    """OHLCV candle data"""
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: int


class HistoricalDataResponse(BaseModel):
    """Historical data response"""
    symbol: str
    exchange: str
    interval: str
    total_candles: int
    date_range: Dict[str, str]
    candles: List[OHLCVData]


@router.get("/api/historical/symbols")
async def get_available_symbols():
    """Get list of symbols with historical data"""
    try:
        import psycopg2
        
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", os.getenv("POSTGRES_HOST", "localhost")),
            port=int(os.getenv("DB_PORT", os.getenv("POSTGRES_PORT", 5432))),
            database=os.getenv("DB_NAME", os.getenv("POSTGRES_DB", "quantalgo_db")),
            user=os.getenv("DB_USER", os.getenv("POSTGRES_USER", "postgres")),
            password=os.getenv("DB_PASSWORD", os.getenv("POSTGRES_PASSWORD", "postgres"))
        )
        
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT symbol, exchange, COUNT(*) as candle_count,
                       MIN(timestamp) as first_candle, MAX(timestamp) as last_candle
                FROM ohlcv
                GROUP BY symbol, exchange
                ORDER BY symbol
            """)
            rows = cur.fetchall()
        
        conn.close()
        
        symbols = []
        for row in rows:
            symbols.append({
                "symbol": row[0],
                "exchange": row[1],
                "candle_count": row[2],
                "first_candle": row[3].isoformat() if row[3] else None,
                "last_candle": row[4].isoformat() if row[4] else None
            })
        
        return {"symbols": symbols}
        
    except Exception as e:
        logger.error(f"Error getting symbols: {e}")
        return {"symbols": []}


@router.get("/api/historical/data", response_model=HistoricalDataResponse)
async def get_historical_data(
    symbol: str = Query(..., description="Symbol to fetch"),
    exchange: str = Query("MCX", description="Exchange"),
    start_date: str = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: str = Query(None, description="End date (YYYY-MM-DD)"),
    interval: str = Query("1m", description="Candle interval"),
    limit: int = Query(1000, ge=1, le=10000, description="Max candles to return")
):
    """Get historical OHLCV data for a symbol"""
    try:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        
        conn = psycopg2.connect(
            host=os.getenv("DB_HOST", os.getenv("POSTGRES_HOST", "localhost")),
            port=int(os.getenv("DB_PORT", os.getenv("POSTGRES_PORT", 5432))),
            database=os.getenv("DB_NAME", os.getenv("POSTGRES_DB", "quantalgo_db")),
            user=os.getenv("DB_USER", os.getenv("POSTGRES_USER", "postgres")),
            password=os.getenv("DB_PASSWORD", os.getenv("POSTGRES_PASSWORD", "postgres"))
        )
        
        # Build query
        query = """
            SELECT timestamp, open, high, low, close, volume
            FROM ohlcv
            WHERE symbol = %s AND exchange = %s
        """
        params = [symbol, exchange]
        
        if start_date:
            query += " AND timestamp >= %s"
            params.append(start_date)
        if end_date:
            query += " AND timestamp <= %s"
            params.append(end_date + " 23:59:59")
        
        query += " ORDER BY timestamp DESC LIMIT %s"
        params.append(limit)
        
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(query, params)
            rows = cur.fetchall()
        
        conn.close()
        
        if not rows:
            return HistoricalDataResponse(
                symbol=symbol,
                exchange=exchange,
                interval=interval,
                total_candles=0,
                date_range={"start": "", "end": ""},
                candles=[]
            )
        
        # Reverse to chronological order
        rows = rows[::-1]
        
        candles = []
        for row in rows:
            candles.append(OHLCVData(
                timestamp=row['timestamp'].isoformat() if row['timestamp'] else "",
                open=float(row['open'] or 0),
                high=float(row['high'] or 0),
                low=float(row['low'] or 0),
                close=float(row['close'] or 0),
                volume=int(row['volume'] or 0)
            ))
        
        return HistoricalDataResponse(
            symbol=symbol,
            exchange=exchange,
            interval=interval,
            total_candles=len(candles),
            date_range={
                "start": candles[0].timestamp if candles else "",
                "end": candles[-1].timestamp if candles else ""
            },
            candles=candles
        )
        
    except Exception as e:
        logger.error(f"Error getting historical data: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/api/historical/export")
async def export_historical_data(
    symbol: str = Query(..., description="Symbol to export"),
    exchange: str = Query("MCX", description="Exchange"),
    start_date: str = Query(None, description="Start date (YYYY-MM-DD)"),
    end_date: str = Query(None, description="End date (YYYY-MM-DD)"),
    format: str = Query("csv", description="Export format (csv/json)")
):
    """Export historical data as CSV or JSON"""
    from fastapi.responses import Response
    import csv
    import io
    import json
    
    # Get data
    data = await get_historical_data(symbol, exchange, start_date, end_date, "1m", 50000)
    
    if format == "csv":
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        for c in data.candles:
            writer.writerow([c.timestamp, c.open, c.high, c.low, c.close, c.volume])
        
        return Response(
            content=output.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename={symbol}_{exchange}.csv"}
        )
    else:
        return Response(
            content=json.dumps([c.dict() for c in data.candles], indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename={symbol}_{exchange}.json"}
        )
