"""Test the product recommendations function."""
from extract_stats import get_product_recommendations

print("Testing product recommendations function...")
print("\nParameters:")
print("  C_SROT: UAE")
print("  Department: Bedroom")
print("  Group: Bedroom Storage")
print("  Sub Group: Nightstand")
print("  Number of items: 10")
print("\n" + "="*60)

try:
    items_30d, items_90d = get_product_recommendations(
        c_srot='UAE',
        department='Bedroom',
        group='Bedroom Storage',
        sub_group='Nightstand',
        n_items=10
    )
    
    print(f"\nLast 30 days - Top {len(items_30d)} items:")
    print("-" * 100)
    if len(items_30d) > 0:
        # Format numbers for display
        display_30d = items_30d.copy()
        display_30d['total_qty'] = display_30d['total_qty'].apply(lambda x: f"{int(x):,}")
        display_30d['total_revenue'] = display_30d['total_revenue'].apply(lambda x: f"{x:,.2f}")
        display_30d['total_margin'] = display_30d['total_margin'].apply(lambda x: f"{x:,.2f}")
        print(display_30d.to_string(index=False))
    else:
        print("No items found for last 30 days")
    
    print(f"\n\nLast 90 days - Top {len(items_90d)} items:")
    print("-" * 100)
    if len(items_90d) > 0:
        # Format numbers for display
        display_90d = items_90d.copy()
        display_90d['total_qty'] = display_90d['total_qty'].apply(lambda x: f"{int(x):,}")
        display_90d['total_revenue'] = display_90d['total_revenue'].apply(lambda x: f"{x:,.2f}")
        display_90d['total_margin'] = display_90d['total_margin'].apply(lambda x: f"{x:,.2f}")
        print(display_90d.to_string(index=False))
    else:
        print("No items found for last 90 days")
        
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()
