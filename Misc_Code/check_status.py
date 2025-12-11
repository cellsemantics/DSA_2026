"""Check upload status."""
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
try:
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    cur = conn.cursor()
    
    # Check if table exists
    cur.execute("""
        SELECT EXISTS (
            SELECT FROM information_schema.tables 
            WHERE table_name = 'furplan_sales'
        )
    """)
    table_exists = cur.fetchone()[0]
    
    if table_exists:
        cur.execute("SELECT COUNT(*) FROM furplan_sales")
        count = cur.fetchone()[0]
        
        # Check year distribution
        cur.execute("""
            SELECT order_year, COUNT(*) as rows
            FROM furplan_sales
            WHERE order_year IS NOT NULL
            GROUP BY order_year
            ORDER BY order_year
        """)
        year_dist = cur.fetchall()
        
        print(f"✓ Table 'furplan_sales' exists")
        print(f"✓ Total rows: {count:,}")
        print(f"\nYear distribution:")
        for year, rows in year_dist:
            print(f"  {year}: {rows:,} rows")
    else:
        print("⏳ Table 'furplan_sales' does not exist yet - upload may still be in progress")
    
    cur.close()
    conn.close()
    
except Exception as e:
    print(f"Error: {e}")
