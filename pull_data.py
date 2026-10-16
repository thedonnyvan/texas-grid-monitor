"""
pull_data.py
Pulls the last 7 days of hourly ERCOT (Texas grid) data from the EIA API
and saves it into a local SQLite database (grid.db).

Tables created:
  generation  - hourly generation by fuel type (solar, wind, gas, coal, nuclear, ...)
  demand      - hourly electricity demand for ERCOT

Run with:  python3 pull_data.py
"""

import os
import sqlite3
import sys
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
from dotenv import load_dotenv

# --- Settings -------------------------------------------------------------
DAYS_BACK = 7
DB_FILE = "grid.db"
BASE_URL = "https://api.eia.gov/v2/electricity/rto"

# --- Load API key from .env -----------------------------------------------
load_dotenv()
EIA_API_KEY = os.getenv("EIA_API_KEY")

if not EIA_API_KEY:
    sys.exit("No EIA_API_KEY found. Add it to your .env file and save it.")


def get_with_retries(url, params, attempts=4, timeout=90):
    """GET with retries, since the EIA API is sometimes slow or briefly down."""
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
            if resp.status_code == 200:
                return resp
            problem = f"HTTP {resp.status_code}: {resp.text[:200]}"
        except requests.exceptions.RequestException as e:
            problem = f"{type(e).__name__}"

        if attempt == attempts:
            sys.exit(f"EIA request failed after {attempts} tries ({problem}). Try again later.")
        wait = 15 * attempt
        print(f"  EIA didn't respond ({problem}). Retrying in {wait}s (try {attempt + 1}/{attempts})...")
        time.sleep(wait)


def fetch(endpoint, facets):
    """Fetch hourly ERCOT data from one EIA endpoint, handling pagination."""
    end = datetime.now(timezone.utc)
    start = end - timedelta(days=DAYS_BACK)

    params = {
        "api_key": EIA_API_KEY,
        "frequency": "hourly",
        "data[0]": "value",
        "facets[respondent][]": "ERCO",  # ERCOT's code in EIA data
        "start": start.strftime("%Y-%m-%dT%H"),
        "end": end.strftime("%Y-%m-%dT%H"),
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "length": 5000,
    }
    params.update(facets)

    rows, offset = [], 0
    while True:
        params["offset"] = offset
        resp = get_with_retries(f"{BASE_URL}/{endpoint}/data/", params)

        batch = resp.json()["response"]["data"]
        rows.extend(batch)
        if len(batch) < params["length"]:
            break
        offset += params["length"]

    df = pd.DataFrame(rows)
    if df.empty:
        return df
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["period"] = pd.to_datetime(df["period"])
    return df


def merge_with_existing(conn, table, new_df, key_cols):
    """Combine newly pulled rows with rows already in the database."""
    try:
        old_df = pd.read_sql_query(f"SELECT * FROM {table}", conn, parse_dates=["period"])
    except Exception:
        return new_df  # table doesn't exist yet (first run)
    combined = pd.concat([old_df, new_df], ignore_index=True)
    combined = combined.drop_duplicates(subset=key_cols, keep="last")
    return combined.sort_values(key_cols).reset_index(drop=True)


def main():
    print(f"Pulling the last {DAYS_BACK} days of ERCOT data from EIA...")

    # Generation by fuel type (SUN = solar, WND = wind, NG = natural gas, etc.)
    gen = fetch("fuel-type-data", {})
    gen = gen[["period", "fueltype", "type-name", "value", "value-units"]]
    gen.columns = ["period", "fuel_code", "fuel_name", "mwh", "units"]

    # Demand (type D)
    dem = fetch("region-data", {"facets[type][]": "D"})
    dem = dem[["period", "value", "value-units"]]
    dem.columns = ["period", "demand_mwh", "units"]

    # Merge with what's already saved so history builds up day after day.
    # If an hour was pulled before, the newest value wins (EIA sometimes revises).
    with closing(sqlite3.connect(DB_FILE)) as conn:
        gen = merge_with_existing(conn, "generation", gen, ["period", "fuel_code"])
        dem = merge_with_existing(conn, "demand", dem, ["period"])
        gen.to_sql("generation", conn, if_exists="replace", index=False)
        dem.to_sql("demand", conn, if_exists="replace", index=False)
        conn.commit()

    # Quick summary so you know it worked
    print(f"\nSaved {len(gen):,} generation rows and {len(dem):,} demand rows to {DB_FILE}")
    print(f"Date range: {gen['period'].min()} to {gen['period'].max()}\n")

    totals = gen.groupby("fuel_name")["mwh"].sum().sort_values(ascending=False)
    share = (totals / totals.sum() * 100).round(1)
    print("Share of generation by fuel (all data so far):")
    for fuel, pct in share.items():
        print(f"  {fuel:<20} {pct:>5}%")


if __name__ == "__main__":
    main()
