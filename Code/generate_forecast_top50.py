"""
End-to-end script to generate 4-month monthly forecast for top 50 SKUs.

This script:
1. Reads top 50 SKUs from top_50_core_items.csv
2. Gets SKU details grouped from SKU master
3. Checks keyword mapper for important keywords (score > 0.15)
4. Generates 4-month forecast using LLM, seasonal intelligence, and trend intelligence
5. Outputs one line per SKU with all required information
"""
import pandas as pd
import psycopg2
import json
import re
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict
import sys
import openai
import anthropic
try:
    from openpyxl.styles import PatternFill, Border, Side, Font, Alignment
    from openpyxl.utils import get_column_letter
except ImportError:
    print("Warning: openpyxl not installed. Excel formatting will be limited. Install with: pip install openpyxl")

# Add Misc_Code to path to import extract_keywords function
sys.path.append(str(Path(__file__).parent.parent / 'Misc_Code'))
from extract_keywords import extract_keywords_from_description

# Territories
TERRITORIES = ['KSA', 'UAE', 'OMN', 'QTR']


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


def get_next_4_months():
    """Get the next 4 months starting from October (since last data is September)."""
    # Last data is September, so forecast window is Oct, Nov, Dec, Jan
    months = []
    month_names = ['January', 'February', 'March', 'April', 'May', 'June',
                   'July', 'August', 'September', 'October', 'November', 'December']
    month_abbrevs = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
                     'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
    
    # Start from October (month 10)
    start_month = 10
    current_year = datetime.now().year
    
    for i in range(4):
        month_num = start_month + i
        if month_num > 12:
            month_num = month_num - 12
            year = current_year + 1
        else:
            year = current_year
        
        months.append({
            'month_num': month_num,
            'month_name': month_names[month_num - 1],
            'month_abbrev': month_abbrevs[month_num - 1],
            'year': year,
            'column_name': f"{month_abbrevs[month_num - 1]}_{str(year)[-2:]}"  # e.g., Oct_25, Jan_26
        })
    
    return months


def load_keyword_mapper():
    """Load keyword revenue mapping."""
    keyword_path = Path(__file__).parent.parent / 'Artifacts' / 'keyword_revenue_mapping_top50.csv'
    if keyword_path.exists():
        df = pd.read_csv(keyword_path)
        return dict(zip(df['keyword'], df['score']))
    return {}


def check_keyword_safety(description, keyword_mapper):
    """
    Check if keywords in description have scores > 0.15.
    Returns True if we should play safe (min/max score > 0.15).
    """
    if not description or not keyword_mapper:
        return False
    
    # Extract keywords from description
    try:
        keywords = extract_keywords_from_description(description)
        keyword_scores = []
        
        for keyword_phrase, _ in keywords:
            keyword_lower = keyword_phrase.lower().strip()
            if keyword_lower in keyword_mapper:
                keyword_scores.append(keyword_mapper[keyword_lower])
        
        if keyword_scores:
            min_score = min(keyword_scores)
            max_score = max(keyword_scores)
            return max_score > 0.15  # Play safe if max score > 0.15
    except Exception as e:
        print(f"  Warning: Error checking keywords: {e}")
    
    return False


def calculate_baseline_forecast(qty_30d, qty_90d):
    """
    Calculate baseline monthly forecast based on recent sales trends.
    
    Args:
        qty_30d: Quantity sold in last 30 days
        qty_90d: Quantity sold in last 90 days
    
    Returns:
        dict: Baseline monthly forecast
    """
    # Calculate daily rates
    daily_rate_30d = qty_30d / 30.0 if qty_30d > 0 else 0
    daily_rate_90d = qty_90d / 90.0 if qty_90d > 0 else 0
    
    # Use 30d rate if available (more recent), otherwise use 90d rate
    if daily_rate_30d > 0:
        base_daily_rate = daily_rate_30d
        # Check if there's acceleration (30d > 90d average)
        if daily_rate_30d > daily_rate_90d * 1.1:
            # Accelerating trend - use weighted average
            base_daily_rate = (daily_rate_30d * 0.7) + (daily_rate_90d * 0.3)
    else:
        base_daily_rate = daily_rate_90d
    
    # Calculate monthly baseline (30 days per month)
    monthly_baseline = base_daily_rate * 30
    
    return {
        'daily_rate_30d': daily_rate_30d,
        'daily_rate_90d': daily_rate_90d,
        'base_daily_rate': base_daily_rate,
        'monthly_baseline': monthly_baseline,
        'qty_30d': qty_30d,
        'qty_90d': qty_90d
    }


def clean_json_string(json_str):
    """
    Clean JSON string to remove invalid control characters and fix common issues.
    
    Args:
        json_str: Raw JSON string from LLM
        
    Returns:
        str: Cleaned JSON string ready for parsing
    """
    # Step 1: Remove invalid control characters (keep only \n, \r, \t)
    # Control characters 0x00-0x1F except 0x09 (tab), 0x0A (newline), 0x0D (carriage return)
    json_str = re.sub(r'[\x00-\x08\x0B\x0C\x0E-\x1F]', '', json_str)
    
    # Step 2: Fix trailing commas
    json_str = re.sub(r',\s*}', '}', json_str)
    json_str = re.sub(r',\s*]', ']', json_str)
    
    # Step 3: Escape unescaped newlines in string values (but not in the JSON structure itself)
    # This is tricky - we need to escape newlines that are inside string values
    # We'll do this by finding string values and escaping newlines within them
    # Use a regex to find string values and escape newlines
    def escape_newlines_in_strings(match):
        # This matches a JSON string value (content between quotes)
        content = match.group(1)
        # Escape newlines, carriage returns, and tabs
        content = content.replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t')
        return f'"{content}"'
    
    # Match JSON string values: "..." but be careful with escaped quotes
    # Simple approach: replace newlines that are clearly inside string values
    # We'll do this more carefully by parsing character by character
    result = []
    in_string = False
    escape_next = False
    i = 0
    while i < len(json_str):
        char = json_str[i]
        
        if escape_next:
            result.append(char)
            escape_next = False
        elif char == '\\':
            result.append(char)
            escape_next = True
        elif char == '"':
            result.append(char)
            in_string = not in_string
        elif in_string:
            # Inside a string value
            if char == '\n':
                result.append('\\n')
            elif char == '\r':
                result.append('\\r')
            elif char == '\t':
                result.append('\\t')
            elif ord(char) < 32:  # Any other control character
                result.append(' ')  # Replace with space
            else:
                result.append(char)
        else:
            # Outside string - keep as is
            result.append(char)
        i += 1
    
    return ''.join(result)


def load_quantile_master():
    """Load quantile master table for receipt quantity reference."""
    quantile_path = Path(__file__).parent.parent / 'Artifacts' / 'quantile_master_csrot_department.csv'
    if quantile_path.exists():
        df = pd.read_csv(quantile_path)
        # Create a lookup dictionary: (c_srot, department) -> quantiles
        quantile_dict = {}
        for _, row in df.iterrows():
            key = (row['c_srot'], row['department'])
            quantile_dict[key] = {
                'q25': row['q25'],
                'q50': row['q50'],
                'q75': row['q75'],
                'q100': row['q100'],
                'mean': row['mean'],
                'receipt_count': row['receipt_count']
            }
        return quantile_dict
    return {}


