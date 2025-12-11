"""Check table columns."""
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

# Connect and check
conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
cur = conn.cursor()

cur.execute("""
    SELECT column_name, data_type 
    FROM information_schema.columns 
    WHERE table_name = 'furplan_sales' 
    ORDER BY ordinal_position
""")
cols = cur.fetchall()
print("Columns in furplan_sales:")
for col_name, col_type in cols:
    print(f"  {col_name}: {col_type}")

# Sample a few rows
cur.execute("SELECT * FROM furplan_sales LIMIT 3")
rows = cur.fetchall()
print("\nSample rows:")
for i, row in enumerate(rows, 1):
    print(f"\nRow {i}:")
    for j, (col_name, _) in enumerate(cols):
        print(f"  {col_name}: {row[j]}")

cur.close()
conn.close()


