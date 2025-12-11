"""Test monthly seasonal trend intelligence"""
import psycopg2
import pandas as pd
from pathlib import Path
import anthropic
from datetime import datetime
import json

def load_config():
    config = {}
    config_path = Path(__file__).parent / 'config.env'
    with open(config_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                key, value = line.split('=', 1)
                config[key.strip()] = value.strip()
    return config

def get_monthly_seasonal_intelligence_all_months(c_srot, department, group, sub_group, n_items=30):
    """
    Get seasonal sales intelligence for all 12 months in a single API call.
    
    Args:
        c_srot: Territory code
        department: Department name
        group: Product group
        sub_group: Product sub-group
        n_items: Number of top items to analyze per month (default 30)
    
    Returns:
        dict: JSON structure with seasonal intelligence for all 12 months
        {
            "segment": {
                "c_srot": "...",
                "department": "...",
                "group": "...",
                "sub_group": "..."
            },
            "months": {
                "1": {
                    "month_name": "January",
                    "item_count": 30,
                    "summary": "...",
                    "themes": [...],
                    "attributes": {...},
                    "categories": [...]
                },
                ...
            }
        }
    """
    print("Getting seasonal intelligence for all 12 months...")
    
    config = load_config()
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    cur = conn.cursor()
    
    month_data = {}
    month_names = {
        1: "January", 2: "February", 3: "March", 4: "April",
        5: "May", 6: "June", 7: "July", 8: "August",
        9: "September", 10: "October", 11: "November", 12: "December"
    }
    
    # Get top items for each month
    for month in range(1, 13):
        query = """
            SELECT 
                item_description,
                SUM(sales_aed) as total_revenue,
                SUM(sales_aed - COALESCE(cost_price_aed, 0)) as total_margin,
                SUM(ordered_qty) as total_qty,
                (SUM(sales_aed) + SUM(sales_aed - COALESCE(cost_price_aed, 0)) + SUM(ordered_qty) * 100) as score
            FROM furplan_sales
            WHERE c_srot = %s 
              AND department = %s 
              AND "group" = %s 
              AND sub_group = %s
              AND EXTRACT(MONTH FROM order_date) = %s
            GROUP BY item_description
            HAVING SUM(ordered_qty) >= 1 AND SUM(sales_aed) >= 100
            ORDER BY score DESC
            LIMIT %s
        """
        
        cur.execute(query, (c_srot, department, group, sub_group, month, n_items))
        results = cur.fetchall()
        
        if results:
            descriptions = [row[0] for row in results if row[0]]
            month_data[month] = descriptions
            print(f"  Month {month} ({month_names[month]}): {len(descriptions)} items")
        else:
            month_data[month] = []
            print(f"  Month {month} ({month_names[month]}): No data")
    
    cur.close()
    conn.close()
    
    # Prepare prompt for LLM with all months
    prompt_parts = []
    for month in range(1, 13):
        if month_data[month]:
            descriptions_text = "\n".join([f"  - {desc}" for desc in month_data[month]])
            prompt_parts.append(f"MONTH {month} ({month_names[month]}):\n{descriptions_text}")
        else:
            prompt_parts.append(f"MONTH {month} ({month_names[month]}): No data available")
    
    full_prompt = "\n\n".join(prompt_parts)
    
    system_prompt = """You are an expert retail analyst specializing in seasonal sales patterns. 
Analyze the product descriptions provided for each month and generate concise seasonal sales intelligence summaries.
For each month, identify:
1. Key seasonal themes (what types of products sell well in that month)
2. Common product attributes (materials, colors, styles)
3. Product categories that are popular
4. Any notable patterns or trends

Format your response as a structured report with clear sections for each month."""
    
    user_prompt = f"""Based on the top {n_items} selling items (by combined revenue, margin, and quantity) for each month across all years, 
analyze the product descriptions below and provide seasonal sales intelligence summaries for all 12 months.

Product Descriptions by Month:
{full_prompt}

Please provide a comprehensive seasonal intelligence report covering all 12 months. For each month with data, provide:
1. Key seasonal themes (list of themes)
2. Common product attributes (materials, colors, styles as a structured object)
3. Product categories that are popular (list of categories)
4. Summary text (2-3 paragraphs describing patterns and trends)

IMPORTANT: Format your response as a JSON object with this structure:
{{
  "months": {{
    "1": {{
      "month_name": "January",
      "summary": "2-3 paragraph summary text",
      "themes": ["theme1", "theme2", ...],
      "attributes": {{
        "materials": ["material1", "material2", ...],
        "colors": ["color1", "color2", ...],
        "styles": ["style1", "style2", ...]
      }},
      "categories": ["category1", "category2", ...]
    }},
    ...
  }}
}}

Only include months that have data. For months without data, omit them from the JSON."""
    
    # Call Claude API
    try:
        api_key = config.get('CLAUDE_API_KEY')
        if not api_key:
            print("Error: CLAUDE_API_KEY not found in config.env")
            return {}
        client = anthropic.Anthropic(api_key=api_key)
        
        print("\nCalling Claude API for all 12 months...")
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=4000,
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt}
            ]
        )
        
        full_summary = response.content[0].text
        print("✓ Generated seasonal summaries for all months")
        
        # Try to extract JSON from the response
        try:
            # Look for JSON block in the response
            json_start = full_summary.find('{')
            json_end = full_summary.rfind('}') + 1
            
            if json_start >= 0 and json_end > json_start:
                json_text = full_summary[json_start:json_end]
                parsed_data = json.loads(json_text)
                
                # Build the final JSON structure
                result = {
                    "segment": {
                        "c_srot": c_srot,
                        "department": department,
                        "group": group,
                        "sub_group": sub_group
                    },
                    "months": {}
                }
                
                # Process each month from the parsed data
                for month_num in range(1, 13):
                    month_str = str(month_num)
                    if month_str in parsed_data.get("months", {}):
                        month_data = parsed_data["months"][month_str]
                        # Add item count
                        month_data["item_count"] = len(month_data.get("descriptions", [])) if month_data.get("descriptions") else len(month_data.get("items", [])) if month_data.get("items") else 0
                        result["months"][month_str] = month_data
                    elif month_data[month_num]:  # If we have data for this month
                        # Fallback: create structure from text summary
                        result["months"][month_str] = {
                            "month_name": month_names[month_num],
                            "item_count": len(month_data[month_num]) if month_data[month_num] else 0,
                            "summary": full_summary if month_num == 1 else "",
                            "themes": [],
                            "attributes": {
                                "materials": [],
                                "colors": [],
                                "styles": []
                            },
                            "categories": []
                        }
                
                return result
            else:
                # If no JSON found, create structure from text
                raise ValueError("No JSON found in response")
                
        except (json.JSONDecodeError, ValueError, KeyError) as e:
            print(f"Warning: Could not parse JSON from LLM response: {e}")
            print("Falling back to text-based structure...")
            
            # Fallback: create basic structure from text
            result = {
                "segment": {
                    "c_srot": c_srot,
                    "department": department,
                    "group": group,
                    "sub_group": sub_group
                },
                "months": {}
            }
            
            # Parse text response by month
            lines = full_summary.split('\n')
            current_month = None
            current_text = []
            
            for line in lines:
                for month_num, month_name in month_names.items():
                    if month_name.upper() in line.upper() or f"MONTH {month_num}" in line.upper():
                        if current_month is not None:
                            result["months"][str(current_month)] = {
                                "month_name": month_names[current_month],
                                "item_count": len(month_data[current_month]) if current_month in month_data else 0,
                                "summary": '\n'.join(current_text).strip(),
                                "themes": [],
                                "attributes": {
                                    "materials": [],
                                    "colors": [],
                                    "styles": []
                                },
                                "categories": []
                            }
                        current_month = month_num
                        current_text = [line]
                        break
                else:
                    if current_month is not None:
                        current_text.append(line)
            
            # Save last month
            if current_month is not None:
                result["months"][str(current_month)] = {
                    "month_name": month_names[current_month],
                    "item_count": len(month_data[current_month]) if current_month in month_data else 0,
                    "summary": '\n'.join(current_text).strip(),
                    "themes": [],
                    "attributes": {
                        "materials": [],
                        "colors": [],
                        "styles": []
                    },
                    "categories": []
                }
            
            return result
        
    except Exception as e:
        print(f"Error calling Claude API: {e}")
        import traceback
        traceback.print_exc()
        return {}