def get_llm_forecast(description, sales_history_by_territory, baseline_forecast, seasonal_info, trend_info, keyword_safe, next_4_months, department, quantile_master, stock_by_territory, cost_sales_margin):
    """
    Generate LLM forecast for next 4 months, grounded in historical sales data and quantile constraints.
    
    Args:
        description: Product description
        sales_history_by_territory: Sales data by territory
        baseline_forecast: Calculated baseline forecast from historical data
        seasonal_info: Seasonal intelligence
        trend_info: Trend intelligence
        keyword_safe: Boolean indicating if keywords suggest playing safe
        next_4_months: List of next 4 months info
        department: Department name for quantile lookup
        quantile_master: Dictionary mapping (territory, department) to quantile data
        stock_by_territory: Dictionary mapping territory to current stock levels
        cost_sales_margin: Dictionary with avg_cost, avg_sales, avg_margin_pct
    
    Returns:
        dict: Forecast data with reasoning, validated against quantile constraints
    """
    config = load_config()
    llm_provider = config.get('LLM_PROVIDER', 'openai')
    
    # Calculate total baseline
    total_baseline = baseline_forecast['monthly_baseline'] * 4
    
    # Prepare detailed sales history
    sales_detail = "Historical Sales Data:\n"
    sales_detail += f"  Last 30 days: {baseline_forecast['qty_30d']:.0f} units ({baseline_forecast['daily_rate_30d']:.2f} units/day)\n"
    sales_detail += f"  Last 90 days: {baseline_forecast['qty_90d']:.0f} units ({baseline_forecast['daily_rate_90d']:.2f} units/day)\n"
    sales_detail += f"  Calculated monthly baseline: {baseline_forecast['monthly_baseline']:.0f} units/month\n"
    sales_detail += f"  Calculated 4-month baseline: {total_baseline:.0f} units\n"
    
    # Territory breakdown with stock information
    sales_detail += "\nBy Territory (with current stock levels):\n"
    for territory, data in sales_history_by_territory.items():
        stock_qty = stock_by_territory.get(territory, 0)
        sales_detail += f"  {territory}: 30d={data['qty_30d']:.0f}, 90d={data['qty_90d']:.0f}, Current Stock={stock_qty:.0f} units\n"
        # Add note about potential out-of-stock impact
        if stock_qty == 0 and data['qty_30d'] == 0 and data['qty_90d'] > 0:
            sales_detail += f"    [WARNING] {territory} has ZERO stock but had sales in past 90 days - likely OUT OF STOCK, recent low sales may be due to stockout\n"
        elif stock_qty == 0 and data['qty_90d'] == 0:
            sales_detail += f"    Note: {territory} has ZERO stock and no recent sales - may be new market or discontinued\n"
    
    # Add quantile reference data for informational purposes only (NOT for constraining forecasts)
    quantile_info = "\n" + "="*80 + "\n"
    quantile_info += "RECEIPT QUANTITY QUANTILES - REFERENCE INFORMATION ONLY\n"
    quantile_info += "="*80 + "\n"
    quantile_info += "These quantiles represent HISTORICAL RECEIPT PATTERNS for this department/territory.\n"
    quantile_info += "This information is provided for REFERENCE ONLY - do NOT let it bias your demand forecast.\n"
    quantile_info += "Forecast based on actual demand patterns, seasonal intelligence, and trends.\n\n"
    
    territories_found = False
    
    for territory in TERRITORIES:
        key = (territory, department)
        if key in quantile_master:
            q_data = quantile_master[key]
            q25, q50, q75, q100 = q_data['q25'], q_data['q50'], q_data['q75'], q_data['q100']
            mean = q_data['mean']
            receipt_count = q_data['receipt_count']
            
            quantile_info += f"{territory} (based on {receipt_count:,} historical order receipts):\n"
            quantile_info += f"  - 25th percentile: {q25:.0f} units\n"
            quantile_info += f"  - 50th percentile (median): {q50:.0f} units\n"
            quantile_info += f"  - 75th percentile: {q75:.0f} units\n"
            quantile_info += f"  - 100th percentile (max): {q100:.0f} units\n"
            quantile_info += f"  - Average: {mean:.0f} units\n\n"
            
            territories_found = True
    
    if not territories_found:
        quantile_info += "  (No quantile data available for this department/territory combination)\n"
    
    quantile_info += "="*80 + "\n"
    
    # Prepare prompt with strong constraints - emphasize SKU master data
    prompt = f"""You are a demand forecasting analyst. Generate a REALISTIC 4-month demand forecast based on SKU MASTER DERIVED PAST SALES DATA.

Product Description: {description}

{sales_detail}

{quantile_info}

IMPORTANT: All historical sales data above is derived from SKU master table (sales_by_territory field). 
This includes:
- Last 30 days and 90 days quantities by territory (KSA, UAE, OMN, QTR)
- Daily sales rates calculated from this SKU master data
- Monthly baseline projections derived from these historical patterns
- Current stock levels by territory (shown above)

CRITICAL: STOCK AVAILABILITY ANALYSIS
- If a territory shows ZERO stock but had sales in the past 90 days, this indicates OUT OF STOCK situation
- Low or zero recent sales (30 days) combined with zero stock likely means the product is OUT OF STOCK, not that demand has disappeared
- When stock is zero but historical sales exist, you should forecast based on historical demand patterns, NOT recent low sales
- Example: If UAE has 0 stock but had 50 units sold in past 90 days, forecast should reflect the historical demand (50/3 = ~17 units/month), not the recent 0 sales

Seasonal Intelligence: {seasonal_info}

Trend Intelligence: {trend_info}

Keyword Safety Indicator: {'HIGH - Play safe, these keywords are associated with significant revenue' if keyword_safe else 'NORMAL'}

FINANCIAL METRICS (CRITICAL FOR DECISION MAKING):
- Average Cost Price: {cost_sales_margin.get('avg_cost', 0):.2f} AED
- Average Sales Price: {cost_sales_margin.get('avg_sales', 0):.2f} AED
- Average Margin %: {cost_sales_margin.get('avg_margin_pct', 0):.2f}%
- Historical Margin Analysis (based on past sales data):
  * High margin (>50%): Product is highly profitable, can be more aggressive in forecasting if demand signals are strong
  * Medium margin (25-50%): Balanced approach - forecast conservatively unless strong demand signals
  * Low margin (10-25%): Be conservative - focus on high-confidence demand, avoid over-forecasting
  * Very low margin (<10%): Be very conservative - minimize forecast unless clear recovery signals
  * Negative margin: Be extremely conservative - only forecast if there's strong evidence of demand recovery

FORECASTING APPROACH:
1. ANALYZE PRODUCT-SEASONAL ALIGNMENT: 
   - Compare the product description attributes (materials, colors, styles, features) with seasonal intelligence for each month
   - Identify which months the product is likely to perform better/worse based on seasonal preferences
   - Example: "Product has white color and modern style -> aligns with Month X seasonal preference for light colors and contemporary designs"

2. ANALYZE PRODUCT-TREND ALIGNMENT:
   - Compare product attributes with global trends
   - Determine if product aligns with current market trends (increase forecast) or not (decrease forecast)
   - Example: "Product features [X] which aligns with trend of [Y] -> slight increase justified"

3. FORECASTING METHODOLOGY:
   - START FROM BASELINE (historical average from SKU master)
   - Apply seasonal adjustments based on product-seasonal alignment (typically ±20-50% from baseline per month)
   - Apply trend adjustments based on product-trend alignment (typically ±10-30% from baseline)
   - Consider stock availability: if zero stock but historical sales exist, forecast should reflect true demand potential
   - If keyword safety is HIGH, be slightly more conservative (reduce by 10-20%)
   - MARGIN-BASED DECISION MAKING (CRITICAL - USE HISTORICAL MARGIN DATA):
     * High margin products (>50%): Can be more aggressive if seasonal/trend signals are strong
     * Medium margin products (25-50%): Balanced approach - moderate adjustments based on signals
     * Low margin products (10-25%): Be conservative - only increase forecast with strong evidence
     * Very low margin products (<10%): Be very conservative - minimize forecast unless clear recovery signals
     * Negative margin: Extremely conservative - minimize forecast unless clear recovery signals
     * IMPORTANT: Explicitly consider the historical margin % ({cost_sales_margin.get('avg_margin_pct', 0):.2f}%) when making forecasting decisions
   - DO NOT let quantile information bias your forecast - forecast based on actual demand patterns
   - For each country, monthly forecasts should be within 0.3x to 3.0x of that country's historical monthly average
   - Total 4-month forecast per country should be within 0.3x to 3.0x of that country's 4-month baseline

IMPORTANT: 
- Quantile information is provided for REFERENCE ONLY - do NOT constrain your forecasts based on it
- Forecast based on actual demand patterns, seasonal intelligence, and trends
- The quantile data will be used later for rationalization, not for constraining your demand forecast

Forecast the next 4 months for EACH COUNTRY (KSA, UAE, OMN, QTR):
- Month 1: {next_4_months[0]['month_name']} {next_4_months[0]['year']}
- Month 2: {next_4_months[1]['month_name']} {next_4_months[1]['year']}
- Month 3: {next_4_months[2]['month_name']} {next_4_months[2]['year']}
- Month 4: {next_4_months[3]['month_name']} {next_4_months[3]['year']}

Provide your forecast as JSON with country-wise breakdown:
{{
    "ksa": {{
        "month1_qty": <number - based on KSA historical data>,
        "month2_qty": <number - based on KSA historical data>,
        "month3_qty": <number - based on KSA historical data>,
        "month4_qty": <number - based on KSA historical data>,
        "total_4month": <sum of month1-4>
    }},
    "uae": {{
        "month1_qty": <number - based on UAE historical data>,
        "month2_qty": <number - based on UAE historical data>,
        "month3_qty": <number - based on UAE historical data>,
        "month4_qty": <number - based on UAE historical data>,
        "total_4month": <sum of month1-4>
    }},
    "omn": {{
        "month1_qty": <number - based on OMN historical data>,
        "month2_qty": <number - based on OMN historical data>,
        "month3_qty": <number - based on OMN historical data>,
        "month4_qty": <number - based on OMN historical data>,
        "total_4month": <sum of month1-4>
    }},
    "qtr": {{
        "month1_qty": <number - based on QTR historical data>,
        "month2_qty": <number - based on QTR historical data>,
        "month3_qty": <number - based on QTR historical data>,
        "month4_qty": <number - based on QTR historical data>,
        "total_4month": <sum of month1-4>
    }},
    "total_4month_demand": <sum across all countries>,
    "reasoning": "<Your reasoning MUST follow this structure:

OVERALL APPROACH:
1. Overall forecasting strategy: Explain your general approach to forecasting this product
2. Historical margin analysis (REQUIRED): Analyze the historical margin % ({cost_sales_margin.get('avg_margin_pct', 0):.2f}%) and explicitly explain how it influenced your forecasting decisions:
   - If high margin (>50%): Explain how this allowed for more aggressive forecasting and why
   - If medium margin (25-50%): Explain how this required balanced approach and how you applied it
   - If low margin (10-25%): Explain how this required conservative forecasting and what adjustments you made
   - If very low margin (<10%): Explain how this required very conservative approach and how you minimized risk
   - If negative margin: Explain how this required extremely conservative approach and what precautions you took
   - MUST explicitly state: "Given the historical margin of X%, I [increased/decreased/maintained] the forecast because..."
3. Product-seasonal alignment: How the product description attributes relate to seasonal intelligence across all months
4. Product-trend alignment: How global trends apply to this specific product
5. Stock availability considerations: Overall assessment of stock levels and their impact on demand
6. Keyword safety impact: If keyword safety is HIGH, explain how it affects your forecast

DETAILED ANALYSIS BY COUNTRY:
For EACH country (KSA, UAE, OMN, QTR), provide:
1. Historical performance: Summarize 30d/90d sales and baseline for this country
2. Stock situation: Current stock level and whether it indicates out-of-stock
3. Seasonal adjustments: How seasonal patterns for each month affect this country's forecast
4. Trend adjustments: How global trends affect this country's forecast
5. Monthly forecast rationale: Explain the forecast for each of the 4 months, including:
   - Month 1: [month name] - [rationale]
   - Month 2: [month name] - [rationale]
   - Month 3: [month name] - [rationale]
   - Month 4: [month name] - [rationale]
6. Country summary: Total 4-month forecast and key factors driving it

Use clear, layman-friendly language. Structure it as:
- OVERALL APPROACH: [your overall approach]
- KSA ANALYSIS: [detailed KSA analysis]
- UAE ANALYSIS: [detailed UAE analysis]
- OMN ANALYSIS: [detailed OMN analysis]
- QTR ANALYSIS: [detailed QTR analysis]>"
}}
"""
    
    try:
        if llm_provider == 'openai':
            client = openai.OpenAI(api_key=config.get('OPENAI_API_KEY'))
            response = client.chat.completions.create(
                model=config.get('OPENAI_MODEL', 'gpt-4o'),
                messages=[
                    {"role": "system", "content": "You are an expert demand forecasting analyst."},
                    {"role": "user", "content": prompt}
                ],
                temperature=0.3
            )
            result_text = response.choices[0].message.content
        else:  # claude
            client = anthropic.Anthropic(api_key=config.get('CLAUDE_API_KEY'))
            response = client.messages.create(
                model=config.get('CLAUDE_MODEL', 'claude-3-5-sonnet-20240620'),
                max_tokens=2000,
                messages=[
                    {"role": "user", "content": prompt}
                ]
            )
            result_text = response.content[0].text
        
        # Parse JSON from response
        # Step 1: Extract JSON from markdown code blocks if present
        if '```json' in result_text:
            result_text = result_text.split('```json')[1].split('```')[0].strip()
        elif '```' in result_text:
            result_text = result_text.split('```')[1].split('```')[0].strip()
        
        # Step 2: Clean JSON string to handle control characters and other issues
        result_text = clean_json_string(result_text)
        
        # Step 3: Try to parse JSON
        try:
            forecast_data = json.loads(result_text)
        except json.JSONDecodeError as e:
            # If parsing still fails, try to extract just the JSON object
            json_start = result_text.find('{')
            json_end = result_text.rfind('}') + 1
            if json_start >= 0 and json_end > json_start:
                result_text = result_text[json_start:json_end]
                # Clean again
                result_text = clean_json_string(result_text)
                try:
                    forecast_data = json.loads(result_text)
                except json.JSONDecodeError as e2:
                    # If still failing, raise with helpful error message
                    raise json.JSONDecodeError(
                        f"Failed to parse LLM JSON response after cleanup. "
                        f"Original error: {str(e)}. "
                        f"Second attempt error: {str(e2)}. "
                        f"Response length: {len(result_text)}. "
                        f"Please check LLM response format.",
                        result_text,
                        e2.pos if hasattr(e2, 'pos') else 0
                    )
            else:
                raise json.JSONDecodeError(
                    f"Failed to find valid JSON object in LLM response. "
                    f"Error: {str(e)}",
                    result_text,
                    e.pos if hasattr(e, 'pos') else 0
                )
        
        # Ensure all territories are present and round values
        territories = ['ksa', 'uae', 'omn', 'qtr']
        territory_mapping = {'ksa': 'KSA', 'uae': 'UAE', 'omn': 'OMN', 'qtr': 'QTR'}
        
        for territory in territories:
            if territory not in forecast_data:
                # Initialize if missing
                forecast_data[territory] = {
                    'month1_qty': 0,
                    'month2_qty': 0,
                    'month3_qty': 0,
                    'month4_qty': 0,
                    'total_4month': 0
                }
            
            # Round to integers
            forecast_data[territory]['month1_qty'] = round(forecast_data[territory].get('month1_qty', 0))
            forecast_data[territory]['month2_qty'] = round(forecast_data[territory].get('month2_qty', 0))
            forecast_data[territory]['month3_qty'] = round(forecast_data[territory].get('month3_qty', 0))
            forecast_data[territory]['month4_qty'] = round(forecast_data[territory].get('month4_qty', 0))
            
            # Recalculate total for territory
            forecast_data[territory]['total_4month'] = (
                forecast_data[territory]['month1_qty'] + 
                forecast_data[territory]['month2_qty'] + 
                forecast_data[territory]['month3_qty'] + 
                forecast_data[territory]['month4_qty']
            )
        
        # Calculate total across all countries
        forecast_data['total_4month_demand'] = sum(forecast_data[t]['total_4month'] for t in territories)
        
        return forecast_data
        
    except Exception as e:
        print(f"  Warning: LLM forecast error: {e}")
        # Return baseline forecast as fallback (country-wise)
        fallback_forecast = {
            "ksa": {"month1_qty": 0, "month2_qty": 0, "month3_qty": 0, "month4_qty": 0, "total_4month": 0},
            "uae": {"month1_qty": 0, "month2_qty": 0, "month3_qty": 0, "month4_qty": 0, "total_4month": 0},
            "omn": {"month1_qty": 0, "month2_qty": 0, "month3_qty": 0, "month4_qty": 0, "total_4month": 0},
            "qtr": {"month1_qty": 0, "month2_qty": 0, "month3_qty": 0, "month4_qty": 0, "total_4month": 0},
            "total_4month_demand": 0,
            "reasoning": f"Using baseline forecast from SKU master historical data. LLM error: {str(e)}"
        }
        
        # Calculate baseline per country
        for territory in ['KSA', 'UAE', 'OMN', 'QTR']:
            territory_lower = territory.lower()
            territory_data = sales_history_by_territory.get(territory, {})
            territory_qty_30d = territory_data.get('qty_30d', 0)
            territory_qty_90d = territory_data.get('qty_90d', 0)
            territory_baseline = calculate_baseline_forecast(territory_qty_30d, territory_qty_90d)
            monthly_baseline = territory_baseline['monthly_baseline']
            
            fallback_forecast[territory_lower]['month1_qty'] = round(monthly_baseline)
            fallback_forecast[territory_lower]['month2_qty'] = round(monthly_baseline)
            fallback_forecast[territory_lower]['month3_qty'] = round(monthly_baseline)
            fallback_forecast[territory_lower]['month4_qty'] = round(monthly_baseline)
            fallback_forecast[territory_lower]['total_4month'] = round(monthly_baseline * 4)
        
        fallback_forecast['total_4month_demand'] = sum(fallback_forecast[t]['total_4month'] for t in ['ksa', 'uae', 'omn', 'qtr'])
        
        return fallback_forecast


