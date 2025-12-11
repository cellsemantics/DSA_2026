"""
Create SKU Master Refined Table

This script creates a cleaned and refined version of the SKU master table
with specific columns mapped from the current sku_master table.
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
    """Main function to create refined SKU master table."""
    print("=" * 80)
    print("SKU Master Refined Table Creation")
    print("=" * 80)
    
    try:
        # Load config
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        if not conn_string:
            print("Error: SUPABASE_CONNECTION_STRING not found in config.env")
            return 1
        
        # Connect to database
        print("\nConnecting to database...")
        conn = psycopg2.connect(conn_string)
        cur = conn.cursor()
        
        # Query data from existing sku_master table
        print("\n[1/8] Querying data from sku_master table...")
        query = """
            SELECT 
                csrot,
                department,
                group_value,
                sub_group,
                item_code,
                item_description,
                avg_sales_aed,
                total_cost_aed,
                total_ordered_qty,
                total_sales_aed,
                total_margin_aed,
                pcode_description,
                product_target_price_level_description,
                qty_last_1m,
                sales_last_1m,
                qty_last_3m,
                stock_qty,
                on_order_qty,
                lead_time_days
            FROM sku_master
            ORDER BY item_code
        """
        
        print("  → Executing query...")
        df = pd.read_sql_query(query, conn)
        print(f"✓ [1/8] Loaded {len(df):,} rows from sku_master")
        
        # Note: Duplicate item_codes are expected (same item in different regions)
        duplicate_count = df['item_code'].duplicated().sum()
        if duplicate_count > 0:
            print(f"  Note: Found {duplicate_count:,} duplicate item_code values (expected - same items in different regions)")
        
        # Calculate average cost price (total_cost_aed / total_ordered_qty)
        print("\n[2/8] Calculating average cost price...")
        df['avg_cost_price_aed'] = 0.0
        mask = df['total_ordered_qty'] > 0
        if mask.any():
            print(f"  → Processing {mask.sum():,} rows with orders...")
            df.loc[mask, 'avg_cost_price_aed'] = (
                df.loc[mask, 'total_cost_aed'].fillna(0) / 
                df.loc[mask, 'total_ordered_qty'].fillna(1)
            )
        print(f"✓ [2/8] Calculated avg_cost_price_aed for {mask.sum():,} rows with orders")
        
        # Calculate average margin percentage ((avg_sales_aed - avg_cost_price_aed) / avg_sales_aed * 100)
        print("\n[3/8] Calculating average margin percentage...")
        df['avg_margin'] = 0.0
        mask = df['avg_sales_aed'] > 0
        if mask.any():
            df.loc[mask, 'avg_margin'] = (
                (df.loc[mask, 'avg_sales_aed'].fillna(0) - df.loc[mask, 'avg_cost_price_aed'].fillna(0)) /
                df.loc[mask, 'avg_sales_aed'].fillna(1) * 100
            )
        print(f"✓ [3/8] Calculated avg_margin percentage for {mask.sum():,} rows with sales")
        
        # Rename columns to match refined table structure
        print("\n[4/8] Preparing refined table columns...")
        refined_df = pd.DataFrame()
        
        # Segment variables (separate columns)
        refined_df['csrot'] = df['csrot']
        refined_df['department'] = df['department']
        refined_df['group_value'] = df['group_value']
        refined_df['sub_group'] = df['sub_group']
        
        # Product ID
        refined_df['item_code'] = df['item_code']
        
        # Product Description
        refined_df['item_description'] = df['item_description']
        
        # Avg. Cost price
        refined_df['avg_cost_price_aed'] = df['avg_cost_price_aed']
        
        # Avg. Sales Price
        refined_df['avg_sales_aed'] = df['avg_sales_aed']
        
        # Avg. margin percentage (calculated)
        refined_df['avg_margin'] = df['avg_margin']
        
        # P code description
        refined_df['pcode_description'] = df['pcode_description']
        
        # Target price description
        refined_df['product_target_price_level_description'] = df['product_target_price_level_description']
        
        # Last 1 month QTY
        refined_df['qty_last_1m'] = df['qty_last_1m']
        
        # Last 1 month revenue
        refined_df['sales_last_1m'] = df['sales_last_1m']
        
        # Last 3 months QTY
        refined_df['qty_last_3m'] = df['qty_last_3m']
        
        # Life time Qty
        refined_df['lifetime_qty'] = df['total_ordered_qty']
        
        # Life time revenue
        refined_df['lifetime_revenue'] = df['total_sales_aed']
        
        # In stock
        refined_df['stock_qty'] = df['stock_qty']
        
        # In transit
        refined_df['on_order_qty'] = df['on_order_qty']
        
        # Lead time (in days)
        refined_df['lead_time_days'] = df['lead_time_days']
        
        print(f"✓ [4/8] Prepared {len(refined_df.columns)} columns")
        
        # Drop existing table if exists
        print("\n[5/8] Dropping existing sku_master_refined table if exists...")
        cur.execute("DROP TABLE IF EXISTS sku_master_refined CASCADE")
        conn.commit()
        print("✓ [5/8] Table dropped")
        
        # Determine column types - optimized
        print("\n[6/8] Analyzing data types...")
        column_types = {}
        
        # Pre-define types for known columns (faster than analyzing each)
        known_types = {
            'csrot': 'VARCHAR(50)',
            'department': 'VARCHAR(100)',
            'group_value': 'VARCHAR(200)',
            'sub_group': 'VARCHAR(200)',
            'item_code': 'VARCHAR(50)',
            'item_description': 'TEXT',
            'pcode_description': 'TEXT',
            'product_target_price_level_description': 'TEXT',
            'avg_cost_price_aed': 'DOUBLE PRECISION',
            'avg_sales_aed': 'DOUBLE PRECISION',
            'avg_margin': 'DOUBLE PRECISION',
            'qty_last_1m': 'BIGINT',
            'sales_last_1m': 'DOUBLE PRECISION',
            'qty_last_3m': 'BIGINT',
            'lifetime_qty': 'BIGINT',
            'lifetime_revenue': 'DOUBLE PRECISION',
            'stock_qty': 'DOUBLE PRECISION',
            'on_order_qty': 'DOUBLE PRECISION',
            'lead_time_days': 'DOUBLE PRECISION'
        }
        
        for col in refined_df.columns:
            if col in known_types:
                column_types[col] = known_types[col]
            else:
                # Fallback for unknown columns
                col_data = refined_df[col].dropna()
                if len(col_data) == 0:
                    column_types[col] = 'TEXT'
                elif col_data.dtype in ['int64', 'Int64']:
                    column_types[col] = 'BIGINT'
                elif col_data.dtype in ['float64', 'Float64']:
                    column_types[col] = 'DOUBLE PRECISION'
                else:
                    column_types[col] = 'TEXT'
        
        # Create table
        print("\n[7/8] Creating sku_master_refined table...")
        create_columns = [f'"{col}" {column_types[col]}' for col in refined_df.columns]
        create_sql = f"""
            CREATE TABLE sku_master_refined (
                {', '.join(create_columns)}
            )
        """
        cur.execute(create_sql)
        conn.commit()
        print("✓ [7/8] Table created")
        
        # Add composite primary key on (item_code, csrot) since same item can exist in different regions
        print("  → Adding composite primary key constraint...")
        try:
            cur.execute("ALTER TABLE sku_master_refined ADD PRIMARY KEY (item_code, csrot)")
            conn.commit()
            print("  ✓ Composite primary key added on (item_code, csrot)")
        except Exception as e:
            print(f"  Note: Could not add composite primary key: {e}")
            # Try adding index instead
            try:
                cur.execute("CREATE INDEX IF NOT EXISTS idx_sku_master_refined_item_code_csrot ON sku_master_refined(item_code, csrot)")
                conn.commit()
                print("  ✓ Index added on (item_code, csrot)")
            except Exception as e2:
                print(f"  Could not add index: {e2}")
        
        # Prepare data for insertion
        print("\n[8/8] Preparing data for insertion...")
        print("  → Converting DataFrame to tuples...")
        
        # Convert DataFrame to list of tuples - MUCH faster than iterrows()
        # Replace NaN with None for database insertion
        refined_df_clean = refined_df.where(pd.notna(refined_df), None)
        
        # Convert to list of tuples - this is much faster than iterrows()
        data_tuples = [tuple(row) for row in refined_df_clean.values]
        print(f"  → Prepared {len(data_tuples):,} rows for insertion")
        
        # Insert data in batches
        print(f"  → Inserting {len(data_tuples):,} rows in batches...")
        batch_size = 1000
        total_batches = (len(data_tuples) + batch_size - 1) // batch_size
        
        columns_str = ', '.join([f'"{col}"' for col in refined_df.columns])
        placeholders = ', '.join(['%s'] * len(refined_df.columns))
        insert_sql = f"INSERT INTO sku_master_refined ({columns_str}) VALUES %s"
        
        start_time = time.time()
        for i in range(0, len(data_tuples), batch_size):
            batch = data_tuples[i:i+batch_size]
            execute_values(cur, insert_sql, batch)
            batch_num = (i // batch_size) + 1
            if batch_num % 5 == 0 or batch_num == total_batches:
                elapsed_so_far = time.time() - start_time
                print(f"    → Batch {batch_num}/{total_batches} ({len(batch)} rows) - {elapsed_so_far:.1f}s elapsed")
        
        conn.commit()
        elapsed = time.time() - start_time
        print(f"✓ [8/8] Inserted {len(data_tuples):,} rows in {elapsed:.2f} seconds")
        
        # Verify
        print("\nVerifying upload...")
        cur.execute("SELECT COUNT(*) FROM sku_master_refined")
        count = cur.fetchone()[0]
        print(f"✓ Verified: {count:,} rows in sku_master_refined table")
        
        if count == len(data_tuples):
            print("✓ All rows successfully inserted!")
        else:
            print(f"⚠ Warning: Expected {len(data_tuples):,} rows but found {count:,}")
        
        # Show column mapping summary
        print("\n" + "=" * 80)
        print("Column Mapping Summary:")
        print("=" * 80)
        print("Segment Variables (separate columns):")
        print("  - csrot")
        print("  - department")
        print("  - group_value")
        print("  - sub_group")
        print("\nProduct Information:")
        print("  - item_code (Product ID)")
        print("  - item_description (Product Desc.)")
        print("\nPricing & Margin:")
        print("  - avg_cost_price_aed (Avg. Cost price)")
        print("  - avg_sales_aed (Avg. Sales Price)")
        print("  - avg_margin (Avg. margin percentage - calculated)")
        print("\nProduct Classifications:")
        print("  - pcode_description (P code description)")
        print("  - product_target_price_level_description (Target price description)")
        print("\nSales Metrics:")
        print("  - qty_last_1m (Last 1 month QTY)")
        print("  - sales_last_1m (Last 1 month revenue)")
        print("  - qty_last_3m (Last 3 months QTY)")
        print("  - lifetime_qty (Life time Qty)")
        print("  - lifetime_revenue (Life time revenue)")
        print("\nInventory:")
        print("  - stock_qty (In stock)")
        print("  - on_order_qty (In transit)")
        print("  - lead_time_days (Lead time in days)")
        print("=" * 80)
        
        # Show sample
        print("\nSample rows (first 3):")
        cur.execute("SELECT * FROM sku_master_refined LIMIT 3")
        sample = cur.fetchall()
        for idx, row in enumerate(sample, 1):
            print(f"\n  Row {idx}:")
            for col, val in zip(refined_df.columns, row):
                if isinstance(val, float):
                    print(f"    {col}: {val:.2f}")
                else:
                    print(f"    {col}: {val}")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("✓ SKU Master Refined table creation completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == '__main__':
    exit(main())

