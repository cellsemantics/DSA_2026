"""
Post-Processing Test Script for Budget Forecast Workflow

This script takes already processed forecast files and performs all post-processing:
1. Loads intermediate forecast CSVs
2. Combines all forecasts
3. Calculates safety stock
4. Calculates recommended_qty
5. Calculates sku_budget_allocation and adjusted_to_total
6. Merges with segment_subset to ensure all SKUs are included
7. Creates final budget planner

Usage:
    python test_post_processing.py <artifacts_directory> [ordering_budget] [avg_lead_time_months]

Example:
    python test_post_processing.py "artifacts/budget_forecast_refined/20251203_123352" 1000000 5
"""
import pandas as pd
import sys
from pathlib import Path
from datetime import datetime
from typing import Optional

def calculate_safety_stock(row: pd.Series, demand_timeframe_months: int) -> int:
    """
    Calculate safety stock based on product characteristics.
    
    Rules:
    - High demand/stable products (Core-lines): 30% safety stock of forecasted demand
    - Experimental products (New Arrivals/New Lines): 20% of forecasted demand
    - Low demand + already in stock: 10% of forecasted demand
    - Default: 15% of forecasted demand
    """
    pcode_desc = str(row.get('pcode_description', '') or '').lower()
    
    # Handle NaN values properly
    forecasted_demand_val = row.get('forecasted_demand', 0)
    if pd.isna(forecasted_demand_val):
        forecasted_demand = 0
    else:
        forecasted_demand = int(float(forecasted_demand_val))
    
    stock_qty_val = row.get('stock_qty', 0)
    if pd.isna(stock_qty_val):
        stock_qty = 0
    else:
        stock_qty = int(float(stock_qty_val))
    
    # Determine product type
    is_core_line = any(term in pcode_desc for term in ['continued', 'key', 'promotional', 'core'])
    is_experimental = any(term in pcode_desc for term in ['new arrivals', 'new lines', 'just arrived'])
    is_low_demand = forecasted_demand < 10  # Threshold for low demand
    
    # Apply safety stock rules - percentage of forecasted demand for the period
    if is_core_line:
        # High demand/stable: 30% safety stock of forecasted demand
        safety_stock = int(forecasted_demand * 0.30)
    elif is_experimental:
        # Experimental: 20% safety stock of forecasted demand
        safety_stock = int(forecasted_demand * 0.20)
    elif is_low_demand and stock_qty > 0:
        # Low demand + in stock: 10% safety stock of forecasted demand
        safety_stock = int(forecasted_demand * 0.10)
    else:
        # Default: 15% safety stock of forecasted demand
        safety_stock = int(forecasted_demand * 0.15)
    
    return safety_stock

def load_forecast_files(artifacts_dir: Path) -> pd.DataFrame:
    """Load and combine all intermediate forecast CSV files."""
    print("Step 1: Loading forecast files...")
    
    # Find all intermediate forecast files
    intermediate_files = sorted(artifacts_dir.glob("intermediate_forecast_*.csv"))
    
    if not intermediate_files:
        print("✗ Error: No intermediate forecast files found")
        sys.exit(1)
    
    print(f"  Found {len(intermediate_files)} intermediate forecast file(s)")
    
    # Load and combine all intermediate files
    all_forecasts = []
    for file in intermediate_files:
        df = pd.read_csv(file)
        all_forecasts.append(df)
        print(f"  ✓ Loaded {file.name}: {len(df)} items")
    
    # Combine all forecasts
    combined = pd.concat(all_forecasts, ignore_index=True)
    
    # Remove duplicates (keep last occurrence if any)
    combined = combined.drop_duplicates(subset=['item_code'], keep='last')
    
    print(f"✓ Combined {len(combined):,} unique forecasts\n")
    return combined

