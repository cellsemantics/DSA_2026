"""
Extract statistics from furplan_sales table.
"""
import psycopg2
import pandas as pd
from pathlib import Path
import openai
from io import StringIO
from datetime import datetime
from pydantic import BaseModel, Field
from typing import List, Set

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

def get_sales_stats():
    """
    Extract sales statistics from furplan_sales table.
    
    Returns:
        tuple: (revenue_df, sku_count_df)
            - revenue_df: Revenue per year per C_SROT
            - sku_count_df: Total unique SKUs sold each year per C_SROT
    """
    # Load config
    config = load_config()
    
    # Connect to database
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    
    # 1. Revenue per year per C_SROT
    revenue_query = """
        SELECT 
            order_year,
            c_srot,
            SUM(sales_aed) as revenue_aed
        FROM furplan_sales
        WHERE order_year IS NOT NULL 
          AND c_srot IS NOT NULL
        GROUP BY order_year, c_srot
        ORDER BY order_year, c_srot
    """
    
    revenue_df = pd.read_sql_query(revenue_query, conn)
    
    # Convert to millions AED and round
    revenue_df['revenue_million_aed'] = (revenue_df['revenue_aed'] / 1_000_000).round()
    revenue_df = revenue_df.drop('revenue_aed', axis=1)
    
    # 2. Total unique SKUs sold each year per C_SROT
    sku_query = """
        SELECT 
            order_year,
            c_srot,
            COUNT(DISTINCT item_code) as unique_skus
        FROM furplan_sales
        WHERE order_year IS NOT NULL 
          AND c_srot IS NOT NULL
          AND item_code IS NOT NULL
        GROUP BY order_year, c_srot
        ORDER BY order_year, c_srot
    """
    
    sku_count_df = pd.read_sql_query(sku_query, conn)
    
    conn.close()
    
    return revenue_df, sku_count_df

def get_monthly_avg_stats_2025():
    """
    Extract monthly average revenue and unique SKUs by C_SROT, Department, Group, Sub Group for 2025.
    
    Returns:
        DataFrame: Monthly averages with columns (c_srot, department, group, sub_group, 
                   avg_monthly_revenue_million_aed, avg_monthly_unique_skus)
    """
    # Load config
    config = load_config()
    
    # Connect to database
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    
    # Get monthly stats per C_SROT, Department, Group, Sub Group for 2025
    monthly_query = """
        WITH monthly_stats AS (
            SELECT 
                c_srot,
                department,
                "group",
                sub_group,
                order_month,
                SUM(sales_aed) as monthly_revenue_aed,
                COUNT(DISTINCT item_code) as monthly_unique_skus
            FROM furplan_sales
            WHERE order_year = 2025
              AND c_srot IS NOT NULL
              AND department IS NOT NULL
              AND "group" IS NOT NULL
              AND sub_group IS NOT NULL
              AND item_code IS NOT NULL
            GROUP BY c_srot, department, "group", sub_group, order_month
        )
        SELECT 
            c_srot,
            department,
            "group",
            sub_group,
            ROUND(AVG(monthly_revenue_aed) / 1000000.0) as avg_monthly_revenue_million_aed,
            ROUND(AVG(monthly_unique_skus)) as avg_monthly_unique_skus
        FROM monthly_stats
        GROUP BY c_srot, department, "group", sub_group
        ORDER BY c_srot, department, "group", sub_group
    """
    
    monthly_avg_df = pd.read_sql_query(monthly_query, conn)
    
    conn.close()
    
    return monthly_avg_df