def get_seasonal_intelligence(month_num, c_srot, department, group, sub_group, conn):
    """
    Get seasonal intelligence for a specific month by querying historical sales data.
    
    Args:
        month_num: Month number (1-12)
        c_srot: Territory code (KSA, UAE, OMN, QTR)
        department: Department name
        group: Product group
        sub_group: Product sub-group
        conn: Database connection
    
    Returns:
        str: Seasonal intelligence summary for the month
    """
    try:
        cur = conn.cursor()
        
        # Query top items for this month in this segment
        query = """
            SELECT 
                item_description,
                SUM(sales_aed) as total_revenue,
                SUM(ordered_qty) as total_qty
            FROM furplan_sales
            WHERE c_srot = %s 
              AND department = %s 
              AND "group" = %s 
              AND sub_group = %s
              AND EXTRACT(MONTH FROM order_date) = %s
            GROUP BY item_description
            HAVING SUM(ordered_qty) >= 1 AND SUM(sales_aed) >= 100
            ORDER BY (SUM(sales_aed) + SUM(ordered_qty) * 100) DESC
            LIMIT 30
        """
        
        cur.execute(query, (c_srot, department, group, sub_group, month_num))
        results = cur.fetchall()
        cur.close()
        
        if not results:
            # Fallback to generic seasonal pattern
            month_names = {
                1: "January", 2: "February", 3: "March", 4: "April",
                5: "May", 6: "June", 7: "July", 8: "August",
                9: "September", 10: "October", 11: "November", 12: "December"
            }
            return f"{month_names.get(month_num, 'Month')} - Standard seasonal pattern (no historical data available for this segment)"
        
        # Extract product descriptions
        descriptions = [row[0] for row in results if row[0]]
        
        # Analyze patterns in descriptions
        # Look for common themes: materials, colors, styles
        all_text = ' '.join(descriptions).lower()
        
        # Common materials
        materials = ['wood', 'metal', 'fabric', 'leather', 'glass', 'marble', 'plastic', 'rattan', 'wicker']
        found_materials = [m for m in materials if m in all_text]
        
        # Common colors
        colors = ['white', 'black', 'brown', 'grey', 'gray', 'beige', 'walnut', 'natural', 'cream', 'ivory']
        found_colors = [c for c in colors if c in all_text]
        
        # Common styles
        styles = ['modern', 'classic', 'contemporary', 'traditional', 'minimalist', 'luxury', 'rustic']
        found_styles = [s for s in styles if s in all_text]
        
        month_names = {
            1: "January", 2: "February", 3: "March", 4: "April",
            5: "May", 6: "June", 7: "July", 8: "August",
            9: "September", 10: "October", 11: "November", 12: "December"
        }
        
        # Build intelligence summary
        summary_parts = [f"{month_names.get(month_num, 'Month')} Seasonal Intelligence:"]
        summary_parts.append(f"Based on analysis of top {len(descriptions)} selling items in this segment:")
        
        if found_materials:
            summary_parts.append(f"Popular materials: {', '.join(found_materials[:5])}")
        if found_colors:
            summary_parts.append(f"Popular colors: {', '.join(found_colors[:5])}")
        if found_styles:
            summary_parts.append(f"Popular styles: {', '.join(found_styles[:3])}")
        
        # Add month-specific context
        month_context = {
            1: "Post-holiday period, typically lower demand, focus on value and functionality",
            2: "Valentine's season, moderate demand, romantic and elegant styles perform well",
            3: "Spring season begins, increasing demand, fresh colors and modern designs",
            4: "Spring peak, high demand, outdoor and seasonal items popular",
            5: "Pre-summer, moderate demand, transition to summer styles",
            6: "Summer begins, moderate demand, light colors and airy designs",
            7: "Summer peak, high demand, outdoor furniture and cooling materials",
            8: "Summer continues, moderate demand, back-to-school preparations",
            9: "Back to school, moderate demand, functional and practical items",
            10: "Fall season, moderate demand, warm colors and cozy styles",
            11: "Pre-holiday, high demand, gift items and premium products",
            12: "Holiday season, peak demand, luxury items and complete sets"
        }
        summary_parts.append(month_context.get(month_num, "Standard seasonal pattern"))
        
        return " | ".join(summary_parts)
        
    except Exception as e:
        # Fallback to generic
        month_names = {
            1: "January", 2: "February", 3: "March", 4: "April",
            5: "May", 6: "June", 7: "July", 8: "August",
            9: "September", 10: "October", 11: "November", 12: "December"
        }
        return f"{month_names.get(month_num, 'Month')} - Standard seasonal pattern (error: {str(e)})"


