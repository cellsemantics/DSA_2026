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
cur = conn.cursor()

cur.execute("SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = 'sku_master_refined')")
exists = cur.fetchone()[0]
print(f'sku_master_refined table exists: {exists}')

if exists:
    cur.execute("SELECT COUNT(*) FROM sku_master_refined")
    count = cur.fetchone()[0]
    print(f'Rows in sku_master_refined: {count:,}')

conn.close()