def get_product_recommendations(c_srot, department, group, sub_group, n_items):
    """
    Get top N product recommendations based on revenue and margin.
    
    Args:
        c_srot: Region code (e.g., 'UAE', 'KSA', 'OMN', 'QTR')
        department: Department name
        group: Product group
        sub_group: Product sub-group
        n_items: Number of items to recommend
    
    Returns:
        tuple: (items_30d, items_90d)
            - items_30d: DataFrame with columns (item_code, item_description, total_qty, total_revenue, total_margin, margin_pct, avg_price) for last 30 days
            - items_90d: DataFrame with columns (item_code, item_description, total_qty, total_revenue, total_margin, margin_pct, avg_price) for last 90 days
    """
    # Load config
    config = load_config()
    
    # Connect to database
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    cur = conn.cursor()
    
    # Get max order_date as reference
    cur.execute("SELECT MAX(order_date) FROM furplan_sales")
    max_date = cur.fetchone()[0]
    
    if max_date is None:
        cur.close()
        conn.close()
        return pd.DataFrame(columns=['item_code', 'item_description', 'total_qty', 'total_revenue', 'total_margin']), pd.DataFrame(columns=['item_code', 'item_description', 'total_qty', 'total_revenue', 'total_margin'])
    
    def get_items_for_period(days):
        """Get top N items for a given number of days - simple and fast SQL query."""
        query = """
            SELECT 
                item_code,
                item_description,
                total_qty,
                total_revenue,
                total_margin,
                CASE 
                    WHEN total_revenue > 0 THEN (total_margin / total_revenue * 100)
                    ELSE 0
                END as margin_pct,
                CASE 
                    WHEN total_qty > 0 THEN (total_revenue / total_qty)
                    ELSE 0
                END as avg_price
            FROM (
                SELECT 
                    item_code,
                    item_description,
                    SUM(ordered_qty) as total_qty,
                    SUM(sales_aed) as total_revenue,
                    SUM(sales_aed - COALESCE(cost_price_aed, 0)) as total_margin
                FROM furplan_sales
                WHERE c_srot = %s
                  AND department = %s
                  AND "group" = %s
                  AND sub_group = %s
                  AND order_date >= %s - INTERVAL '1 day' * %s
                  AND order_date <= %s
                  AND item_code IS NOT NULL
                  AND item_description IS NOT NULL
                GROUP BY item_code, item_description
                HAVING SUM(sales_aed) > 0
            ) AS period_data
            ORDER BY (total_revenue + total_margin) DESC
            LIMIT %s
        """
        
        cur.execute(query, (c_srot, department, group, sub_group, max_date, days, max_date, n_items))
        results = cur.fetchall()
        
        if not results:
            return pd.DataFrame(columns=['item_code', 'item_description', 'total_qty', 'total_revenue', 'total_margin', 'margin_pct', 'avg_price'])
        
        df = pd.DataFrame(results, columns=['item_code', 'item_description', 'total_qty', 'total_revenue', 'total_margin', 'margin_pct', 'avg_price'])
        # Round revenue, margin, margin percentage, and average price
        df['total_revenue'] = df['total_revenue'].round(2)
        df['total_margin'] = df['total_margin'].round(2)
        df['margin_pct'] = df['margin_pct'].round(2)
        df['avg_price'] = df['avg_price'].round(2)
        return df
    
    # Get items for 30-day and 90-day periods
    items_30d = get_items_for_period(30)
    items_90d = get_items_for_period(90)
    
    cur.close()
    conn.close()
    
    return items_30d, items_90d

# Import strict validation from llm_validation module
try:
    from llm_validation import (
        validate_forecast_item,
        validate_forecast_batch,
        ForecastItem
    )
    USE_STRICT_VALIDATION = True
except ImportError:
    # Fallback to local models if llm_validation not available
    USE_STRICT_VALIDATION = False
class ProductForecast(BaseModel):
    """Pydantic model to validate product forecast output and prevent hallucination."""
    item_code: str = Field(..., description="Item code from input data")
    item_description: str = Field(..., description="Item description from input data")
    recommended_qty: int = Field(..., ge=0, description="Recommended quantity for next 30 days")
    price_recommendation: str = Field(..., description="Price recommendation: HIGHER_PRICE or LOWER_PRICE")
    reasoning: str = Field(..., min_length=20, description="Detailed reasoning for the recommendation")

