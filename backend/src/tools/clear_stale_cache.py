r"""
Clear stale Redis cache and in-memory OHLC data
This script removes old tick data from Redis to force fresh data collection

Usage:
    python -m src.tools.clear_stale_cache
    
Or from PowerShell:
    cd D:\QuantAlgo_CrudeOil-FastUvi
    python src\tools\clear_stale_cache.py
"""

import redis
import logging
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def clear_redis_cache():
    """Clear all tick data from Redis"""
    try:
        # Get Redis config from environment
        redis_host = os.getenv('REDIS_HOST', 'localhost')
        redis_port = int(os.getenv('REDIS_PORT', 6379))
        redis_db = int(os.getenv('REDIS_DB', 0))
        redis_password = os.getenv('REDIS_PASSWORD', None)
        
        logger.info(f"🔌 Connecting to Redis: {redis_host}:{redis_port}/{redis_db}")
        
        r = redis.Redis(
            host=redis_host, 
            port=redis_port, 
            db=redis_db, 
            password=redis_password if redis_password else None,
            decode_responses=True
        )
        
        # Test connection
        r.ping()
        logger.info("✅ Redis connection successful")
        
        # Get all keys matching tick patterns
        patterns = [
            'ticks:*',        # All tick data lists
            'ohlc:*',         # All OHLC aggregates  
            'tick_buffer:*'   # Tick buffer helper keys
        ]
        
        total_deleted = 0
        for pattern in patterns:
            keys = r.keys(pattern)
            if keys:
                logger.info(f"📋 Found {len(keys)} keys matching '{pattern}'")
                deleted = r.delete(*keys)
                total_deleted += deleted
                logger.info(f"🗑️  Deleted {deleted} keys")
            else:
                logger.info(f"✓ No keys matching '{pattern}'")

        # Handle direct keys that don't match pattern wildcards
        direct_keys = [
            'tick_stream',          # Primary Redis stream
            'latest_ticks',         # Hash of last tick per token
            'total_ticks_processed',# Running counter used by dashboards
            'tps_window'            # Tick-per-second sliding window
        ]

        logger.info(f"\n🎯 Checking direct keys...")
        for key in direct_keys:
            if r.exists(key):
                # Show key info before deleting
                key_type = r.type(key)
                if key_type == 'stream':
                    stream_len = r.xlen(key)
                    logger.info(f"📊 Stream '{key}': {stream_len} entries")
                elif key_type == 'hash':
                    hash_len = r.hlen(key)
                    logger.info(f"📊 Hash '{key}': {hash_len} fields")
                
                deleted = r.delete(key)
                total_deleted += deleted
                logger.info(f"🗑️  Deleted key '{key}'")
            else:
                logger.info(f"✓ Key '{key}' not found (already clean)")
        
        logger.info(f"\n{'='*60}")
        logger.info(f"✅ CACHE CLEAR COMPLETE")
        logger.info(f"📊 Total deleted: {total_deleted} keys from Redis")
        logger.info(f"🔄 Fresh ticks will be collected on next WebSocket connection")
        logger.info(f"{'='*60}")
        
    except redis.ConnectionError as e:
        logger.error(f"❌ Redis connection failed: {e}")
        logger.error(f"💡 Make sure Redis server is running on {redis_host}:{redis_port}")
        raise
    except Exception as e:
        logger.error(f"❌ Error clearing Redis cache: {e}")
        raise

if __name__ == "__main__":
    logger.info("🧹 Starting Redis cache cleanup...")
    logger.info(f"⚠️  This will DELETE all tick data from Redis!")
    
    try:
        clear_redis_cache()
    except KeyboardInterrupt:
        logger.info("\n⚠️  Cache clear cancelled by user")
    except Exception as e:
        logger.error(f"\n❌ Cache clear failed: {e}")
        exit(1)
