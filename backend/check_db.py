#!/usr/bin/env python3
"""Check PostgreSQL database tables and fix error tracking."""
import sys
sys.stdout.reconfigure(encoding='utf-8')

from sqlalchemy import create_engine, text, inspect
import os
from dotenv import load_dotenv
import psycopg2

load_dotenv()

print("=" * 60)
print("CREATING ERROR TRACKING TABLES:")
print("=" * 60)

# Use direct psycopg2 connection for reliable DDL
conn = psycopg2.connect(
    host='localhost',
    port=5432,
    dbname='quantalgo_db',
    user='postgres',
    password='postgres'
)
conn.autocommit = True
cur = conn.cursor()

# Step 1: Drop existing objects
print("Step 1: Dropping existing objects...")
cur.execute("DROP TABLE IF EXISTS error_breadcrumbs CASCADE")
cur.execute("DROP TABLE IF EXISTS error_events CASCADE")
cur.execute("DROP TABLE IF EXISTS error_issues CASCADE")
print("OK - Dropped existing tables")

# Step 2: Create error_issues table
print("Step 2: Creating error_issues table...")
cur.execute("""
CREATE TABLE error_issues (
    id SERIAL PRIMARY KEY,
    fingerprint VARCHAR(32) UNIQUE NOT NULL,
    title VARCHAR(500) NOT NULL,
    culprit VARCHAR(200),
    level VARCHAR(20) DEFAULT 'error',
    exception_type VARCHAR(100),
    exception_value TEXT,
    filename VARCHAR(300),
    function VARCHAR(100),
    module VARCHAR(200),
    event_count INTEGER DEFAULT 1,
    user_count INTEGER DEFAULT 0,
    first_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_seen TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR(20) DEFAULT 'unresolved',
    resolved_at TIMESTAMP,
    source VARCHAR(20) DEFAULT 'backend',
    tags JSONB DEFAULT '{}'
)
""")
print("OK - Created error_issues")

cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_fingerprint ON error_issues(fingerprint)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_last_seen ON error_issues(last_seen)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_level ON error_issues(level)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_issues_status ON error_issues(status)")
print("OK - Created error_issues indexes")

# Step 3: Create error_events table
print("Step 3: Creating error_events table...")
cur.execute("""
CREATE TABLE error_events (
    id SERIAL PRIMARY KEY,
    event_id VARCHAR(36) UNIQUE NOT NULL,
    issue_id INTEGER REFERENCES error_issues(id),
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    level VARCHAR(20) DEFAULT 'error',
    message TEXT NOT NULL,
    exception_type VARCHAR(100),
    exception_value TEXT,
    stacktrace JSONB,
    breadcrumbs JSONB,
    tags JSONB DEFAULT '{}',
    extra JSONB DEFAULT '{}',
    request_method VARCHAR(10),
    request_url VARCHAR(500),
    request_data JSONB,
    user_id VARCHAR(100),
    user_data JSONB,
    trading_context JSONB,
    source VARCHAR(20) DEFAULT 'backend',
    filename VARCHAR(300),
    function VARCHAR(100),
    module VARCHAR(200),
    lineno INTEGER,
    environment VARCHAR(50),
    server_name VARCHAR(100)
)
""")
print("OK - Created error_events")

cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_event_id ON error_events(event_id)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_timestamp ON error_events(timestamp)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_level ON error_events(level)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_events_issue_id ON error_events(issue_id)")
print("OK - Created error_events indexes")

# Step 4: Create error_breadcrumbs table  
print("Step 4: Creating error_breadcrumbs table...")
cur.execute("""
CREATE TABLE error_breadcrumbs (
    id SERIAL PRIMARY KEY,
    event_id VARCHAR(36),
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    type VARCHAR(50),
    category VARCHAR(100),
    message TEXT,
    level VARCHAR(20),
    data JSONB
)
""")
print("OK - Created error_breadcrumbs")

cur.execute("CREATE INDEX IF NOT EXISTS ix_error_breadcrumbs_event_id ON error_breadcrumbs(event_id)")
cur.execute("CREATE INDEX IF NOT EXISTS ix_error_breadcrumbs_timestamp ON error_breadcrumbs(timestamp)")
print("OK - Created error_breadcrumbs indexes")

cur.close()
conn.close()

# Verify with fresh connection
print("\n" + "=" * 60)
print("Verifying...")
conn2 = psycopg2.connect(
    host='localhost',
    port=5432,
    dbname='quantalgo_db',
    user='postgres',
    password='postgres'
)
cur2 = conn2.cursor()
cur2.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename LIKE 'error%'")
tables = [r[0] for r in cur2.fetchall()]
print(f"Error tables: {tables}")

cur2.execute("SELECT indexname FROM pg_indexes WHERE indexname LIKE 'ix_error%'")
indexes = [r[0] for r in cur2.fetchall()]
print(f"Error indexes: {indexes}")
cur2.close()
conn2.close()

print("\nDone!")
cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename")
tables = cur.fetchall()
for t in tables:
    print(f"  ✓ {t[0]}")

print("\n" + "=" * 60)
print("CHECKING FOR CONFIG TABLE:")
print("=" * 60)
cur.execute("SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname='public' AND tablename='app_config')")
config_exists = cur.fetchone()[0]
if config_exists:
    print("  ✓ app_config table EXISTS")
    cur.execute("SELECT * FROM app_config ORDER BY id DESC LIMIT 5")
    configs = cur.fetchall()
    print(f"\n  Recent configs: {len(configs)} rows")
    for c in configs:
        print(f"    {c}")
else:
    print("  ✗ app_config table DOES NOT EXIST")
    print("\n  ⚠️  WARNING: Settings are NOT being saved to PostgreSQL!")
    print("  ⚠️  They are only in environment variables (lost on restart)")

cur.close()
conn.close()
