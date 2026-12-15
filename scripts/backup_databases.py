"""
Database Backup Script - PostgreSQL + QuestDB + Redis
Creates dumps for safety backup
"""
import os
import sys
import subprocess
import requests
import gzip
import shutil
from datetime import datetime
from pathlib import Path

# Backup directory
BACKUP_DIR = Path(r"D:\QuantAlgo_CrudeOil-FastUvi\backups\database")

# PostgreSQL settings
PG_HOST = os.getenv('DB_HOST', 'localhost')
PG_PORT = os.getenv('DB_PORT', '5432')
PG_DATABASE = os.getenv('DB_NAME', 'quantalgo_db')
PG_USER = os.getenv('DB_USER', 'postgres')
PG_PASSWORD = os.getenv('DB_PASSWORD', 'postgres')

# QuestDB settings
QUESTDB_HOST = os.getenv('QUESTDB_HOST', 'localhost')
QUESTDB_PORT = os.getenv('QUESTDB_HTTP_PORT', '9000')

# Redis settings
REDIS_HOST = os.getenv('REDIS_HOST', 'localhost')
REDIS_PORT = os.getenv('REDIS_PORT', '6379')


def print_header(text):
    print()
    print("=" * 60)
    print(f"  {text}")
    print("=" * 60)


def find_pg_dump():
    """Find pg_dump - check Docker first, then local"""
    # Check if PostgreSQL container is running
    try:
        result = subprocess.run(
            ['docker', 'ps', '--filter', 'name=postgres', '--format', '{{.Names}}'],
            capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.strip():
            container = result.stdout.strip().split('\n')[0]
            return ('docker', container)
    except FileNotFoundError:
        pass
    
    # Check if in PATH
    try:
        result = subprocess.run(['pg_dump', '--version'], capture_output=True, text=True)
        if result.returncode == 0:
            return ('local', 'pg_dump')
    except FileNotFoundError:
        pass
    
    # Common PostgreSQL installation paths on Windows
    pg_paths = [
        r"C:\Program Files\PostgreSQL\16\bin\pg_dump.exe",
        r"C:\Program Files\PostgreSQL\15\bin\pg_dump.exe",
        r"C:\Program Files\PostgreSQL\14\bin\pg_dump.exe",
    ]
    
    for path in pg_paths:
        if os.path.exists(path):
            return ('local', path)
    
    return None


def backup_postgresql_python(timestamp):
    """Backup PostgreSQL tables as CSV using Python (fallback)"""
    try:
        import psycopg2
    except ImportError:
        print("Error: psycopg2 not installed")
        return False
    
    try:
        conn = psycopg2.connect(
            host=PG_HOST, port=PG_PORT, database=PG_DATABASE,
            user=PG_USER, password=PG_PASSWORD
        )
        cur = conn.cursor()
        
        # Get all tables
        cur.execute("""
            SELECT table_name FROM information_schema.tables 
            WHERE table_schema = 'public'
        """)
        tables = [row[0] for row in cur.fetchall()]
        
        print(f"Found {len(tables)} tables")
        
        for table in tables:
            try:
                cur.execute(f'SELECT COUNT(*) FROM "{table}"')
                count = cur.fetchone()[0]
                
                if count == 0:
                    print(f"  {table}: (empty, skipping)")
                    continue
                
                print(f"  {table}: {count} rows...", end=" ")
                
                backup_file = BACKUP_DIR / f"postgresql_{table}_{timestamp}.csv.gz"
                
                with gzip.open(backup_file, 'wt', encoding='utf-8') as f:
                    cur.copy_expert(f'COPY "{table}" TO STDOUT WITH CSV HEADER', f)
                
                size_mb = backup_file.stat().st_size / (1024 * 1024)
                print(f"OK ({size_mb:.2f} MB)")
                
            except Exception as e:
                print(f"Error: {e}")
        
        conn.close()
        return True
        
    except Exception as e:
        print(f"Error: {e}")
        return False


def backup_postgresql():
    """Backup PostgreSQL - tries Docker pg_dump, local pg_dump, then Python fallback"""
    print_header("POSTGRESQL BACKUP")
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    backup_file = BACKUP_DIR / f"postgresql_{timestamp}.sql.gz"
    
    pg_info = find_pg_dump()
    
    if pg_info:
        mode, target = pg_info
        
        if mode == 'docker':
            # Use pg_dump inside Docker container
            print(f"Using Docker container: {target}")
            print(f"Dumping {PG_DATABASE}...")
            
            try:
                dump_cmd = [
                    'docker', 'exec', target,
                    'pg_dump',
                    '-U', PG_USER,
                    '-d', PG_DATABASE,
                    '--no-owner',
                    '--no-acl'
                ]
                
                env = os.environ.copy()
                env['PGPASSWORD'] = PG_PASSWORD
                
                process = subprocess.Popen(dump_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                stdout, stderr = process.communicate()
                
                if process.returncode == 0:
                    with gzip.open(backup_file, 'wb') as f:
                        f.write(stdout)
                    
                    size_mb = backup_file.stat().st_size / (1024 * 1024)
                    print(f"OK: {backup_file.name} ({size_mb:.2f} MB)")
                    return True
                else:
                    print(f"Docker pg_dump failed: {stderr.decode()}")
            except Exception as e:
                print(f"Docker error: {e}")
        
        elif mode == 'local':
            # Use local pg_dump
            print(f"Using local: {target}")
            print(f"Dumping {PG_DATABASE}...")
            
            try:
                dump_cmd = [
                    target,
                    '-h', PG_HOST,
                    '-p', PG_PORT,
                    '-U', PG_USER,
                    '-d', PG_DATABASE,
                    '--no-owner',
                    '--no-acl'
                ]
                
                env = os.environ.copy()
                env['PGPASSWORD'] = PG_PASSWORD
                
                process = subprocess.Popen(dump_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)
                stdout, stderr = process.communicate()
                
                if process.returncode == 0:
                    with gzip.open(backup_file, 'wb') as f:
                        f.write(stdout)
                    
                    size_mb = backup_file.stat().st_size / (1024 * 1024)
                    print(f"OK: {backup_file.name} ({size_mb:.2f} MB)")
                    return True
                else:
                    print(f"pg_dump failed: {stderr.decode()}")
            except Exception as e:
                print(f"pg_dump error: {e}")
    
    # Fallback: Python-based CSV export
    print("Using Python CSV export fallback...")
    return backup_postgresql_python(timestamp)


def backup_questdb():
    """Backup QuestDB tables via HTTP API"""
    print_header("QUESTDB BACKUP")
    
    base_url = f"http://{QUESTDB_HOST}:{QUESTDB_PORT}"
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    try:
        # Get all tables
        response = requests.get(f"{base_url}/exec", params={"query": "SHOW TABLES"}, timeout=10)
        if response.status_code != 200:
            print(f"Error: QuestDB returned {response.status_code}")
            return False
        
        tables = [row[0] for row in response.json().get('dataset', [])]
        print(f"Found {len(tables)} tables: {', '.join(tables)}")
        
        if not tables:
            print("No tables to backup")
            return True
        
        # Export each table as CSV
        for table in tables:
            try:
                # Get row count
                count_resp = requests.get(f"{base_url}/exec", params={"query": f'SELECT COUNT(*) FROM "{table}"'}, timeout=10)
                row_count = 0
                if count_resp.status_code == 200:
                    data = count_resp.json()
                    if data.get('dataset'):
                        row_count = data['dataset'][0][0]
                
                if row_count == 0:
                    print(f"  {table}: (empty, skipping)")
                    continue
                
                print(f"  {table}: {row_count} rows...", end=" ")
                
                # Export via CSV endpoint
                csv_url = f"{base_url}/exp"
                csv_resp = requests.get(csv_url, params={"query": f'SELECT * FROM "{table}"'}, timeout=300, stream=True)
                
                if csv_resp.status_code == 200:
                    backup_file = BACKUP_DIR / f"questdb_{table}_{timestamp}.csv.gz"
                    with gzip.open(backup_file, 'wb') as f:
                        for chunk in csv_resp.iter_content(chunk_size=8192):
                            f.write(chunk)
                    
                    size_mb = backup_file.stat().st_size / (1024 * 1024)
                    print(f"OK ({size_mb:.2f} MB)")
                else:
                    print(f"Failed ({csv_resp.status_code})")
                    
            except Exception as e:
                print(f"Error: {e}")
        
        return True
        
    except requests.exceptions.ConnectionError:
        print(f"Error: Cannot connect to QuestDB at {base_url}")
        print("Make sure QuestDB is running")
        return False
    except Exception as e:
        print(f"Error: {e}")
        return False


def find_redis_container():
    """Find Redis Docker container"""
    try:
        result = subprocess.run(
            ['docker', 'ps', '--filter', 'name=redis', '--format', '{{.Names}}'],
            capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip().split('\n')[0]
    except FileNotFoundError:
        pass
    return None


def backup_redis():
    """Backup Redis using BGSAVE via Docker"""
    print_header("REDIS BACKUP")
    
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    
    # Find Redis container
    container = find_redis_container()
    if not container:
        print("Redis container not found, trying Python fallback...")
        return backup_redis_python(timestamp)
    
    print(f"Using Docker container: {container}")
    
    try:
        # Trigger BGSAVE
        print("Triggering BGSAVE...")
        result = subprocess.run(
            ['docker', 'exec', container, 'redis-cli', 'BGSAVE'],
            capture_output=True, text=True
        )
        
        if result.returncode != 0:
            print(f"BGSAVE failed: {result.stderr}")
            return backup_redis_python(timestamp)
        
        # Wait for save to complete
        import time
        time.sleep(2)
        
        # Copy dump.rdb from container
        backup_file = BACKUP_DIR / f"redis_{timestamp}.rdb.gz"
        temp_file = BACKUP_DIR / f"redis_{timestamp}.rdb"
        
        result = subprocess.run(
            ['docker', 'cp', f'{container}:/data/dump.rdb', str(temp_file)],
            capture_output=True, text=True
        )
        
        if result.returncode == 0 and temp_file.exists():
            # Compress
            with open(temp_file, 'rb') as f_in:
                with gzip.open(backup_file, 'wb') as f_out:
                    shutil.copyfileobj(f_in, f_out)
            temp_file.unlink()
            
            size_mb = backup_file.stat().st_size / (1024 * 1024)
            print(f"OK: {backup_file.name} ({size_mb:.2f} MB)")
            return True
        else:
            print(f"Failed to copy dump.rdb: {result.stderr}")
            return backup_redis_python(timestamp)
            
    except Exception as e:
        print(f"Error: {e}")
        return backup_redis_python(timestamp)


def backup_redis_python(timestamp):
    """Backup Redis keys using Python (fallback)"""
    try:
        import redis
        import json
    except ImportError:
        print("Error: redis package not installed")
        return False
    
    try:
        r = redis.Redis(host=REDIS_HOST, port=int(REDIS_PORT), decode_responses=True)
        r.ping()
        
        # Get all keys
        keys = r.keys('*')
        print(f"Found {len(keys)} keys")
        
        if not keys:
            print("No data to backup")
            return True
        
        # Export keys to JSON
        backup_file = BACKUP_DIR / f"redis_{timestamp}.json.gz"
        data = {}
        
        for key in keys:
            try:
                key_type = r.type(key)
                if key_type == 'string':
                    data[key] = {'type': 'string', 'value': r.get(key)}
                elif key_type == 'list':
                    data[key] = {'type': 'list', 'value': r.lrange(key, 0, -1)}
                elif key_type == 'set':
                    data[key] = {'type': 'set', 'value': list(r.smembers(key))}
                elif key_type == 'hash':
                    data[key] = {'type': 'hash', 'value': r.hgetall(key)}
                elif key_type == 'zset':
                    data[key] = {'type': 'zset', 'value': r.zrange(key, 0, -1, withscores=True)}
            except Exception:
                pass
        
        with gzip.open(backup_file, 'wt', encoding='utf-8') as f:
            json.dump(data, f)
        
        size_mb = backup_file.stat().st_size / (1024 * 1024)
        print(f"OK: {backup_file.name} ({size_mb:.2f} MB) - {len(data)} keys")
        return True
        
    except Exception as e:
        print(f"Error: {e}")
        return False


def cleanup_old_backups(keep_days=7):
    """Remove backups older than keep_days"""
    print_header("CLEANUP OLD BACKUPS")
    
    if not BACKUP_DIR.exists():
        return
    
    cutoff = datetime.now().timestamp() - (keep_days * 24 * 60 * 60)
    removed = 0
    
    for f in BACKUP_DIR.glob("*.gz"):
        if f.stat().st_mtime < cutoff:
            f.unlink()
            removed += 1
            print(f"  Removed: {f.name}")
    
    if removed == 0:
        print(f"  No backups older than {keep_days} days")
    else:
        print(f"  Removed {removed} old backups")


def main():
    print()
    print("=" * 60)
    print("  DATABASE BACKUP - PostgreSQL + QuestDB + Redis")
    print("=" * 60)
    print(f"  Backup directory: {BACKUP_DIR}")
    
    # Create backup directory
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    
    # Backup PostgreSQL
    pg_ok = backup_postgresql()
    
    # Backup QuestDB
    quest_ok = backup_questdb()
    
    # Backup Redis
    redis_ok = backup_redis()
    
    # Cleanup old backups
    cleanup_old_backups(keep_days=7)
    
    # Summary
    print_header("SUMMARY")
    print(f"  PostgreSQL: {'OK' if pg_ok else 'FAILED'}")
    print(f"  QuestDB:    {'OK' if quest_ok else 'FAILED'}")
    print(f"  Redis:      {'OK' if redis_ok else 'FAILED'}")
    print(f"  Location:   {BACKUP_DIR}")
    print()


if __name__ == '__main__':
    main()
