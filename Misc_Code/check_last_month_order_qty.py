"""
Check Last 1 Month Order Quantity for Segment

This script queries the sku_master table to show last 1 month order quantity
for each item in the segment.

Usage:
    python check_last_month_order_qty.py <c_srot> <department> <group> <sub_group>

Example:
    python check_last_month_order_qty.py UAE Bedroom "Bedroom Storage" Nightstand
"""
import pandas as pd
import psycopg2
import sys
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
    """Main function."""
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)
    
    c_srot = sys.argv[1]
    department = sys.argv[2]
    group = sys.argv[3]
    sub_group = sys.argv[4]
    
    print("=" * 80)
    print("Last 1 Month Order Quantity for Segment")
    print("=" * 80)
    print(f"Segment: {c_srot} / {department} / {group} / {sub_group}\n")
    
    # Load config
    config = load_config()
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    
    # First, check what columns are available
    print("Step 1: Checking available columns...")
    sample_df = pd.read_sql_query('SELECT * FROM sku_master LIMIT 1', conn)
    print(f"✓ Found {len(sample_df.columns)} columns")
    
    # Look for quantity-related columns
    qty_columns = [col for col in sample_df.columns if 'qty' in col.lower() or 'quantity' in col.lower()]
    print(f"  Quantity-related columns: {', '.join(qty_columns)}")
    
    # Look for last month columns
    last_month_cols = [col for col in sample_df.columns if 'last' in col.lower() and ('1' in col.lower() or 'month' in col.lower())]
    print(f"  Last month columns: {', '.join(last_month_cols)}")
    print()
    
    # Query the segment data
    print("Step 2: Querying segment data...")
    
    # Try to find the correct column name for last 1 month quantity
    # Common variations: qty_last_1m, qty_last_1_month, last_1_month_qty, etc.
    possible_cols = ['qty_last_1m', 'qty_last_1_month', 'last_1_month_qty', 'last_month_qty', 'qty_1m']
    qty_col = None
    
    for col in possible_cols:
        if col in sample_df.columns:
            qty_col = col
            break
    
    if not qty_col:
        # Try to find any column with '1' and 'm' or 'month'
        for col in sample_df.columns:
            if ('1' in col.lower() and 'm' in col.lower()) or ('last' in col.lower() and '1' in col.lower()):
                qty_col = col
                break
    
    if not qty_col:
        print("⚠ Warning: Could not find last 1 month quantity column")
        print("  Available columns with 'qty' or 'quantity':")
        for col in qty_columns:
            print(f"    - {col}")
        qty_col = qty_columns[0] if qty_columns else 'qty_last_1m'
        print(f"\n  Using: {qty_col}")
    
    # Check if refined master exists and has data
    cur = conn.cursor()
    cur.execute("SELECT EXISTS (SELECT FROM information_schema.tables WHERE table_name = 'sku_master_refined')")
    refined_exists = cur.fetchone()[0]
    cur.close()
    
    # Use refined master if it exists, otherwise use original
    table_name = 'sku_master_refined' if refined_exists else 'sku_master'
    if refined_exists:
        print(f"  Using sku_master_refined table")
    else:
        print(f"  Using sku_master table (refined master not found)")
    
    # Build query
    query = f"""
        SELECT 
            item_code,
            item_description,
            qty_last_1m as last_1m_order_qty,
            stock_qty,
            on_order_qty
        FROM {table_name}
        WHERE csrot = %s
          AND department = %s
          AND group_value = %s
          AND sub_group = %s
        ORDER BY qty_last_1m DESC, item_code
    """
    
    try:
        df = pd.read_sql_query(query, conn, params=(c_srot, department, group, sub_group))
        print(f"✓ Found {len(df):,} items\n")
    except Exception as e:
        print(f"✗ Error querying data: {e}")
        print("\nTrying alternative query...")
        # Try with lowercase column names
        query = f"""
            SELECT 
                item_code,
                item_description,
                {qty_col.lower()} as last_1m_order_qty,
                stock_qty,
                on_order_qty
            FROM sku_master
            WHERE LOWER(csrot) = LOWER(%s)
              AND LOWER(department) = LOWER(%s)
              AND LOWER(group_value) = LOWER(%s)
              AND LOWER(sub_group) = LOWER(%s)
            ORDER BY {qty_col.lower()} DESC, item_code
        """
        df = pd.read_sql_query(query, conn, params=(c_srot, department, group, sub_group))
        print(f"✓ Found {len(df):,} items\n")
    
    conn.close()
    
    # Display summary
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total items in segment: {len(df):,}")
    
    # Fill NaN with 0 for calculations
    df['last_1m_order_qty'] = df['last_1m_order_qty'].fillna(0)
    
    total_qty = df['last_1m_order_qty'].sum()
    items_with_orders = (df['last_1m_order_qty'] > 0).sum()
    items_with_zero = (df['last_1m_order_qty'] == 0).sum()
    
    print(f"Total last 1 month order quantity: {total_qty:,.0f} units")
    print(f"Items with orders (>0): {items_with_orders:,}")
    print(f"Items with zero orders: {items_with_zero:,}")
    print()
    
    # Show items with orders
    if items_with_orders > 0:
        print("Items with last 1 month orders:")
        print("-" * 80)
        ordered_items = df[df['last_1m_order_qty'] > 0].copy()
        ordered_items = ordered_items.sort_values('last_1m_order_qty', ascending=False)
        print(ordered_items[['item_code', 'item_description', 'last_1m_order_qty', 'stock_qty', 'on_order_qty']].to_string(index=False))
        print()
    
    # Show top 20 items (even if zero)
    print("=" * 80)
    print("ALL ITEMS (sorted by last 1 month order qty)")
    print("=" * 80)
    display_df = df[['item_code', 'item_description', 'last_1m_order_qty', 'stock_qty', 'on_order_qty']].head(20)
    print(display_df.to_string(index=False))
    
    if len(df) > 20:
        print(f"\n... and {len(df) - 20} more items")
    
    # Save to CSV
    output_file = Path(__file__).parent / f"last_1m_order_qty_{c_srot}_{department}_{group}_{sub_group}.csv"
    output_file = output_file.with_name(output_file.name.replace(' ', '_').replace('/', '_'))
    df.to_csv(output_file, index=False)
    print(f"\n✓ Data saved to: {output_file}")
    print("=" * 80)
    
    return 0

if __name__ == '__main__':
    exit(main())

