"""Check indexes on furplan_sales table."""
import psycopg2
from pathlib import Path

# Load config
config = {}
config_path = Path(__file__).parent / 'config.env'
with open(config_path, 'r') as f:
    for line in f:
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            config[key.strip()] = value.strip()

conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
cur = conn.cursor()

# Check existing indexes
cur.execute("""
    SELECT 
        indexname,
        indexdef
    FROM pg_indexes
    WHERE tablename = 'furplan_sales'
    ORDER BY indexname
""")

indexes = cur.fetchall()
print("Existing indexes on furplan_sales:")
if indexes:
    for idx_name, idx_def in indexes:
        print(f"  {idx_name}: {idx_def}")
else:
    print("  No indexes found!")

cur.close()
conn.close()


