#!/usr/bin/env python3
"""
Sentry Integration Test Script
Run: python test_sentry.py
"""
import sys
import os

# Add backend to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv('../.env')

import sentry_sdk
from src.core.sentry_integration import init_sentry, capture_exception, capture_message


def test_sentry_connection():
    """Test Sentry connection and send test events."""
    print("=" * 60)
    print("🔍 SENTRY INTEGRATION TEST")
    print("=" * 60)
    
    # Check DSN
    dsn = os.getenv("SENTRY_DSN", "")
    if not dsn:
        print("❌ SENTRY_DSN not set in .env")
        print("   Get your DSN from https://sentry.io")
        return False
    
    print(f"✅ SENTRY_DSN: {dsn[:50]}...")
    print(f"   Environment: {os.getenv('SENTRY_ENVIRONMENT', 'development')}")
    print()
    
    # Initialize Sentry
    print("📡 Initializing Sentry SDK...")
    result = init_sentry()
    
    if not result:
        print("❌ Sentry initialization failed")
        return False
    
    print("✅ Sentry SDK initialized")
    print()
    
    # Test 1: Send a message
    print("📤 Test 1: Sending info message...")
    capture_message("QuantAlgo test message - Sentry connected!", level="info")
    print("   ✅ Message sent")
    
    # Test 2: Send a warning
    print("📤 Test 2: Sending warning...")
    capture_message("QuantAlgo test warning - Trading system check", level="warning")
    print("   ✅ Warning sent")
    
    # Test 3: Capture an exception
    print("📤 Test 3: Sending test exception...")
    try:
        # Simulate a trading error
        raise ValueError("Test error: Simulated order validation failure")
    except Exception as e:
        capture_exception(e)
        print("   ✅ Exception captured")
    
    # Test 4: Exception with context
    print("📤 Test 4: Sending exception with trading context...")
    try:
        # Use new Sentry SDK 2.x API
        sentry_sdk.set_tag("trading.symbol", "CRUDEOIL25JANFUT")
        sentry_sdk.set_tag("trading.action", "BUY")
        sentry_sdk.set_context("order", {
            "symbol": "CRUDEOIL25JANFUT",
            "quantity": 100,
            "price": 6450.50,
            "order_type": "LIMIT"
        })
        raise RuntimeError("Test error: Simulated order execution failure")
    except Exception as e:
        capture_exception(e)
        print("   ✅ Exception with context captured")
    
    # Flush to ensure all events are sent
    print()
    print("⏳ Flushing events to Sentry...")
    sentry_sdk.flush(timeout=10)
    print("✅ All events flushed")
    
    print()
    print("=" * 60)
    print("✅ SENTRY TEST COMPLETE")
    print("=" * 60)
    print()
    print("📊 Check your Sentry dashboard:")
    print("   https://sentry.io → Issues")
    print()
    print("You should see:")
    print("   • 2 info/warning messages")
    print("   • 2 exceptions with stack traces")
    print("   • Trading context on the last exception")
    
    return True


def test_performance_tracing():
    """Test Sentry performance tracing."""
    print()
    print("=" * 60)
    print("⚡ PERFORMANCE TRACING TEST")
    print("=" * 60)
    
    import time
    
    # Create a transaction
    with sentry_sdk.start_transaction(op="test", name="Sentry Integration Test") as transaction:
        
        # Span 1: Simulated API call
        with sentry_sdk.start_span(op="http.client", description="Fetch market data"):
            time.sleep(0.1)  # Simulate network delay
            print("   ✅ Span 1: Market data fetch (100ms)")
        
        # Span 2: Simulated calculation
        with sentry_sdk.start_span(op="function", description="Calculate Greeks"):
            time.sleep(0.05)  # Simulate processing
            print("   ✅ Span 2: Greeks calculation (50ms)")
        
        # Span 3: Simulated database
        with sentry_sdk.start_span(op="db.query", description="Save to database"):
            time.sleep(0.02)  # Simulate DB write
            print("   ✅ Span 3: Database save (20ms)")
    
    sentry_sdk.flush(timeout=5)
    print()
    print("✅ Performance trace sent!")
    print("   Check Sentry → Performance → Traces")


if __name__ == "__main__":
    print()
    success = test_sentry_connection()
    
    if success:
        test_performance_tracing()
    
    print()
