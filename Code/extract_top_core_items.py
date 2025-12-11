"""
Extract Top 50 Core Line Items with Good Sales from SKU Master

This script queries the sku_master table, filters for core line items (pcode C, K, or P),
extracts and sums sales_90d across all territories, and outputs the top 50 items.
"""
import pandas as pd
import psycopg2
import json
from pathlib import Path
from datetime import datetime

# Core line pcode values
CORE_LINE_PCODES = ['C', 'K', 'P']  # Continued, Key, and Promotional lines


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


def parse_sales_90d(sales_json_str):
    """
    Parse sales_by_territory JSON and sum sales_90d across all territories.
    
    Args:
        sales_json_str (str): JSON string containing sales data by territory
        
    Returns:
        float: Sum of sales_90d across all territories
    """
    try:
        sales_data = json.loads(sales_json_str)
        total_sales_90d = 0.0
        
        # Territories to check: KSA, UAE, OMN, QTR
        territories = ['KSA', 'UAE', 'OMN', 'QTR']
        
        for territory in territories:
            if territory in sales_data:
                territory_data = sales_data[territory]
                if isinstance(territory_data, dict) and 'sales_90d' in territory_data:
                    try:
                        sales_90d = float(territory_data['sales_90d'])
                        total_sales_90d += sales_90d
                    except (ValueError, TypeError):
                        pass  # Skip if conversion fails
        
        return total_sales_90d
    except (json.JSONDecodeError, TypeError):
        return 0.0


def is_core_line(sku_details_json_str):
    """
    Check if item is a core line (pcode C, K, or P).
    
    Args:
        sku_details_json_str (str): JSON string containing SKU details
        
    Returns:
        bool: True if pcode is in CORE_LINE_PCODES
    """
    try:
        sku_details = json.loads(sku_details_json_str)
        pcode = sku_details.get('pcode', '')
        return pcode in CORE_LINE_PCODES
    except (json.JSONDecodeError, TypeError, AttributeError):
        return False


def extract_sku_info(sku_details_json_str):
    """
    Extract relevant information from sku_details JSON.
    
    Args:
        sku_details_json_str (str): JSON string containing SKU details
        
    Returns:
        dict: Extracted information
    """
    try:
        sku_details = json.loads(sku_details_json_str)
        return {
            'description': sku_details.get('description', ''),
            'department': sku_details.get('department', ''),
            'group_value': sku_details.get('group_value', ''),
            'sub_group': sku_details.get('sub_group', ''),
            'pcode': sku_details.get('pcode', ''),
            'hem': sku_details.get('hem', ''),
            'csrot': sku_details.get('csrot', '')
        }
    except (json.JSONDecodeError, TypeError, AttributeError):
        return {
            'description': '',
            'department': '',
            'group_value': '',
            'sub_group': '',
            'pcode': '',
            'hem': '',
            'csrot': ''
        }


def get_sales_by_territory(sales_json_str):
    """
    Extract sales_90d breakdown by territory.
    
    Args:
        sales_json_str (str): JSON string containing sales data by territory
        
    Returns:
        dict: Sales_90d by territory
    """
    try:
        sales_data = json.loads(sales_json_str)
        territory_sales = {}
        
        territories = ['KSA', 'UAE', 'OMN', 'QTR']
        for territory in territories:
            if territory in sales_data:
                territory_data = sales_data[territory]
                if isinstance(territory_data, dict) and 'sales_90d' in territory_data:
                    try:
                        territory_sales[territory] = float(territory_data['sales_90d'])
                    except (ValueError, TypeError):
                        territory_sales[territory] = 0.0
                else:
                    territory_sales[territory] = 0.0
            else:
                territory_sales[territory] = 0.0
        
        return territory_sales
    except (json.JSONDecodeError, TypeError):
        return {'KSA': 0.0, 'UAE': 0.0, 'OMN': 0.0, 'QTR': 0.0}


