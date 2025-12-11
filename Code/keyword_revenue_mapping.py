"""
Systematically extract keywords from top 50 core SKU descriptions and map revenue to keywords.

This script:
1. Reads top 50 core line items from top_50_core_items.csv
2. Extracts keywords from each SKU description
3. Maps sales_90d revenue to each keyword additively across SKUs
4. Scores keywords between 0-1 (normalized by total revenue)
5. Identifies which keywords are associated with sales overall
"""
import pandas as pd
import psycopg2
import json
from pathlib import Path
from collections import defaultdict
import sys

# Add Misc_Code to path to import extract_keywords function
sys.path.append(str(Path(__file__).parent.parent / 'Misc_Code'))
from extract_keywords import extract_keywords_from_description

# Core line pcode values
CORE_LINE_PCODES = ['C', 'K', 'P']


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
        
        territories = ['KSA', 'UAE', 'OMN', 'QTR']
        for territory in territories:
            if territory in sales_data:
                territory_data = sales_data[territory]
                if isinstance(territory_data, dict) and 'sales_90d' in territory_data:
                    try:
                        sales_90d = float(territory_data['sales_90d'])
                        total_sales_90d += sales_90d
                    except (ValueError, TypeError):
                        pass
        return total_sales_90d
    except (json.JSONDecodeError, TypeError):
        return 0.0


def is_core_line(sku_details_json_str):
    """Check if item is a core line (pcode C, K, or P)."""
    try:
        sku_details = json.loads(sku_details_json_str)
        pcode = sku_details.get('pcode', '')
        return pcode in CORE_LINE_PCODES
    except (json.JSONDecodeError, TypeError, AttributeError):
        return False


def extract_description(sku_details_json_str):
    """Extract description from sku_details JSON."""
    try:
        sku_details = json.loads(sku_details_json_str)
        return sku_details.get('description', '')
    except (json.JSONDecodeError, TypeError, AttributeError):
        return ''


def main():
    """Main function to extract keywords and map revenue."""
    print("=" * 80)
    print("Keyword Revenue Mapping for Top 50 Core Line Items")
    print("=" * 80)
    
    try:
        # Load top 50 items from CSV
        top_50_path = Path(__file__).parent.parent / 'Artifacts' / 'top_50_core_items.csv'
        
        if not top_50_path.exists():
            print(f"Error: Top 50 items file not found: {top_50_path}")
            print("Please run extract_top_core_items.py first to generate the file.")
            return 1
        
        print(f"\nLoading top 50 items from: {top_50_path}")
        top_50_df = pd.read_csv(top_50_path)
        top_50_item_codes = top_50_df['item_code'].unique().tolist()
        print(f"✓ Loaded {len(top_50_item_codes):,} unique item codes from top 50 list")
        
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
        
        # Query only top 50 items
        print("Querying top 50 items from sku_master table...")
        placeholders = ','.join(['%s'] * len(top_50_item_codes))
        cur.execute(f"""
            SELECT item_code, sku_details, sales_by_territory 
            FROM sku_master
            WHERE item_code IN ({placeholders})
        """, top_50_item_codes)
        rows = cur.fetchall()
        print(f"✓ Retrieved {len(rows):,} rows for top 50 items")
        
        # Process rows and extract keywords
        print("\nProcessing top 50 items and extracting keywords...")
        keyword_revenue = defaultdict(float)  # keyword -> total revenue
        keyword_sku_count = defaultdict(int)   # keyword -> number of SKUs
        keyword_skus = defaultdict(list)       # keyword -> list of item_codes
        
        total_processed = 0
        
        for row in rows:
            item_code, sku_details, sales_by_territory = row
            
            # Extract description
            description = extract_description(sku_details)
            if not description:
                continue
            
            # Get sales_90d
            sales_90d = parse_sales_90d(sales_by_territory)
            if sales_90d <= 0:
                continue  # Skip items with no sales
            
            # Extract keywords
            try:
                keywords = extract_keywords_from_description(description)
                
                # Map revenue to each keyword
                for keyword_phrase, score in keywords:
                    keyword_lower = keyword_phrase.lower().strip()
                    keyword_revenue[keyword_lower] += sales_90d
                    keyword_sku_count[keyword_lower] += 1
                    if item_code not in keyword_skus[keyword_lower]:
                        keyword_skus[keyword_lower].append(item_code)
                
                total_processed += 1
                
                if total_processed % 10 == 0:
                    print(f"  Processed {total_processed:,} items...")
                    
            except Exception as e:
                print(f"  Warning: Error processing {item_code}: {e}")
                continue
        
        print(f"\n✓ Processed {total_processed:,} items from top 50 list")
        print(f"✓ Extracted {len(keyword_revenue):,} unique keywords")
        
        # Calculate total revenue for normalization
        total_revenue = sum(keyword_revenue.values())
        max_revenue = max(keyword_revenue.values()) if keyword_revenue else 0
        
        print(f"\nTotal revenue across all keywords: ${total_revenue:,.2f}")
        print(f"Max revenue for a single keyword: ${max_revenue:,.2f}")
        
        # Create DataFrame with keyword scores
        print("\nCalculating keyword scores...")
        keyword_data = []
        
        for keyword, revenue in keyword_revenue.items():
            # Score: normalize by max revenue (0-1 scale)
            score = round(revenue / max_revenue, 2) if max_revenue > 0 else 0.0
            
            keyword_data.append({
                'keyword': keyword,
                'total_revenue': revenue,
                'score': score,
                'sku_count': keyword_sku_count[keyword],
                'unique_skus': len(keyword_skus[keyword])
            })
        
        # Convert to DataFrame and sort by score descending
        df = pd.DataFrame(keyword_data)
        df = df.sort_values('score', ascending=False)
        
        print(f"✓ Calculated scores for {len(df):,} keywords")
        
        # Save to CSV
        output_path = Path(__file__).parent.parent / 'Artifacts' / 'keyword_revenue_mapping_top50.csv'
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        df.to_csv(output_path, index=False)
        print(f"\n✓ Results saved to: {output_path}")
        
        # Display top keywords
        print("\n" + "=" * 80)
        print("Top 20 Keywords by Revenue Score:")
        print("=" * 80)
        print(f"{'Rank':<6} {'Keyword':<30} {'Score':<8} {'Revenue':<15} {'SKUs':<8}")
        print("-" * 80)
        
        for rank, (idx, row) in enumerate(df.head(20).iterrows(), 1):
            print(f"{rank:<6} {row['keyword']:<30} {row['score']:<8.2f} "
                  f"${row['total_revenue']:>12,.2f} {row['sku_count']:<8}")
        
        # Display statistics
        print("\n" + "=" * 80)
        print("Statistics:")
        print("=" * 80)
        print(f"Total unique keywords: {len(df):,}")
        print(f"Keywords with score >= 0.10: {len(df[df['score'] >= 0.10]):,}")
        print(f"Keywords with score >= 0.50: {len(df[df['score'] >= 0.50]):,}")
        print(f"Average revenue per keyword: ${df['total_revenue'].mean():,.2f}")
        print(f"Median revenue per keyword: ${df['total_revenue'].median():,.2f}")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("✓ Keyword revenue mapping completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    exit(main())

