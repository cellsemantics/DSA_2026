# Demand Forecasting Process Documentation

## Overview
End-to-end demand forecasting system for top 50 core SKUs using LLM-based forecasting, seasonal intelligence, trend analysis, and quantile-based rationalization.

---

## Data Flow

```
Database Tables
    ↓
[Step 1] Extract Top 50 Core Items
    ↓
top_50_core_items.csv
    ↓
[Step 2] Keyword Revenue Mapping
    ↓
keyword_revenue_mapping_top50.csv
    ↓
[Step 3] Generate Quantile Master
    ↓
quantile_master_csrot_department.csv
    ↓
[Step 4] Generate Forecasts (uses all above)
    ↓
forecast_top50_4months_YYYYMMDD_HHMMSS.xlsx
```

---

## Step 1: Top 50 Core Items Selection

**Script**: `Code/extract_top_core_items.py`

**Usage**:
```bash
cd Code
python extract_top_core_items.py
```

**Database Query**:
```sql
SELECT item_code, sku_details, sales_by_territory, lead_time_days 
FROM sku_master
```

**Data Wrangling**:
1. **Filter Core Lines**: Extract `pcode` from `sku_details` JSON field
   - Filter: `pcode IN ('C', 'K', 'P')` (Continued, Key, Promotional lines)
   - Source: `sku_master.sku_details` (JSON) → `pcode` field

2. **Extract Sales Data**: Parse `sales_by_territory` JSON field
   - Source: `sku_master.sales_by_territory` (JSON)
   - Structure: `{"KSA": {"sales_90d": value, ...}, "UAE": {...}, "OMN": {...}, "QTR": {...}}`
   - Calculation: Sum `sales_90d` across all territories (KSA, UAE, OMN, QTR)
   - Formula: `total_sales_90d = Σ(sales_90d[territory])` for all territories

3. **Ranking**: Sort by `total_sales_90d` (descending)

4. **Selection**: Top 50 items

**Output**: `Artifacts/top_50_core_items.csv`
- Columns: `item_code`, `description`, `department`, `group_value`, `sub_group`, `pcode`, `hem`, `sales_90d`, `sales_by_territory` (JSON), `lead_time_days`

**Key Database Fields**:
- Table: `sku_master`
- Fields: `item_code`, `sku_details` (JSON), `sales_by_territory` (JSON), `lead_time_days`

---

## Step 2: Keyword Revenue Mapping

**Script**: `Code/keyword_revenue_mapping.py`

**Usage**:
```bash
cd Code
python keyword_revenue_mapping.py
```

**Input**: `Artifacts/top_50_core_items.csv`

**Database Query**:
```sql
SELECT item_code, sku_details, sales_by_territory 
FROM sku_master
WHERE item_code IN (top_50_item_codes)
```

**Data Wrangling**:

1. **Keyword Extraction** (per SKU):
   - Model: `sentence-transformers/all-MiniLM-L6-v2` (via KeyBERT)
   - Source: `sku_details` JSON → `description` field
   - Parameters:
     - N-gram range: (1, 3) words
     - Top N: 10 keywords per SKU
     - MMR diversity: 0.5
   - Output: List of (keyword_phrase, relevance_score) tuples

2. **Revenue Mapping**:
   - For each SKU:
     - Extract `sales_90d` from `sales_by_territory` JSON (summed across territories)
     - For each extracted keyword:
       - Add `sales_90d` to keyword's total revenue
       - Formula: `keyword_revenue[keyword] += sales_90d`
   - Keywords appearing in multiple SKUs accumulate revenue additively

3. **Scoring** (0-1 scale):
   - Find maximum revenue: `max_revenue = max(keyword_revenue.values())`
   - Normalize: `score = keyword_revenue / max_revenue`
   - Round to 2 decimal places

**Output**: `Artifacts/keyword_revenue_mapping_top50.csv`
- Columns: `keyword`, `total_revenue`, `sku_count`, `score`

**Usage in Forecasting**:
- Keywords with `score > 0.15` trigger "keyword safety" indicator
- LLM uses this to be more conservative in forecasting

---

## Step 3: Quantile Master Table Generation

