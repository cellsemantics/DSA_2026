"""
Generate Monthly Seasonal Intelligence Report

This script generates LLM-based seasonal sales intelligence for all 12 months
for a given product segment. It analyzes top-selling items per month and
generates insights about seasonal themes, product attributes, and trends.

Usage:
    python generate_seasonal_intelligence.py <c_srot> <department> <group> <sub_group> [n_items]

Example:
    python generate_seasonal_intelligence.py UAE Bedroom "Bedroom Storage" Nightstand 30

Output:
    Saves JSON file to: seasonal_intelligence_<segment>_<timestamp>.json
"""
import psycopg2
import json
from pathlib import Path
import anthropic
from datetime import datetime
import sys
from pydantic import BaseModel, Field
from typing import List, Dict, Optional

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

# Pydantic models for JSON structure validation
class SegmentInfo(BaseModel):
    """Segment information."""
    c_srot: str = Field(..., description="Territory code")
    department: str = Field(..., description="Department name")
    group: str = Field(..., description="Product group")
    sub_group: str = Field(..., description="Product sub-group")

class MonthAttributes(BaseModel):
    """Product attributes for a month."""
    materials: List[str] = Field(default_factory=list, description="List of materials")
    colors: List[str] = Field(default_factory=list, description="List of colors")
    styles: List[str] = Field(default_factory=list, description="List of styles")

class MonthIntelligence(BaseModel):
    """Monthly seasonal intelligence."""
    month_name: str = Field(..., description="Full month name")
    item_count: int = Field(..., ge=0, description="Number of items analyzed")
    summary: str = Field(..., min_length=10, description="2-3 paragraph summary")
    themes: List[str] = Field(default_factory=list, description="List of seasonal themes")
    attributes: MonthAttributes = Field(..., description="Product attributes")
    categories: List[str] = Field(default_factory=list, description="List of product categories")

class SeasonalIntelligenceReport(BaseModel):
    """Complete seasonal intelligence report structure."""
    segment: SegmentInfo = Field(..., description="Segment information")
    generated_at: str = Field(..., description="ISO format timestamp")
    months: Dict[str, MonthIntelligence] = Field(default_factory=dict, description="Monthly intelligence by month number (1-12)")

def get_monthly_seasonal_intelligence(c_srot, department, group, sub_group, n_items=30):
    """
    Get seasonal sales intelligence for all 12 months in a single API call.
    
    Args:
        c_srot: Territory code (e.g., "UAE", "KSA", "QTR")
        department: Department name (e.g., "Bedroom")
        group: Product group (e.g., "Bedroom Storage")
        sub_group: Product sub-group (e.g., "Nightstand")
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
            "generated_at": "2025-01-15T10:30:00",
            "months": {
                "1": {
                    "month_name": "January",
                    "item_count": 30,
                    "summary": "...",
                    "themes": ["theme1", "theme2"],
                    "attributes": {
                        "materials": ["wood", "metal"],
                        "colors": ["white", "brown"],
                        "styles": ["modern", "classic"]
                    },
                    "categories": ["category1", "category2"]
                },
                ...
            }
        }
    """
    print(f"Generating seasonal intelligence for segment: {c_srot} / {department} / {group} / {sub_group}")
    print(f"Analyzing top {n_items} items per month...")
    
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
    print("\nQuerying database for monthly top items...")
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
            print(f"  Month {month:2d} ({month_names[month]:9s}): {len(descriptions):2d} items")
        else:
            month_data[month] = []
            print(f"  Month {month:2d} ({month_names[month]:9s}): No data")
    
    cur.close()
    conn.close()
    
    # Check if we have any data
    months_with_data = [m for m in range(1, 13) if month_data[m]]
    if not months_with_data:
        print("\nError: No data found for any month in this segment.")
        return None
    
    print(f"\nFound data for {len(months_with_data)} months")
    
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
Analyze the product descriptions provided for each month and generate structured seasonal sales intelligence.

For each month with data, extract:
1. Key seasonal themes (what types of products sell well in that month)
2. Common product attributes (materials, colors, styles)
3. Product categories that are popular
4. Summary text describing patterns and trends

IMPORTANT: You must respond with ONLY valid JSON. No markdown, no code blocks, just pure JSON."""
    
    user_prompt = f"""Based on the top {n_items} selling items (by combined revenue, margin, and quantity) for each month across all years, 
analyze the product descriptions below and provide seasonal sales intelligence summaries for all 12 months.

Product Descriptions by Month:
{full_prompt}

