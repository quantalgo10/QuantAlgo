#!/usr/bin/env python3
"""
🗄️ DATABASE MIGRATION HELPER
=============================

Wrapper script for Alembic migrations with common operations.

Usage:
    # Check current migration status
    python db_migrate.py status
    
    # Create a new migration
    python db_migrate.py create "Add column xyz to trades"
    
    # Apply all pending migrations
    python db_migrate.py upgrade
    
    # Rollback last migration
    python db_migrate.py downgrade
    
    # Show migration history
    python db_migrate.py history
"""

import os
import sys
import subprocess
from pathlib import Path

# Ensure we're in backend directory
BACKEND_DIR = Path(__file__).parent
os.chdir(BACKEND_DIR)

# Load environment
from dotenv import load_dotenv
load_dotenv(BACKEND_DIR.parent / '.env')


def run_alembic(*args):
    """Run alembic command and return result."""
    cmd = ['alembic'] + list(args)
    print(f"🔧 Running: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False)
    return result.returncode


def status():
    """Show current migration status."""
    print("\n📋 Current Migration Status")
    print("=" * 40)
    return run_alembic('current')


def upgrade(revision='head'):
    """Apply migrations up to revision (default: head)."""
    print(f"\n⬆️ Upgrading to: {revision}")
    print("=" * 40)
    return run_alembic('upgrade', revision)


def downgrade(revision='-1'):
    """Rollback migrations (default: 1 step back)."""
    print(f"\n⬇️ Downgrading: {revision}")
    print("=" * 40)
    
    # Safety confirmation
    if revision == 'base':
        confirm = input("⚠️ This will rollback ALL migrations! Type 'yes' to confirm: ")
        if confirm.lower() != 'yes':
            print("Cancelled.")
            return 1
    
    return run_alembic('downgrade', revision)


def create(message):
    """Create a new migration."""
    print(f"\n📝 Creating migration: {message}")
    print("=" * 40)
    return run_alembic('revision', '-m', message)


def autogenerate(message):
    """Auto-generate migration from model changes."""
    print(f"\n🔍 Auto-generating migration: {message}")
    print("=" * 40)
    return run_alembic('revision', '--autogenerate', '-m', message)


def history():
    """Show migration history."""
    print("\n📜 Migration History")
    print("=" * 40)
    return run_alembic('history', '--verbose')


def heads():
    """Show current head revisions."""
    print("\n🎯 Current Heads")
    print("=" * 40)
    return run_alembic('heads')


def check():
    """Check if database is up to date."""
    print("\n✅ Checking Database State")
    print("=" * 40)
    return run_alembic('check')


def show_help():
    """Show help message."""
    print("""
🗄️ DATABASE MIGRATION HELPER
=============================

Commands:
    status      Show current migration status
    upgrade     Apply all pending migrations (or specify revision)
    downgrade   Rollback last migration (or specify revision)
    create      Create a new empty migration
    autogen     Auto-generate migration from model changes
    history     Show migration history
    heads       Show current head revisions
    check       Check if database is up to date
    help        Show this help message

Examples:
    python db_migrate.py status
    python db_migrate.py upgrade
    python db_migrate.py downgrade -1
    python db_migrate.py create "Add user preferences table"
    python db_migrate.py history
    
Environment:
    Reads database connection from .env file
    Supports: DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME
    Or: DATABASE_URL
""")


def main():
    if len(sys.argv) < 2:
        show_help()
        return 0
    
    command = sys.argv[1].lower()
    args = sys.argv[2:] if len(sys.argv) > 2 else []
    
    commands = {
        'status': status,
        'current': status,
        'upgrade': lambda: upgrade(args[0] if args else 'head'),
        'up': lambda: upgrade(args[0] if args else 'head'),
        'downgrade': lambda: downgrade(args[0] if args else '-1'),
        'down': lambda: downgrade(args[0] if args else '-1'),
        'create': lambda: create(args[0] if args else 'migration'),
        'new': lambda: create(args[0] if args else 'migration'),
        'autogen': lambda: autogenerate(args[0] if args else 'auto migration'),
        'auto': lambda: autogenerate(args[0] if args else 'auto migration'),
        'history': history,
        'log': history,
        'heads': heads,
        'check': check,
        'verify': check,
        'help': show_help,
        '-h': show_help,
        '--help': show_help,
    }
    
    if command in commands:
        return commands[command]()
    else:
        print(f"❌ Unknown command: {command}")
        show_help()
        return 1


if __name__ == '__main__':
    sys.exit(main() or 0)