**Script**: `Code/generate_quantile_master.py`

**Usage**:
```bash
cd Code
python generate_quantile_master.py
```

**Database Query**:
```sql
SELECT 
    "Territory" as c_srot,
    "Department_Desc" as department,
    CAST(REPLACE("Qty_Receipt", ',', '') AS NUMERIC) as qty_receipt
FROM "Receipt_details_from_2023_till_dateSheet1"
WHERE "Territory" IS NOT NULL
  AND "Department_Desc" IS NOT NULL
  AND "Qty_Receipt" IS NOT NULL
  AND "Qty_Receipt" != ''
  AND TRIM("Qty_Receipt") != ''
  AND CAST(REPLACE("Qty_Receipt", ',', '') AS NUMERIC) > 0
ORDER BY "Territory", "Department_Desc", CAST(REPLACE("Qty_Receipt", ',', '') AS NUMERIC)
```

**Data Wrangling**:

1. **Data Cleaning**:
   - Remove commas from `Qty_Receipt` (e.g., "2,280" → 2280)
   - Filter: `qty_receipt > 0`

2. **Grouping**:
   - Group by: `(Territory, Department_Desc)`
   - Each group contains all individual receipt quantities for that combination

3. **Quantile Calculation** (per group):
   - Q25: `numpy.percentile(receipt_qtys, 25)` - 25th percentile
   - Q50: `numpy.percentile(receipt_qtys, 50)` - Median
   - Q75: `numpy.percentile(receipt_qtys, 75)` - 75th percentile
   - Q100: `numpy.percentile(receipt_qtys, 100)` - Maximum
   - Mean: `numpy.mean(receipt_qtys)`
   - Std: `numpy.std(receipt_qtys)`
   - Count: Number of receipt records

**Output**: `Artifacts/quantile_master_csrot_department.csv`
- Columns: `c_srot`, `department`, `q25`, `q50`, `q75`, `q100`, `mean`, `std`, `receipt_count`

**Key Database Fields**:
- Table: `Receipt_details_from_2023_till_dateSheet1`
- Fields: `Territory`, `Department_Desc`, `Qty_Receipt` (string with commas)

**Purpose**: Represents typical order sizes per territory/department for rationalizing forecasts

---

## Step 4: Demand Forecasting

**Script**: `Code/generate_forecast_top50.py`

**Usage**:
```bash
cd Code
python generate_forecast_top50.py
```

**Inputs**:
- `Artifacts/top_50_core_items.csv`
- `Artifacts/keyword_revenue_mapping_top50.csv`
- `Artifacts/quantile_master_csrot_department.csv`

**Forecast Window**:
- Start: October (month 10) - since last data is September
- Months: October, November, December, January
- Column names: `Oct_25`, `Nov_25`, `Dec_25`, `Jan_26` (format: `{MonthAbbrev}_{YY}`)

---

### 4.1 Data Preparation

**Database Queries**:

1. **SKU Master Data**:
```sql
SELECT item_code, sku_details, stock_by_territory, sales_by_territory, lead_time_days
FROM sku_master
WHERE item_code IN (top_50_item_codes)
```

**Fields Used**:
- `sku_details` (JSON): `description`, `department`, `group_value`, `sub_group`, `pcode`, `hem`, `csrot`
- `stock_by_territory` (JSON): `{"KSA": {"stock_qty": value}, "UAE": {...}, ...}`
- `sales_by_territory` (JSON): `{"KSA": {"qty_30d": value, "qty_90d": value, "sales_30d": value, "sales_90d": value}, ...}`

2. **Financial Metrics** (per item_code):
```sql
SELECT 
    AVG(cost_col) as avg_cost,
    AVG(sales_col) as avg_sales,
    COUNT(*) as record_count
FROM furplan_sales
WHERE item_code = %s
  AND cost_col IS NOT NULL
  AND sales_col IS NOT NULL
  AND cost_col > 0
```

**Margin Calculation**:
- Formula: `avg_margin_pct = ((avg_sales - avg_cost) / avg_cost) * 100`
- Uses same rounded `avg_cost` and `avg_sales` values stored in SKU_info for consistency

