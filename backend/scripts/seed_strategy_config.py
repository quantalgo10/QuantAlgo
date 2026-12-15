#!/usr/bin/env python3
"""
Seed Strategy Config to PostgreSQL

Run this script to migrate strategy_params.json to PostgreSQL.
Safe to run multiple times - only seeds if tables are empty.

Usage:
    python scripts/seed_strategy_config.py
    python scripts/seed_strategy_config.py --force  # Overwrite existing
"""
import sys
import os
import argparse

# Add parent to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from src.core.strategy_config_manager import config_manager


def main():
    parser = argparse.ArgumentParser(description='Seed strategy config to PostgreSQL')
    parser.add_argument('--force', action='store_true', help='Force overwrite existing config')
    args = parser.parse_args()
    
    print("=" * 60)
    print("STRATEGY CONFIG SEEDER")
    print("=" * 60)
    
    print(f"\n📁 JSON Source: {config_manager._json_path}")
    print(f"🐘 PostgreSQL: {config_manager._db_config['host']}:{config_manager._db_config['port']}/{config_manager._db_config['dbname']}")
    print(f"🔄 Force Mode: {args.force}")
    
    print("\n" + "-" * 60)
    print("Starting seed process...")
    print("-" * 60)
    
    success = config_manager.seed_from_json(force=args.force)
    
    if success:
        print("\n✅ Seeding completed successfully!")
        
        # Show stats
        stats = config_manager.get_stats()
        print(f"\n📊 Stats:")
        print(f"   Categories: {stats.get('categories', 0)}")
        print(f"   History Records: {stats.get('history_records', 0)}")
        
        # Show categories
        config = config_manager.get_full_config()
        print(f"\n📋 Categories loaded:")
        for cat in sorted(config.keys()):
            field_count = len(config[cat]) if isinstance(config[cat], dict) else 1
            print(f"   • {cat}: {field_count} fields")
    else:
        print("\n❌ Seeding failed!")
        sys.exit(1)
    
    print("\n" + "=" * 60)
    print("Done!")
    print("=" * 60)


if __name__ == "__main__":
    main()
