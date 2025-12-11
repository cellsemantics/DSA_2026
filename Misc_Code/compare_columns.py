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

# Get columns from sku_master
df = pd.read_sql_query('SELECT * FROM sku_master LIMIT 1', conn)
actual_columns = set(df.columns)

# Expected columns from the old script
expected_columns = {
    'avg_cost_price_aed',  # This was expected but may not exist
    'avg_sales_aed',
    'pcode_description',
    'product_target_price_level_description',
    'qty_last_1m',
    'sales_last_1m',
    'qty_last_3m',
    'total_ordered_qty',
    'total_sales_aed',
    'stock_qty',
    'on_order_qty'
}

print("=" * 80)
print("COLUMN STRUCTURE COMPARISON")
print("=" * 80)
print("\nExpected columns (from old script):")
for col in sorted(expected_columns):
    exists = col in actual_columns
    status = "✓ EXISTS" if exists else "✗ MISSING"
    print(f"  {status}: {col}")

print("\n" + "=" * 80)
print("KEY FINDINGS:")
print("=" * 80)

# Check specific columns
checks = {
    'avg_cost_price_aed': 'avg_cost_price_aed',
    'avg_sales_aed': 'avg_sales_aed',
    'total_cost_aed': 'total_cost_aed',
    'total_ordered_qty': 'total_ordered_qty',
    'total_sales_aed': 'total_sales_aed',
    'total_margin_aed': 'total_margin_aed'
}

for name, col in checks.items():
    exists = col in actual_columns
    print(f"{name}: {'✓ EXISTS' if exists else '✗ MISSING'}")

print("\n" + "=" * 80)
print("CHANGES DETECTED:")
print("=" * 80)

if 'avg_cost_price_aed' not in actual_columns:
    print("✗ avg_cost_price_aed does NOT exist - needs to be calculated")
    if 'total_cost_aed' in actual_columns and 'total_ordered_qty' in actual_columns:
        print("  → Can calculate: total_cost_aed / total_ordered_qty")
else:
    print("✓ avg_cost_price_aed exists")

if 'total_cost_aed' in actual_columns:
    print("✓ total_cost_aed exists (NEW)")
if 'total_margin_aed' in actual_columns:
    print("✓ total_margin_aed exists (NEW)")

print("\n" + "=" * 80)
print("All columns in sku_master:")
print("=" * 80)
for i, col in enumerate(sorted(actual_columns), 1):
    print(f"{i:2d}. {col}")

conn.close()




