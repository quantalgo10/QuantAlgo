import sys
import io
import json
import os
import signal
import time
import redis
import traceback
import logging
from datetime import datetime
from pathlib import Path

# === Force UTF-8 encoding for stdout and stderr ===
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# === Add parent paths to allow imports from sibling directories ===
_current_file = Path(__file__).resolve()
_src_dir = _current_file.parent.parent  # backend/src
_backend_dir = _src_dir.parent  # backend
for _path in [str(_src_dir), str(_backend_dir), str(_src_dir / 'tools')]:
    if _path not in sys.path:
        sys.path.insert(0, _path)

# Setup logging for debugging - handle Docker container environments gracefully
_log_handlers = [logging.StreamHandler(sys.stdout)]
try:
    # Try to create file handler, skip if permission denied (Docker container)
    _log_file = os.getenv('LOG_FILE', 'option_chain_worker.log')
    if _log_file:
        _log_handlers.append(logging.FileHandler(_log_file, encoding='utf-8'))
except (PermissionError, OSError):
    pass  # Skip file logging in restricted environments

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=_log_handlers,
    force=True
)
logger = logging.getLogger(__name__)

try:
    from crudeoil_option_live_mcx import (
        nearest_expiry,
        fetch_chain,
        spot_price,
        process_chain,
        support_resistance,
        trend,
        get_strike_step,
    )
except ImportError as e:
    logger.error(f"Failed to import crudeoil_option_live_mcx: {e}")
    sys.exit(1)

# === Config ===
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
REFRESH_SEC = int(os.getenv("OC_REFRESH_SEC", 3))
MAX_RETRIES = 5  # v9.3: Increased retries
BASE_RETRY_DELAY = 2  # v9.3: Base delay for exponential backoff

# MCX instruments supported by this worker
MCX_INSTRUMENTS = {'CRUDEOIL', 'CRUDEOILM', 'NATURALGAS', 'GOLD', 'GOLDM', 'SILVER', 'SILVERM', 'COPPER'}

# === Enhanced Redis Connection with Exponential Backoff (v9.3) ===
def get_redis_client():
    """Get Redis client with exponential backoff retry logic"""
    for attempt in range(MAX_RETRIES):
        try:
            client = redis.Redis.from_url(REDIS_URL, decode_responses=True, socket_timeout=10)
            client.ping()  # Test connection
            return client
        except Exception as e:
            # v9.3: Exponential backoff
            wait_time = BASE_RETRY_DELAY * (2 ** attempt)  # 2, 4, 8, 16, 32 seconds
            logger.warning(f"Redis connection attempt {attempt + 1}/{MAX_RETRIES} failed: {e}. Retrying in {wait_time}s...")
            if attempt < MAX_RETRIES - 1:
                time.sleep(wait_time)
            else:
                logger.error(f"Redis connection failed after {MAX_RETRIES} attempts")
                raise

redis_client = get_redis_client()

def get_current_mcx_instrument():
    """
    Get current MCX instrument from Redis session.
    Returns None if no active MCX session.
    """
    try:
        session_raw = redis_client.get('session:current')
        if not session_raw:
            return None
        
        session = json.loads(session_raw)
        if not session.get('active'):
            return None
        
        instrument = session.get('instrument', '').upper()
        exchange = session.get('exchange', '').upper()
        
        # Only handle MCX instruments
        if exchange == 'MCX' and instrument in MCX_INSTRUMENTS:
            return instrument
        
        return None
    except Exception as e:
        logger.debug(f"Could not read session from Redis: {e}")
        return None

# === Graceful Exit ===
should_exit = False

def handle_signal(sig, frame):
    global should_exit
    logger.info(f"[worker] [SHUTDOWN] Received signal {sig}, exiting gracefully...")
    should_exit = True

signal.signal(signal.SIGINT, handle_signal)
signal.signal(signal.SIGTERM, handle_signal)

# === Enhanced Core Logic with Error Handling ===
def build_snapshot(instrument: str):
    """Build option chain snapshot for given instrument"""
    try:
        logger.debug(f"Fetching nearest expiry for {instrument}...")
        expiry = nearest_expiry(instrument)
        
        logger.debug(f"Fetching chain for {instrument} expiry: {expiry}")
        chain_df = fetch_chain(expiry, instrument)
        
        logger.debug(f"Getting {instrument} futures LTP...")
        fut_ltp = float(chain_df["UnderlyingValue"].iloc[0]) if "UnderlyingValue" in chain_df.columns else spot_price(instrument)
        if fut_ltp < 100:
            fut_ltp *= 100  # adjust if raw price is small

        logger.debug(f"Processing {instrument} chain...")
        rows, stats = process_chain(chain_df, fut_ltp, expiry, instrument)
        
        logger.debug("Calculating support/resistance...")
        sup, res = support_resistance(rows)
        
        stats.update({
            "support": sup,
            "resistance": res,
            "trend": trend(stats["pcr"], stats["atm_pcr"]),
            "instrument": instrument,
        })
        
        snapshot = {
            "instrument": instrument,
            "expiry": expiry,
            "rows": rows,
            "stats": stats,
            "ts": int(time.time()),
            "worker_status": "healthy",
            "fut_ltp": fut_ltp
        }
        
        logger.debug(f"[{instrument}] Snapshot built successfully: {len(rows)} rows, LTP: {fut_ltp}")
        return snapshot
        
    except Exception as e:
        logger.error(f"[{instrument}] Error building snapshot: {e}")
        logger.error(traceback.format_exc())
        
        # Return error snapshot
        return {
            "instrument": instrument,
            "expiry": "ERROR",
            "rows": [],
            "stats": {"error": str(e), "instrument": instrument},
            "ts": int(time.time()),
            "worker_status": "error",
            "error_details": traceback.format_exc()
        }

