"""Test the LLM product forecast function."""
from extract_stats import get_llm_product_forecast

print("Testing LLM Product Forecast...")
print("\nParameters:")
print("  C_SROT: UAE")
print("  Department: Bedroom")
print("  Group: Bedroom Storage")
print("  Sub Group: Nightstand")
print("  Number of items to analyze: 200")
print("\n" + "="*60)

try:
    forecast_df = get_llm_product_forecast(
        c_srot='UAE',
        department='Bedroom',
        group='Bedroom Storage',
        sub_group='Nightstand',
        n_items=200
    )
    
    print(f"\nForecast Results - {len(forecast_df)} products:")
    print("-" * 100)
    if len(forecast_df) > 0:
        print(forecast_df.head(20).to_string(index=False))
        print(f"\n... (showing first 20 of {len(forecast_df)} products)")
    else:
        print("No forecast data returned")
        
except Exception as e:
    print(f"Error: {e}")
    import traceback
    traceback.print_exc()