**Key Database Fields**:
- Table: `furplan_sales`
- Fields: `item_code`, `cost_aed` (or `cost`), `sales_aed` (or `sales`)

3. **Seasonal Intelligence** (per month, territory, department, group, sub_group):
```sql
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
```

**Key Database Fields**:
- Table: `furplan_sales`
- Fields: `c_srot`, `department`, `group`, `sub_group`, `order_date`, `item_description`, `sales_aed`, `ordered_qty`

---

### 4.2 Historical Data Analysis

**For each SKU**:

1. **Parse Sales History**:
   - Source: `sales_by_territory` JSON from `sku_master`
   - Extract per territory (KSA, UAE, OMN, QTR):
     - `qty_30d`: Quantity sold in last 30 days
     - `qty_90d`: Quantity sold in last 90 days
     - `sales_30d`: Sales value in last 30 days
     - `sales_90d`: Sales value in last 90 days

2. **Baseline Forecast Calculation**:
   - Daily rates:
     - `daily_rate_30d = qty_30d / 30.0`
     - `daily_rate_90d = qty_90d / 90.0`
   - Base daily rate selection:
     - If `daily_rate_30d > 0`:
       - If `daily_rate_30d > daily_rate_90d * 1.1` (accelerating):
         - `base_daily_rate = (daily_rate_30d * 0.7) + (daily_rate_90d * 0.3)`
       - Else:
         - `base_daily_rate = daily_rate_30d`
     - Else:
       - `base_daily_rate = daily_rate_90d`
   - Monthly baseline:
     - `monthly_baseline = base_daily_rate * 30`

3. **Stock Analysis**:
   - Source: `stock_by_territory` JSON from `sku_master`
   - Extract: `stock_qty` per territory
   - Out-of-stock detection: `stock_qty == 0 AND qty_90d > 0`

---

### 4.3 LLM Forecast Generation

**Prompt Components**:

1. **Product Information**:
   - Description from `sku_details.description`
   - Department, group, sub_group from `sku_details`

2. **Historical Sales Data**:
   - Total 30d/90d quantities and sales
   - Territory-wise breakdown with daily rates
   - Baseline monthly forecast

3. **Stock Information**:
   - Current stock levels by territory
   - Out-of-stock warnings

4. **Financial Metrics**:
   - Average cost price: `avg_cost` (AED)
   - Average sales price: `avg_sales` (AED)
   - Average margin %: `((avg_sales - avg_cost) / avg_cost) * 100`

5. **Seasonal Intelligence** (4 months):
   - Top 30 items per month in same segment
   - Popular materials, colors, styles extracted from descriptions

6. **Trend Intelligence**:
   - Static: "Current market trends show preference for modern designs, neutral colors, and functional storage solutions."

7. **Quantile Reference** (informational only):
   - Q25, Q50, Q75, Q100 per territory/department
   - NOT used to constrain forecasts

8. **Keyword Safety**:
   - HIGH if any keyword score > 0.15
   - NORMAL otherwise

**LLM Decision Logic**:

- **Margin-Based**:
  - High margin (>50%): More aggressive if signals strong
  - Medium margin (25-50%): Balanced approach
  - Low margin (10-25%): Conservative
  - Very low margin (<10%): Very conservative
  - Negative margin: Extremely conservative

- **Seasonal Alignment**: Product attributes vs. seasonal preferences
- **Trend Alignment**: Product features vs. market trends
- **Stock Availability**: Adjust for out-of-stock situations
- **Keyword Safety**: More conservative if HIGH

**LLM Output Format**:
```json
{
    "ksa": {
        "month1_qty": <number>,
        "month2_qty": <number>,
        "month3_qty": <number>,
        "month4_qty": <number>,
        "total_4month": <sum>
    },
    "uae": {...},
    "omn": {...},
    "qtr": {...},
    "total_4month_demand": <sum across all>,
    "reasoning": "<structured text>"
}
```

