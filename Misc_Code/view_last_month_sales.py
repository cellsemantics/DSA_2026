"""
View Last One Month Sales for Segment

This script queries both sku_master_refined and sku_master (original) tables
to show last one month sales for each item in the segment.

Usage:
    python view_last_month_sales.py <c_srot> <department> <group> <sub_group>

Example:
    python view_last_month_sales.py UAE Bedroom "Bedroom Storage" Nightstand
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

def get_last_month_sales_refined(c_srot: str, department: str, group: str, sub_group: str) -> pd.DataFrame:
    """Get last one month sales from sku_master_refined."""
    config = load_config()
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    
    query = """
        SELECT 
            item_code,
            item_description,
            qty_last_1m,
            sales_last_1m,
            stock_qty,
            on_order_qty
        FROM sku_master_refined
        WHERE csrot = %s
          AND department = %s
          AND group_value = %s
          AND sub_group = %s
        ORDER BY item_code
    """
    
    df = pd.read_sql_query(query, conn, params=(c_srot, department, group, sub_group))
    conn.close()
    
    return df

def get_last_month_sales_original(c_srot: str, department: str, group: str, sub_group: str) -> pd.DataFrame:
    """Get last one month sales from sku_master (original)."""
    config = load_config()
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    
    query = """
        SELECT 
            item_code,
            item_description,
            qty_last_1m,
            sales_last_1m,
            stock_qty,
            on_order_qty
        FROM sku_master
        WHERE csrot = %s
          AND department = %s
          AND group_value = %s
          AND sub_group = %s
        ORDER BY item_code
    """
    
    df = pd.read_sql_query(query, conn, params=(c_srot, department, group, sub_group))
    conn.close()
    
    return df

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
    print("Last One Month Sales Comparison")
    print("=" * 80)
    print(f"Segment: {c_srot} / {department} / {group} / {sub_group}\n")
    
    # Query sku_master_refined
    print("Step 1: Querying sku_master_refined...")
    df_refined = get_last_month_sales_refined(c_srot, department, group, sub_group)
    print(f"✓ Found {len(df_refined):,} items in sku_master_refined\n")
    
    # Query sku_master (original)
    print("Step 2: Querying sku_master (original)...")
    df_original = get_last_month_sales_original(c_srot, department, group, sub_group)
    print(f"✓ Found {len(df_original):,} items in sku_master\n")
    
    # Merge for comparison
    print("Step 3: Merging data for comparison...")
    merged = df_refined.merge(
        df_original,
        on='item_code',
        how='outer',
        suffixes=('_refined', '_original'),
        indicator=True
    )
    
    # Sort by item_code
    merged = merged.sort_values('item_code').reset_index(drop=True)
    
    # Display summary
    print("\n" + "=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total items in sku_master_refined: {len(df_refined):,}")
    print(f"Total items in sku_master (original): {len(df_original):,}")
    print(f"Items only in refined: {len(merged[merged['_merge'] == 'left_only']):,}")
    print(f"Items only in original: {len(merged[merged['_merge'] == 'right_only']):,}")
    print(f"Items in both: {len(merged[merged['_merge'] == 'both']):,}")
    
    # Calculate totals
    total_qty_refined = df_refined['qty_last_1m'].sum()
    total_sales_refined = df_refined['sales_last_1m'].sum()
    total_qty_original = df_original['qty_last_1m'].sum()
    total_sales_original = df_original['sales_last_1m'].sum()
    
    print(f"\nTotal Last 1 Month Quantity:")
    print(f"  sku_master_refined: {total_qty_refined:,.0f} units")
    print(f"  sku_master (original): {total_qty_original:,.0f} units")
    print(f"  Difference: {total_qty_refined - total_qty_original:,.0f} units")
    
    print(f"\nTotal Last 1 Month Sales:")
    print(f"  sku_master_refined: {total_sales_refined:,.2f} AED")
    print(f"  sku_master (original): {total_sales_original:,.2f} AED")
    print(f"  Difference: {total_sales_refined - total_sales_original:,.2f} AED")
    
    # Save to CSV
    output_file = Path(__file__).parent / f"last_month_sales_comparison_{c_srot}_{department}_{group}_{sub_group}.csv"
    output_file = output_file.with_name(output_file.name.replace(' ', '_').replace('/', '_'))
    
    # Select columns for output
    output_cols = [
        'item_code',
        'item_description_refined',
        'qty_last_1m_refined',
        'sales_last_1m_refined',
        'stock_qty_refined',
        'on_order_qty_refined',
        'item_description_original',
        'qty_last_1m_original',
        'sales_last_1m_original',
        'stock_qty_original',
        'on_order_qty_original',
        '_merge'
    ]
    
    # Rename _merge column
    merged_output = merged.copy()
    merged_output['_merge'] = merged_output['_merge'].map({
        'left_only': 'Only in Refined',
        'right_only': 'Only in Original',
        'both': 'In Both'
    })
    
    # Select available columns
    available_cols = [col for col in output_cols if col in merged_output.columns]
    merged_output[available_cols].to_csv(output_file, index=False)
    
    print(f"\n✓ Comparison saved to: {output_file}")
    
    # Display first 20 rows
    print("\n" + "=" * 80)
    print("FIRST 20 ITEMS (Detailed View)")
    print("=" * 80)
    
    display_cols = [
        'item_code',
        'qty_last_1m_refined',
        'sales_last_1m_refined',
        'qty_last_1m_original',
        'sales_last_1m_original'
    ]
    available_display_cols = [col for col in display_cols if col in merged_output.columns]
    
    print(merged_output[available_display_cols].head(20).to_string(index=False))
    
    if len(merged_output) > 20:
        print(f"\n... and {len(merged_output) - 20} more items (see CSV file for full details)")
    
    print("\n" + "=" * 80)
    
    return 0

if __name__ == '__main__':
    exit(main())




