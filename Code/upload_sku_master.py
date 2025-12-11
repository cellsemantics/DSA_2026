"""
Upload SKU Master CSV to PostgreSQL

This script uploads SKU_master.csv to the sku_master table in PostgreSQL.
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

# Enum mappings
PCODE_MAPPING = {
    'A': 'New Arrivals - yet to Arrive',
    'N': 'New Lines - Just arrived in business',
    'C': 'Continued Lines - will be continued for longer period - called CORE LINES',
    'K': 'Key Lines - will be continued for longer period - called CORE LINES',
    'P': 'Promotional lines - will have lower margin as promotional drive - called CORE LINES',
    'E': 'E-commerce Lines - E commerce exclusive lines',
    'T': 'Transitional Lines - to be discontinued soon',
    'D': 'Discontinued Lines - will not be ordered again - will phase out soon'
}

PRODUCT_TARGET_MAPPING = {
    'High': 'Target price level of product (high-end)',
    'Mid': 'Target price level of product (mid-level)',
    'Entry': 'Target price level of product (entry-level)'
}

def main():
    """Main function to upload SKU master data."""
    print("=" * 80)
    print("SKU Master Data Upload")
    print("=" * 80)
    
    try:
        # Load config
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        if not conn_string:
            print("Error: SUPABASE_CONNECTION_STRING not found in config.env")
            return 1
        
        # Read CSV file
        data_path = Path(__file__).parent.parent / 'Data' / 'sku_master_new_24th_sept.csv'
        print(f"\nReading CSV file: {data_path}")
        
        if not data_path.exists():
            print(f"Error: File not found: {data_path}")
            return 1
        
        # Read CSV with type inference
        df = pd.read_csv(data_path, low_memory=False)
        print(f"✓ Loaded {len(df):,} rows, {len(df.columns)} columns")
        
        # Clean column names
        df.columns = df.columns.str.strip().str.lower().str.replace(' ', '_').str.replace('-', '_')
        print(f"Columns: {', '.join(df.columns[:10])}...")
        
        # Add description columns for enum codes (keep original codes)
        print("\nAdding enum description columns...")
        if 'pcode' in df.columns:
            df['pcode_description'] = df['pcode'].map(PCODE_MAPPING).fillna('')
            mapped_count = df['pcode_description'].ne('').sum()
            print(f"  Added pcode_description for {mapped_count:,} rows")
        
        # Find product_target_price_level column (might have different name)
        target_col = None
        for col in df.columns:
            if 'target' in col.lower() and 'price' in col.lower():
                target_col = col
                break
        
        if target_col:
            df[f'{target_col}_description'] = df[target_col].map(PRODUCT_TARGET_MAPPING).fillna('')
            mapped_count = df[f'{target_col}_description'].ne('').sum()
            print(f"  Added {target_col}_description for {mapped_count:,} rows")
        
        # Connect to database
        print("\nConnecting to database...")
        conn = psycopg2.connect(conn_string)
        cur = conn.cursor()
        
        # Drop existing table if exists
        print("\nDropping existing table if exists...")
        cur.execute("DROP TABLE IF EXISTS sku_master CASCADE")
        conn.commit()
        print("✓ Table dropped")
        
        # Determine column types (after enum mapping, so descriptions are considered)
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
            
            # Special handling for enum description columns - use TEXT for long descriptions
            if col.endswith('_description'):
                column_types[col] = 'TEXT'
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
            CREATE TABLE sku_master (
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
        insert_sql = f"INSERT INTO sku_master ({columns_str}) VALUES %s"
        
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
        cur.execute("SELECT COUNT(*) FROM sku_master")
        count = cur.fetchone()[0]
        print(f"✓ Verified: {count:,} rows in sku_master table")
        
        # Show sample
        cur.execute("SELECT * FROM sku_master LIMIT 3")
        sample = cur.fetchall()
        print(f"\nSample rows (first 3):")
        for idx, row in enumerate(sample, 1):
            print(f"  Row {idx}: {dict(zip(df.columns, row))}")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("✓ SKU Master upload completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == '__main__':
    exit(main())

