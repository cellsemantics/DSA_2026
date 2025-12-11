"""
Generate Global Trends Report using Tavily API

This script analyzes top-performing products from the last 90 days for a given segment,
extracts meaningful product phrases (2-3 words) from product descriptions, queries Tavily API,
and generates a global trends JSON report.

Usage:
    python generate_global_trends.py <c_srot> <department> <group> <sub_group> [n_items]

Example:
    python generate_global_trends.py UAE Bedroom "Bedroom Storage" Nightstand 50

Output:
    Saves JSON file to: global_trends_<segment>_<timestamp>.json
"""
import psycopg2
import json
import re
import pandas as pd
from pathlib import Path
from datetime import datetime
from collections import Counter
import sys
from pydantic import BaseModel, Field
from typing import List
import time

try:
    from pytrends.request import TrendReq
except ImportError:
    print("Error: pytrends not installed. Install with: pip install pytrends")
    sys.exit(1)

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

# Pydantic model for JSON structure validation
class GlobalTrendsReport(BaseModel):
    """Global trends report structure."""
    segment: str = Field(..., description="Segment in format: c_srot/department/group/sub_group")
    generated_at: str = Field(..., description="Timestamp in format: YYYY-MM-DD HH:MM:SS")
    trending_styles: List[str] = Field(default_factory=list, description="List of trending style keywords")

def extract_keywords_from_descriptions(descriptions, max_keywords=20):
    """
    Extract meaningful product phrases (2-3 words) from product descriptions.
    These should be commonly searched product phrases, not single words.
    
    Args:
        descriptions: List of product description strings
        max_keywords: Maximum number of phrases to extract
    
    Returns:
        list: List of meaningful product phrase strings (2-3 words)
    """
    # Common stop words and region-specific terms to remove
    stop_words = {
        'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
        'of', 'with', 'by', 'from', 'as', 'is', 'was', 'are', 'were', 'be',
        'been', 'being', 'have', 'has', 'had', 'do', 'does', 'did', 'will',
        'would', 'should', 'could', 'may', 'might', 'must', 'can', 'this',
        'that', 'these', 'those', 'i', 'you', 'he', 'she', 'it', 'we', 'they',
        'piece', 'pieces', 'inch', 'cm', 'mm', 'size', 'color', 'colour'
    }
    
    # Region-specific terms to remove
    region_terms = {'uae', 'ksa', 'qtr', 'qatar', 'saudi', 'arabia', 'emirates', 'dubai', 'abu', 'dhabi'}
    
    # Common generic furniture words that don't add value as standalone
    generic_words = {'stand', 'table', 'chair', 'sofa', 'bed', 'set', 'unit', 'cabinet', 'drawer', 'door'}
    
    # Collect meaningful phrases (2-3 words)
    all_phrases = []
    
    for desc in descriptions:
        if not desc or pd.isna(desc):
            continue
        
        desc_str = str(desc).lower()
        
        # Extract words (minimum 3 characters)
        words = re.findall(r'\b[a-zA-Z]{3,}\b', desc_str)
        
        # Filter out stop words, region terms, and generic words
        filtered_words = [
            w for w in words 
            if w not in stop_words 
            and w not in region_terms
            and len(w) >= 3
        ]
        
        # Generate 2-word phrases
        for i in range(len(filtered_words) - 1):
            phrase = f"{filtered_words[i]} {filtered_words[i+1]}"
            # Only add if both words are meaningful (not both generic)
            if not (filtered_words[i] in generic_words and filtered_words[i+1] in generic_words):
                all_phrases.append(phrase)
        
        # Generate 3-word phrases
        for i in range(len(filtered_words) - 2):
            phrase = f"{filtered_words[i]} {filtered_words[i+1]} {filtered_words[i+2]}"
            # Only add if at least one word is not generic
            if not all(w in generic_words for w in [filtered_words[i], filtered_words[i+1], filtered_words[i+2]]):
                all_phrases.append(phrase)
    
    # Get most common phrases
    phrase_counts = Counter(all_phrases)
    
    # Filter out phrases that are too generic or appear only once
    meaningful_phrases = [
        phrase for phrase, count in phrase_counts.most_common(max_keywords * 2)
        if count >= 2  # Must appear at least twice across products
        and len(phrase.split()) >= 2  # Must be at least 2 words
        and not all(word in generic_words for word in phrase.split())  # Not all generic words
    ]
    
    # Return top N most common meaningful phrases
    return meaningful_phrases[:max_keywords]