**Reasoning Structure** (required by LLM):
```
OVERALL APPROACH:
1. Overall forecasting strategy
2. Historical margin analysis (REQUIRED - must explicitly state how margin influenced decisions)
3. Product-seasonal alignment
4. Product-trend alignment
5. Stock availability considerations
6. Keyword safety impact

DETAILED ANALYSIS BY COUNTRY:
KSA ANALYSIS:
1. Historical performance
2. Stock situation
3. Seasonal adjustments
4. Trend adjustments
5. Monthly forecast rationale (Month 1-4)
6. Country summary

[Same for UAE, OMN, QTR]
```

---

### 4.4 Rationalization

**Process** (per country, per month):

1. **Monthly Rationalization**:
   - Input: Monthly forecast from LLM (e.g., `month1_qty`)
   - Lookup: Quantile master for `(territory_code, department)`
   - Rules:
     - If `monthly_forecast ≤ Q75`: Keep as is → `rationalized_month = monthly_forecast`
     - If `Q75 < monthly_forecast ≤ Q100`: Cap at Q75 → `rationalized_month = Q75`
     - If `monthly_forecast > Q100`: Cap at Q100 → `rationalized_month = Q100`
   - If no quantile data: Keep original forecast

2. **4-Month Total**:
   - Sum rationalized monthly forecasts:
     - `rationalized_4month = Σ(rationalized_month[i])` for i = 1 to 4

**Purpose**: Ensures forecasts align with typical order sizes from historical receipts

---

### 4.5 Final Calculations

**For each country** (KSA, UAE, OMN, QTR):

1. **Forecast Qty**: `forecast_qty = LLM_total_4month` (unbiased)

2. **Rationalized Qty**: `rationalized_qty = Σ(rationalized_monthly_forecasts)`

3. **Stock**: `stock = stock_by_territory[country]` (from `sku_master.stock_by_territory` JSON)

4. **Reorder Qty**: `reorder_qty = max(0, rationalized_qty - stock)`

5. **Budget**: `budget = reorder_qty × avg_cost`

**Totals**:
- `total_4month_demand = Σ(forecast_qty)` across all countries
- `total_rationalized_qty = Σ(rationalized_qty)` across all countries
- `total_reorder_qty = Σ(reorder_qty)` across all countries
- `total_budget = Σ(budget)` across all countries

---

## Output Structure

**File**: `Artifacts/forecast_top50_4months_YYYYMMDD_HHMMSS.xlsx`

**Column Groups**:

1. **SKU Identification**:
   - `item_code`: SKU identifier
   - `product_description`: Product description (separate column)
   - `sku_master_info`: JSON with full SKU details, past sales, financial metrics

2. **Total Demand**:
   - `total_4month_demand`: Sum of forecast_qty across all countries

3. **Per Country Columns** (KSA, UAE, OMN, QTR):
   - `{country}_Oct_25`: Monthly forecast for October 2025
   - `{country}_Nov_25`: Monthly forecast for November 2025
   - `{country}_Dec_25`: Monthly forecast for December 2025
   - `{country}_Jan_26`: Monthly forecast for January 2026
   - `{country}_forecast_qty`: Original 4-month forecast (unbiased)
   - `{country}_rationalized_qty`: Rationalized 4-month quantity
   - `{country}_stock`: Current stock level
   - `{country}_reorder_qty`: What needs to be ordered (`max(0, rationalized_qty - stock)`)
   - `{country}_budget`: Budget for reorder (`reorder_qty × avg_cost`)

4. **Financial Totals**:
   - `avg_cost`: Average cost price (AED)
   - `total_rationalized_qty`: Total across all countries
   - `total_reorder_qty`: Total across all countries
   - `total_budget`: Total budget (AED)

5. **Other**:
   - `in_transit`: Placeholder (currently 0)
   - `Reasoning`: LLM-generated reasoning with structured sections (double newlines between sections)

**Excel Formatting**:
- Color-coded column groups (SKU info: light blue, KSA: light orange, UAE: light blue, OMN: light purple, QTR: light green)
- Borders around all cells
- Bold white text on dark blue header
- Frozen header row
- No text wrapping for `sku_master_info` and `Reasoning` columns
- Hierarchically indented JSON in `sku_master_info`

---

## Database Schema Reference

### Table: `sku_master`

