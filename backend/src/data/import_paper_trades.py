"""
Import Paper Orders from JSONL files to PostgreSQL trade table.
Enables ML Observer training on historical paper trades.
"""
import json
import logging
import os
import sys
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any

import psycopg2
from psycopg2.extras import execute_batch

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Database config from environment
DB_CONFIG = {
    'host': os.getenv('DB_HOST', 'localhost'),
    'port': int(os.getenv('DB_PORT', '5432')),
    'dbname': os.getenv('DB_NAME', 'quantalgo_db'),
    'user': os.getenv('DB_USER', 'postgres'),
    'password': os.getenv('DB_PASSWORD', 'postgres')
}


def parse_jsonl_file(filepath: Path) -> List[Dict[str, Any]]:
    """Parse a JSONL file and return list of orders."""
    orders = []
    try:
        with open(filepath, 'r') as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    order = json.loads(line)
                    orders.append(order)
                except json.JSONDecodeError as e:
                    logger.warning(f"  Line {line_num}: Invalid JSON - {e}")
    except Exception as e:
        logger.error(f"Error reading {filepath}: {e}")
    return orders


def transform_order_to_trade(order: Dict[str, Any]) -> Dict[str, Any]:
    """Transform JSONL order format to trade table format."""
    # Parse timestamp
    ts_str = order.get('timestamp', '')
    try:
        timestamp = datetime.strptime(ts_str, '%Y-%m-%d %H:%M:%S')
    except:
        timestamp = datetime.now()
    
    # Extract symbol info
    symbol = order.get('symbol', '')
    
    # Determine contract type from symbol
    contract_type = None
    if '-CE' in symbol or symbol.endswith('CE'):
        contract_type = 'CE'
    elif '-PE' in symbol or symbol.endswith('PE'):
        contract_type = 'PE'
    
    # Map order side to action
    side = order.get('side', '').upper()
    action = side if side in ('BUY', 'SELL') else None
    
    # Get prices
    price = order.get('price', 0)
    qty = order.get('qty', 0)
    
    # Signal snapshot if available
    signal_snapshot = order.get('signal_snapshot')
    if signal_snapshot and isinstance(signal_snapshot, dict):
        signal_snapshot = json.dumps(signal_snapshot)
    else:
        signal_snapshot = None
    
    return {
        'timestamp': timestamp,
        'symbol': symbol,
        'contract_type': contract_type,
        'action': action,
        'quantity': qty,
        'price': price,
        'order_id': order.get('order_id', ''),
        'strategy_id': order.get('mode', 'paper'),
        'pnl': order.get('pnl'),  # May be None for entries
        'signal_snapshot': signal_snapshot,
        'entry_price': price if action == 'BUY' else None,
        'exit_price': price if action == 'SELL' else None,
        'exit_reason': order.get('reason')
    }


def import_to_postgres(trades: List[Dict[str, Any]], conn) -> int:
    """Import trades to PostgreSQL. Returns count of inserted rows."""
    if not trades:
        return 0
    
    insert_query = """
        INSERT INTO trade (
            timestamp, symbol, contract_type, action, quantity, price,
            order_id, strategy_id, pnl, signal_snapshot, 
            entry_price, exit_price, exit_reason
        ) VALUES (
            %(timestamp)s, %(symbol)s, %(contract_type)s, %(action)s, %(quantity)s, %(price)s,
            %(order_id)s, %(strategy_id)s, %(pnl)s, %(signal_snapshot)s,
            %(entry_price)s, %(exit_price)s, %(exit_reason)s
        )
        ON CONFLICT (order_id) DO NOTHING
    """
    
    try:
        with conn.cursor() as cur:
            # Check if order_id has unique constraint
            cur.execute("""
                SELECT COUNT(*) FROM pg_indexes 
                WHERE tablename = 'trade' AND indexdef LIKE '%order_id%'
            """)
            has_order_id_index = cur.fetchone()[0] > 0
            
            if not has_order_id_index:
                # Add unique constraint on order_id to prevent duplicates
                logger.info("Adding unique constraint on order_id...")
                try:
                    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_trade_order_id ON trade(order_id)")
                    conn.commit()
                except Exception as e:
                    logger.warning(f"Could not create index: {e}")
                    conn.rollback()
            
            # Batch insert
            execute_batch(cur, insert_query, trades, page_size=100)
            inserted = cur.rowcount
            conn.commit()
            return inserted
    except Exception as e:
        logger.error(f"Insert error: {e}")
        conn.rollback()
        return 0


