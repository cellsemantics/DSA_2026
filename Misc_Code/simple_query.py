"""Simple SQL query to check segment revenue."""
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

# Simple query
query = """
    SELECT SUM(sales_aed) as total_revenue_2025
    FROM furplan_sales
    WHERE c_srot = 'UAE'
      AND department = 'Bedroom'
      AND "group" = 'Bedroom Storage'
      AND sub_group = 'Nightstand'
      AND order_year = 2025
"""

cur.execute(query)
result = cur.fetchone()

if result:
    revenue = result[0]
    if revenue:
        print(f"Total Revenue 2025: {revenue:,.2f} AED")
    else:
        print("No revenue found (NULL or 0)")
else:
    print("No data found")

cur.close()
conn.close()

