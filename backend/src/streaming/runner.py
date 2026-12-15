"""
Live Streaming Runner
Runs WebSocket streamer with ML Observer integration

Usage:
    python -m src.streaming.runner --symbols NIFTY,BANKNIFTY
    python -m src.streaming.runner --exchange MCX --symbols CRUDEOIL
"""
import argparse
import logging
import signal
import sys
import time
from datetime import datetime

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s | %(levelname)-7s | %(name)s | %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger('streaming')

# Popular tokens (for quick start)
POPULAR_TOKENS = {
    'NSE': {
        'NIFTY': '99926000',
        'BANKNIFTY': '99926009',
        'FINNIFTY': '99926037',
        'RELIANCE': '2885',
        'TCS': '11536',
        'INFY': '1594',
        'HDFCBANK': '1333',
    },
    'MCX': {
        'CRUDEOIL': '464925',  # Current month futures
        'GOLD': '464926',
        'SILVER': '464927',
        'NATURALGAS': '464928',
    },
    'BSE': {
        'SENSEX': '99919000',
    }
}


def on_signal(snapshot: dict):
    """Callback when signal is generated"""
    symbol = snapshot.get('symbol', 'UNKNOWN')
    option_type = snapshot.get('option_type', '?')
    spot_price = snapshot.get('spot_price', 0)
    indicators = snapshot.get('indicators', {})
    
    rsi = indicators.get('rsi', 50)
    bb_pos = indicators.get('bb_position', 0.5)
    macd_diff = indicators.get('macd_diff', 0)
    
    emoji = '📈' if option_type == 'CE' else '📉'
    
    print()
    print("=" * 60)
    print(f"{emoji} SIGNAL: {symbol} → {option_type}")
    print("=" * 60)
    print(f"   Spot Price: ₹{spot_price:,.2f}")
    print(f"   RSI: {rsi:.1f}")
    print(f"   BB Position: {bb_pos:.1%}")
    print(f"   MACD Diff: {macd_diff:.2f}")
    print(f"   Time: {datetime.now().strftime('%H:%M:%S')}")
    print("=" * 60)
    print()


def on_tick(tick: dict):
    """Callback for each tick (for debugging)"""
    token = tick.get('token', '')
    ltp = tick.get('last_traded_price', 0)
    if ltp > 10000:
        ltp = ltp / 100
    # Uncomment for verbose tick logging:
    # logger.debug(f"Tick: {token} @ {ltp:.2f}")


def main():
    parser = argparse.ArgumentParser(description='Live Streaming with ML Observer')
    parser.add_argument('--symbols', type=str, default='NIFTY',
                       help='Comma-separated symbols (default: NIFTY)')
    parser.add_argument('--exchange', type=str, default='NSE',
                       help='Exchange (NSE, NFO, MCX, BSE)')
    parser.add_argument('--verbose', action='store_true',
                       help='Enable verbose tick logging')
    
    args = parser.parse_args()
    
    # Import streamer
    try:
        from src.streaming import WebSocketStreamer
    except ImportError:
        # Running from backend directory
        sys.path.insert(0, '.')
        from src.streaming import WebSocketStreamer
    
    # Parse symbols
    symbol_names = [s.strip().upper() for s in args.symbols.split(',')]
    exchange = args.exchange.upper()
    
    # Build symbol list with tokens
    symbols = []
    exchange_tokens = POPULAR_TOKENS.get(exchange, {})
    
    for name in symbol_names:
        if name in exchange_tokens:
            symbols.append({
                'symbol': name,
                'exchange': exchange,
                'token': exchange_tokens[name]
            })
        else:
            logger.warning(f"Token not found for {name} on {exchange}")
            logger.info(f"Available: {list(exchange_tokens.keys())}")
    
    if not symbols:
        logger.error("No valid symbols found")
        return
    
    # Create streamer
    streamer = WebSocketStreamer()
    
    # Handle Ctrl+C
    def signal_handler(sig, frame):
        logger.info("\nShutting down...")
        streamer.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Connect
    logger.info("")
    logger.info("=" * 60)
    logger.info("🚀 LIVE STREAMING WITH ML OBSERVER")
    logger.info("=" * 60)
    logger.info(f"Symbols: {[s['symbol'] for s in symbols]}")
    logger.info(f"Exchange: {exchange}")
    logger.info("=" * 60)
    logger.info("")
    
    if not streamer.connect():
        logger.error("Failed to connect to Angel One")
        return
    
    # Set callbacks
    streamer.on_signal = on_signal
    if args.verbose:
        streamer.on_tick = on_tick
    
    # Subscribe
    streamer.subscribe(symbols)
    
    # Start streaming
    streamer.start_streaming()
    
    logger.info("")
    logger.info("✅ Streaming started! Press Ctrl+C to stop")
    logger.info("   Signals will be published to Redis for ML Observer")
    logger.info("")
    
    # Keep running
    try:
        while streamer.is_streaming:
            time.sleep(1)
            
            # Print stats every 60 seconds
            stats = streamer.get_stats()
            if stats['ticks_received'] > 0 and stats['ticks_received'] % 100 == 0:
                logger.info(f"Stats: {stats['ticks_received']} ticks, "
                          f"{stats['signals_generated']} signals")
    except KeyboardInterrupt:
        pass
    finally:
        streamer.stop()


if __name__ == '__main__':
    main()
