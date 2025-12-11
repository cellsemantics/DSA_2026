# Order Planning Workflow - Complete Summary

## Overview
This workflow generates 4-month monthly demand forecasts for top-performing core SKU products using a combination of historical sales data, LLM intelligence, seasonal patterns, and market trends.

## Workflow Components

### 1. Data Sources

#### Top 50 Core Items (`extract_top_core_items.py`)
- **Source**: `sku_master` table in PostgreSQL
- **Filter**: Core line items (pcode: C, K, or P)
- **Selection**: Top 50 items by `sales_90d` (summed across all territories)
- **Output**: `Artifacts/top_50_core_items.csv`
- **Contains**: item_code, description, department, group_value, total_sales_90d, territory breakdowns

#### SKU Master Data
- **Source**: `sku_master` table
- **Key Fields**:
  - `item_code`: Unique SKU identifier
  - `sku_details`: JSON with description, department, group, pcode, hem, csrot (territory)
  - `stock_by_territory`: JSON with stock quantities per territory (KSA, UAE, OMN, QTR)
  - `sales_by_territory`: JSON with sales data per territory:
    - `qty_30d`: Quantity sold in last 30 days
    - `qty_90d`: Quantity sold in last 90 days
    - `sales_30d`: Revenue in last 30 days
    - `sales_90d`: Revenue in last 90 days
  - `lead_time_days`: Supplier lead time

#### Keyword Revenue Mapping (`keyword_revenue_mapping.py`)
- **Source**: Extracts keywords from SKU descriptions using KeyBERT
- **Process**: Maps sales_90d revenue to each keyword additively across SKUs
- **Output**: `Artifacts/keyword_revenue_mapping_top50.csv`
- **Contains**: keyword, total_revenue, score (0-1 normalized), sku_count
- **Purpose**: Identifies which keywords are associated with high sales
- **Safety Indicator**: If keywords have score > 0.15, suggests "play safe" (conservative forecasting)

### 2. Forecast Generation Process

#### Step 1: Baseline Calculation (`calculate_baseline_forecast`)
**Purpose**: Calculate realistic monthly forecast based on historical sales patterns

**Process**:
1. Extract `qty_30d` and `qty_90d` from `sales_by_territory` (summed across all territories)
2. Calculate daily rates:
   - `daily_rate_30d = qty_30d / 30`
   - `daily_rate_90d = qty_90d / 90`
3. Determine base daily rate:
   - If `daily_rate_30d > 0`: Use 30d rate (more recent)
   - If accelerating (30d rate > 90d rate * 1.1): Use weighted average (70% 30d + 30% 90d)
   - Otherwise: Use 90d rate
4. Calculate monthly baseline: `monthly_baseline = base_daily_rate * 30`

**Example**:
- qty_30d = 60 units → daily_rate_30d = 2.0 units/day
- qty_90d = 150 units → daily_rate_90d = 1.67 units/day
- Since 2.0 > 1.67 * 1.1 (1.84), use weighted: (2.0 * 0.7) + (1.67 * 0.3) = 1.9 units/day
- Monthly baseline = 1.9 * 30 = 57 units/month

#### Step 2: Seasonal Intelligence (`get_seasonal_intelligence`)
**Purpose**: Provide month-specific seasonal patterns to adjust forecasts

**Current Implementation** (Simplified):
- Returns general seasonal descriptions for each month
- Examples:
  - January: "Post-holiday period, typically lower demand"
  - November: "Pre-holiday, high demand"
  - December: "Holiday season, peak demand"

**How It Works**:
1. Takes month number (1-12) as input
2. Returns seasonal context for that month
3. LLM uses this to adjust monthly forecasts (typically ±20-30% from baseline)

**Future Enhancement**:
- Can load from `generate_seasonal_intelligence.py` output (JSON files)
- Would contain detailed analysis of:
  - Top-selling items per month
  - Seasonal themes (colors, materials, styles)
  - Product attributes that perform well in each month
  - Month-specific demand patterns

#### Step 3: Trend Intelligence (`get_trend_intelligence`)
**Purpose**: Provide market trend information to adjust forecasts

**Current Implementation** (Simplified):
- Returns general market trend statement
- Example: "Current market trends show preference for modern designs, neutral colors, and functional storage solutions."

**How It Works**:
1. Provides context about current market preferences
2. LLM uses this to identify if product attributes align with trends
3. If aligned: Slightly increase forecast
4. If not aligned: Slightly decrease forecast

