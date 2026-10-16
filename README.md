# Texas Grid Monitor

An automated pipeline that tracks renewable energy on the Texas power grid (ERCOT). It pulls hourly data from the U.S. Energy Information Administration, stores it in SQL, visualizes it in Tableau, and uses a Claude AI agent to write a daily analyst brief.

**[View the live Tableau dashboard](https://public.tableau.com/views/texas-grid-monitor/TexasGridMonitor?:language=en-US&publish=yes&:sid=&:redirect=auth&:display_count=n&:origin=viz_share_link)**

![Dashboard screenshot](dashboard.png)

## What it does

Every morning, the pipeline:

1. **Pulls** the latest hourly generation (by fuel type) and demand data for ERCOT from the EIA API, merging it into a growing SQLite history.
2. **Computes KPIs in SQL**: daily renewable share, solar and wind output, and peak and average demand. Only complete 24-hour days are kept.
3. **Exports** clean CSVs that feed a Tableau dashboard.
4. **Runs an AI agent** that investigates the data on its own and writes a short analyst brief, saved to [`briefs/`](briefs/).

## The AI agent

The agent (`agent.py`) is built on the Claude API with tool use. It isn't given fixed queries. Instead, it gets two tools:

- `get_schema`: inspect the database structure
- `run_sql`: run SQL queries against the data

Claude decides what to investigate: it finds the latest complete day, computes the key numbers, compares them to recent days, and flags anything unusual (such as a drop in wind output or a demand spike). It then writes a structured Markdown brief.

Safeguards:
- The database is opened **read-only**, so the agent can't modify data.
- Only `SELECT` queries are allowed, and results are capped in size.
- The agent loop is capped at 10 tool rounds to control cost.
- The prompt requires every reported number to come from an actual query.

## Architecture

```
EIA API ──► pull_data.py ──► grid.db (SQLite)
                                 │
              ┌──────────────────┴──────────────────┐
              ▼                                     ▼
   export_for_tableau.py                        agent.py
   (SQL KPI queries)                      (Claude + SQL tools)
              │                                     │
              ▼                                     ▼
     CSVs ──► Tableau dashboard            briefs/brief_DATE.md

run_daily.sh runs all three daily via macOS launchd
```

## Tech stack

- **Python**: pandas, requests
- **SQL**: SQLite (KPI queries with CTEs, aggregation, joins)
- **Tableau Public**: dashboard
- **Claude API**: AI agent with tool use
- **launchd**: daily scheduling on macOS

## Results

_Collected over one month of daily runs (Oct 16 to Nov 16, 2026). Summary coming at the end of the run._

## Project structure

```
pull_data.py            # fetch EIA data and merge into grid.db
export_for_tableau.py   # SQL KPI queries, then CSVs for Tableau
agent.py                # Claude agent that writes the daily brief
run_daily.sh            # runs the full pipeline once
briefs/                 # daily analyst briefs written by the agent
```

## Running it yourself

1. Get free API keys from [EIA](https://www.eia.gov/opendata/) and the [Claude Console](https://console.anthropic.com).
2. Create a `.env` file:
   ```
   ANTHROPIC_API_KEY=your-key
   EIA_API_KEY=your-key
   ```
3. Install dependencies and run:
   ```
   pip install -r requirements.txt
   python3 pull_data.py
   python3 export_for_tableau.py
   python3 agent.py
   ```

## Data notes

- Source: U.S. Energy Information Administration (EIA), Hourly Electric Grid Monitor, respondent ERCO.
- Timestamps are hourly in UTC, so daily totals are UTC days.
- Renewable = solar, wind, and hydro.

---
Built by Donavan Drouin