class ProductForecastList(BaseModel):
    """List of product forecasts."""
    products: List[ProductForecast]

def get_llm_product_forecast(c_srot, department, group, sub_group, n_items=200):
    """
    Use LLM to analyze top products and forecast next 30 days demand.
    
    Args:
        c_srot: Region code
        department: Department name
        group: Product group
        sub_group: Product sub-group
        n_items: Number of top items to analyze (default 200)
    
    Returns:
        DataFrame with columns: item_code, item_description, recommended_qty, price_recommendation,
        30d_qty, 90d_qty, 30d_revenue, 90d_revenue, 30d_margin_pct, 90d_margin_pct, 
        30d_avg_price, 90d_avg_price, reasoning
    """
    # Load config
    config = load_config()
    
    # Get top products for 30-day and 90-day periods
    print(f"Getting top {n_items} products for analysis...")
    items_30d, items_90d = get_product_recommendations(c_srot, department, group, sub_group, n_items)
    
    if len(items_30d) == 0 and len(items_90d) == 0:
        print("No products found for the specified segment.")
        return pd.DataFrame(columns=['item_code', 'item_description', 'recommended_qty', 'price_recommendation',
                                     '30d_qty', '90d_qty', '30d_revenue', '90d_revenue', 
                                     '30d_margin_pct', '90d_margin_pct', '30d_avg_price', '90d_avg_price', 'reasoning'])
    
    # Save recommendation data to CSV for cross-checking
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    base_name = f'recommendations_{c_srot}_{department}_{group}_{sub_group}_{timestamp}'.replace(' ', '_').replace('/', '_')
    
    items_30d.to_csv(f'{base_name}_30d.csv', index=False)
    items_90d.to_csv(f'{base_name}_90d.csv', index=False)
    print(f"Saved recommendation data to {base_name}_30d.csv and {base_name}_90d.csv for cross-checking")
    
    # Merge 30d and 90d data on item_code
    merged = pd.merge(
        items_30d, 
        items_90d, 
        on=['item_code', 'item_description'], 
        how='outer',
        suffixes=('_30d', '_90d')
    )
    
    # Fill NaN values with 0 for missing periods
    merged['total_qty_30d'] = merged['total_qty_30d'].fillna(0)
    merged['total_revenue_30d'] = merged['total_revenue_30d'].fillna(0)
    merged['total_margin_30d'] = merged['total_margin_30d'].fillna(0)
    merged['margin_pct_30d'] = merged['margin_pct_30d'].fillna(0)
    merged['avg_price_30d'] = merged['avg_price_30d'].fillna(0)
    merged['total_qty_90d'] = merged['total_qty_90d'].fillna(0)
    merged['total_revenue_90d'] = merged['total_revenue_90d'].fillna(0)
    merged['total_margin_90d'] = merged['total_margin_90d'].fillna(0)
    merged['margin_pct_90d'] = merged['margin_pct_90d'].fillna(0)
    merged['avg_price_90d'] = merged['avg_price_90d'].fillna(0)
    
    # Prepare data for LLM
    data_text = "Product Sales Data (Last 30 days vs Last 90 days):\n\n"
    data_text += "item_code|item_description|30d_qty|30d_revenue|30d_margin_pct|30d_avg_price|90d_qty|90d_revenue|90d_margin_pct|90d_avg_price\n"
    
    for _, row in merged.iterrows():
        data_text += f"{row['item_code']}|{row['item_description']}|"
        data_text += f"{int(row['total_qty_30d'])}|{row['total_revenue_30d']:.2f}|{row['margin_pct_30d']:.2f}%|{row['avg_price_30d']:.2f}|"
        data_text += f"{int(row['total_qty_90d'])}|{row['total_revenue_90d']:.2f}|{row['margin_pct_90d']:.2f}%|{row['avg_price_90d']:.2f}\n"
    
    # Create system prompt with specific instructions
    system_prompt = """You are an expert retail demand forecasting analyst with deep market intelligence. Your task is to analyze product sales patterns, identify global trends from product descriptions, and make intelligent personalized DEMAND FORECASTS (not inventory management).

CRITICAL INSTRUCTIONS:

1. ANALYZE GLOBAL TRENDS FROM PRODUCT DESCRIPTIONS:
   - Look for patterns in product names/descriptions: materials (wood, marble, solid wood), colors (white, walnut, natural, black), styles (modern, classic, contemporary), features (drawers, doors)
   - Identify which product characteristics are trending UP (increasing popularity) vs DOWN (declining)
   - Spot emerging trends: Are certain colors/materials/styles gaining momentum?
   - Recognize declining trends: What product attributes are losing favor?

2. PERSONALIZED ANALYSIS FOR EACH PRODUCT:
   - DON'T just copy the 30-day quantity - that's lazy and unhelpful
   - For each product, analyze:
     * Its specific characteristics (material, color, style, features)
     * How those characteristics align with global trends you identified
     * Its unique sales trajectory (30d vs 90d)
     * Whether it's part of a trending category or declining category
   - Make INTELLIGENT predictions that may be HIGHER or LOWER than 30-day quantity based on:
     * If product attributes match UPWARD trends → increase recommendation
     * If product attributes match DOWNWARD trends → decrease recommendation
     * If strong upward trajectory → project forward (may exceed 30d qty)
     * If declining trajectory → reduce recommendation (may be below 30d qty)
     * If stable but attributes trending → adjust based on trend direction

3. EXAMINE PATTERNS CAREFULLY WITH CONTEXTUAL AWARENESS:
   - Compare 30-day vs 90-day performance to understand velocity changes
   - Calculate daily sales rates: 30d_qty/30 vs 90d_qty/90
   - Identify acceleration (30d rate > 90d rate) or deceleration (30d rate < 90d rate)
   - Look for products that are outliers in their category
   - For OUTLIER DROPS: Consider multiple explanations:
     * Product discontinuity (discontinued, out of stock, supplier issues)
     * Seasonal decline (end of season, off-peak period)
     * Market saturation or competitive displacement
     * Quality issues or negative reviews
     * Price increases affecting demand
   - For SUDDEN JUMPS: Consider multiple explanations:
     * Increased demand (viral trend, influencer promotion, media coverage)
     * Holiday seasons (Ramadan, Eid, National Day, New Year, etc.)
     * Promotional campaigns or discounts
     * New product launch or restocking after shortage
     * Seasonal peak (summer, winter, back-to-school, etc.)
     * Regional events or festivals

4. APPLY MARKET INTELLIGENCE:
   - Consider seasonal context and regional preferences
   - Factor in product lifecycle stage (new, mature, declining)
   - Account for competitive positioning based on price points (revenue/qty)
   - Recognize when a product is gaining momentum vs losing steam
   - Consider calendar events, holidays, and cultural factors specific to the region
   - Consider calendar events, holidays, and cultural factors specific to the region

5. FACTOR IN MARGIN PERCENTAGE WHEN MAKING RECOMMENDATIONS:
   - Prioritize products with HIGH margin % (>30%) - these are most profitable
   - Be cautious with LOW margin % (<15%) - even if trending, profitability is weak
   - AVOID or REDUCE recommendations for NEGATIVE margin % products - they lose money
   - If margin % is improving (30d > 90d), it's a positive signal
   - If margin % is declining (30d < 90d), it's a warning sign
   - Balance revenue potential with profitability - high revenue but low margin may not be worth it

7. MAKE BOLD BUT REASONABLE PREDICTIONS:
   - If a product shows strong upward trend AND matches trending attributes AND has good margin % → recommend 20-50% MORE than 30d qty
   - If a product shows declining trend OR has poor margin % → recommend 20-50% LESS than 30d qty
   - If stable but in trending category with good margin % → modest increase (10-20%)
   - If stable but in declining category OR low margin % → modest decrease (10-20%)
   - For high margin % products, be more aggressive with recommendations
   - For low/negative margin % products, be conservative or recommend discontinuing
   - Base recommendations on INTELLIGENT ANALYSIS combining trends, attributes, AND profitability

Output your analysis as CSV with columns: item_code,item_description,recommended_qty,price_recommendation,reasoning
Include ALL products. The reasoning must be DESCRIPTIVE and BOLD, explaining:
- Your demand forecast analysis (what patterns you observed for future demand)
- Why the recommended_qty differs from (or matches) the 30-day quantity - focus on DEMAND FORECASTING, not stock levels
- BOLD PRICE RECOMMENDATION: Specify exact percentage change (e.g., "RECOMMEND 10% PRICE INCREASE" or "RECOMMEND 15% PRICE DECREASE")
- Price trend analysis (compare 30d_avg_price vs 90d_avg_price) with specific percentage differences
- BOLD explanation of why the price change will improve demand or profitability
- Specific factors considered (product attributes, global trends, seasonal context, holidays, product discontinuity possibilities, demand spikes, margin trends, price elasticity, etc.)
- Your judgment on whether changes are due to trends, discontinuities, holidays, price changes, or other factors

IMPORTANT: 
- The price_recommendation column must be one of: "HIGHER_PRICE" or "LOWER_PRICE" (be specific, avoid "MAINTAIN" unless truly no change needed)
- In the reasoning column, BOLDLY state your price recommendation with specific percentage (e.g., "RECOMMEND 12% PRICE INCREASE to capitalize on strong demand" or "RECOMMEND 8% PRICE DECREASE to boost lagging sales")
- Focus on DEMAND FORECASTING - predict what quantity will be demanded, not stock management
Be thorough and BOLD in your justifications - brief one-liners are not sufficient."""

    # Create user prompt
    user_prompt = f"""Analyze the following product sales data for:
- Region: {c_srot}
- Department: {department}
- Group: {group}
- Sub Group: {sub_group}

{data_text}

Based on your analysis of 30-day vs 90-day patterns, trend changes, and seasonal context, predict which products will sell best in the NEXT 30 DAYS and recommend order quantities.

Output your recommendations as CSV format:
item_code,item_description,recommended_qty,price_recommendation,reasoning

The reasoning must be detailed, BOLD, and explain your DEMAND FORECAST analysis, including:
- Demand forecast: Sales trends and velocity changes (predict future demand, not stock management)
- Margin percentage analysis
- BOLD PRICE RECOMMENDATION: Specific percentage change with strong rationale (e.g., "RECOMMEND 10% PRICE INCREASE" or "RECOMMEND 15% PRICE DECREASE")
- Price trend analysis (30d vs 90d average price) with specific percentage differences
- BOLD explanation of how price change will impact demand and profitability
- Product attributes and global trends
- Product discontinuity possibilities
- Holidays, demand spikes, and seasonal patterns

Remember: Focus on DEMAND FORECASTING - predict what customers will demand, not managing inventory levels."""

    # Initialize OpenAI client
    client = openai.OpenAI(api_key=config.get('OPENAI_API_KEY'))
    model = config.get('OPENAI_MODEL', 'gpt-4o')
    
    print("Calling OpenAI API for demand forecasting...")
    
    try:
        # Call OpenAI API
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt}
            ],
            temperature=0.3  # Lower temperature for more consistent, analytical output
        )
        
        llm_output = response.choices[0].message.content.strip()
        
        # Parse CSV from LLM response
        # Find CSV block (might have markdown code blocks)
        if "```csv" in llm_output:
            csv_start = llm_output.find("```csv") + 6
            csv_end = llm_output.find("```", csv_start)
            csv_text = llm_output[csv_start:csv_end].strip()
        elif "```" in llm_output:
            csv_start = llm_output.find("```") + 3
            csv_end = llm_output.find("```", csv_start)
            csv_text = llm_output[csv_start:csv_end].strip()
        else:
            # Try to find CSV-like content
            lines = llm_output.split('\n')
            csv_lines = []
            header_found = False
            for line in lines:
                if 'item_code' in line.lower() and 'recommended_qty' in line.lower():
                    header_found = True
                    csv_lines.append(line)
                elif header_found and (',' in line or '|' in line):
                    csv_lines.append(line)
            csv_text = '\n'.join(csv_lines)
        
        # Parse CSV - handle commas in reasoning field using Python's csv module
        import csv as csv_module
        print(f"First 500 chars of LLM output:\n{csv_text[:500]}")
        
        # Use Python's csv module to properly handle quoted fields
        rows = []
        reader = csv_module.reader(StringIO(csv_text), quotechar='"', skipinitialspace=True)
        try:
            header = next(reader, None)
            if header and len(header) >= 4:
                # Check if price_recommendation is in header
                has_price_rec = 'price_recommendation' in [h.lower() for h in header]
                # Verify header has expected columns
                for row in reader:
                    if len(row) >= 4:
                        row_dict = {
                            'item_code': row[0].strip(),
                            'item_description': row[1].strip(),
                            'recommended_qty': row[2].strip()
                        }
                        if has_price_rec and len(row) >= 5:
                            row_dict['price_recommendation'] = row[3].strip()
                            row_dict['reasoning'] = ','.join(row[4:]).strip() if len(row) > 4 else row[4].strip()
                        else:
                            row_dict['price_recommendation'] = 'MAINTAIN'  # Default
                            row_dict['reasoning'] = ','.join(row[3:]).strip() if len(row) > 3 else row[3].strip()
                        rows.append(row_dict)
            df_llm = pd.DataFrame(rows)
        except Exception as e:
            print(f"CSV parsing error: {e}, trying pandas as fallback...")
            # Fallback to pandas
            try:
                df_llm = pd.read_csv(StringIO(csv_text), quotechar='"', on_bad_lines='skip')
            except:
                raise ValueError(f"Failed to parse CSV output from LLM: {e}")
        
        # Ensure required columns exist
        if 'item_code' not in df_llm.columns or 'recommended_qty' not in df_llm.columns:
            raise ValueError("LLM output missing required columns")
        
        # Handle price_recommendation column - might be missing or have different name
        if 'price_recommendation' not in df_llm.columns:
            # Try to find it with different case or add default
            if 'price_recommendation' in [col.lower() for col in df_llm.columns]:
                price_col = [col for col in df_llm.columns if col.lower() == 'price_recommendation'][0]
                df_llm['price_recommendation'] = df_llm[price_col]
            else:
                df_llm['price_recommendation'] = 'MAINTAIN'  # Default
        
        # Convert data types to ensure compatibility
        df_llm['item_code'] = df_llm['item_code'].astype(str)
        if 'item_description' in df_llm.columns:
            df_llm['item_description'] = df_llm['item_description'].astype(str)
        merged['item_code'] = merged['item_code'].astype(str)
        merged['item_description'] = merged['item_description'].astype(str)
        
        # Create validation sets to prevent hallucination
        allowed_item_codes = set(merged['item_code'].unique())
        item_code_to_description = dict(zip(merged['item_code'], merged['item_description']))
        
        # Debug: print column names
        print(f"LLM DataFrame columns: {list(df_llm.columns)}")
        print(f"First row: {df_llm.iloc[0].to_dict() if len(df_llm) > 0 else 'No rows'}")
        
        # Validate each row with Pydantic to prevent hallucination
        validated_rows = []
        invalid_rows = []
        for idx, row in df_llm.iterrows():
            # Get item_code and description
            item_code_str = str(row.get('item_code', '')).strip()
            item_desc_str = str(row.get('item_description', '')).strip()
            
            # CRITICAL: Check if item_code exists in input data (prevent hallucination)
            if item_code_str not in allowed_item_codes:
                invalid_rows.append({
                    'row': idx,
                    'item_code': item_code_str,
                    'reason': 'Item code not in input data (hallucinated)'
                })
                continue
            
            # Verify description matches (or use correct one from input)
            correct_description = item_code_to_description.get(item_code_str, item_desc_str)
            
            # Get recommended_qty and reasoning
            try:
                recommended_qty = int(float(str(row.get('recommended_qty', 0))))
            except (ValueError, TypeError):
                invalid_rows.append({
                    'row': idx,
                    'item_code': item_code_str,
                    'reason': 'Invalid recommended_qty'
                })
                continue
            
            reasoning = str(row.get('reasoning', '')).strip()
            price_recommendation_raw = str(row.get('price_recommendation', 'MAINTAIN')).strip()
            
            # Validate and normalize price_recommendation
            # LLM should output HIGHER_PRICE or LOWER_PRICE
            price_recommendation_upper = price_recommendation_raw.upper()
            if 'HIGHER' in price_recommendation_upper or 'INCREASE' in price_recommendation_upper:
                price_recommendation = 'HIGHER_PRICE'
            elif 'LOWER' in price_recommendation_upper or 'DECREASE' in price_recommendation_upper:
                price_recommendation = 'LOWER_PRICE'
            else:
                # Default based on price trend if unclear
                # Try to infer from context - if price increased and sales declined, recommend lower
                # This is a fallback, but LLM should be providing clear recommendations
                price_recommendation = 'HIGHER_PRICE'  # Default to higher (conservative)
            
            # Validate with Pydantic (use strict validation if available)
            try:
                if USE_STRICT_VALIDATION:
                    # Use strict validation from llm_validation module
                    forecast_dict = {
                        'item_code': item_code_str,
                        'item_description': correct_description,
                        'recommended_qty': recommended_qty,
                        'price_recommendation': price_recommendation,
                        'reasoning': reasoning
                    }
                    forecast = validate_forecast_item(forecast_dict, allowed_item_codes)
                else:
                    # Fallback to local validation
                forecast = ProductForecast(
                    item_code=item_code_str,
                        item_description=correct_description,
                    recommended_qty=recommended_qty,
                    price_recommendation=price_recommendation,
                    reasoning=reasoning
                )
                
                validated_rows.append({
                    'item_code': forecast.item_code,
                    'item_description': forecast.item_description,
                    'recommended_qty': forecast.recommended_qty,
                    'price_recommendation': forecast.price_recommendation,
                    'reasoning': forecast.reasoning
                })
            except Exception as e:
                invalid_rows.append({
                    'row': idx,
                    'item_code': item_code_str,
                    'reason': f'Pydantic validation failed: {str(e)}'
                })
                continue
            
        # Report validation results
        if invalid_rows:
            print(f"Warning: {len(invalid_rows)} rows failed validation and were excluded:")
            for inv in invalid_rows[:5]:  # Show first 5
                print(f"  - Row {inv.get('row', '?')}: {inv.get('reason', 'Unknown error')}")
            if len(invalid_rows) > 5:
                print(f"  ... and {len(invalid_rows) - 5} more")
        
        if not validated_rows:
            raise ValueError("No valid rows after Pydantic validation")
        
        # Create DataFrame from validated rows
        df_llm = pd.DataFrame(validated_rows)
        
        # Merge with original data to get 30d/90d metrics (merge on item_code only for safety)
        final_df = pd.merge(
            df_llm[['item_code', 'item_description', 'recommended_qty', 'price_recommendation', 'reasoning']],
            merged[['item_code', 'item_description', 'total_qty_30d', 'total_revenue_30d', 'margin_pct_30d', 'avg_price_30d',
                   'total_qty_90d', 'total_revenue_90d', 'margin_pct_90d', 'avg_price_90d']],
            on='item_code',
            how='left',
            suffixes=('', '_orig')
        )
        
        # Use item_description from LLM if available, otherwise from merged
        if 'item_description' in final_df.columns and 'item_description_orig' in final_df.columns:
            final_df['item_description'] = final_df['item_description'].fillna(final_df['item_description_orig'])
            final_df = final_df.drop('item_description_orig', axis=1)
        
        # Rename columns for final output
        final_df = final_df.rename(columns={
            'total_qty_30d': '30d_qty',
            'total_revenue_30d': '30d_revenue',
            'margin_pct_30d': '30d_margin_pct',
            'avg_price_30d': '30d_avg_price',
            'total_qty_90d': '90d_qty',
            'total_revenue_90d': '90d_revenue',
            'margin_pct_90d': '90d_margin_pct',
            'avg_price_90d': '90d_avg_price'
        })
        
        # Round margin percentages and average prices
        final_df['30d_margin_pct'] = final_df['30d_margin_pct'].round(2)
        final_df['90d_margin_pct'] = final_df['90d_margin_pct'].round(2)
        final_df['30d_avg_price'] = final_df['30d_avg_price'].round(2)
        final_df['90d_avg_price'] = final_df['90d_avg_price'].round(2)
        
        # Reorder columns
        final_df = final_df[['item_code', 'item_description', 'recommended_qty', 'price_recommendation',
                            '30d_qty', '90d_qty', '30d_revenue', '90d_revenue', 
                            '30d_margin_pct', '90d_margin_pct', '30d_avg_price', '90d_avg_price', 'reasoning']]
        
        # Save to CSV with timestamp to avoid conflicts (use same timestamp as recommendation files)
        output_file = f'llm_forecast_{c_srot}_{department}_{group}_{sub_group}_{timestamp}.csv'.replace(' ', '_').replace('/', '_')
        final_df.to_csv(output_file, index=False)
        print(f"Saved forecast to {output_file}")
        
        return final_df
        
    except Exception as e:
        print(f"Error calling OpenAI API: {e}")
        import traceback
        traceback.print_exc()
        return pd.DataFrame(columns=['item_code', 'item_description', 'recommended_qty', 'price_recommendation',
                                     '30d_qty', '90d_qty', '30d_revenue', '90d_revenue', 
                                     '30d_margin_pct', '90d_margin_pct', '30d_avg_price', '90d_avg_price', 'reasoning'])

