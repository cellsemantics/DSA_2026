"""Test database query"""
import psycopg2
import pandas as pd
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

def test_query():
    print("Testing database query...")
    
    try:
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        
        if not conn_string:
            print("ERROR: SUPABASE_CONNECTION_STRING not found")
            return
        
        print(f"Connecting to database...")
        conn = psycopg2.connect(conn_string)
        
        # Test simple query
        query = "SELECT COUNT(*) as total FROM furplan_sales"
        df = pd.read_sql(query, conn)
        print(f"\n✓ Query successful!")
        print(f"Total rows in furplan_sales: {df['total'].iloc[0]:,}")
        
        # Test with filters
        query2 = """
            SELECT 
                c_srot,
                COUNT(DISTINCT item_code) as unique_items,
                SUM(sales_aed) as total_revenue
            FROM furplan_sales
            WHERE order_date >= CURRENT_DATE - INTERVAL '30 days'
            GROUP BY c_srot
            ORDER BY total_revenue DESC
            LIMIT 5
        """
        df2 = pd.read_sql(query2, conn)
        print(f"\n✓ Filtered query successful!")
        print(f"\nTop 5 territories (last 30 days):")
        print(df2.to_string(index=False))
        
        conn.close()
        print("\n✓ Database connection test PASSED")
        
    except Exception as e:
        print(f"\n✗ ERROR: {e}")
        import traceback
        traceback.print_exc()

if __name__ == '__main__':
    test_query()

