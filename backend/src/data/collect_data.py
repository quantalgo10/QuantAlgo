#!/usr/bin/env python
"""
Interactive Data Collector Menu
===============================
Easy-to-use menu for collecting options data from multiple exchanges.

Just run: python collect_data.py
"""

import os
import sys
from pathlib import Path

# Add parent to path
sys.path.insert(0, str(Path(__file__).parent))

def clear_screen():
    os.system('cls' if os.name == 'nt' else 'clear')

def print_header():
    print("""
╔══════════════════════════════════════════════════════════════════╗
║         📊 QuantAlgo Multi-Exchange Data Collector 📊            ║
╠══════════════════════════════════════════════════════════════════╣
║                     Select what to collect:                      ║
╚══════════════════════════════════════════════════════════════════╝
""")

def print_menu():
    print("""
┌──────────────────────────────────────────────────────────────────┐
│  🛢️  MCX COMMODITIES                                             │
├──────────────────────────────────────────────────────────────────┤
│   1. CRUDEOIL     - MCX Crude Oil Options                       │
│   2. NATURALGAS   - MCX Natural Gas Options                     │
│   3. GOLD         - MCX Gold Options                            │
│   4. SILVER       - MCX Silver Options                          │
│   5. GOLDM        - MCX Gold Mini Options                       │
│   6. SILVERM      - MCX Silver Mini Options                     │
├──────────────────────────────────────────────────────────────────┤
│  📈 NSE INDEX OPTIONS                                            │
├──────────────────────────────────────────────────────────────────┤
│   7. NIFTY        - NSE Nifty 50 Options                        │
│   8. BANKNIFTY    - NSE Bank Nifty Options                      │
│   9. FINNIFTY     - NSE Fin Nifty Options                       │
│  10. MIDCPNIFTY   - NSE Midcap Nifty Options                    │
├──────────────────────────────────────────────────────────────────┤
│  📊 BSE INDEX OPTIONS                                            │
├──────────────────────────────────────────────────────────────────┤
│  11. SENSEX       - BSE Sensex Options                          │
│  12. BANKEX       - BSE Bankex Options                          │
├──────────────────────────────────────────────────────────────────┤
│  ⚡ QUICK ACTIONS                                                 │
├──────────────────────────────────────────────────────────────────┤
│  20. ALL MCX      - Collect all MCX commodities                 │
│  21. ALL NSE      - Collect all NSE indices                     │
│  22. ALL BSE      - Collect all BSE indices                     │
│  23. ALL          - Collect EVERYTHING                          │
├──────────────────────────────────────────────────────────────────┤
│  🔧 UTILITIES                                                     │
├──────────────────────────────────────────────────────────────────┤
│  30. Update Instruments   - Refresh instrument master data      │
│  31. Check DB Stats       - Show database statistics            │
│  32. List Configurations  - Show all available configs          │
├──────────────────────────────────────────────────────────────────┤
│   0. EXIT                                                        │
└──────────────────────────────────────────────────────────────────┘
""")

def get_days():
    """Get number of days from user"""
    while True:
        try:
            days_input = input("\n📅 How many days to collect? [7]: ").strip()
            if days_input == "":
                return 7
            days = int(days_input)
            if 1 <= days <= 365:
                return days
            print("❌ Please enter a number between 1 and 365")
        except ValueError:
            print("❌ Please enter a valid number")

def run_collector(exchange: str, underlying: str, days: int):
    """Run the multi-exchange collector"""
    print(f"\n🚀 Starting {exchange}/{underlying} collection for {days} days...\n")
    
    try:
        from multi_exchange_collector import MultiExchangeCollector, EXCHANGE_CONFIGS
        
        if exchange not in EXCHANGE_CONFIGS:
            print(f"❌ Unknown exchange: {exchange}")
            return
        
        if underlying not in EXCHANGE_CONFIGS[exchange]:
            print(f"❌ Unknown underlying: {underlying}")
            return
        
        config = EXCHANGE_CONFIGS[exchange][underlying]
        collector = MultiExchangeCollector(config)
        collector.collect_data(days)
        
        print(f"\n✅ {underlying} collection complete!")
        
    except Exception as e:
        print(f"\n❌ Error: {e}")

def run_all_for_exchange(exchange: str, days: int):
    """Run collector for all underlyings in an exchange"""
    from multi_exchange_collector import EXCHANGE_CONFIGS
    
    if exchange not in EXCHANGE_CONFIGS:
        print(f"❌ Unknown exchange: {exchange}")
        return
    
    underlyings = list(EXCHANGE_CONFIGS[exchange].keys())
    print(f"\n🚀 Collecting {len(underlyings)} underlyings from {exchange}...")
    
    for underlying in underlyings:
        run_collector(exchange, underlying, days)

