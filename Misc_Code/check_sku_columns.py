import pandas as pd
import psycopg2
from pathlib import Path

def load_config():
    config = {}
    config_path = Path(__file__).parent / 'config.env'
    with open(config_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                config[key.strip()] = value.strip()
    return config

config = load_config()
conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])

# Get column names
df = pd.read_sql_query('SELECT * FROM sku_master LIMIT 1', conn)
print('Columns in sku_master:')
for i, col in enumerate(df.columns, 1):
    print(f'{i:2d}. {col}')

print(f'\nTotal columns: {len(df.columns)}')

conn.close()




