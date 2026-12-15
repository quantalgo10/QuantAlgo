#!/usr/bin/env python
"""
Unified Data Collection Runner
==============================
Simple script to collect options data from multiple exchanges.

Usage:
    python run_collector.py                    # Show help
    python run_collector.py crude              # MCX CRUDEOIL (default)
    python run_collector.py nifty              # NSE NIFTY
    python run_collector.py banknifty          # NSE BANKNIFTY
    python run_collector.py sensex             # BSE SENSEX
    python run_collector.py all                # All underlyings
    python run_collector.py --days 14 nifty    # Last 14 days
"""

import sys
import argparse
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

# Shortcut mappings
SHORTCUTS = {
    # MCX
    "crude": ("MCX", "CRUDEOIL"),
    "crudeoil": ("MCX", "CRUDEOIL"),
    "gas": ("MCX", "NATURALGAS"),
    "naturalgas": ("MCX", "NATURALGAS"),
    "gold": ("MCX", "GOLD"),
    "goldm": ("MCX", "GOLDM"),
    "silver": ("MCX", "SILVER"),
    "silverm": ("MCX", "SILVERM"),
    
    # NFO (NSE)
    "nifty": ("NFO", "NIFTY"),
    "banknifty": ("NFO", "BANKNIFTY"),
    "finnifty": ("NFO", "FINNIFTY"),
    "midcap": ("NFO", "MIDCPNIFTY"),
    "midcpnifty": ("NFO", "MIDCPNIFTY"),
    
    # BFO (BSE)
    "sensex": ("BFO", "SENSEX"),
    "bankex": ("BFO", "BANKEX"),
}


def show_help():
    print("""
╔══════════════════════════════════════════════════════════════╗
║            Multi-Exchange Options Data Collector             ║
╠══════════════════════════════════════════════════════════════╣
║  Usage: python run_collector.py [--days N] <shortcut|all>    ║
╠══════════════════════════════════════════════════════════════╣
║  MCX Commodities:                                            ║
║    crude, crudeoil    → MCX CRUDEOIL                        ║
║    gas, naturalgas    → MCX NATURALGAS                      ║
║    gold, goldm        → MCX GOLD / GOLDM                    ║
║    silver, silverm    → MCX SILVER / SILVERM                ║
╠══════════════════════════════════════════════════════════════╣
║  NSE Index Options:                                          ║
║    nifty              → NSE NIFTY                           ║
║    banknifty          → NSE BANKNIFTY                       ║
║    finnifty           → NSE FINNIFTY                        ║
║    midcap, midcpnifty → NSE MIDCPNIFTY                      ║
╠══════════════════════════════════════════════════════════════╣
║  BSE Index Options:                                          ║
║    sensex             → BSE SENSEX                          ║
║    bankex             → BSE BANKEX                          ║
╠══════════════════════════════════════════════════════════════╣
║  Special:                                                    ║
║    all                → Collect all underlyings             ║
║    list               → List available configurations       ║
╠══════════════════════════════════════════════════════════════╣
║  Examples:                                                   ║
║    python run_collector.py crude                             ║
║    python run_collector.py --days 14 nifty                   ║
║    python run_collector.py all                               ║
╚══════════════════════════════════════════════════════════════╝
""")


def main():
    parser = argparse.ArgumentParser(
        description="Multi-Exchange Options Data Collector",
        add_help=False
    )
    parser.add_argument("target", nargs="?", default="help",
                       help="Shortcut name, 'all', 'list', or 'help'")
    parser.add_argument("--days", type=int, default=7,
                       help="Number of days to collect (default: 7)")
    parser.add_argument("-h", "--help", action="store_true")
    
    args = parser.parse_args()
    
    if args.help or args.target == "help":
        show_help()
        return
    
    if args.target == "list":
        from multi_exchange_collector import EXCHANGE_CONFIGS
        print("\n📋 Available Configurations:")
        print("="*50)
        for exchange, underlyings in EXCHANGE_CONFIGS.items():
            print(f"\n{exchange}:")
            for underlying, config in underlyings.items():
                print(f"   {underlying} (Lot: {config.lot_size}, Strike: {config.strike_interval})")
        return
    
    if args.target == "all":
        from multi_exchange_collector import collect_all
        print(f"\n🚀 Collecting ALL underlyings for last {args.days} days...\n")
        collect_all(args.days)
        return
    
    # Check shortcut
    target = args.target.lower()
    if target not in SHORTCUTS:
        print(f"❌ Unknown shortcut: {args.target}")
        print(f"   Available: {', '.join(sorted(SHORTCUTS.keys()))}")
        return
    
    exchange, underlying = SHORTCUTS[target]
    
    from multi_exchange_collector import MultiExchangeCollector, EXCHANGE_CONFIGS
    
    config = EXCHANGE_CONFIGS[exchange][underlying]
    print(f"\n🚀 Collecting {exchange}/{underlying} for last {args.days} days...\n")
    
    collector = MultiExchangeCollector(config)
    collector.collect_data(args.days)


if __name__ == "__main__":
    main()
