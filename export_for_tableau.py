"""
export_for_tableau.py
Runs KPI queries against grid.db and exports CSV files for Tableau Public.

Creates a tableau/ folder with:
  generation.csv   - hourly generation by fuel, tagged renewable or not
  demand.csv       - hourly ERCOT demand
  daily_kpis.csv   - one row per day: total generation, renewable share,
                     solar/wind totals, peak and average demand

Run with:  python3 export_for_tableau.py   (after pull_data.py)
"""

import os
import sqlite3

import pandas as pd

DB_FILE = "grid.db"
OUT_DIR = "tableau"

# Solar, wind, and hydro count as renewable
RENEWABLE_CODES = "('SUN', 'WND', 'WAT')"

# Only days with all 24 hours of data (skips partial first/last days)
COMPLETE_DAYS = """
    SELECT DATE(period) FROM generation
    GROUP BY DATE(period)
    HAVING COUNT(DISTINCT period) = 24
"""

QUERIES = {
    "generation": f"""
        SELECT
            period,
            DATE(period)                       AS day,
            fuel_code,
            fuel_name,
            mwh,
            CASE WHEN fuel_code IN {RENEWABLE_CODES}
                 THEN 'Renewable' ELSE 'Non-renewable' END AS category
        FROM generation
        WHERE DATE(period) IN ({COMPLETE_DAYS})
        ORDER BY period, fuel_code
    """,
    "demand": f"""
        SELECT period, DATE(period) AS day, demand_mwh
        FROM demand
        WHERE DATE(period) IN ({COMPLETE_DAYS})
        ORDER BY period
    """,
    "daily_kpis": f"""
        WITH gen AS (
            SELECT
                DATE(period) AS day,
                SUM(mwh) AS total_mwh,
                SUM(CASE WHEN fuel_code IN {RENEWABLE_CODES} THEN mwh ELSE 0 END) AS renewable_mwh,
                SUM(CASE WHEN fuel_code = 'SUN' THEN mwh ELSE 0 END) AS solar_mwh,
                SUM(CASE WHEN fuel_code = 'WND' THEN mwh ELSE 0 END) AS wind_mwh
            FROM generation
            WHERE DATE(period) IN ({COMPLETE_DAYS})
            GROUP BY DATE(period)
        ),
        dem AS (
            SELECT
                DATE(period) AS day,
                MAX(demand_mwh) AS peak_demand_mwh,
                ROUND(AVG(demand_mwh), 0) AS avg_demand_mwh
            FROM demand
            GROUP BY DATE(period)
        )
        SELECT
            gen.day,
            gen.total_mwh,
            gen.renewable_mwh,
            ROUND(100.0 * gen.renewable_mwh / gen.total_mwh, 1) AS renewable_share_pct,
            gen.solar_mwh,
            gen.wind_mwh,
            dem.peak_demand_mwh,
            dem.avg_demand_mwh
        FROM gen
        LEFT JOIN dem ON gen.day = dem.day
        ORDER BY gen.day
    """,
}


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    with sqlite3.connect(DB_FILE) as conn:
        for name, sql in QUERIES.items():
            df = pd.read_sql_query(sql, conn)
            path = os.path.join(OUT_DIR, f"{name}.csv")
            df.to_csv(path, index=False)
            print(f"Wrote {path} ({len(df):,} rows)")

        kpis = pd.read_sql_query(QUERIES["daily_kpis"], conn)

    print("\nDaily renewable share:")
    for _, row in kpis.iterrows():
        print(f"  {row['day']}  {row['renewable_share_pct']:>5}%   peak demand {row['peak_demand_mwh']:,.0f} MWh")


if __name__ == "__main__":
    main()
