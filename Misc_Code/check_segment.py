"""Check if segment has data."""
import psycopg2
import pandas as pd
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

# Simple query to check total revenue in 2025
query = """
    SELECT 
        COUNT(*) as total_rows,
        SUM(sales_aed) as total_revenue_2025,
        COUNT(DISTINCT item_code) as unique_items
    FROM furplan_sales
    WHERE c_srot = 'UAE'
      AND department = 'Bedroom'
      AND "group" = 'Bedroom Storage'
      AND sub_group = 'Nightstand'
      AND order_year = 2025
"""

df = pd.read_sql_query(query, conn)
print("Segment Data Check:")
print(df.to_string(index=False))

# Also check date range
query2 = """
    SELECT 
        MIN(order_date) as min_date,
        MAX(order_date) as max_date,
        COUNT(*) as total_rows
    FROM furplan_sales
    WHERE c_srot = 'UAE'
      AND department = 'Bedroom'
      AND "group" = 'Bedroom Storage'
      AND sub_group = 'Nightstand'
"""

df2 = pd.read_sql_query(query2, conn)
print("\nDate Range:")
print(df2.to_string(index=False))

conn.close()


