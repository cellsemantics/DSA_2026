"""Get sample values for testing."""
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

# Get sample values
query = """
    SELECT DISTINCT c_srot, department, "group", sub_group
    FROM furplan_sales
    WHERE c_srot IS NOT NULL
      AND department IS NOT NULL
      AND "group" IS NOT NULL
      AND sub_group IS NOT NULL
    LIMIT 5
"""

df = pd.read_sql_query(query, conn)
print("Sample values for testing:")
print(df.to_string(index=False))

conn.close()