def update_instruments():
    """Update instrument master data"""
    print("\n📥 Updating instrument master data...")
    
    try:
        from instrument_loader import load_instruments_from_api_to_db
        success = load_instruments_from_api_to_db()
        
        if success:
            print("✅ Instruments updated successfully!")
        else:
            print("❌ Failed to update instruments")
            
    except Exception as e:
        print(f"❌ Error: {e}")

def show_db_stats():
    """Show database statistics"""
    print("\n📊 Database Statistics:")
    print("="*50)
    
    try:
        import psycopg2
        conn = psycopg2.connect('postgresql://postgres:postgres@localhost/quantalgo_db')
        cur = conn.cursor()
        
        # OHLCV stats
        cur.execute("SELECT COUNT(*) FROM ohlcv")
        total = cur.fetchone()[0]
        print(f"Total OHLCV rows: {total:,}")
        
        # By exchange
        cur.execute("""
            SELECT exchange, underlying, COUNT(*) 
            FROM ohlcv 
            GROUP BY exchange, underlying 
            ORDER BY COUNT(*) DESC
        """)
        
        print("\nBy Exchange/Underlying:")
        for row in cur.fetchall():
            print(f"  {row[0]}/{row[1]}: {row[2]:,}")
        
        # Date range
        cur.execute("SELECT MIN(timestamp), MAX(timestamp) FROM ohlcv")
        min_date, max_date = cur.fetchone()
        print(f"\nDate Range: {min_date} to {max_date}")
        
        # Instruments
        cur.execute("SELECT COUNT(*), updated_date FROM instruments GROUP BY updated_date ORDER BY updated_date DESC LIMIT 5")
        print("\nRecent Instrument Updates:")
        for row in cur.fetchall():
            print(f"  {row[1]}: {row[0]:,} instruments")
        
        conn.close()
        
    except Exception as e:
        print(f"❌ Error: {e}")

def list_configs():
    """List all available configurations"""
    print("\n📋 Available Configurations:")
    print("="*50)
    
    try:
        from multi_exchange_collector import EXCHANGE_CONFIGS
        
        for exchange, underlyings in EXCHANGE_CONFIGS.items():
            print(f"\n{exchange}:")
            for underlying, config in underlyings.items():
                print(f"  {underlying}")
                print(f"    Lot Size: {config.lot_size}")
                print(f"    Strike Interval: {config.strike_interval}")
                print(f"    Trading Hours: {config.trading_hours[0]}:00 - {config.trading_hours[1]}:30")
                
    except Exception as e:
        print(f"❌ Error: {e}")

def main():
    """Main menu loop"""
    
    # Menu option mappings
    SINGLE_OPTIONS = {
        1: ("MCX", "CRUDEOIL"),
        2: ("MCX", "NATURALGAS"),
        3: ("MCX", "GOLD"),
        4: ("MCX", "SILVER"),
        5: ("MCX", "GOLDM"),
        6: ("MCX", "SILVERM"),
        7: ("NFO", "NIFTY"),
        8: ("NFO", "BANKNIFTY"),
        9: ("NFO", "FINNIFTY"),
        10: ("NFO", "MIDCPNIFTY"),
        11: ("BFO", "SENSEX"),
        12: ("BFO", "BANKEX"),
    }
    
    while True:
        clear_screen()
        print_header()
        print_menu()
        
        try:
            choice = input("👉 Enter your choice: ").strip()
            
            if choice == "":
                continue
            
            choice = int(choice)
            
            if choice == 0:
                print("\n👋 Goodbye! Happy Trading!")
                break
            
            elif choice in SINGLE_OPTIONS:
                exchange, underlying = SINGLE_OPTIONS[choice]
                days = get_days()
                run_collector(exchange, underlying, days)
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 20:  # All MCX
                days = get_days()
                run_all_for_exchange("MCX", days)
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 21:  # All NSE
                days = get_days()
                run_all_for_exchange("NFO", days)
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 22:  # All BSE
                days = get_days()
                run_all_for_exchange("BFO", days)
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 23:  # All
                days = get_days()
                print("\n🚀 Collecting ALL data. This will take a while...")
                for exchange in ["MCX", "NFO", "BFO"]:
                    run_all_for_exchange(exchange, days)
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 30:  # Update instruments
                update_instruments()
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 31:  # DB Stats
                show_db_stats()
                input("\n⏎ Press Enter to continue...")
            
            elif choice == 32:  # List configs
                list_configs()
                input("\n⏎ Press Enter to continue...")
            
            else:
                print("❌ Invalid choice. Please try again.")
                input("\n⏎ Press Enter to continue...")
                
        except ValueError:
            print("❌ Please enter a valid number")
            input("\n⏎ Press Enter to continue...")
        except KeyboardInterrupt:
            print("\n\n👋 Goodbye!")
            break
        except Exception as e:
            print(f"❌ Error: {e}")
            input("\n⏎ Press Enter to continue...")

if __name__ == "__main__":
    main()