Generate a JSON object with this exact structure:
{{
  "months": {{
    "1": {{
      "month_name": "January",
      "summary": "2-3 paragraph summary describing seasonal patterns, trends, and insights for this month",
      "themes": ["theme1", "theme2", "theme3"],
      "attributes": {{
        "materials": ["material1", "material2"],
        "colors": ["color1", "color2"],
        "styles": ["style1", "style2"]
      }},
      "categories": ["category1", "category2"]
    }},
    "2": {{
      "month_name": "February",
      ...
    }},
    ...
  }}
}}

Rules:
- Only include months that have data (omit months with "No data available")
- For each month, provide realistic themes, attributes, and categories based on the product descriptions
- Summary should be 2-3 paragraphs, analyzing seasonal patterns and trends
- Return ONLY valid JSON, no markdown formatting"""
    
    # Call Claude API
    try:
        api_key = config.get('CLAUDE_API_KEY')
        if not api_key:
            print("Error: CLAUDE_API_KEY not found in config.env")
            return None
        client = anthropic.Anthropic(api_key=api_key)
        
        print("\nCalling Claude API to generate seasonal intelligence...")
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=8000,  # Increased for full JSON response
            system=system_prompt,
            messages=[
                {"role": "user", "content": user_prompt}
            ]
        )
        
        full_response = response.content[0].text
        print("✓ Received response from Claude API")
        
        # Try to extract JSON from the response
        try:
            # Look for JSON block in the response
            json_start = full_response.find('{')
            json_end = full_response.rfind('}') + 1
            
            if json_start >= 0 and json_end > json_start:
                json_text = full_response[json_start:json_end]
                
                # Try to fix common JSON issues (truncated strings, unclosed objects)
                # If JSON is incomplete, try to close it properly
                if json_text.count('{') > json_text.count('}'):
                    # Missing closing braces - try to add them
                    missing_braces = json_text.count('{') - json_text.count('}')
                    json_text += '}' * missing_braces
                
                # Try to fix truncated strings in summary fields
                # Look for unclosed strings and close them
                import re
                # Find all summary fields and ensure they're properly closed
                summary_pattern = r'"summary":\s*"([^"]*(?:\\.[^"]*)*)"'
                matches = list(re.finditer(summary_pattern, json_text))
                if not matches:
                    # If no properly closed summary found, try to fix
                    summary_start = json_text.find('"summary":')
                    if summary_start >= 0:
                        # Find the opening quote after summary
                        quote_start = json_text.find('"', summary_start + 10)
                        if quote_start >= 0:
                            # Find if there's a closing quote before the next field
                            next_field = json_text.find('"', quote_start + 1)
                            if next_field > 0 and json_text[next_field-1] != '"' and json_text[next_field-1] != '\\':
                                # Might be truncated, try to close it
                                # Look for the end of the value
                                end_pos = json_text.find('",', quote_start + 1)
                                if end_pos < 0:
                                    # No closing found, try to add it before next field
                                    next_comma = json_text.find(',', quote_start + 100)
                                    if next_comma > 0:
                                        json_text = json_text[:next_comma] + '"' + json_text[next_comma:]
                
                try:
                    parsed_data = json.loads(json_text)
                except json.JSONDecodeError as json_err:
                    # If still fails, try to extract just the months object
                    print(f"  Warning: JSON parse error, attempting recovery: {json_err}")
                    # Try to extract months object directly
                    months_match = re.search(r'"months":\s*\{([^}]*\{[^}]*\}[^}]*)*\}', json_text, re.DOTALL)
                    if months_match:
                        months_text = '{' + months_match.group(0) + '}'
                        try:
                            parsed_data = json.loads(months_text)
                        except:
                            raise json_err
                    else:
                        raise json_err
                
                # Build the final JSON structure
                result_dict = {
                    "segment": {
                        "c_srot": c_srot,
                        "department": department,
                        "group": group,
                        "sub_group": sub_group
                    },
                    "generated_at": datetime.now().isoformat(),
                    "months": {}
                }
                
                # Process each month from the parsed data
                for month_num in range(1, 13):
                    month_str = str(month_num)
                    if month_str in parsed_data.get("months", {}):
                        month_info = parsed_data["months"][month_str]
                        # Add item count
                        month_info["item_count"] = len(month_data[month_num]) if month_num in month_data else 0
                        
                        # Ensure all required fields exist with defaults
                        if "themes" not in month_info:
                            month_info["themes"] = []
                        if "attributes" not in month_info:
                            month_info["attributes"] = {"materials": [], "colors": [], "styles": []}
                        if "categories" not in month_info:
                            month_info["categories"] = []
                        if "summary" not in month_info:
                            month_info["summary"] = "No summary available"
                        
                        result_dict["months"][month_str] = month_info
                
                # Validate with Pydantic
                try:
                    result = SeasonalIntelligenceReport(**result_dict)
                    print(f"✓ Successfully parsed and validated JSON for {len(result.months)} months")
                    return result.model_dump()
                except Exception as e:
                    print(f"Warning: Pydantic validation failed: {e}")
                    print("Returning unvalidated structure...")
                    return result_dict
            else:
                raise ValueError("No JSON found in response")
                
        except (json.JSONDecodeError, ValueError, KeyError) as e:
            print(f"Error: Could not parse JSON from LLM response: {e}")
            print("Attempting to recover partial data...")
            
            # Try to extract partial months data even if JSON is incomplete
            try:
                # Look for any complete month objects
                import re
                months_pattern = r'"(\d+)":\s*\{([^}]*"month_name"[^}]*"summary"[^}]*"themes"[^}]*"attributes"[^}]*"categories"[^}]*)\}'
                months_found = re.findall(months_pattern, full_response, re.DOTALL)
                
                if months_found:
                    print(f"  Found {len(months_found)} complete month entries")
                    result_dict = {
                        "segment": {
                            "c_srot": c_srot,
                            "department": department,
                            "group": group,
                            "sub_group": sub_group
                        },
                        "generated_at": datetime.now().isoformat(),
                        "months": {}
                    }
                    
                    # Try to extract what we can
                    for month_str, month_content in months_found:
                        try:
                            month_obj = json.loads('{' + month_content + '}')
                            month_obj["item_count"] = len(month_data[int(month_str)]) if int(month_str) in month_data else 0
                            if "themes" not in month_obj:
                                month_obj["themes"] = []
                            if "attributes" not in month_obj:
                                month_obj["attributes"] = {"materials": [], "colors": [], "styles": []}
                            if "categories" not in month_obj:
                                month_obj["categories"] = []
                            if "summary" not in month_obj:
                                month_obj["summary"] = "Summary unavailable due to parsing error"
                            result_dict["months"][month_str] = month_obj
                        except:
                            continue
                    
                    if result_dict["months"]:
                        print(f"  Recovered {len(result_dict['months'])} months")
                        return result_dict
            except Exception as recovery_err:
                print(f"  Recovery also failed: {recovery_err}")
            
            print("Response preview:", full_response[:500])
            return None
        
    except Exception as e:
        print(f"Error calling Claude API: {e}")
        import traceback
        traceback.print_exc()
        return None

def main():
    """Main entry point for command-line usage."""
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)
    
    c_srot = sys.argv[1]
    department = sys.argv[2]
    group = sys.argv[3]
    sub_group = sys.argv[4]
    n_items = int(sys.argv[5]) if len(sys.argv) > 5 else 30
    
    print("=" * 80)
    print("Monthly Seasonal Intelligence Generator")
    print("=" * 80)
    
    # Generate intelligence
    result = get_monthly_seasonal_intelligence(
        c_srot=c_srot,
        department=department,
        group=group,
        sub_group=sub_group,
        n_items=n_items
    )
    
    if result:
        # Validate with Pydantic before saving
        try:
            validated_result = SeasonalIntelligenceReport(**result)
            result_dict = validated_result.model_dump()
        except Exception as e:
            print(f"Warning: Final validation failed: {e}")
            print("Saving unvalidated structure...")
            result_dict = result
        
        # Create artifacts folder structure
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        artifacts_dir = Path(__file__).parent / 'artifacts'
        season_intel_dir = artifacts_dir / 'season_intel' / timestamp
        season_intel_dir.mkdir(parents=True, exist_ok=True)
        
        # Save to JSON file
        segment_name = f"{c_srot}_{department}_{group}_{sub_group}".replace(' ', '_').replace('/', '_')
        output_file = season_intel_dir / f"seasonal_intelligence_{segment_name}_{timestamp}.json"
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(result_dict, f, indent=2, ensure_ascii=False)
        
        print(f"\n✓ Seasonal intelligence saved to: {output_file}")
        print(f"  Generated for {len(result_dict['months'])} months")
        print(f"  Segment: {c_srot} / {department} / {group} / {sub_group}")
    else:
        print("\n✗ Failed to generate seasonal intelligence")
        sys.exit(1)

if __name__ == '__main__':
    main()

