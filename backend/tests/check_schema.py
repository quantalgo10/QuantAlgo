import psycopg2
conn = psycopg2.connect(host='localhost', port=5432, dbname='quantalgo_db', user='postgres', password='postgres')
cur = conn.cursor()
cur.execute("""
    SELECT column_name, data_type, character_maximum_length 
    FROM information_schema.columns 
    WHERE table_name = 'trade' 
    ORDER BY ordinal_position
""")
print('Trade table schema:')
for row in cur.fetchall():
    col, dtype, maxlen = row
    print(f'  {col}: {dtype}' + (f'({maxlen})' if maxlen else ''))
conn.close()