def get_trend_intelligence():
    """Get trend intelligence."""
    # Simplified trend intelligence
    # In production, this would load from generated trend intelligence files
    return "Current market trends show preference for modern designs, neutral colors, and functional storage solutions."


def parse_stock_by_territory(stock_json_str):
    """Parse stock_by_territory JSON."""
    try:
        stock_data = json.loads(stock_json_str)
        result = {}
        for territory in TERRITORIES:
            if territory in stock_data:
                territory_data = stock_data[territory]
                if isinstance(territory_data, dict) and 'stock_qty' in territory_data:
                    try:
                        result[territory] = int(float(territory_data['stock_qty']))
                    except (ValueError, TypeError):
                        result[territory] = 0
                else:
                    result[territory] = 0
            else:
                result[territory] = 0
        return result
    except (json.JSONDecodeError, TypeError):
        return {t: 0 for t in TERRITORIES}


def get_avg_cost_sales_margin(item_code, conn):
    """Get average cost, sales, and margin % from furplan_sales table."""
    try:
        cur = conn.cursor()
        
        # First, try to find the correct column names by querying table structure
        # Try common variations of column names
        possible_cost_cols = ['cost_aed', 'cost', 'cost_price', 'unit_cost', 'cost_price_aed']
        possible_sales_cols = ['sales_aed', 'sales', 'sales_price', 'unit_price', 'selling_price', 'sales_price_aed']
        possible_item_cols = ['item_code', 'itemcode', 'item', 'product_code', 'sku']
        
        # Query to get actual column names
        cur.execute("""
            SELECT column_name 
            FROM information_schema.columns 
            WHERE table_name = 'furplan_sales'
            ORDER BY ordinal_position
        """)
        actual_columns = [row[0].lower() for row in cur.fetchall()]
        
        # Find matching column names (case-insensitive)
        cost_col = None
        sales_col = None
        item_col = None
        
        for col in actual_columns:
            if not cost_col and any(c in col for c in ['cost']):
                cost_col = col
            if not sales_col and any(s in col for s in ['sales', 'price']) and 'cost' not in col:
                sales_col = col
            if not item_col and any(i in col for i in ['item', 'product', 'sku']):
                item_col = col
        
        # Fallback to common names if not found
        if not cost_col:
            cost_col = 'cost_aed' if 'cost_aed' in actual_columns else 'cost'
        if not sales_col:
            sales_col = 'sales_aed' if 'sales_aed' in actual_columns else 'sales'
        if not item_col:
            item_col = 'item_code' if 'item_code' in actual_columns else 'itemcode'
        
        # Now query with the correct column names
        # Calculate average cost and average sales, then compute margin from averages
        # Margin % = (avg_sales - avg_cost) / avg_cost * 100 (markup percentage)
        query = f"""
            SELECT 
                AVG("{cost_col}") as avg_cost,
                AVG("{sales_col}") as avg_sales,
                COUNT(*) as record_count
            FROM furplan_sales
            WHERE "{item_col}" = %s
              AND "{cost_col}" IS NOT NULL
              AND "{sales_col}" IS NOT NULL
              AND "{cost_col}" > 0
        """
        
        cur.execute(query, (item_code,))
        row = cur.fetchone()
        
        if row and row[0] is not None and row[2] > 0:  # row[2] is record_count
            avg_cost = float(row[0]) if row[0] else 0
            avg_sales = float(row[1]) if row[1] else 0
            
            # Calculate margin from average cost and average sales
            # Margin % = (avg_sales - avg_cost) / avg_cost * 100
            # Use the same avg_cost and avg_sales values that will be stored in SKU_info
            if avg_cost > 0:
                avg_margin_pct = ((avg_sales - avg_cost) / avg_cost) * 100
            else:
                avg_margin_pct = 0
            
            # Round values
            avg_cost_rounded = round(avg_cost, 2)
            avg_sales_rounded = round(avg_sales, 2)
            avg_margin_pct_rounded = round(avg_margin_pct, 2)
            
            # Recalculate margin from rounded values to ensure consistency
            # This ensures margin matches exactly with the avg_cost and avg_sales in SKU_info
            if avg_cost_rounded > 0:
                avg_margin_pct_rounded = round(((avg_sales_rounded - avg_cost_rounded) / avg_cost_rounded) * 100, 2)
            
            result = {
                'avg_cost': avg_cost_rounded,
                'avg_sales': avg_sales_rounded,
                'avg_margin_pct': avg_margin_pct_rounded
            }
            cur.close()
            return result
        else:
            # Debug: check if item_code exists at all
            cur.execute(f'SELECT COUNT(*) FROM furplan_sales WHERE "{item_col}" = %s', (item_code,))
            count = cur.fetchone()[0]
            if count == 0:
                print(f"    Warning: Item code {item_code} not found in furplan_sales table")
            else:
                print(f"    Warning: Item code {item_code} found but no valid cost/sales data (found {count} rows, but none with valid cost/sales)")
            cur.close()
            
    except Exception as e:
        print(f"    Warning: Could not fetch cost/sales/margin for {item_code}: {e}")
        import traceback
        traceback.print_exc()
    
    return {'avg_cost': 0, 'avg_sales': 0, 'avg_margin_pct': 0}


