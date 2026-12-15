"""
Test Error Log Handler
Generates sample errors to test the error log viewer
"""
import logging
import time
from datetime import datetime

# Setup logger
logger = logging.getLogger(__name__)

def test_error_logging():
    """Generate sample errors for testing"""
    print("\n" + "="*60)
    print("🧪 TESTING ERROR LOG HANDLER")
    print("="*60 + "\n")
    
    # Test 1: Simple ERROR
    print("1. Generating simple ERROR...")
    logger.error("Sample error message for testing error log viewer")
    time.sleep(0.5)
    
    # Test 2: ERROR with context
    print("2. Generating ERROR with context...")
    logger.error(f"Database connection failed at {datetime.now()}")
    time.sleep(0.5)
    
    # Test 3: CRITICAL error
    print("3. Generating CRITICAL error...")
    logger.critical("Critical system failure - trading engine stopped")
    time.sleep(0.5)
    
    # Test 4: ERROR with exception
    print("4. Generating ERROR with exception...")
    try:
        result = 10 / 0
    except ZeroDivisionError as e:
        logger.error("Math operation failed", exc_info=True)
    time.sleep(0.5)
    
    # Test 5: Multiple errors
    print("5. Generating multiple errors...")
    for i in range(3):
        logger.error(f"Sequential error #{i+1} for testing")
        time.sleep(0.2)
    
    print("\n" + "="*60)
    print("✅ Test errors generated successfully!")
    print("📊 Check Admin UI > Error Logs tab to view them")
    print("="*60 + "\n")

if __name__ == '__main__':
    # Setup logging to match mcx.py format
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    
    # Setup error handler
    try:
        import sys
        import os
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
        
        from src.core.error_log_handler import setup_error_logging
        import redis
        
        # Connect to Redis
        redis_url = os.getenv('REDIS_URL', 'redis://localhost:6379/0')
        redis_client = redis.Redis.from_url(redis_url, decode_responses=True, socket_timeout=2)
        
        # Test connection
        redis_client.ping()
        print("✅ Redis connected")
        
        # Setup error handler
        handler = setup_error_logging(redis_client, max_errors=500)
        if handler:
            print("✅ Error log handler initialized")
            test_error_logging()
        else:
            print("❌ Failed to initialize error handler")
    except Exception as e:
        print(f"❌ Error: {e}")
        print("\nMake sure Redis is running:")
        print("  redis-server")
