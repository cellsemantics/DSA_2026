"""
Upload FurPlan Sales data to PostgreSQL table.
"""
import pandas as pd
import psycopg2
from psycopg2.extras import execute_values
import os
from pathlib import Path

# Load config from config.env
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
    # Load config
    config = load_config()
    
    # Get connection string
    conn_string = config.get('SUPABASE_CONNECTION_STRING')
    if not conn_string:
        # Build from individual parameters
        conn_string = f"postgresql://{config.get('SUPABASE_USER')}:{config.get('SUPABASE_PASSWORD')}@{config.get('SUPABASE_HOST')}:{config.get('SUPABASE_PORT')}/{config.get('SUPABASE_DATABASE')}"
    
    # Read Excel file
    data_path = Path(__file__).parent.parent / 'Data' / 'FurPlan_Sales_2023_2024_2025_YTD_15092025.xlsx'
    print(f"Reading Excel file: {data_path}")
    
    # Read all sheets
    print("Reading all sheets from Excel file...")
    all_sheets = pd.read_excel(data_path, sheet_name=None)
    print(f"Found {len(all_sheets)} sheets: {list(all_sheets.keys())}")
    
    # Combine all sheets into one dataframe
    dfs = []
    for sheet_name, sheet_df in all_sheets.items():
        print(f"  Sheet '{sheet_name}': {len(sheet_df)} rows")
        dfs.append(sheet_df)
    
    df = pd.concat(dfs, ignore_index=True)
    print(f"\nCombined total: {len(df)} rows, {len(df.columns)} columns")
    print(f"Columns: {list(df.columns)}")
    
    # Clean column names for PostgreSQL (replace spaces, special chars)
    df.columns = [col.replace(' ', '_').replace('-', '_').replace('(', '').replace(')', '').replace('/', '_') for col in df.columns]
    df.columns = [col.lower() for col in df.columns]
    
    # Connect to PostgreSQL
    print("\nConnecting to PostgreSQL...")
    conn = psycopg2.connect(conn_string)
    cur = conn.cursor()
    
    # Create table
    table_name = 'furplan_sales'
    print(f"\nCreating table: {table_name}")
    
    # Drop table if exists
    cur.execute(f"DROP TABLE IF EXISTS {table_name}")
    
    # Create table with appropriate column types
    # Generate CREATE TABLE statement
    col_defs = []
    for col in df.columns:
        dtype = df[col].dtype
        if pd.api.types.is_integer_dtype(dtype):
            col_type = 'BIGINT'
        elif pd.api.types.is_float_dtype(dtype):
            col_type = 'DOUBLE PRECISION'
        elif pd.api.types.is_datetime64_any_dtype(dtype):
            col_type = 'TIMESTAMP'
        else:
            col_type = 'TEXT'
        col_defs.append(f'"{col}" {col_type}')
    
    create_table_sql = f"""
    CREATE TABLE {table_name} (
        {', '.join(col_defs)}
    )
    """
    
    cur.execute(create_table_sql)
    print(f"Table {table_name} created")
    
    # Insert data
    print(f"\nInserting {len(df)} rows...")
    
    # Convert DataFrame to list of tuples
    values = [tuple(row) for row in df.values]
    columns = ','.join([f'"{col}"' for col in df.columns])
    
    # Insert in batches using execute_values
    batch_size = 1000
    for i in range(0, len(values), batch_size):
        batch = values[i:i+batch_size]
        execute_values(cur, f'INSERT INTO {table_name} ({columns}) VALUES %s', batch)
        print(f"  Inserted {min(i+batch_size, len(values))}/{len(values)} rows")
    
    # Commit
    conn.commit()
    print("\nData uploaded successfully!")
    
    # Verify
    cur.execute(f"SELECT COUNT(*) FROM {table_name}")
    count = cur.fetchone()[0]
    print(f"Total rows in table: {count}")
    
    cur.close()
    conn.close()

if __name__ == '__main__':
    main()