def load_segment_subset(artifacts_dir: Path) -> pd.DataFrame:
    """Load the segment subset CSV file."""
    print("Step 2: Loading segment subset...")
    
    # Find segment subset file
    segment_files = list(artifacts_dir.glob("segment_subset_*.csv"))
    
    if not segment_files:
        print("✗ Error: No segment subset file found")
        sys.exit(1)
    
    segment_file = segment_files[0]
    segment_df = pd.read_csv(segment_file)
    print(f"✓ Loaded {segment_file.name}: {len(segment_df)} SKUs\n")
    
    return segment_df

def main():
    """Main post-processing function."""
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    
    artifacts_dir = Path(sys.argv[1])
    ordering_budget = float(sys.argv[2]) if len(sys.argv) > 2 else None
    avg_lead_time = int(sys.argv[3]) if len(sys.argv) > 3 else 5
    
    if not artifacts_dir.exists():
        print(f"✗ Error: Directory does not exist: {artifacts_dir}")
        sys.exit(1)
    
    print("=" * 80)
    print("Post-Processing Test Script - Budget Forecast Workflow")
    print("=" * 80)
    print(f"Artifacts Directory: {artifacts_dir}")
    if ordering_budget:
        print(f"Ordering Budget: {ordering_budget:,.2f} AED")
    print(f"Average Lead Time: {avg_lead_time} months")
    print()
    
    # Step 1: Load forecast files
    final_forecasts = load_forecast_files(artifacts_dir)
    
    # Step 2: Load segment subset
    segment_skus = load_segment_subset(artifacts_dir)
    
    # Step 3: Calculate safety stock
    print("Step 3: Calculating safety stock...")
    final_forecasts['safety_stock'] = final_forecasts.apply(
        lambda row: calculate_safety_stock(row, avg_lead_time), axis=1
    )
    print(f"✓ Calculated safety stock for {len(final_forecasts):,} items\n")
    
    # Step 4: Calculate quantity to order
    print("Step 4: Calculating quantities to order...")
    # Quantity to order = forecasted_demand - stock_qty - on_order_qty + safety_stock
    final_forecasts['qty_to_order'] = (
        final_forecasts['forecasted_demand'].fillna(0) - 
        final_forecasts['stock_qty'].fillna(0) - 
        final_forecasts['on_order_qty'].fillna(0) + 
        final_forecasts['safety_stock']
    ).clip(lower=0).astype(int)
    print(f"✓ Calculated quantities to order\n")
    
    # Step 5: Calculate budget allocation
    print("Step 5: Calculating budget allocation...")
    # SKU budget allocation = qty_to_order * avg_cost_price_aed
    final_forecasts['sku_budget_allocation'] = (
        final_forecasts['qty_to_order'] * final_forecasts['avg_cost_price_aed']
    ).round(2)
    
    # Calculate adjusted_to_total: linearly scale to conform to ordering_budget
    if ordering_budget and ordering_budget > 0:
        total_sku_budget = final_forecasts['sku_budget_allocation'].sum()
        if total_sku_budget > 0:
            scaling_factor = ordering_budget / total_sku_budget
            final_forecasts['adjusted_to_total'] = (
                final_forecasts['sku_budget_allocation'] * scaling_factor
            ).round(2)
        else:
            final_forecasts['adjusted_to_total'] = final_forecasts['sku_budget_allocation'].copy()
    else:
        # If no ordering_budget provided, use sku_budget_allocation as-is
        final_forecasts['adjusted_to_total'] = final_forecasts['sku_budget_allocation'].copy()
    
    # Calculate adjusted_rounded_qty: quantity based on adjusted budget, rounded to whole number
    final_forecasts['adjusted_rounded_qty'] = (
        final_forecasts['adjusted_to_total'] / final_forecasts['avg_cost_price_aed']
    ).round(0).astype(int)
    
    print(f"✓ Calculated budget allocation\n")
    
    # Step 6: Merge with segment_skus to ensure all SKUs are included
    print("Step 6: Merging with segment subset to include all SKUs...")
    final_output = segment_skus.merge(
        final_forecasts[['item_code', 'forecasted_demand', 'qty_to_order', 
                        'reasoning', 'safety_stock', 'sku_budget_allocation', 
                        'adjusted_rounded_qty', 'adjusted_to_total']],
        on='item_code', how='left'
    )
    
    # Fill missing forecasted_demand with 0 for SKUs that weren't processed
    final_output['forecasted_demand'] = final_output['forecasted_demand'].fillna(0).astype(int)
    final_output['safety_stock'] = final_output['safety_stock'].fillna(0).astype(int)
    final_output['qty_to_order'] = final_output['qty_to_order'].fillna(0).astype(int)
    final_output['sku_budget_allocation'] = final_output['sku_budget_allocation'].fillna(0).round(2)
    final_output['adjusted_rounded_qty'] = final_output['adjusted_rounded_qty'].fillna(0).astype(int)
    final_output['adjusted_to_total'] = final_output['adjusted_to_total'].fillna(0).round(2)
    final_output['reasoning'] = final_output['reasoning'].fillna('No forecast generated')
    
    print(f"✓ Merged data: {len(final_output):,} total SKUs ({len(final_forecasts):,} with forecasts)\n")
    
    # Step 7: Reorder columns
    print("Step 7: Reordering columns...")
    column_order = [
        'csrot', 'department', 'group_value', 'sub_group',
        'item_code', 'item_description',
        'qty_to_order',
        'sku_budget_allocation',
        'adjusted_rounded_qty',
        'adjusted_to_total',
        'reasoning',
        'pcode_description',
        'avg_cost_price_aed', 'avg_sales_aed', 'avg_margin',
        'product_target_price_level_description',
        'qty_last_1m', 'sales_last_1m', 'qty_last_3m',
        'lifetime_qty', 'lifetime_revenue',
        'stock_qty', 'on_order_qty',
        'forecasted_demand', 'safety_stock'
    ]
    
    # Ensure all columns exist
    for col in column_order:
        if col not in final_output.columns:
            final_output[col] = None
    
    final_output = final_output[column_order]
    print(f"✓ Reordered columns\n")
    
    # Step 8: Save final budget planner
    print("Step 8: Saving final budget planner...")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    final_file = artifacts_dir / f"budget_planner_{timestamp}.csv"
    final_output.to_csv(final_file, index=False)
    print(f"✓ Final budget planner saved to: {final_file}\n")
    
    # Print summary
    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total SKUs in segment: {len(final_output):,}")
    print(f"SKUs with forecasts: {len(final_forecasts):,}")
    print(f"SKUs without forecasts: {len(final_output) - len(final_forecasts):,}")
    print(f"Total forecasted demand: {final_output['forecasted_demand'].sum():,.0f} units")
    print(f"Total qty to order (with safety stock): {final_output['qty_to_order'].sum():,.0f} units")
    print(f"Total SKU budget allocation: {final_output['sku_budget_allocation'].sum():,.2f} AED")
    print(f"Total adjusted to total: {final_output['adjusted_to_total'].sum():,.2f} AED")
    print(f"Total adjusted rounded qty: {final_output['adjusted_rounded_qty'].sum():,.0f} units")
    if ordering_budget:
        budget_utilization_before = (final_output['sku_budget_allocation'].sum() / ordering_budget) * 100
        budget_utilization_after = (final_output['adjusted_to_total'].sum() / ordering_budget) * 100
        print(f"Budget utilization (before adjustment): {budget_utilization_before:.1f}%")
        print(f"Budget utilization (after adjustment): {budget_utilization_after:.1f}%")
        print(f"Remaining budget: {ordering_budget - final_output['adjusted_to_total'].sum():,.2f} AED")
    print("=" * 80)
    
    return 0

if __name__ == '__main__':
    exit(main())