def main():
    """Main import function."""
    print("\n" + "=" * 60)
    print("  📥 JSONL → PostgreSQL Trade Importer")
    print("=" * 60)
    
    # Find JSONL files - check multiple locations
    possible_dirs = [
        Path(__file__).parent.parent.parent / 'logs',  # backend/logs
        Path('logs'),
        Path('backend/logs'),
        Path(__file__).parent / 'logs',
    ]
    
    logs_dir = None
    jsonl_files = []
    for d in possible_dirs:
        if d.exists():
            files = sorted(d.glob('paper-orders-*.jsonl'))
            if files:
                logs_dir = d
                jsonl_files = files
                break
    
    if not jsonl_files:
        print(f"\n❌ No paper-orders-*.jsonl files found!")
        print(f"   Searched in: {[str(d) for d in possible_dirs]}")
        return
    
    print(f"\n📁 Found {len(jsonl_files)} JSONL files in {logs_dir}")
    
    # Connect to PostgreSQL
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        print(f"✅ Connected to PostgreSQL: {DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['dbname']}")
    except Exception as e:
        print(f"❌ Database connection failed: {e}")
        return
    
    # Check current trade count
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM trade")
        initial_count = cur.fetchone()[0]
    print(f"📊 Current trades in database: {initial_count:,}")
    
    # Process each file
    total_orders = 0
    total_imported = 0
    
    print("\n" + "-" * 60)
    for filepath in jsonl_files:
        print(f"\n📄 Processing: {filepath.name}")
        
        # Parse JSONL
        orders = parse_jsonl_file(filepath)
        print(f"   Parsed: {len(orders)} orders")
        
        if not orders:
            continue
        
        # Transform to trade format
        trades = [transform_order_to_trade(o) for o in orders]
        valid_trades = [t for t in trades if t['action'] and t['symbol']]
        print(f"   Valid: {len(valid_trades)} trades")
        
        # Import to PostgreSQL
        imported = import_to_postgres(valid_trades, conn)
        print(f"   Imported: {imported} new rows")
        
        total_orders += len(orders)
        total_imported += imported
    
    # Final summary
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM trade")
        final_count = cur.fetchone()[0]
        
        cur.execute("""
            SELECT action, COUNT(*) 
            FROM trade 
            GROUP BY action
        """)
        by_action = dict(cur.fetchall())
        
        cur.execute("""
            SELECT MIN(timestamp)::date, MAX(timestamp)::date 
            FROM trade
        """)
        date_range = cur.fetchone()
    
    conn.close()
    
    print("\n" + "=" * 60)
    print("  📊 IMPORT SUMMARY")
    print("=" * 60)
    print(f"\n  Files processed: {len(jsonl_files)}")
    print(f"  Total orders parsed: {total_orders:,}")
    print(f"  New trades imported: {total_imported:,}")
    print(f"\n  Database stats:")
    print(f"    Before: {initial_count:,} trades")
    print(f"    After: {final_count:,} trades")
    print(f"    BUY orders: {by_action.get('BUY', 0):,}")
    print(f"    SELL orders: {by_action.get('SELL', 0):,}")
    if date_range[0]:
        print(f"    Date range: {date_range[0]} → {date_range[1]}")
    print("\n" + "=" * 60 + "\n")


if __name__ == '__main__':
    main()
