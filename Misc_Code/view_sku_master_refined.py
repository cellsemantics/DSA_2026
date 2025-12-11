"""
View Random Entries from SKU Master Refined Table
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
    """View 2 random entries from sku_master_refined."""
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
        
        # Query 2 random rows
        print("\nFetching 2 random entries from sku_master_refined...")
        query = "SELECT * FROM sku_master_refined ORDER BY RANDOM() LIMIT 2"
        df = pd.read_sql_query(query, conn)
        
        print(f"\n{'='*100}")
        print(f"SKU Master Refined - 2 Random Entries")
        print(f"{'='*100}\n")
        
        # Display each row with all columns
        for idx, (_, row) in enumerate(df.iterrows(), 1):
            print(f"\n{'='*100}")
            print(f"ENTRY {idx}")
            print(f"{'='*100}\n")
            
            for col in df.columns:
                value = row[col]
                if pd.isna(value):
                    value_str = "NULL"
                elif isinstance(value, float):
                    value_str = f"{value:,.2f}" if value != 0 else "0.00"
                elif isinstance(value, (int, pd.Int64Dtype)):
                    value_str = f"{value:,}" if value != 0 else "0"
                else:
                    value_str = str(value)
                
                print(f"{col:45s}: {value_str}")
        
        print(f"\n{'='*100}")
        print(f"Total columns: {len(df.columns)}")
        print(f"{'='*100}\n")
        
        conn.close()
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == '__main__':
    exit(main())