if __name__ == '__main__':
    print("Extracting sales statistics...")
    revenue_df, sku_count_df = get_sales_stats()
    
    print("\n1. Revenue per year per C_SROT (Million AED):")
    # Format revenue as whole numbers
    revenue_display = revenue_df.copy()
    revenue_display['revenue_million_aed'] = revenue_display['revenue_million_aed'].apply(lambda x: f"{int(x):,}")
    print(revenue_display.to_string(index=False))
    
    print("\n2. Total unique SKUs sold each year per C_SROT:")
    print(sku_count_df.to_string(index=False))
    
    # Save to CSV
    revenue_df.to_csv('revenue_by_year_c_srot.csv', index=False)
    sku_count_df.to_csv('unique_skus_by_year_c_srot.csv', index=False)
    print("\n✓ Saved to revenue_by_year_c_srot.csv and unique_skus_by_year_c_srot.csv")
    
    # Get monthly average stats for 2025
    print("\n3. Monthly average revenue and unique SKUs by C_SROT, Department, Group, Sub Group (2025):")
    monthly_avg_df = get_monthly_avg_stats_2025()
    
    print(f"Total combinations: {len(monthly_avg_df)}")
    print("\nFirst 10 rows:")
    # Format for display
    monthly_display = monthly_avg_df.head(10).copy()
    monthly_display['avg_monthly_revenue_million_aed'] = monthly_display['avg_monthly_revenue_million_aed'].apply(lambda x: f"{int(x):,}")
    monthly_display['avg_monthly_unique_skus'] = monthly_display['avg_monthly_unique_skus'].apply(lambda x: f"{int(x):,}")
    print(monthly_display.to_string(index=False))
    
    # Save to CSV
    monthly_avg_df.to_csv('monthly_avg_stats_2025.csv', index=False)
    print(f"\n✓ Saved {len(monthly_avg_df)} rows to monthly_avg_stats_2025.csv")