def rationalize_monthly_forecast_by_quantiles(monthly_forecast, territory_code, department, quantile_master):
    """
    Rationalize a monthly forecast quantity based on quantile data.
    
    Args:
        monthly_forecast: Monthly forecast quantity (unbiased)
        territory_code: Territory code (KSA, UAE, OMN, QTR)
        department: Department name
        quantile_master: Dictionary mapping (territory, department) to quantile data
    
    Returns:
        int: Rationalized monthly quantity based on typical order sizes
    """
    quantile_key = (territory_code, department)
    if quantile_key not in quantile_master:
        # No quantile data - return original forecast
        return round(monthly_forecast)
    
    q_data = quantile_master[quantile_key]
    q25, q50, q75, q100 = q_data['q25'], q_data['q50'], q_data['q75'], q_data['q100']
    
    # Rationalization logic for monthly orders:
    # - If forecast is within Q25-Q75 range: keep as is (reasonable)
    # - If forecast > Q75 but <= Q100: cap at Q75 (typical high order)
    # - If forecast > Q100: cap at Q100 (maximum historical order)
    # - If forecast < Q25: keep as is (small orders are acceptable)
    
    if monthly_forecast <= q75:
        # Within typical range - keep as is
        return round(monthly_forecast)
    elif monthly_forecast <= q100:
        # Above typical but within max - cap at Q75
        return round(q75)
    else:
        # Exceeds maximum - cap at Q100
        return round(q100)


def parse_sales_by_territory(sales_json_str):
    """Parse sales_by_territory JSON for historical data."""
    try:
        sales_data = json.loads(sales_json_str)
        result = {}
        for territory in TERRITORIES:
            if territory in sales_data:
                territory_data = sales_data[territory]
                if isinstance(territory_data, dict):
                    result[territory] = {
                        'qty_30d': int(float(territory_data.get('qty_30d', 0))),
                        'qty_90d': int(float(territory_data.get('qty_90d', 0))),
                        'sales_30d': float(territory_data.get('sales_30d', 0)),
                        'sales_90d': float(territory_data.get('sales_90d', 0))
                    }
                else:
                    result[territory] = {'qty_30d': 0, 'qty_90d': 0, 'sales_30d': 0, 'sales_90d': 0}
            else:
                result[territory] = {'qty_30d': 0, 'qty_90d': 0, 'sales_30d': 0, 'sales_90d': 0}
        return result
    except (json.JSONDecodeError, TypeError):
        return {t: {'qty_30d': 0, 'qty_90d': 0, 'sales_30d': 0, 'sales_90d': 0} for t in TERRITORIES}


