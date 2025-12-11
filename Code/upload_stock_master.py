"""
Upload Stock Master CSV to PostgreSQL

This script uploads Furniture Stock Master CSV to the stock_master table in PostgreSQL.
It drops and recreates the table to ensure fresh data.
"""
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
from pathlib import Path
import time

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
    """Main function to upload Stock Master data."""
    print("=" * 80)
    print("Stock Master Data Upload")
    print("=" * 80)
    
    try:
        # Load config
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        if not conn_string:
            print("Error: SUPABASE_CONNECTION_STRING not found in config.env")
            return 1
        
        # Read CSV file - try the main file first, fallback to sample
        data_path = Path(__file__).parent.parent / 'Data' / 'Furniture Stock Master Jan - Oct 2025(01-SEP-2025).csv'
        if not data_path.exists():
            # Try sample file as fallback
            data_path = Path(__file__).parent.parent / 'Data' / 'Furniture_Stock_Master_Sample_200.csv'
            print(f"Main file not found, using sample file: {data_path}")
        
        print(f"\nReading CSV file: {data_path}")
        
        if not data_path.exists():
            print(f"Error: File not found: {data_path}")
            return 1
        
        # Read CSV with type inference
        print("Loading CSV file (this may take a moment for large files)...")
        df = pd.read_csv(data_path, low_memory=False)
        print(f"✓ Loaded {len(df):,} rows, {len(df.columns)} columns")
        
        # Clean column names for PostgreSQL
        df.columns = df.columns.str.strip().str.lower().str.replace(' ', '_').str.replace('-', '_').str.replace('/', '_')
        print(f"Columns: {', '.join(df.columns[:10])}...")
        
        # Connect to database
        print("\nConnecting to database...")
        conn = psycopg2.connect(conn_string)
        cur = conn.cursor()
        
        # Drop existing table if exists
        print("\nDropping existing table if exists...")
        cur.execute("DROP TABLE IF EXISTS stock_master CASCADE")
        conn.commit()
        print("✓ Table dropped")
        
        # Determine column types
        print("\nAnalyzing data types...")
        column_types = {}
        
        for col in df.columns:
            col_data = df[col].dropna()
            
            if len(col_data) == 0:
                column_types[col] = 'TEXT'
                continue
            
            # Check for date columns
            if 'date' in col.lower():
                column_types[col] = 'TIMESTAMP'
                continue
            
            # Check for numeric columns
            if col_data.dtype in ['int64', 'Int64']:
                # Check if values are within bigint range
                if col_data.max() <= 9223372036854775807 and col_data.min() >= -9223372036854775808:
                    column_types[col] = 'BIGINT'
                else:
                    column_types[col] = 'NUMERIC'
            elif col_data.dtype in ['float64', 'Float64']:
                column_types[col] = 'DOUBLE PRECISION'
            else:
                # String/object type
                max_length = col_data.astype(str).str.len().max()
                if max_length > 255:
                    column_types[col] = 'TEXT'
                else:
                    column_types[col] = f'VARCHAR({min(max_length * 2, 1000)})'
        
        # Create table
        print("\nCreating table...")
        create_columns = [f'"{col}" {column_types[col]}' for col in df.columns]
        create_sql = f"""
            CREATE TABLE stock_master (
                {', '.join(create_columns)}
            )
        """
        cur.execute(create_sql)
        conn.commit()
        print("✓ Table created")
        
        # Prepare data for insertion
        print("\nPreparing data for insertion...")
        
        # Convert DataFrame to list of tuples, handling pd.NA
        data_tuples = []
        for _, row in df.iterrows():
            tuple_row = []
            for val in row:
                if pd.isna(val):
                    tuple_row.append(None)
                elif isinstance(val, (int, float)) and pd.isna(val):
                    tuple_row.append(None)
                else:
                    tuple_row.append(val)
            data_tuples.append(tuple(tuple_row))
        
        # Insert data in batches
        print(f"Inserting {len(data_tuples):,} rows...")
        batch_size = 1000
        total_batches = (len(data_tuples) + batch_size - 1) // batch_size
        
        columns_str = ', '.join([f'"{col}"' for col in df.columns])
        placeholders = ', '.join(['%s'] * len(df.columns))
        insert_sql = f"INSERT INTO stock_master ({columns_str}) VALUES %s"
        
        start_time = time.time()
        for i in range(0, len(data_tuples), batch_size):
            batch = data_tuples[i:i+batch_size]
            execute_values(cur, insert_sql, batch)
            batch_num = (i // batch_size) + 1
            if batch_num % 10 == 0 or batch_num == total_batches:
                print(f"  Inserted batch {batch_num}/{total_batches} ({len(batch)} rows)")
        
        conn.commit()
        elapsed = time.time() - start_time
        print(f"✓ Inserted {len(data_tuples):,} rows in {elapsed:.2f} seconds")
        
        # Verify
        print("\nVerifying upload...")
        cur.execute("SELECT COUNT(*) FROM stock_master")
        count = cur.fetchone()[0]
        print(f"✓ Verified: {count:,} rows in stock_master table")
        
        # Show sample
        cur.execute("SELECT * FROM stock_master LIMIT 3")
        sample = cur.fetchall()
        print(f"\nSample rows (first 3):")
        for idx, row in enumerate(sample, 1):
            print(f"  Row {idx}: {dict(zip(df.columns, row))}")
        
        # Show column summary
        print(f"\nTable columns ({len(df.columns)} total):")
        for col in df.columns:
            print(f"  - {col}")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("✓ Stock Master upload completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == '__main__':
    exit(main())

