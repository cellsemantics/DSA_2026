"""
Generate Master Quantile Table for Receipt Quantities

This script creates a master table with quantiles (25th, 50th, 75th, 100th percentile) 
of individual receipt quantities grouped by CSROT (territory) and Department.
This table will be used by the LLM forecaster to rationalize demand forecasts.
"""
import pandas as pd
import psycopg2
import numpy as np
from pathlib import Path
from datetime import datetime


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


def main():
    """Main function to generate quantile master table."""
    print("=" * 80)
    print("Generate Master Quantile Table (CSROT, Department)")
    print("=" * 80)
    
    try:
        # Load config
        config = load_config()
        conn_string = config.get('SUPABASE_CONNECTION_STRING')
        if not conn_string:
            print("Error: SUPABASE_CONNECTION_STRING not found in config.env")
            return 1
        
        # Connect to database
        print("\nConnecting to database...")
        conn = psycopg2.connect(conn_string)
        
        # Query individual receipt quantities grouped by CSROT and Department
        print("Querying Receipt_details_from_2023_till_dateSheet1 table for individual receipt quantities...")
        query = """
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
        """
        
        df = pd.read_sql_query(query, conn)
        print(f"[OK] Retrieved {len(df):,} individual receipt records")
        
        if len(df) == 0:
            print("Error: No data found in Receipt_details_from_2023_till_dateSheet1 table")
            conn.close()
            return 1
        
        # Calculate quantiles by CSROT and Department
        print("\nCalculating quantiles (25th, 50th, 75th, 100th percentile)...")
        quantile_data = []
        
        grouped = df.groupby(['c_srot', 'department'])
        
        for (c_srot, department), group_df in grouped:
            receipt_qtys = group_df['qty_receipt'].values
            
            if len(receipt_qtys) > 0:
                q25 = np.percentile(receipt_qtys, 25)
                q50 = np.percentile(receipt_qtys, 50)  # Median
                q75 = np.percentile(receipt_qtys, 75)
                q100 = np.percentile(receipt_qtys, 100)  # Maximum
                
                quantile_data.append({
                    'c_srot': c_srot,
                    'department': department,
                    'q25': round(q25, 2),
                    'q50': round(q50, 2),
                    'q75': round(q75, 2),
                    'q100': round(q100, 2),
                    'receipt_count': len(receipt_qtys),
                    'mean': round(np.mean(receipt_qtys), 2),
                    'std': round(np.std(receipt_qtys), 2)
                })
        
        # Create DataFrame
        quantile_df = pd.DataFrame(quantile_data)
        quantile_df = quantile_df.sort_values(['c_srot', 'department'])
        
        print(f"[OK] Calculated quantiles for {len(quantile_df):,} CSROT-Department combinations")
        
        # Save to CSV
        output_path = Path(__file__).parent.parent / 'Artifacts' / 'quantile_master_csrot_department.csv'
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        quantile_df.to_csv(output_path, index=False)
        print(f"\n[OK] Quantile master table saved to: {output_path}")
        
        # Display summary
        print("\n" + "=" * 80)
        print("Quantile Master Table Summary:")
        print("=" * 80)
        print(f"Total CSROT-Department combinations: {len(quantile_df)}")
        print(f"\nSample rows:")
        print(quantile_df.head(10).to_string(index=False))
        
        # Statistics
        print(f"\nQuantile Statistics:")
        print(f"  Q25 range: {quantile_df['q25'].min():.2f} - {quantile_df['q25'].max():.2f}")
        print(f"  Q50 (median) range: {quantile_df['q50'].min():.2f} - {quantile_df['q50'].max():.2f}")
        print(f"  Q75 range: {quantile_df['q75'].min():.2f} - {quantile_df['q75'].max():.2f}")
        print(f"  Q100 (max) range: {quantile_df['q100'].min():.2f} - {quantile_df['q100'].max():.2f}")
        
        # By CSROT
        print(f"\nBy CSROT:")
        for c_srot in quantile_df['c_srot'].unique():
            c_srot_df = quantile_df[quantile_df['c_srot'] == c_srot]
            print(f"  {c_srot}: {len(c_srot_df)} departments")
        
        conn.close()
        
        print("\n" + "=" * 80)
        print("[OK] Quantile master table generation completed successfully!")
        print("=" * 80)
        return 0
        
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
        return 1


if __name__ == '__main__':
    exit(main())