def main():
    """Main function to generate forecasts."""
    print("=" * 80)
    print("Generate 4-Month Forecast for Top 50 SKUs")
    print("=" * 80)
    
    try:
        # Load top 50 items
        top_50_path = Path(__file__).parent.parent / 'Artifacts' / 'top_50_core_items.csv'
        if not top_50_path.exists():
            print(f"Error: Top 50 items file not found: {top_50_path}")
            print("Please run extract_top_core_items.py first.")
            return 1
        
        print(f"\nLoading top 50 items from: {top_50_path}")
        top_50_df = pd.read_csv(top_50_path)
        top_50_item_codes = top_50_df['item_code'].unique().tolist()
        print(f"[OK] Loaded {len(top_50_item_codes):,} item codes")
        
        # Limit to 10 items for testing
        top_50_item_codes = top_50_item_codes[:10]
        print(f"  [Processing first 10 items for testing]")
        
        # Load keyword mapper
        print("\nLoading keyword mapper...")
        keyword_mapper = load_keyword_mapper()
        print(f"[OK] Loaded {len(keyword_mapper):,} keywords")
        
        # Load quantile master table
        print("\nLoading quantile master table...")
        quantile_master = load_quantile_master()
        print(f"[OK] Loaded quantiles for {len(quantile_master):,} CSROT-Department combinations")
        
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
        
        # Get next 4 months
        next_4_months = get_next_4_months()
        month_names = ', '.join([f"{m['month_name']} {m['year']}" for m in next_4_months])
        print(f"\nForecasting for next 4 months: {month_names}")
        
        # Query SKU master data for top 50 items
        print("\nQuerying SKU master data...")
        placeholders = ','.join(['%s'] * len(top_50_item_codes))
        cur.execute(f"""
            SELECT item_code, sku_details, stock_by_territory, sales_by_territory, lead_time_days
            FROM sku_master
            WHERE item_code IN ({placeholders})
        """, top_50_item_codes)
        rows = cur.fetchall()
        print(f"[OK] Retrieved {len(rows):,} rows")
        
        # Process each unique item_code
        print("\nProcessing SKUs and generating forecasts...")
        forecast_results = []
        
        # Group by item_code
        item_data = defaultdict(list)
        for row in rows:
            item_code, sku_details, stock_by_territory, sales_by_territory, lead_time_days = row
            item_data[item_code].append({
                'sku_details': sku_details,
                'stock_by_territory': stock_by_territory,
                'sales_by_territory': sales_by_territory,
                'lead_time_days': lead_time_days
            })
        
        processed = 0
        total_to_process = len([ic for ic in top_50_item_codes if ic in item_data])
        for item_code in top_50_item_codes:
            if item_code not in item_data:
                continue
            
            processed += 1
            print(f"\nProcessing {processed}/{total_to_process}: {item_code}")
            
            # Get first occurrence for main details
            first_row = item_data[item_code][0]
            sku_details_str = first_row['sku_details']
            
            try:
                sku_details = json.loads(sku_details_str)
                description = sku_details.get('description', '')
                department = sku_details.get('department', '')
                group_value = sku_details.get('group_value', '')
                sub_group = sku_details.get('sub_group', '')
                pcode = sku_details.get('pcode', '')
                hem = sku_details.get('hem', '')
            except:
                continue
            
            # Check keyword safety
            keyword_safe = check_keyword_safety(description, keyword_mapper)
            if keyword_safe:
                print(f"  [WARNING] Keyword safety: HIGH (play safe)")
            
            # Aggregate stock and sales by territory
            stock_by_territory = {t: 0 for t in TERRITORIES}
            sales_history_by_territory = {t: {'qty_30d': 0, 'qty_90d': 0, 'sales_30d': 0, 'sales_90d': 0} for t in TERRITORIES}
            
            # Aggregate all territory data
            territory_sku_details = {}
            for row in item_data[item_code]:
                # Parse stock
                stock = parse_stock_by_territory(row['stock_by_territory'])
                for territory in TERRITORIES:
                    stock_by_territory[territory] += stock.get(territory, 0)
                
                # Parse sales
                sales = parse_sales_by_territory(row['sales_by_territory'])
                for territory in TERRITORIES:
                    sales_history_by_territory[territory]['qty_30d'] += sales[territory]['qty_30d']
                    sales_history_by_territory[territory]['qty_90d'] += sales[territory]['qty_90d']
                    sales_history_by_territory[territory]['sales_30d'] += sales[territory]['sales_30d']
                    sales_history_by_territory[territory]['sales_90d'] += sales[territory]['sales_90d']
                
                # Store territory-specific SKU details
                try:
                    sku_detail = json.loads(row['sku_details'])
                    csrot = sku_detail.get('csrot', '')
                    if csrot:
                        territory_sku_details[csrot] = sku_detail
                except:
                    pass
            
            # Calculate baseline forecast from historical data
            total_qty_30d = sum(s['qty_30d'] for s in sales_history_by_territory.values())
            total_qty_90d = sum(s['qty_90d'] for s in sales_history_by_territory.values())
            total_sales_90d = sum(s['sales_90d'] for s in sales_history_by_territory.values())
            
            baseline_forecast = calculate_baseline_forecast(total_qty_30d, total_qty_90d)
            print(f"  Baseline: {baseline_forecast['monthly_baseline']:.0f} units/month (from 30d={total_qty_30d:.0f}, 90d={total_qty_90d:.0f})")
            
            # Get seasonal intelligence for each of the next 4 months
            # Use the primary territory (first one with data) or UAE as default
            primary_territory = 'UAE'
            for territory in TERRITORIES:
                if sales_history_by_territory.get(territory, {}).get('qty_90d', 0) > 0:
                    primary_territory = territory
                    break
            
            seasonal_intelligence = {}
            for month_info in next_4_months:
                month_num = month_info['month_num']
                seasonal_intelligence[month_num] = get_seasonal_intelligence(
                    month_num, primary_territory, department, group_value, sub_group, conn
                )
            
            # Combine seasonal intelligence for all 4 months
            seasonal_info = "\n".join([
                f"Month {i+1} ({next_4_months[i]['month_name']}): {seasonal_intelligence[next_4_months[i]['month_num']]}"
                for i in range(4)
            ])
            
            trend_info = get_trend_intelligence()
            
            # Get avg cost, sales, margin from sales table (needed for LLM forecast)
            cost_sales_margin = get_avg_cost_sales_margin(item_code, conn)
            
            # Generate LLM forecast (grounded in baseline, including margin considerations)
            print(f"  Generating LLM forecast (grounded in historical data with full seasonal intelligence, margin analysis, and quantile reference)...")
            forecast = get_llm_forecast(
                description,
                sales_history_by_territory,
                baseline_forecast,
                seasonal_info,
                trend_info,
                keyword_safe,
                next_4_months,
                department,
                quantile_master,
                stock_by_territory,
                cost_sales_margin
            )
            
            # Prepare SKU master information (nested JSON for territories) with past sales data
            sku_master_info = {
                'item_code': item_code,
                'description': description,
                'department': department,
                'group_value': group_value,
                'sub_group': sub_group,
                'pcode': pcode,
                'hem': hem,
                'lead_time_days': first_row['lead_time_days'],
                'territories': territory_sku_details,
                'avg_cost': cost_sales_margin['avg_cost'],
                'avg_sales': cost_sales_margin['avg_sales'],
                'avg_margin_pct': cost_sales_margin['avg_margin_pct'],
                'past_sales_data': {
                    'total_30d_qty': total_qty_30d,
                    'total_90d_qty': total_qty_90d,
                    'total_90d_sales': total_sales_90d,
                    'by_territory': {}
                }
            }
            
            # Add territory-wise sales data
            for territory in TERRITORIES:
                territory_data = sales_history_by_territory.get(territory, {})
                sku_master_info['past_sales_data']['by_territory'][territory] = {
                    'qty_30d': territory_data.get('qty_30d', 0),
                    'qty_90d': territory_data.get('qty_90d', 0),
                    'sales_30d': territory_data.get('sales_30d', 0),
                    'sales_90d': territory_data.get('sales_90d', 0),
                    'daily_rate_30d': round(territory_data.get('qty_30d', 0) / 30.0, 2) if territory_data.get('qty_30d', 0) > 0 else 0,
                    'daily_rate_90d': round(territory_data.get('qty_90d', 0) / 90.0, 2) if territory_data.get('qty_90d', 0) > 0 else 0
                }
            
            # Calculate rationalized quantities and budgets per country
            territory_mapping = {'KSA': 'ksa', 'UAE': 'uae', 'OMN': 'omn', 'QTR': 'qtr'}
            avg_cost = cost_sales_margin['avg_cost']
            
            # Store original forecast (unbiased) and calculate rationalized quantities
            forecast_qtys = {}  # Original forecast quantities
            rationalized_qtys = {}  # Rationalized based on quantiles
            reorder_qtys = {}  # Reorder qty = max(0, rationalized_qty - stock)
            budgets = {}  # Budget = Reorder Qty * Cost
            
            for territory_code, territory_key in territory_mapping.items():
                # Get original 4-month forecast (unbiased)
                territory_4month_forecast = forecast.get(territory_key, {}).get('total_4month', 0)
                forecast_qtys[territory_key] = territory_4month_forecast
                
                # Rationalize each monthly forecast separately, then sum
                # Quantiles are per-order (monthly), so we need to rationalize monthly forecasts
                monthly_forecasts = [
                    forecast.get(territory_key, {}).get('month1_qty', 0),
                    forecast.get(territory_key, {}).get('month2_qty', 0),
                    forecast.get(territory_key, {}).get('month3_qty', 0),
                    forecast.get(territory_key, {}).get('month4_qty', 0)
                ]
                
                # Rationalize each month separately
                rationalized_monthly = []
                for monthly_qty in monthly_forecasts:
                    rationalized_month = rationalize_monthly_forecast_by_quantiles(
                        monthly_qty,
                        territory_code,
                        department,
                        quantile_master
                    )
                    rationalized_monthly.append(rationalized_month)
                
                # Sum rationalized monthly forecasts to get 4-month total
                rationalized_4month = sum(rationalized_monthly)
                rationalized_qtys[territory_key] = rationalized_4month
                
                # Calculate reorder qty = max(0, rationalized_qty - stock)
                territory_stock = stock_by_territory.get(territory_code, 0)
                reorder_qty = max(0, rationalized_4month - territory_stock)
                reorder_qtys[territory_key] = reorder_qty
                
                # Calculate budget based on reorder qty (only budget for what needs to be ordered)
                budgets[territory_key] = round(reorder_qty * avg_cost, 2) if avg_cost > 0 else 0
            
            # Calculate totals
            total_4month_demand = sum(forecast_qtys.values())
            total_rationalized_qty = sum(rationalized_qtys.values())
            total_reorder_qty = sum(reorder_qtys.values())
            total_budget = sum(budgets.values())
            
            # Format reasoning with proper newlines to separate sections
            reasoning_text = forecast.get('reasoning', '')
            # Add double newlines between major sections for better readability
            reasoning_formatted = reasoning_text.replace('\n\n', '\n')  # First normalize
            # Add double newlines before section headers
            reasoning_formatted = reasoning_formatted.replace('OVERALL APPROACH:', '\n\nOVERALL APPROACH:')
            reasoning_formatted = reasoning_formatted.replace('KSA ANALYSIS:', '\n\nKSA ANALYSIS:')
            reasoning_formatted = reasoning_formatted.replace('UAE ANALYSIS:', '\n\nUAE ANALYSIS:')
            reasoning_formatted = reasoning_formatted.replace('OMN ANALYSIS:', '\n\nOMN ANALYSIS:')
            reasoning_formatted = reasoning_formatted.replace('QTR ANALYSIS:', '\n\nQTR ANALYSIS:')
            # Clean up any triple newlines
            reasoning_formatted = reasoning_formatted.replace('\n\n\n', '\n\n')
            # Strip leading/trailing whitespace
            reasoning_formatted = reasoning_formatted.strip()
            
            # Get month column names
            month1_col = f"ksa_{next_4_months[0]['column_name']}"
            month2_col = f"ksa_{next_4_months[1]['column_name']}"
            month3_col = f"ksa_{next_4_months[2]['column_name']}"
            month4_col = f"ksa_{next_4_months[3]['column_name']}"
            
            # Create result row with country-wise forecast, rationalized qty, and budget
            # Format JSON with hierarchical indentation
            result_row = {
                'item_code': item_code,
                'product_description': description,  # Separate column for description
                'sku_master_info': json.dumps(sku_master_info, indent=2),
                'total_4month_demand': total_4month_demand,
                # KSA columns with clear month names
                f'ksa_{next_4_months[0]["column_name"]}': forecast.get('ksa', {}).get('month1_qty', 0),
                f'ksa_{next_4_months[1]["column_name"]}': forecast.get('ksa', {}).get('month2_qty', 0),
                f'ksa_{next_4_months[2]["column_name"]}': forecast.get('ksa', {}).get('month3_qty', 0),
                f'ksa_{next_4_months[3]["column_name"]}': forecast.get('ksa', {}).get('month4_qty', 0),
                'ksa_forecast_qty': forecast_qtys.get('ksa', 0),
                'ksa_rationalized_qty': rationalized_qtys.get('ksa', 0),
                'ksa_stock': stock_by_territory['KSA'],
                'ksa_reorder_qty': reorder_qtys.get('ksa', 0),
                'ksa_budget': budgets.get('ksa', 0),
                # UAE columns with clear month names
                f'uae_{next_4_months[0]["column_name"]}': forecast.get('uae', {}).get('month1_qty', 0),
                f'uae_{next_4_months[1]["column_name"]}': forecast.get('uae', {}).get('month2_qty', 0),
                f'uae_{next_4_months[2]["column_name"]}': forecast.get('uae', {}).get('month3_qty', 0),
                f'uae_{next_4_months[3]["column_name"]}': forecast.get('uae', {}).get('month4_qty', 0),
                'uae_forecast_qty': forecast_qtys.get('uae', 0),
                'uae_rationalized_qty': rationalized_qtys.get('uae', 0),
                'uae_stock': stock_by_territory['UAE'],
                'uae_reorder_qty': reorder_qtys.get('uae', 0),
                'uae_budget': budgets.get('uae', 0),
                # OMN columns with clear month names
                f'omn_{next_4_months[0]["column_name"]}': forecast.get('omn', {}).get('month1_qty', 0),
                f'omn_{next_4_months[1]["column_name"]}': forecast.get('omn', {}).get('month2_qty', 0),
                f'omn_{next_4_months[2]["column_name"]}': forecast.get('omn', {}).get('month3_qty', 0),
                f'omn_{next_4_months[3]["column_name"]}': forecast.get('omn', {}).get('month4_qty', 0),
                'omn_forecast_qty': forecast_qtys.get('omn', 0),
                'omn_rationalized_qty': rationalized_qtys.get('omn', 0),
                'omn_stock': stock_by_territory['OMN'],
                'omn_reorder_qty': reorder_qtys.get('omn', 0),
                'omn_budget': budgets.get('omn', 0),
                # QTR columns with clear month names
                f'qtr_{next_4_months[0]["column_name"]}': forecast.get('qtr', {}).get('month1_qty', 0),
                f'qtr_{next_4_months[1]["column_name"]}': forecast.get('qtr', {}).get('month2_qty', 0),
                f'qtr_{next_4_months[2]["column_name"]}': forecast.get('qtr', {}).get('month3_qty', 0),
                f'qtr_{next_4_months[3]["column_name"]}': forecast.get('qtr', {}).get('month4_qty', 0),
                'qtr_forecast_qty': forecast_qtys.get('qtr', 0),
                'qtr_rationalized_qty': rationalized_qtys.get('qtr', 0),
                'qtr_stock': stock_by_territory['QTR'],
                'qtr_reorder_qty': reorder_qtys.get('qtr', 0),
                'qtr_budget': budgets.get('qtr', 0),
                # Cost and totals
                'avg_cost': avg_cost,
                'total_rationalized_qty': total_rationalized_qty,
                'total_reorder_qty': total_reorder_qty,
                'total_budget': round(total_budget, 2),
                # Other columns
                'in_transit': 0,  # Placeholder - would need separate data source
                'Reasoning': reasoning_formatted
            }
            
            forecast_results.append(result_row)
        
        # Create DataFrame
        df = pd.DataFrame(forecast_results)
        
        # Save to CSV and Excel with timestamp
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        artifacts_dir = Path(__file__).parent.parent / 'Artifacts'
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        
        # Save CSV
        csv_path = artifacts_dir / f'forecast_top50_4months_{timestamp}.csv'
        df.to_csv(csv_path, index=False)
        print(f"\n[OK] Results saved to CSV: {csv_path}")
        
        # Save Excel with formatting
        excel_path = artifacts_dir / f'forecast_top50_4months_{timestamp}.xlsx'
        with pd.ExcelWriter(excel_path, engine='openpyxl') as writer:
            df.to_excel(writer, sheet_name='Forecast', index=False)
            
            # Get workbook and worksheet
            workbook = writer.book
            worksheet = writer.sheets['Forecast']
            
            # Import openpyxl styles (if available)
            try:
                from openpyxl.styles import PatternFill, Border, Side, Font, Alignment
                from openpyxl.utils import get_column_letter
                formatting_available = True
            except ImportError:
                print("  Warning: openpyxl styles not available, skipping formatting")
                formatting_available = False
            
            if formatting_available:
                # Define colors for column groups
                colors = {
                    'info': 'E8F4F8',  # Light blue for SKU info
                    'ksa': 'FFF4E6',   # Light orange for KSA
                    'uae': 'E6F3FF',  # Light blue for UAE
                    'omn': 'F0E6FF',  # Light purple for OMN
                    'qtr': 'E6FFE6',  # Light green for QTR
                    'other': 'F5F5F5'  # Light gray for other
                }
                
                # Define border
                thin_border = Border(
                    left=Side(style='thin'),
                    right=Side(style='thin'),
                    top=Side(style='thin'),
                    bottom=Side(style='thin')
                )
                
                # Header row formatting
                header_fill = PatternFill(start_color='366092', end_color='366092', fill_type='solid')
                header_font = Font(bold=True, color='FFFFFF', size=11)
                
                # Format header row
                for col_idx, col_name in enumerate(df.columns, 1):
                    cell = worksheet.cell(row=1, column=col_idx)
                    cell.fill = header_fill
                    cell.font = header_font
                    cell.border = thin_border
                    cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
                    # Auto-adjust column width
                    worksheet.column_dimensions[get_column_letter(col_idx)].width = max(len(str(col_name)) + 2, 15)
                
                # Format data rows and apply column group colors
                for row_idx in range(2, len(df) + 2):
                    # Item code and product description columns
                    if 'item_code' in df.columns:
                        col_pos = df.columns.get_loc('item_code') + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['info'], end_color=colors['info'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    if 'product_description' in df.columns:
                        col_pos = df.columns.get_loc('product_description') + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['info'], end_color=colors['info'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='left', vertical='top', wrap_text=True)
                    
                    # SKU Master Info column
                    if 'sku_master_info' in df.columns:
                        col_pos = df.columns.get_loc('sku_master_info') + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['info'], end_color=colors['info'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='left', vertical='top', wrap_text=False)
                    
                    # Total 4-month demand
                    if 'total_4month_demand' in df.columns:
                        col_pos = df.columns.get_loc('total_4month_demand') + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['other'], end_color=colors['other'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # KSA columns
                    ksa_cols = [col for col in df.columns if col.startswith('ksa_')]
                    for col_name in ksa_cols:
                        col_pos = df.columns.get_loc(col_name) + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['ksa'], end_color=colors['ksa'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # UAE columns
                    uae_cols = [col for col in df.columns if col.startswith('uae_')]
                    for col_name in uae_cols:
                        col_pos = df.columns.get_loc(col_name) + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['uae'], end_color=colors['uae'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # OMN columns
                    omn_cols = [col for col in df.columns if col.startswith('omn_')]
                    for col_name in omn_cols:
                        col_pos = df.columns.get_loc(col_name) + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['omn'], end_color=colors['omn'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # QTR columns
                    qtr_cols = [col for col in df.columns if col.startswith('qtr_')]
                    for col_name in qtr_cols:
                        col_pos = df.columns.get_loc(col_name) + 1
                        cell = worksheet.cell(row=row_idx, column=col_pos)
                        cell.fill = PatternFill(start_color=colors['qtr'], end_color=colors['qtr'], fill_type='solid')
                        cell.border = thin_border
                        cell.alignment = Alignment(horizontal='center', vertical='center')
                    
                    # Other columns (in_transit, Reasoning)
                    other_cols = ['in_transit', 'Reasoning']
                    for col_name in other_cols:
                        if col_name in df.columns:
                            col_pos = df.columns.get_loc(col_name) + 1
                            cell = worksheet.cell(row=row_idx, column=col_pos)
                            cell.fill = PatternFill(start_color=colors['other'], end_color=colors['other'], fill_type='solid')
                            cell.border = thin_border
                            if col_name == 'Reasoning':
                                cell.alignment = Alignment(horizontal='left', vertical='top', wrap_text=False)
                            else:
                                cell.alignment = Alignment(horizontal='center', vertical='center')
                
                # Freeze header row
                worksheet.freeze_panes = 'A2'
            
        print(f"[OK] Results saved to Excel (formatted): {excel_path}")
        
        # Display summary
        print("\n" + "=" * 80)
        print("Forecast Summary:")
        print("=" * 80)
        print(f"Total SKUs processed: {len(df)}")
        print(f"Total 4-month demand (all countries): {df['total_4month_demand'].sum():,.0f} units")
        print(f"Average 4-month demand per SKU: {df['total_4month_demand'].mean():,.0f} units")
        print(f"\nCountry-wise forecast totals:")
        print(f"  KSA: {df['ksa_forecast_qty'].sum():,.0f} units (Rationalized: {df['ksa_rationalized_qty'].sum():,.0f})")
        print(f"  UAE: {df['uae_forecast_qty'].sum():,.0f} units (Rationalized: {df['uae_rationalized_qty'].sum():,.0f})")
        print(f"  OMN: {df['omn_forecast_qty'].sum():,.0f} units (Rationalized: {df['omn_rationalized_qty'].sum():,.0f})")
        print(f"  QTR: {df['qtr_forecast_qty'].sum():,.0f} units (Rationalized: {df['qtr_rationalized_qty'].sum():,.0f})")
        print(f"\nTop 5 SKUs by forecasted demand:")
        top_5 = df.nlargest(5, 'total_4month_demand')[['item_code', 'total_4month_demand', 'ksa_forecast_qty', 'uae_forecast_qty', 'omn_forecast_qty', 'qtr_forecast_qty']]
        for idx, row in top_5.iterrows():
            print(f"  {row['item_code']}: {row['total_4month_demand']:,.0f} units (KSA:{row['ksa_forecast_qty']:.0f}, UAE:{row['uae_forecast_qty']:.0f}, OMN:{row['omn_forecast_qty']:.0f}, QTR:{row['qtr_forecast_qty']:.0f})")
        
        cur.close()
        conn.close()
        
        print("\n" + "=" * 80)
        print("[OK] Forecast generation completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\n[ERROR] Error: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    exit(main())