if __name__ == '__main__':
    import sys
    sys.stdout.flush()
    # Test with the segment from the image
    print("=" * 80, flush=True)
    print("Monthly Seasonal Intelligence - All 12 Months", flush=True)
    print("=" * 80, flush=True)
    
    # Use the segment from the image
    c_srot = "UAE"
    department = "Bedroom"
    group = "Bedroom Storage"
    sub_group = "Nightstand"
    
    print(f"Segment: {c_srot} / {department} / {group} / {sub_group}\n")
    
    month_names = {
        1: "January", 2: "February", 3: "March", 4: "April",
        5: "May", 6: "June", 7: "July", 8: "August",
        9: "September", 10: "October", 11: "November", 12: "December"
    }
    
    # Get all summaries in one API call
    all_summaries = get_monthly_seasonal_intelligence_all_months(
        c_srot=c_srot,
        department=department,
        group=group,
        sub_group=sub_group,
        n_items=30
    )
    
    # Print all summaries
    print("\n\n" + "=" * 80)
    print("COMPLETE SEASONAL INTELLIGENCE REPORT")
    print("=" * 80)
    print(f"Segment: {c_srot} / {department} / {group} / {sub_group}\n")
    
    for month in range(1, 13):
        if month in all_summaries and all_summaries[month]:
            print(f"\n{'='*80}")
            print(f"MONTH {month}: {month_names[month].upper()}")
            print(f"{'='*80}")
            print(all_summaries[month])
        else:
            print(f"\n{'='*80}")
            print(f"MONTH {month}: {month_names[month].upper()} - No data available")
            print(f"{'='*80}")
    
    print("\n" + "=" * 80)
    print(f"Summary: Generated {len([m for m in all_summaries.values() if m])} out of 12 monthly summaries")
    print("=" * 80)

