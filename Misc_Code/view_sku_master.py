"""
View SKU Master Table Data Head
"""
import pandas as pd
import psycopg2
from pathlib import Path

def load_config():
    """Load configuration from config.env file."""
    config = {}
    config_path = Path(__file__).parent / 'config.env'
    with open(config_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                config[key.strip()] = value.strip()
    return config

def main():
    """View SKU master table head."""
    try:
        # Load config
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        if not conn_string:
            print("Error: SUPABASE_CONNECTION_STRING not found in config.env")
            return 1
        
        # Connect to database
        print("Connecting to database...")
        conn = psycopg2.connect(conn_string)
        
        # Query SKU master table
        print("\nFetching SKU master table data...")
        query = "SELECT * FROM sku_master LIMIT 10"
        df = pd.read_sql_query(query, conn)
        
        print(f"\n{'='*80}")
        print(f"SKU Master Table - First 10 Rows (Total columns: {len(df.columns)})")
        print(f"{'='*80}\n")
        
        # Display with pandas options for better formatting
        pd.set_option('display.max_columns', None)
        pd.set_option('display.width', None)
        pd.set_option('display.max_colwidth', 50)
        pd.set_option('display.expand_frame_repr', False)
        
        print(df.to_string(index=False))
        
        # Show table info
        print(f"\n{'='*80}")
        print("Table Information:")
        print(f"{'='*80}")
        print(f"Total rows in table: {pd.read_sql_query('SELECT COUNT(*) as count FROM sku_master', conn)['count'].iloc[0]:,}")
        print(f"Columns ({len(df.columns)}):")
        for i, col in enumerate(df.columns, 1):
            print(f"  {i:2d}. {col}")
        
        conn.close()
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == '__main__':
    exit(main())