**Key Fields**:
- `item_code` (TEXT): SKU identifier
- `sku_details` (JSON): Contains:
  - `description`: Product description
  - `department`: Department name
  - `group_value`: Product group
  - `sub_group`: Product sub-group
  - `pcode`: Product code (C/K/P for core lines)
  - `hem`: HEM code
  - `csrot`: Territory code
- `stock_by_territory` (JSON): `{"KSA": {"stock_qty": value}, "UAE": {...}, ...}`
- `sales_by_territory` (JSON): `{"KSA": {"qty_30d": value, "qty_90d": value, "sales_30d": value, "sales_90d": value}, ...}`
- `lead_time_days` (NUMERIC): Lead time in days

### Table: `furplan_sales`

**Key Fields**:
- `item_code` (TEXT): SKU identifier
- `c_srot` (TEXT): Territory code (KSA, UAE, OMN, QTR)
- `department` (TEXT): Department name
- `group` (TEXT): Product group
- `sub_group` (TEXT): Product sub-group
- `item_description` (TEXT): Product description
- `order_date` (DATE): Order date
- `cost_aed` (NUMERIC): Cost price in AED (or `cost` column)
- `sales_aed` (NUMERIC): Sales price in AED (or `sales` column)
- `ordered_qty` (NUMERIC): Ordered quantity

### Table: `Receipt_details_from_2023_till_dateSheet1`

**Key Fields**:
- `Territory` (TEXT): Territory code (KSA, UAE, OMN, QTR)
- `Department_Desc` (TEXT): Department description
- `Qty_Receipt` (TEXT): Receipt quantity (string with commas, e.g., "2,280")

---

## Key Calculations Summary

1. **Sales Aggregation**: `total_sales_90d = Σ(sales_90d[territory])` for all territories
2. **Baseline Forecast**: `monthly_baseline = base_daily_rate × 30` where `base_daily_rate` is calculated from 30d/90d rates
3. **Margin %**: `avg_margin_pct = ((avg_sales - avg_cost) / avg_cost) × 100`
4. **Rationalization**: Per-month capping based on Q75/Q100 from quantile master
5. **Reorder Qty**: `reorder_qty = max(0, rationalized_qty - stock)`
6. **Budget**: `budget = reorder_qty × avg_cost`

---

## Execution Order

1. **Prerequisites**: Ensure database tables are populated
   - `sku_master` with `sku_details`, `sales_by_territory`, `stock_by_territory`
   - `furplan_sales` with sales transactions
   - `Receipt_details_from_2023_till_dateSheet1` with receipt data

2. **Step 1**: Extract top 50 core items
   ```bash
   python Code/extract_top_core_items.py
   ```

3. **Step 2**: Generate keyword revenue mapping
   ```bash
   python Code/keyword_revenue_mapping.py
   ```

4. **Step 3**: Generate quantile master
   ```bash
   python Code/generate_quantile_master.py
   ```

5. **Step 4**: Generate forecasts
   ```bash
   python Code/generate_forecast_top50.py
   ```

**Note**: Steps 1-3 can be run once and reused. Step 4 should be run regularly for updated forecasts.

---

## Configuration

**File**: `Code/config.env`

**Required Variables**:
- `SUPABASE_CONNECTION_STRING`: PostgreSQL connection string
- `OPENAI_API_KEY` or `CLAUDE_API_KEY`: LLM API key
- `LLM_PROVIDER`: `openai` or `claude`
- `OPENAI_MODEL`: Model name (default: `gpt-4o`)
- `CLAUDE_MODEL`: Model name (default: `claude-3-5-sonnet-20240620`)

---

## Dependencies

**Python Packages**:
- `pandas`: Data manipulation
- `psycopg2`: PostgreSQL database connection
- `openpyxl`: Excel file generation and formatting
- `keybert`: Keyword extraction
- `sentence-transformers`: Embedding model for KeyBERT
- `openai`: OpenAI API client (if using OpenAI)
- `anthropic`: Claude API client (if using Claude)
- `numpy`: Quantile calculations

**Installation**:
```bash
pip install pandas psycopg2-binary openpyxl keybert sentence-transformers openai anthropic numpy
```