def main():
    """Main function to extract top 50 core line items."""
    print("=" * 80)
    print("Extract Top 50 Core Line Items with Good Sales")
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
        
        # Query all rows from sku_master
        print("Querying sku_master table...")
        cur.execute("SELECT item_code, sku_details, sales_by_territory, lead_time_days FROM sku_master")
        rows = cur.fetchall()
        print(f"✓ Retrieved {len(rows):,} rows")
        
        # Process rows
        print("\nProcessing data...")
        core_items = []
        
        for row in rows:
            item_code, sku_details, sales_by_territory, lead_time_days = row
            
            # Check if core line
            if not is_core_line(sku_details):
                continue
            
            # Parse sales_90d
            total_sales_90d = parse_sales_90d(sales_by_territory)
            
            # Extract SKU info
            sku_info = extract_sku_info(sku_details)
            
            # Get sales breakdown by territory
            territory_sales = get_sales_by_territory(sales_by_territory)
            
            core_items.append({
                'item_code': item_code,
                'description': sku_info['description'],
                'department': sku_info['department'],
                'group_value': sku_info['group_value'],
                'sub_group': sku_info['sub_group'],
                'pcode': sku_info['pcode'],
                'hem': sku_info['hem'],
                'total_sales_90d': total_sales_90d,
                'sales_90d_ksa': territory_sales['KSA'],
                'sales_90d_uae': territory_sales['UAE'],
                'sales_90d_omn': territory_sales['OMN'],
                'sales_90d_qtr': territory_sales['QTR'],
                'lead_time_days': lead_time_days
            })
        
        print(f"✓ Found {len(core_items):,} core line items")
        
        # Convert to DataFrame
        df = pd.DataFrame(core_items)
        
        # Group by item_code and aggregate
        print("\nGrouping by item_code and aggregating sales...")
        grouped = df.groupby('item_code').agg({
            'description': 'first',
            'department': 'first',
            'group_value': 'first',
            'sub_group': 'first',
            'pcode': 'first',
            'hem': 'first',
            'total_sales_90d': 'sum',  # Sum sales across all territories
            'sales_90d_ksa': 'sum',
            'sales_90d_uae': 'sum',
            'sales_90d_omn': 'sum',
            'sales_90d_qtr': 'sum',
            'lead_time_days': 'first'
        }).reset_index()
        
        print(f"✓ Aggregated to {len(grouped):,} unique item_codes")
        
        # Sort by total_sales_90d descending
        grouped = grouped.sort_values('total_sales_90d', ascending=False)
        
        # Get top 50
        top_50 = grouped.head(50)
        
        print(f"\n✓ Top 50 core line items identified")
        print(f"  Total sales_90d range: ${top_50['total_sales_90d'].min():,.2f} - ${top_50['total_sales_90d'].max():,.2f}")
        
        # Save to CSV
        output_path = Path(__file__).parent.parent / 'Artifacts' / 'top_50_core_items.csv'
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        top_50.to_csv(output_path, index=False)
        print(f"\n✓ Results saved to: {output_path}")
        
        # Display summary
        print("\n" + "=" * 80)
        print("Top 10 Core Line Items (by sales_90d):")
        print("=" * 80)
        for rank, (idx, row) in enumerate(top_50.head(10).iterrows(), 1):
            print(f"\n{rank}. {row['item_code']}")
            print(f"   Description: {row['description']}")
            print(f"   Department: {row['department']} | Group: {row['group_value']}")
            print(f"   Total Sales (90d): ${row['total_sales_90d']:,.2f}")
            print(f"   Territory Breakdown: KSA=${row['sales_90d_ksa']:,.2f}, "
                  f"UAE=${row['sales_90d_uae']:,.2f}, OMN=${row['sales_90d_omn']:,.2f}, "
                  f"QTR=${row['sales_90d_qtr']:,.2f}")
            print(f"   Lead Time: {row['lead_time_days']} days")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("✓ Extraction completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    exit(main())

