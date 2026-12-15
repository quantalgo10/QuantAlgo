"""
🕐 SCHEDULER SERVICE v9.3
==========================
Automated scheduled operations for QuantAlgo Trading Platform

Features:
- Auto daily reset at midnight IST
- Auto square-off before market close (NSE 3:25 PM, MCX 11:25 PM)
- Auto daily summary notification
- Configurable via environment variables
- Graceful start/stop

Environment Variables:
- SCHEDULER_ENABLED: Enable/disable scheduler (default: true)
- AUTO_SQUARE_OFF_ENABLED: Enable auto square-off (default: true)
- AUTO_DAILY_RESET_ENABLED: Enable auto daily reset (default: true)
- NSE_SQUARE_OFF_TIME: NSE square-off time (default: 15:25)
- MCX_SQUARE_OFF_TIME: MCX square-off time (default: 23:25)
"""

import logging
import os
from datetime import datetime, timedelta
from typing import Optional, Callable, Dict, Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
import pytz

logger = logging.getLogger(__name__)

# Timezone
IST = pytz.timezone('Asia/Kolkata')


class TradingScheduler:
    """
    🕐 Trading Scheduler - Manages automated scheduled operations
    
    Handles:
    - Daily reset at midnight
    - Auto square-off before market close
    - Daily summary notifications
    """
    
    def __init__(self):
        self.scheduler: Optional[AsyncIOScheduler] = None
        self._is_running = False
        self._app_reference = None  # Reference to main app for accessing trading engine
        
        # Configuration from environment
        self.enabled = os.getenv('SCHEDULER_ENABLED', 'true').lower() == 'true'
        self.auto_square_off_enabled = os.getenv('AUTO_SQUARE_OFF_ENABLED', 'true').lower() == 'true'
        self.auto_daily_reset_enabled = os.getenv('AUTO_DAILY_RESET_ENABLED', 'true').lower() == 'true'
        self.instrument_refresh_enabled = os.getenv('INSTRUMENT_REFRESH_ENABLED', 'true').lower() == 'true'
        
        # Square-off times (HH:MM format)
        self.nse_square_off_time = os.getenv('NSE_SQUARE_OFF_TIME', '15:25')
        self.mcx_square_off_time = os.getenv('MCX_SQUARE_OFF_TIME', '23:25')
        
        # Warning times (minutes before square-off)
        self.warning_minutes = int(os.getenv('SQUARE_OFF_WARNING_MINUTES', '5'))

        # Instrument refresh time (HH:MM format, IST)
        # Angel publishes a new OpenAPI scrip master overnight; refresh shortly after midnight IST
        self.instrument_refresh_time = os.getenv('INSTRUMENT_REFRESH_TIME', '00:15')
        
        logger.info(f"🕐 TradingScheduler initialized (enabled={self.enabled})")
        logger.info(f"   Auto square-off: {self.auto_square_off_enabled}")
        logger.info(f"   Auto daily reset: {self.auto_daily_reset_enabled}")
        logger.info(f"   Instrument refresh: {self.instrument_refresh_enabled} @ {self.instrument_refresh_time} IST")
        logger.info(f"   NSE square-off: {self.nse_square_off_time} IST")
        logger.info(f"   MCX square-off: {self.mcx_square_off_time} IST")

    def set_app_reference(self, app):
        """Set reference to main FastAPI app for accessing trading components"""
        self._app_reference = app
        logger.info("🔗 Scheduler linked to app")

    def start(self):
        """Start the scheduler"""
        if not self.enabled:
            logger.info("🕐 Scheduler disabled via SCHEDULER_ENABLED=false")
            return
        
        if self._is_running:
            logger.warning("🕐 Scheduler already running")
            return
        
        self.scheduler = AsyncIOScheduler(timezone=IST)
        
        # Add error listener
        self.scheduler.add_listener(self._job_listener, EVENT_JOB_ERROR | EVENT_JOB_EXECUTED)
        
        # Schedule jobs
        self._schedule_daily_reset()
        self._schedule_square_off()
        self._schedule_daily_summary()
        self._schedule_instrument_refresh()
        
        self.scheduler.start()
        self._is_running = True
        logger.info("🕐 Scheduler STARTED - Automated operations active")
        
        # Log scheduled jobs
        for job in self.scheduler.get_jobs():
            logger.info(f"   📅 {job.id}: {job.next_run_time}")

    def stop(self):
        """Stop the scheduler gracefully"""
        if self.scheduler and self._is_running:
            self.scheduler.shutdown(wait=True)
            self._is_running = False
            logger.info("🕐 Scheduler STOPPED")

    def _job_listener(self, event):
        """Listen for job events"""
        if event.exception:
            logger.error(f"❌ Scheduled job failed: {event.job_id} - {event.exception}")
        else:
            logger.info(f"✅ Scheduled job completed: {event.job_id}")

    def _schedule_daily_reset(self):
        """Schedule daily reset at midnight IST"""
        if not self.auto_daily_reset_enabled:
            logger.info("📅 Auto daily reset disabled")
            return
        
        self.scheduler.add_job(
            self._daily_reset_job,
            CronTrigger(hour=0, minute=0, timezone=IST),
            id='daily_reset',
            name='Daily Reset (Midnight IST)',
            replace_existing=True
        )
        logger.info("📅 Scheduled: Daily reset at 00:00 IST")

    def _schedule_square_off(self):
        """Schedule auto square-off before market close"""
        if not self.auto_square_off_enabled:
            logger.info("📅 Auto square-off disabled")
            return
        
        # Parse NSE time
        nse_hour, nse_minute = map(int, self.nse_square_off_time.split(':'))
        
        # NSE Warning (5 min before)
        warn_minute = nse_minute - self.warning_minutes
        warn_hour = nse_hour
        if warn_minute < 0:
            warn_minute += 60
            warn_hour -= 1
        
        self.scheduler.add_job(
            lambda: self._square_off_warning_job('NSE'),
            CronTrigger(hour=warn_hour, minute=warn_minute, day_of_week='mon-fri', timezone=IST),
            id='nse_square_off_warning',
            name=f'NSE Square-Off Warning ({warn_hour}:{warn_minute:02d} IST)',
            replace_existing=True
        )
        
        # NSE Square-off
        self.scheduler.add_job(
            lambda: self._square_off_job('NSE'),
            CronTrigger(hour=nse_hour, minute=nse_minute, day_of_week='mon-fri', timezone=IST),
            id='nse_square_off',
            name=f'NSE Auto Square-Off ({self.nse_square_off_time} IST)',
            replace_existing=True
        )
        logger.info(f"📅 Scheduled: NSE square-off at {self.nse_square_off_time} IST (Mon-Fri)")
        
        # Parse MCX time
        mcx_hour, mcx_minute = map(int, self.mcx_square_off_time.split(':'))
        
        # MCX Warning
        warn_minute = mcx_minute - self.warning_minutes
        warn_hour = mcx_hour
        if warn_minute < 0:
            warn_minute += 60
            warn_hour -= 1
        
        self.scheduler.add_job(
            lambda: self._square_off_warning_job('MCX'),
            CronTrigger(hour=warn_hour, minute=warn_minute, day_of_week='mon-fri', timezone=IST),
            id='mcx_square_off_warning',
            name=f'MCX Square-Off Warning ({warn_hour}:{warn_minute:02d} IST)',
            replace_existing=True
        )
        
        # MCX Square-off
        self.scheduler.add_job(
            lambda: self._square_off_job('MCX'),
            CronTrigger(hour=mcx_hour, minute=mcx_minute, day_of_week='mon-fri', timezone=IST),
            id='mcx_square_off',
            name=f'MCX Auto Square-Off ({self.mcx_square_off_time} IST)',
            replace_existing=True
        )
        logger.info(f"📅 Scheduled: MCX square-off at {self.mcx_square_off_time} IST (Mon-Fri)")

    def _schedule_daily_summary(self):
        """Schedule daily summary notification"""
        # Send summary 5 minutes after MCX close
        mcx_hour, mcx_minute = map(int, self.mcx_square_off_time.split(':'))
        summary_minute = mcx_minute + 5
        summary_hour = mcx_hour
        if summary_minute >= 60:
            summary_minute -= 60
            summary_hour += 1
        if summary_hour >= 24:
            summary_hour = 0
        
        self.scheduler.add_job(
            self._daily_summary_job,
            CronTrigger(hour=summary_hour, minute=summary_minute, day_of_week='mon-fri', timezone=IST),
            id='daily_summary',
            name=f'Daily Summary ({summary_hour}:{summary_minute:02d} IST)',
            replace_existing=True
        )
        logger.info(f"📅 Scheduled: Daily summary at {summary_hour}:{summary_minute:02d} IST (Mon-Fri)")

    def _schedule_instrument_refresh(self):
        """Schedule daily instrument refresh before market open"""
        if not self.instrument_refresh_enabled:
            logger.info("📅 Instrument refresh disabled")
            return

        try:
            refresh_hour, refresh_minute = map(int, self.instrument_refresh_time.split(':'))
        except Exception:
            refresh_hour, refresh_minute = (8, 50)

        self.scheduler.add_job(
            self._instrument_refresh_job,
            CronTrigger(hour=refresh_hour, minute=refresh_minute, timezone=IST),
            id='instrument_refresh',
            name=f'Instrument Refresh ({refresh_hour}:{refresh_minute:02d} IST)',
            replace_existing=True
        )
        logger.info(f"📅 Scheduled: Instrument refresh daily at {refresh_hour}:{refresh_minute:02d} IST")

    # ═══════════════════════════════════════════════════════════════════════
    # JOB IMPLEMENTATIONS
    # ═══════════════════════════════════════════════════════════════════════

    async def _daily_reset_job(self):
        """
        🔄 Daily Reset Job - Runs at midnight IST
        
        Resets:
        - Daily P&L tracking
        - Trade counters
        - Circuit breaker
        - Daily loss limit flag
        """
        logger.info("🔄 DAILY RESET JOB STARTED")
        
        try:
            # Get trading engine from app
            if self._app_reference:
                ws = getattr(self._app_reference, 'ws', None)

                # Reset live engine
                if ws and hasattr(ws, 'live_engine') and ws.live_engine:
                    ws.live_engine.reset_daily_limits()
                    logger.info("✅ Live engine daily limits reset")

                # Reset global trader
                if ws and hasattr(ws, 'live_engine') and ws.live_engine.global_trader:
                    ws.live_engine.global_trader.reset_daily_stats()
                    logger.info("✅ Global trader daily stats reset")

                # Reset paper trader (stored on app, not ws)
                paper_trader = getattr(self._app_reference, 'paper_trader', None)
                if paper_trader:
                    paper_trader.reset()
                    logger.info("✅ Paper trader reset")

                # Clear session + operational caches
                try:
                    from src.core.session_manager import session_manager
                    session_manager.clear_on_startup()
                    await session_manager.set_session(False, None, None, None)
                    logger.info("✅ Session cleared for new trading day")
                except Exception as e:
                    logger.warning(f"Failed to clear session on daily reset: {e}")
            
            # Send notification
            try:
                from src.utils.notifier import get_notifier
                notifier = get_notifier()
                notifier.send_telegram(
                    f"🔄 <b>DAILY RESET COMPLETE</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Date:</b> {datetime.now(IST).strftime('%d %b %Y')}\n"
                    f"<b>Time:</b> {datetime.now(IST).strftime('%H:%M:%S')} IST\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"✅ Daily limits reset\n"
                    f"✅ Trade counters cleared\n"
                    f"✅ Circuit breaker reset\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🚀 Ready for new trading day!",
                    priority=True
                )
            except Exception as e:
                logger.warning(f"Failed to send daily reset notification: {e}")
            
            logger.info("🔄 DAILY RESET JOB COMPLETED")
            
        except Exception as e:
            logger.error(f"❌ Daily reset job failed: {e}")
            raise

    async def _instrument_refresh_job(self):
        """
        📥 Nightly instrument refresh — force-download Angel OpenAPI scrip master after midnight IST.
        App keeps running; only the instruments table is replaced.
        """
        logger.info("📥 INSTRUMENT REFRESH JOB STARTED (force download)")
        try:
            from src.services.instrument_service import ensure_instruments_updated
            if ensure_instruments_updated(force=True):
                logger.info("✅ Instrument refresh completed successfully")
            else:
                logger.warning("⚠️ Instrument refresh failed")
        except Exception as e:
            logger.error(f"❌ Instrument refresh job failed: {e}")
            raise

    async def _square_off_warning_job(self, exchange: str):
        """
        ⚠️ Square-Off Warning - Sent X minutes before auto square-off
        """
        logger.info(f"⚠️ SQUARE-OFF WARNING: {exchange} closing in {self.warning_minutes} minutes")
        
        try:
            # Check if we have open positions
            has_position = False
            position_info = ""
            
            if self._app_reference and hasattr(self._app_reference, 'ws'):
                ws = self._app_reference.ws
                if hasattr(ws, 'live_engine') and ws.live_engine.global_trader:
                    gt = ws.live_engine.global_trader
                    if gt.current_trade:
                        has_position = True
                        pnl = gt.get_current_trade_pnl(gt._current_price) if hasattr(gt, '_current_price') else 0
                        position_info = (
                            f"<b>Position:</b> {gt.current_trade}\n"
                            f"<b>Symbol:</b> {gt.trade_symbol}\n"
                            f"<b>Entry:</b> ₹{gt.trade_entry_price:,.2f}\n"
                            f"<b>Unrealized P&L:</b> ₹{pnl:,.2f}\n"
                        )
            
            # Send warning notification
            from src.utils.notifier import get_notifier
            notifier = get_notifier()
            
            if has_position:
                notifier.send_telegram(
                    f"⚠️ <b>SQUARE-OFF WARNING</b> ⚠️\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Exchange:</b> {exchange}\n"
                    f"<b>Time Remaining:</b> {self.warning_minutes} minutes\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"{position_info}"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"🔔 Position will be auto-closed!",
                    priority=True
                )
            else:
                logger.info(f"No open positions for {exchange} - skipping warning")
                
        except Exception as e:
            logger.error(f"❌ Square-off warning job failed: {e}")

    async def _square_off_job(self, exchange: str):
        """
        🛑 Auto Square-Off Job - Closes all positions before market close
        """
        logger.info(f"🛑 AUTO SQUARE-OFF JOB STARTED: {exchange}")
        
        try:
            closed_positions = []
            total_pnl = 0.0
            
            if self._app_reference and hasattr(self._app_reference, 'ws'):
                ws = self._app_reference.ws
                
                # Check current instrument matches exchange
                current_exchange = getattr(ws, 'exchange', 'MCX')
                if exchange == 'NSE' and current_exchange not in ['NSE', 'NFO', 'BSE', 'BFO']:
                    logger.info(f"Skipping NSE square-off - current exchange is {current_exchange}")
                    return
                if exchange == 'MCX' and current_exchange != 'MCX':
                    logger.info(f"Skipping MCX square-off - current exchange is {current_exchange}")
                    return
                
                def _resolve_live_leg_price(leg_type: str, fallback_px: float = 0.0) -> float:
                    """Resolve freshest market price for CE/PE from gt, strategy df, OHLC df, or info."""
                    gt_obj = getattr(getattr(ws, 'live_engine', None), 'global_trader', None)
                    if gt_obj and getattr(gt_obj, 'current_trade', None) == leg_type:
                        px = getattr(gt_obj, '_current_price', None)
                        if px and float(px) > 0:
                            return float(px)
                    strat_obj = getattr(ws, 'strategy_ce' if leg_type == 'CE' else 'strategy_pe', None)
                    strat_df = getattr(strat_obj, 'data', None) if strat_obj is not None else None
                    if strat_df is not None and hasattr(strat_df, 'empty') and not strat_df.empty and 'ltp' in strat_df.columns:
                        px = float(strat_df['ltp'].iloc[-1])
                        if px > 0:
                            return px
                    ohlc_df = getattr(ws, 'ohlc_ce' if leg_type == 'CE' else 'ohlc_pe', None)
                    if ohlc_df is not None and hasattr(ohlc_df, 'empty') and not ohlc_df.empty and 'close' in ohlc_df.columns:
                        px = float(ohlc_df['close'].iloc[-1])
                        if px > 0:
                            return px
                    info_obj = getattr(ws, 'ce_info' if leg_type == 'CE' else 'pe_info', None) or {}
                    px = float(info_obj.get('ltp', 0) or 0)
                    return px if px > 0 else float(fallback_px or 0.0)

                # 1. Close live / global_trader position
                if hasattr(ws, 'live_engine') and ws.live_engine and ws.live_engine.global_trader:
                    live_eng = ws.live_engine
                    gt = live_eng.global_trader
                    is_live_mode = bool(getattr(live_eng, 'is_live_trading', False))

                    if gt.current_trade:
                        opt_type = gt.current_trade
                        entry_px = float(gt.trade_entry_price or 0.0)
                        symbol_closed = gt.trade_symbol
                        current_price = _resolve_live_leg_price(opt_type, fallback_px=entry_px)

                        if current_price > 0:
                            pnl = gt.get_current_trade_pnl(current_price)

                            if is_live_mode:
                                dispatched = live_eng.execute_live_trade(
                                    option_type=opt_type,
                                    signal='EXIT',
                                    current_price=current_price,
                                    reason='AUTO_SQUARE_OFF_EOD',
                                )
                                if dispatched:
                                    for t in list(getattr(live_eng, '_active_order_threads', [])):
                                        t.join(timeout=5.0)
                                if gt.current_trade is not None:
                                    raise RuntimeError(
                                        f"Broker rejected or failed EOD square-off for {opt_type} ({symbol_closed})"
                                    )
                            else:
                                # Paper / non-live mode: also close native PaperTrader below, then clear gt & strategy
                                gt.exit_trade(current_price, exit_reason='AUTO_SQUARE_OFF_EOD')

                            closed_positions.append({
                                'type': opt_type,
                                'symbol': symbol_closed,
                                'entry': entry_px,
                                'exit': current_price,
                                'pnl': pnl,
                            })
                            total_pnl += pnl
                            logger.info(f"✅ Closed {opt_type} position at ₹{current_price:.2f}, P&L: ₹{pnl:.2f}")
                        else:
                            logger.warning("⚠️ Could not resolve current price for EOD square-off")
                    else:
                        logger.info("No open global_trader positions to square off")

                # 2. Close any open PaperTrader positions at EOD & reset strategies
                paper_trader = getattr(self._app_reference, 'paper_trader', None)
                if paper_trader is not None and getattr(paper_trader, 'positions', None):
                    for sym, pos in list(paper_trader.positions.items()):
                        qty = int(pos.get('qty', 0) or 0)
                        if qty <= 0:
                            continue
                        sym_u = sym.upper()
                        leg_t = 'CE' if sym_u.endswith('CE') else ('PE' if sym_u.endswith('PE') else None)
                        avg_px = float(pos.get('avg_price') or 0.0)
                        cur_px = _resolve_live_leg_price(leg_t, fallback_px=float(pos.get('current_price') or avg_px)) if leg_t else float(pos.get('current_price') or avg_px)
                        if cur_px > 0:
                            paper_trader.execute_signal('SELL', sym, cur_px, qty, reason='AUTO_SQUARE_OFF_EOD', exchange=current_exchange)
                            if not any(c.get('symbol') == sym for c in closed_positions):
                                pnl_p = (cur_px - avg_px) * qty
                                closed_positions.append({
                                    'type': leg_t or 'PAPER',
                                    'symbol': sym,
                                    'entry': avg_px,
                                    'exit': cur_px,
                                    'pnl': pnl_p,
                                })
                                total_pnl += pnl_p

                for strat_attr in ('strategy_ce', 'strategy_pe'):
                    strat = getattr(ws, strat_attr, None)
                    if strat is not None and getattr(getattr(ws, 'live_engine', None), 'global_trader', None) and ws.live_engine.global_trader.current_trade is None:
                        strat.trade_state = 'IDLE'
                        strat.entry_price = None
                        strat.entry_time = None
            
            # Send notification
            from src.utils.notifier import get_notifier
            notifier = get_notifier()
            
            if closed_positions:
                positions_text = "\n".join([
                    f"• {p['type']}: ₹{p['entry']:.2f} → ₹{p['exit']:.2f} (₹{p['pnl']:+,.2f})"
                    for p in closed_positions
                ])
                pnl_emoji = "💰" if total_pnl >= 0 else "💸"
                
                notifier.send_telegram(
                    f"🛑 <b>AUTO SQUARE-OFF COMPLETE</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Exchange:</b> {exchange}\n"
                    f"<b>Time:</b> {datetime.now(IST).strftime('%H:%M:%S')} IST\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Closed Positions:</b>\n{positions_text}\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"{pnl_emoji} <b>Total P&L:</b> ₹{total_pnl:+,.2f}",
                    priority=True
                )
            else:
                notifier.send_telegram(
                    f"🛑 <b>AUTO SQUARE-OFF</b>\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"<b>Exchange:</b> {exchange}\n"
                    f"<b>Time:</b> {datetime.now(IST).strftime('%H:%M:%S')} IST\n"
                    f"━━━━━━━━━━━━━━━━━━\n"
                    f"✅ No open positions\n"
                    f"System is flat.",
                    priority=False
                )
            
            logger.info(f"🛑 AUTO SQUARE-OFF JOB COMPLETED: {exchange}")
            
        except Exception as e:
            logger.error(f"❌ Auto square-off job failed: {e}")
            # Send error notification
            try:
                from src.utils.notifier import get_notifier
                notifier = get_notifier()
                notifier.send_telegram(
                    f"❌ <b>SQUARE-OFF FAILED!</b>\n"
                    f"<b>Exchange:</b> {exchange}\n"
                    f"<b>Error:</b> {str(e)}\n"
                    f"⚠️ Manual intervention required!",
                    priority=True
                )
            except Exception:
                pass
            raise

    async def _daily_summary_job(self):
        """
        📊 Daily Summary Job - Sends end-of-day trading summary
        """
        logger.info("📊 DAILY SUMMARY JOB STARTED")
        
        try:
            summary_data = {
                'date': datetime.now(IST).strftime('%d %b %Y'),
                'total_trades': 0,
                'wins': 0,
                'losses': 0,
                'win_rate': 0,
                'daily_pnl': 0,
                'max_drawdown': 0,
            }
            
            if self._app_reference and hasattr(self._app_reference, 'ws'):
                ws = self._app_reference.ws
                
                if hasattr(ws, 'live_engine') and ws.live_engine.global_trader:
                    gt = ws.live_engine.global_trader
                    summary_data['total_trades'] = gt.total_trades_today
                    summary_data['wins'] = gt.winning_trades
                    summary_data['losses'] = gt.total_trades_today - gt.winning_trades
                    summary_data['win_rate'] = gt.get_win_rate()
                    summary_data['daily_pnl'] = gt.daily_pnl
                    summary_data['max_drawdown'] = gt.get_max_drawdown()
            
            # Send summary notification
            from src.utils.notifier import get_notifier
            notifier = get_notifier()
            
            pnl_emoji = "💰" if summary_data['daily_pnl'] >= 0 else "💸"
            pnl_str = f"+₹{summary_data['daily_pnl']:,.2f}" if summary_data['daily_pnl'] >= 0 else f"-₹{abs(summary_data['daily_pnl']):,.2f}"
            
            notifier.send_telegram(
                f"📊 <b>DAILY TRADING SUMMARY</b>\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Date:</b> {summary_data['date']}\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"<b>Total Trades:</b> {summary_data['total_trades']}\n"
                f"<b>Wins:</b> {summary_data['wins']} 🟢\n"
                f"<b>Losses:</b> {summary_data['losses']} 🔴\n"
                f"<b>Win Rate:</b> {summary_data['win_rate']:.1f}%\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"{pnl_emoji} <b>Net P&L:</b> {pnl_str}\n"
                f"<b>Max Drawdown:</b> {summary_data['max_drawdown']:.1f}%\n"
                f"━━━━━━━━━━━━━━━━━━\n"
                f"🌙 See you tomorrow!",
                priority=True
            )
            
            # Also send email
            notifier.send_email(
                f"Trading Summary - {summary_data['date']}",
                f"Daily P&L: {pnl_str}\nWin Rate: {summary_data['win_rate']:.1f}%\nTotal Trades: {summary_data['total_trades']}"
            )
            
            logger.info("📊 DAILY SUMMARY JOB COMPLETED")
            
        except Exception as e:
            logger.error(f"❌ Daily summary job failed: {e}")
            raise

    # ═══════════════════════════════════════════════════════════════════════
    # PUBLIC API
    # ═══════════════════════════════════════════════════════════════════════

    def get_status(self) -> Dict[str, Any]:
        """Get scheduler status for API/UI"""
        jobs = []
        if self.scheduler:
            for job in self.scheduler.get_jobs():
                jobs.append({
                    'id': job.id,
                    'name': job.name,
                    'next_run': job.next_run_time.isoformat() if job.next_run_time else None,
                })
        
        return {
            'enabled': self.enabled,
            'running': self._is_running,
            'auto_square_off_enabled': self.auto_square_off_enabled,
            'auto_daily_reset_enabled': self.auto_daily_reset_enabled,
            'nse_square_off_time': self.nse_square_off_time,
            'mcx_square_off_time': self.mcx_square_off_time,
            'warning_minutes': self.warning_minutes,
            'scheduled_jobs': jobs,
        }

    def trigger_job(self, job_id: str) -> bool:
        """Manually trigger a scheduled job"""
        if not self.scheduler:
            return False
        
        job = self.scheduler.get_job(job_id)
        if job:
            job.modify(next_run_time=datetime.now(IST))
            logger.info(f"🔄 Manually triggered job: {job_id}")
            return True
        return False


# Global singleton
_scheduler_instance: Optional[TradingScheduler] = None


def get_scheduler() -> TradingScheduler:
    """Get global scheduler instance"""
    global _scheduler_instance
    if _scheduler_instance is None:
        _scheduler_instance = TradingScheduler()
    return _scheduler_instance