**Future Enhancement**:
- Can load from `generate_global_trends.py` output (JSON files)
- Would contain:
  - Trending style keywords extracted from top products
  - Market trend analysis from external sources (Tavily API, Google Trends)
  - Product attribute trends (materials, colors, styles gaining/losing popularity)

#### Step 4: Keyword Safety Check (`check_keyword_safety`)
**Purpose**: Identify if product keywords suggest conservative forecasting

**Process**:
1. Extract keywords from product description using KeyBERT
2. Look up each keyword in `keyword_revenue_mapping_top50.csv`
3. Get scores for matching keywords
4. If max score > 0.15: Flag as "HIGH - Play safe"
5. LLM uses this to be more conservative (closer to baseline or slightly below)

**Rationale**: Keywords with high scores are associated with significant revenue, suggesting these are important products that should be forecasted conservatively to avoid stockouts.

#### Step 5: LLM Forecast Generation (`get_llm_forecast`)
**Purpose**: Generate intelligent monthly forecasts using LLM, grounded in historical data

**Input to LLM**:
1. Product description
2. Detailed historical sales data:
   - Last 30 days: qty and daily rate
   - Last 90 days: qty and daily rate
   - Calculated monthly baseline
   - Territory breakdown
3. Seasonal intelligence for next 4 months
4. Trend intelligence
5. Keyword safety indicator

**LLM Constraints** (in prompt):
- Monthly forecasts must be within 0.5x to 2.0x of baseline
- Total 4-month forecast must be within 0.5x to 2.0x of baseline
- Apply seasonal adjustments (typically ±20-30%)
- If keyword safety HIGH: Be conservative (closer to baseline)

**LLM Output**:
- month1_qty, month2_qty, month3_qty, month4_qty
- total_4month_demand (sum)
- reasoning (detailed explanation)

**Validation & Capping**:
- Hard cap: Max 2.5x baseline per month
- Minimum: 30% of baseline per month
- Rounds to integers
- Recalculates total if needed

### 3. Output Structure

**File**: `Artifacts/forecast_top50_4months.csv`

**Columns**:
- `item_code`: SKU identifier
- `sku_master_info`: Nested JSON containing:
  - item_code, description, department, group_value, sub_group
  - pcode, hem, lead_time_days
  - territories: Object with territory-specific details (csrot, etc.)
- `total_4month_demand`: Sum of next 4 months
- `month1_demand`, `month2_demand`, `month3_demand`, `month4_demand`: Individual month forecasts
- `stock_ksa`, `stock_uae`, `stock_omn`, `stock_qtr`: Current stock by territory
- `in_transit`: Items in transit (placeholder, currently 0)
- `llm_reasoning`: Detailed reasoning from LLM explaining the forecast

## Workflow Flow Diagram

```
1. Load Top 50 SKUs
   ↓
2. For each SKU:
   ├─ Query SKU master data
   ├─ Extract sales history (30d, 90d)
   ├─ Calculate baseline forecast (from daily rates)
   ├─ Check keyword safety (score > 0.15?)
   ├─ Get seasonal intelligence (month-specific patterns)
   ├─ Get trend intelligence (market trends)
   └─ Generate LLM forecast (grounded in baseline)
       ├─ Apply seasonal adjustments
       ├─ Apply trend adjustments
       ├─ Apply keyword safety (if HIGH, be conservative)
       └─ Validate & cap (0.5x - 2.5x baseline)
   ↓
3. Aggregate results
   ↓
4. Save to CSV
```

## Key Features

### Historical Data Grounding
- All forecasts start from calculated baseline (daily rates from 30d/90d sales)
- LLM can only adjust within reasonable bounds (0.5x - 2.0x)
- Hard caps prevent exorbitant numbers (max 2.5x)

### Seasonal Adjustments
- Each month gets seasonal context
- LLM applies month-specific adjustments
- Typically ±20-30% from baseline

### Trend Adjustments
- Market trend information influences forecast
- Products aligned with trends: slight increase
- Products not aligned: slight decrease

### Safety Mechanisms
- Keyword safety: High-scoring keywords → conservative forecasts
- Validation: All forecasts validated and capped
- Fallback: If LLM fails, uses baseline forecast

## Testing Mode

Currently configured to process **5 SKUs** for testing (instead of 50).

To change: Modify line in `generate_forecast_top50.py`:
```python
top_50_item_codes = top_50_item_codes[:5]  # Change 5 to 50 for full run
```


