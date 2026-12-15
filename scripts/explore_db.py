"""
Database Explorer - PostgreSQL + QuestDB
Shows all tables and data in your databases
"""
import os
import sys
import requests

# Add backend to path for .env loading
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))

try:
    import psycopg2
    from psycopg2.extras import RealDictCursor
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False

def print_header(text):
    print()
    print("=" * 60)
    print(f"  {text}")
    print("=" * 60)

def main():
    host = os.getenv('DB_HOST', 'localhost')
    port = int(os.getenv('DB_PORT', '5432'))
    database = os.getenv('DB_NAME', 'quantalgo_db')
    user = os.getenv('DB_USER', 'postgres')
    password = os.getenv('DB_PASSWORD', 'postgres')

    print()
    print("=" * 60)
    print("  POSTGRESQL DATABASE EXPLORER")
    print("=" * 60)

    try:
        conn = psycopg2.connect(
            host=host, port=port, database=database, 
            user=user, password=password
        )
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        print(f"\nConnected to: {database} @ {host}:{port}")
        
        # Get all tables
        cur.execute('''
            SELECT table_name FROM information_schema.tables 
            WHERE table_schema = 'public' ORDER BY table_name
        ''')
        tables = [row['table_name'] for row in cur.fetchall()]
        
        print_header("TABLES IN DATABASE")
        if not tables:
            print("  (no tables found)")
        else:
            for t in tables:
                cur.execute(f'SELECT COUNT(*) as cnt FROM "{t}"')
                cnt = cur.fetchone()['cnt']
                print(f"  {t}: {cnt} rows")
        
        # Show each table structure and sample data
        for table in tables:
            print_header(f"TABLE: {table}")
            
            # Get columns
            cur.execute('''
                SELECT column_name, data_type 
                FROM information_schema.columns 
                WHERE table_name = %s ORDER BY ordinal_position
            ''', [table])
            columns = cur.fetchall()
            
            print("  Columns:")
            for col in columns:
                print(f"    - {col['column_name']}: {col['data_type']}")
            
            # Get sample data (last 5 rows)
            cur.execute(f'SELECT * FROM "{table}" ORDER BY 1 DESC LIMIT 5')
            rows = cur.fetchall()
            
            if rows:
                print("\n  Recent data (last 5 rows):")
                col_names = [c['column_name'] for c in columns][:4]  # First 4 columns
                print("  " + " | ".join(f"{c[:15]:<15}" for c in col_names))
                print("  " + "-" * 65)
                for row in rows:
                    values = [str(row.get(c, ''))[:15] for c in col_names]
                    print("  " + " | ".join(f"{v:<15}" for v in values))
            else:
                print("\n  (no data)")
        
        conn.close()
        print()
        print("=" * 60)
        
    except Exception as e:
        print(f"\nError: {e}")
        print("\nMake sure:")
        print("  1. PostgreSQL is running")
        print("  2. Database 'quantalgo_db' exists")
        print("  3. .env has correct DB credentials")


def explore_questdb():
    """Explore QuestDB tables"""
    questdb_host = os.getenv('QUESTDB_HOST', 'localhost')
    questdb_port = os.getenv('QUESTDB_HTTP_PORT', '9000')
    base_url = f"http://{questdb_host}:{questdb_port}"
    
    print()
    print("=" * 60)
    print("  QUESTDB DATABASE EXPLORER")
    print("=" * 60)
    
    try:
        # Get all tables
        response = requests.get(
            f"{base_url}/exec",
            params={"query": "SHOW TABLES"},
            timeout=5
        )
        
        if response.status_code != 200:
            print(f"\nError: QuestDB returned status {response.status_code}")
            return
        
        data = response.json()
        tables = [row[0] for row in data.get('dataset', [])]
        
        print(f"\nConnected to: QuestDB @ {base_url}")
        print(f"\nTip: Open {base_url} in browser for QuestDB Web Console")
        
        print_header("TABLES IN QUESTDB")
        if not tables:
            print("  (no tables found)")
        else:
            for t in tables:
                # Get row count
                resp = requests.get(
                    f"{base_url}/exec",
                    params={"query": f'SELECT COUNT(*) FROM "{t}"'},
                    timeout=5
                )
                cnt = 0
                if resp.status_code == 200:
                    cnt_data = resp.json()
                    if cnt_data.get('dataset'):
                        cnt = cnt_data['dataset'][0][0]
                print(f"  {t}: {cnt} rows")
        
        # Show sample data from each table
        for table in tables:
            print_header(f"QUESTDB TABLE: {table}")
            
            # Get columns
            resp = requests.get(
                f"{base_url}/exec",
                params={"query": f'SHOW COLUMNS FROM "{table}"'},
                timeout=5
            )
            if resp.status_code == 200:
                col_data = resp.json()
                columns = [row[0] for row in col_data.get('dataset', [])]
                col_types = {row[0]: row[1] for row in col_data.get('dataset', [])}
                
                print("  Columns:")
                for col in columns[:10]:  # First 10 columns
                    print(f"    - {col}: {col_types.get(col, 'unknown')}")
                if len(columns) > 10:
                    print(f"    ... and {len(columns) - 10} more")
            
            # Get sample data
            resp = requests.get(
                f"{base_url}/exec",
                params={"query": f'SELECT * FROM "{table}" LIMIT 5'},
                timeout=5
            )
            if resp.status_code == 200:
                sample = resp.json()
                rows = sample.get('dataset', [])
                cols = [c['name'] for c in sample.get('columns', [])][:4]
                
                if rows:
                    print("\n  Recent data (last 5 rows):")
                    print("  " + " | ".join(f"{c[:15]:<15}" for c in cols))
                    print("  " + "-" * 65)
                    for row in rows[:5]:
                        values = [str(v)[:15] if v else '' for v in row[:4]]
                        print("  " + " | ".join(f"{v:<15}" for v in values))
                else:
                    print("\n  (no data)")
        
        print()
        print("=" * 60)
        
    except requests.exceptions.ConnectionError:
        print(f"\nError: Cannot connect to QuestDB at {base_url}")
        print("Make sure QuestDB is running (docker-compose up -d)")
    except Exception as e:
        print(f"\nError: {e}")


if __name__ == '__main__':
    print("\n" + "=" * 60)
    print("  DATABASE EXPLORER - PostgreSQL + QuestDB")
    print("=" * 60)
    
    # PostgreSQL
    if PSYCOPG2_AVAILABLE:
        main()
    else:
        print("\nPostgreSQL: psycopg2 not installed (pip install psycopg2-binary)")
    
    # QuestDB
    explore_questdb()
    
    print("\nDone!")