def get_top_products_90d(c_srot, department, group, sub_group, n_items=50):
    """
    Get top N products from last 90 days for a segment.
    
    Args:
        c_srot: Territory code
        department: Department name
        group: Product group
        sub_group: Product sub-group
        n_items: Number of top items to retrieve
    
    Returns:
        list: List of product descriptions
    """
    config = load_config()
    conn = psycopg2.connect(config['SUPABASE_CONNECTION_STRING'])
    cur = conn.cursor()
    
    # Get max order_date as reference
    cur.execute("SELECT MAX(order_date) FROM furplan_sales")
    max_date = cur.fetchone()[0]
    
    if max_date is None:
        cur.close()
        conn.close()
        return []
    
    # Query top products from last 90 days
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
          AND order_date >= %s - INTERVAL '90 days'
          AND order_date <= %s
          AND item_description IS NOT NULL
        GROUP BY item_description
        HAVING SUM(sales_aed) > 0
        ORDER BY score DESC
        LIMIT %s
    """
    
    cur.execute(query, (c_srot, department, group, sub_group, max_date, max_date, n_items))
    results = cur.fetchall()
    
    descriptions = [row[0] for row in results if row[0]]
    
    cur.close()
    conn.close()
    
    return descriptions

def get_search_trend_tavily(keyword, api_key, max_results=10):
    """
    Fetches search trend data for a keyword using Tavily API and analyzes upcoming trends.
    
    Args:
        keyword: string - product phrase to search
        api_key: Tavily API key
        max_results: Maximum number of search results to analyze
    
    Returns:
        dict: Dictionary with trend analysis including upcoming trend direction
    """
    try:
        from tavily import TavilyClient
        from datetime import datetime, timedelta
        
        client = TavilyClient(api_key=api_key)
        
        # Search for the keyword
        response = client.search(
            query=keyword,
            search_depth="advanced",
            max_results=max_results,
            include_answer=True,
            include_raw_content=False
        )
        
        if not response or 'results' not in response:
            return None
        
        results = response.get('results', [])
        answer = response.get('answer', '')
        
        if not results:
            return None
        
        # Analyze recency to gauge upcoming trends
        now = datetime.now()
        three_months_ago = now - timedelta(days=90)
        six_months_ago = now - timedelta(days=180)
        
        recent_3m = 0
        recent_6m = 0
        
        for result in results:
            published_date = result.get('published_date')
            if published_date:
                try:
                    pub_date = datetime.fromisoformat(published_date.replace('Z', '+00:00'))
                    pub_date_naive = pub_date.replace(tzinfo=None)
                    if pub_date_naive >= three_months_ago:
                        recent_3m += 1
                    if pub_date_naive >= six_months_ago:
                        recent_6m += 1
                except:
                    pass
        
        # Determine upcoming trend based on recency pattern
        total = len(results)
        recent_3m_pct = (recent_3m / total) if total > 0 else 0
        recent_6m_pct = (recent_6m / total) if total > 0 else 0
        
        # Trend analysis: if >60% of results are from last 3 months, it's strongly upcoming
        # If 40-60% from last 3 months, it's moderately upcoming
        # If <40% but >60% from last 6 months, it's stable
        # Otherwise, it's declining
        if recent_3m_pct >= 0.6:
            trend = "strongly_upcoming"
        elif recent_3m_pct >= 0.4:
            trend = "moderately_upcoming"
        elif recent_6m_pct >= 0.6:
            trend = "stable"
        else:
            trend = "declining"
        
        # Extract key insight and styles from answer summary
        insight = answer[:300] if answer else ""
        
        # Extract style keywords from results (materials, colors, design styles)
        style_keywords = []
        for result in results[:5]:  # Top 5 results
            title = result.get('title', '').lower()
            content = result.get('content', '').lower() if result.get('content') else ''
            text = title + ' ' + content
            
            # Look for style-related terms
            style_terms = ['modern', 'minimalist', 'contemporary', 'rustic', 'industrial', 
                          'scandinavian', 'mid-century', 'bohemian', 'traditional', 'classic',
                          'wood', 'metal', 'glass', 'marble', 'leather', 'fabric',
                          'white', 'black', 'gray', 'brown', 'walnut', 'oak', 'teak',
                          'geometric', 'curved', 'sleek', 'bold', 'neutral', 'vibrant']
            
            for term in style_terms:
                if term in text and term not in style_keywords:
                    style_keywords.append(term)
        
        return {
            'trend': trend,
            'recent_3m_pct': round(recent_3m_pct * 100, 1),
            'insight': insight,
            'styles': style_keywords[:5]  # Top 5 style keywords
        }
            
    except Exception as e:
        print(f"  Error fetching trend for '{keyword}': {e}")
        return None

def query_tavily_trends(keywords, api_key, max_results=10):
    """
    Query Tavily API for given product phrases to get trend data.
    
    Args:
        keywords: List of keyword strings (product phrases) - max 5
        api_key: Tavily API key
        max_results: Maximum number of search results per query
    
    Returns:
        dict: Dictionary with concise trend data for each keyword
    """
    if not keywords:
        return {}
    
    if not api_key:
        print("Error: TAVILY_API_KEY not found in config.env")
        return {}
    
    print(f"Querying Tavily API for {len(keywords)} product phrases...")
    
    trend_data = {}
    
    # Process keywords one at a time
    for idx, keyword in enumerate(keywords, 1):
        print(f"  [{idx}/{len(keywords)}] Querying: '{keyword}'")
        
        try:
            result = get_search_trend_tavily(keyword, api_key, max_results=max_results)
            
            if result is not None:
                trend_data[keyword] = {
                    'trend': result.get('trend', 'unknown'),
                    'recent_3m_pct': result.get('recent_3m_pct', 0),
                    'insight': result.get('insight', ''),
                    'styles': result.get('styles', [])
                }
            else:
                trend_data[keyword] = {
                    'trend': 'no_data',
                    'recent_3m_pct': 0,
                    'insight': '',
                    'styles': []
                }
            
            # Rate limiting
            time.sleep(0.5)
            
        except Exception as e:
            print(f"  Warning: Error processing '{keyword}': {e}")
            trend_data[keyword] = {
                'trend': 'error',
                'recent_3m_pct': 0,
                'insight': ''
            }
            time.sleep(0.5)
    
    return trend_data

def generate_global_trends(c_srot, department, group, sub_group, n_items=50):
    """
    Generate global trends report for a product segment.
    
    Args:
        c_srot: Territory code
        department: Department name
        group: Product group
        sub_group: Product sub-group
        n_items: Number of top items to analyze (default 50)
    
    Returns:
        dict: JSON structure with global trends data
    """
    # Load config
    config = load_config()
    
    print("=" * 80)
    print("Global Trends Generator")
    print("=" * 80)
    print(f"Segment: {c_srot} / {department} / {group} / {sub_group}")
    print(f"Analyzing top {n_items} products from last 90 days\n")
    
    # Get top products
    print("Step 1: Querying database for top products...")
    descriptions = get_top_products_90d(c_srot, department, group, sub_group, n_items)
    
    if not descriptions:
        print("Error: No products found for this segment")
        return None
    
    print(f"✓ Found {len(descriptions)} products")
    
    # Extract keywords (meaningful product phrases) - limit to 5 carefully selected
    print("\nStep 2: Extracting meaningful product phrases (max 5)...")
    all_keywords = extract_keywords_from_descriptions(descriptions, max_keywords=20)
    
    if not all_keywords:
        print("Error: Could not extract product phrases from product descriptions")
        return None
    
    # Select top 5 most representative phrases
    # Prioritize phrases that appear more frequently and are more specific
    keywords = all_keywords[:5]
    
    print(f"✓ Selected {len(keywords)} key phrases for trend analysis: {', '.join(keywords)}")
    
    # Query Tavily API
    print("\nStep 3: Querying Tavily API for trend data...")
    api_key = config.get('TAVILY_API_KEY')
    trend_data = query_tavily_trends(keywords, api_key, max_results=10)
    
    if not trend_data:
        print("Warning: No trend data retrieved from Tavily API")
        trend_data = {}
    
    # Extract all trending styles from upcoming trends
    trending_styles = []
    for phrase, data in trend_data.items():
        trend = data.get('trend', '')
        # Only include styles from upcoming trends (strongly or moderately)
        if trend.endswith('upcoming'):
            styles = data.get('styles', [])
            trending_styles.extend(styles)
    
    # Count style frequency and get most popular (top 10)
    style_counts = Counter(trending_styles)
    top_trending_styles = [style for style, count in style_counts.most_common(10)]
    
    # If no upcoming trends found, extract from all trends
    if not top_trending_styles:
        for phrase, data in trend_data.items():
            styles = data.get('styles', [])
            trending_styles.extend(styles)
        style_counts = Counter(trending_styles)
        top_trending_styles = [style for style, count in style_counts.most_common(10)]
    
    # Also extract from insights for additional context
    all_insights = ' '.join([data.get('insight', '') for data in trend_data.values()]).lower()
    
    # Build simple JSON with just trending styles
    result_dict = {
        "segment": f"{c_srot}/{department}/{group}/{sub_group}",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "trending_styles": top_trending_styles if top_trending_styles else []
    }
    
    # Validate with Pydantic
    try:
        result = GlobalTrendsReport(**result_dict)
        print(f"\n✓ Generated and validated global trends report")
        print(f"  Phrases analyzed: {len(keywords)}")
        print(f"  Trending styles found: {len(result.trending_styles)}")
        print(f"  Top styles: {', '.join(result.trending_styles[:5])}")
        return result.model_dump()
    except Exception as e:
        print(f"Warning: Pydantic validation failed: {e}")
        print("Returning unvalidated structure...")
        return result_dict

def main():
    """Main entry point for command-line usage."""
    if len(sys.argv) < 5:
        print(__doc__)
        sys.exit(1)
    
    c_srot = sys.argv[1]
    department = sys.argv[2]
    group = sys.argv[3]
    sub_group = sys.argv[4]
    n_items = int(sys.argv[5]) if len(sys.argv) > 5 else 50
    
    # Generate trends
    result = generate_global_trends(
        c_srot=c_srot,
        department=department,
        group=group,
        sub_group=sub_group,
        n_items=n_items
    )
    
    if result:
        # Validate with Pydantic before saving
        try:
            validated_result = GlobalTrendsReport(**result)
            result_dict = validated_result.model_dump()
        except Exception as e:
            print(f"Warning: Final validation failed: {e}")
            print("Saving unvalidated structure...")
            result_dict = result
        
        # Create artifacts folder structure
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        artifacts_dir = Path(__file__).parent / 'artifacts'
        global_trend_dir = artifacts_dir / 'global_trend_intel' / timestamp
        global_trend_dir.mkdir(parents=True, exist_ok=True)
        
        # Save to JSON file
        segment_name = f"{c_srot}_{department}_{group}_{sub_group}".replace(' ', '_').replace('/', '_')
        output_file = global_trend_dir / f"global_trends_{segment_name}_{timestamp}.json"
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(result_dict, f, indent=2, ensure_ascii=False)
        
        print(f"\n✓ Global trends report saved to: {output_file}")
    else:
        print("\n✗ Failed to generate global trends report")
        sys.exit(1)

if __name__ == '__main__':
    main()