# === Enhanced Main Loop with Recovery ===
def main():
    global redis_client
    logger.info(f"[worker] [OK] Starting Dynamic MCX Option Chain Worker")
    logger.info(f"[worker] Redis: {REDIS_URL}, Refresh: {REFRESH_SEC}s")
    logger.info(f"[worker] Supported instruments: {', '.join(sorted(MCX_INSTRUMENTS))}")
    
    consecutive_errors = 0
    last_success_time = time.time()
    last_instrument = None
    
    while not should_exit:
        start = time.time()
        
        try:
            # 🔥 Get current MCX instrument from Redis session (DYNAMIC!)
            instrument = get_current_mcx_instrument()
            
            if not instrument:
                # No active MCX session - wait and check again
                if last_instrument:
                    logger.info(f"[worker] Session ended for {last_instrument}, waiting for new MCX session...")
                    last_instrument = None
                time.sleep(REFRESH_SEC)
                continue
            
            # Log instrument change
            if instrument != last_instrument:
                logger.info(f"[worker] 🔄 Switched to {instrument}")
                last_instrument = instrument
            
            # Build snapshot for current instrument
            snap = build_snapshot(instrument)
            
            # Store in Redis with dynamic key: {instrument}:option_chain
            redis_key = f"{instrument.lower()}:option_chain"
            
            try:
                redis_client.set(redis_key, json.dumps(snap), ex=120)  # 2-minute TTL
                
                if snap.get("worker_status") == "healthy":
                    logger.info(f"[worker] [OK] {instrument} snapshot updated ({len(snap.get('rows', []))} rows) → {redis_key}")
                    consecutive_errors = 0
                    last_success_time = time.time()
                else:
                    logger.warning(f"[worker] [WARNING] {instrument} error: {snap.get('stats', {}).get('error', 'Unknown')}")
                    consecutive_errors += 1
                    
            except redis.RedisError as e:
                logger.error(f"[worker] [ERROR] Redis error: {e}")
                consecutive_errors += 1
                
                # Try to reconnect
                try:
                    redis_client = get_redis_client()
                    logger.info("[worker] [RECONNECTED] Redis reconnected successfully")
                except Exception as reconnect_error:
                    logger.error(f"[worker] [ERROR] Redis reconnection failed: {reconnect_error}")
                    
        except Exception as e:
            logger.error(f"[worker] [ERROR] Unexpected error: {e}")
            logger.error(traceback.format_exc())
            consecutive_errors += 1
        
        # Check for too many consecutive errors
        if consecutive_errors >= 5:
            logger.error(f"[worker] [ALERT] Too many consecutive errors ({consecutive_errors}), waiting 30s...")
            time.sleep(30)
            consecutive_errors = 0
        
        # Check for system health
        time_since_success = time.time() - last_success_time
        if time_since_success > 300 and last_instrument:
            logger.error(f"[worker] [ALERT] No successful updates for {time_since_success:.0f}s")
        
        # Wait for next cycle
        time.sleep(REFRESH_SEC)
    
    logger.info("[worker] [EXIT] Gracefully exiting main loop...")

# === Health Check Endpoint (for monitoring) ===
def write_health_status():
    """Write health status to file for external monitoring"""
    try:
        health_data = {
            "timestamp": datetime.now().isoformat(),
            "status": "running",
            "pid": os.getpid(),
            "refresh_interval": REFRESH_SEC
        }
        
        # Use /tmp in containers, or current dir locally
        health_file = os.getenv('HEALTH_FILE', '/tmp/worker_health.json' if os.path.exists('/tmp') else 'worker_health.json')
        with open(health_file, "w") as f:
            json.dump(health_data, f)
            
    except (PermissionError, OSError) as e:
        logger.debug(f"Could not write health status (expected in containers): {e}")
    except Exception as e:
        logger.warning(f"Could not write health status: {e}")

if __name__ == "__main__":
    try:
        # Write initial health status
        write_health_status()
        
        # Start main loop
        main()
        
    except KeyboardInterrupt:
        logger.info("[worker] [STOP] Interrupted by user")
    except Exception as e:
        logger.error(f"[worker] [ERROR] Unhandled exception: {e}")
        logger.error(traceback.format_exc())
        sys.exit(1)
    finally:
        logger.info("[worker] [DONE] Worker shutdown complete")
