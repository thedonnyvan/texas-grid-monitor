"""
agent.py
A Claude agent that investigates grid.db on its own using SQL tools,
then writes a short daily analyst brief about the Texas (ERCOT) grid.

Each brief is saved to briefs/brief_YYYY-MM-DD.md

Run with:  python3 agent.py   (after pull_data.py)
"""

import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import date

from anthropic import Anthropic
from dotenv import load_dotenv

# --- Settings -------------------------------------------------------------
MODEL = "claude-haiku-5-5"   # smallest, cheapest model; plenty for this job
DB_FILE = "grid.db"
BRIEFS_DIR = "briefs"
MAX_STEPS = 10               # safety cap on how many tool rounds the agent gets
MAX_ROWS = 200               # max rows returned per query

load_dotenv()
if not os.getenv("ANTHROPIC_API_KEY"):
    sys.exit("No ANTHROPIC_API_KEY found. Add it to your .env file and save it.")

client = Anthropic()  # reads ANTHROPIC_API_KEY from the environment

# --- Tools the agent can use ----------------------------------------------
TOOLS = [
    {
        "name": "get_schema",
        "description": "List the tables in the grid database and their columns.",
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "run_sql",
        "description": (
            "Run a read-only SQLite SELECT query against the grid database. "
            f"Returns up to {MAX_ROWS} rows as JSON. Aggregate with GROUP BY "
            "rather than pulling raw hourly rows."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "A single SQLite SELECT query."}
            },
            "required": ["query"],
        },
    },
]


def connect():
    # mode=ro opens the database read-only, so the agent can never change data
    return sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True)


def get_schema():
    with closing(connect()) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        schema = {
            t: [f"{col[1]} ({col[2]})" for col in conn.execute(f"PRAGMA table_info('{t}')")]
            for t in tables
        }
    return json.dumps(schema)


def run_sql(query):
    q = query.strip().rstrip(";")
    if not q.lower().startswith(("select", "with")):
        return "Error: only SELECT queries are allowed."
    try:
        with closing(connect()) as conn:
            cur = conn.execute(q)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.Error as e:
        return f"SQL error: {e}"

    result = {"columns": cols, "rows": rows[:MAX_ROWS]}
    if len(rows) > MAX_ROWS:
        result["note"] = f"Truncated to {MAX_ROWS} rows. Aggregate further."
    return json.dumps(result, default=str)


def call_tool(name, args):
    if name == "get_schema":
        return get_schema()
    if name == "run_sql":
        return run_sql(args.get("query", ""))
    return f"Error: unknown tool {name}"


# --- Instructions for the agent -------------------------------------------
SYSTEM = """You are an energy data analyst monitoring the Texas power grid (ERCOT).
You have a SQLite database of hourly data from the U.S. EIA:
- generation: period (hourly, UTC), fuel_code, fuel_name, mwh, units
  fuel codes: SUN = solar, WND = wind, WAT = hydro (these three are renewable),
  NG = natural gas, COL = coal, NUC = nuclear, OTH = other
- demand: period (hourly, UTC), demand_mwh, units

Your job: write a short daily analyst brief.

How to work:
1. Use your tools to investigate. Start with get_schema if you need it.
2. Find the most recent COMPLETE day (a day with 24 distinct hours of data).
   Ignore partial days at the start or end of the data.
3. For that day, compute: renewable share of generation, solar and wind totals,
   peak and average demand.
4. Compare it to the average of the other complete days in the database.
5. Flag anything unusual, such as a big swing in wind or solar, record demand,
   or missing hours, and say why it stands out.

Rules:
- Only report numbers you actually got from a query. Never estimate or invent.
- Round sensibly (e.g. 41.2%, 1.41M MWh).

Your final reply must be ONLY the brief, in Markdown, under 250 words:
# Texas Grid Brief: <date>
**Headline:** one sentence on the most important takeaway.
## Key numbers
(bullets)
## Compared to recent days
(bullets)
## Flags
(bullets, or "None today.")
"""


def main():
    messages = [{
        "role": "user",
        "content": "Write the analyst brief for the most recent complete day in the database.",
    }]
    total_in = total_out = 0
    brief = None

    print("Agent is investigating the data...")
    for _ in range(MAX_STEPS):
        resp = client.messages.create(
            model=MODEL,
            max_tokens=4000,
            system=SYSTEM,
            tools=TOOLS,
            messages=messages,
        )
        total_in += resp.usage.input_tokens
        total_out += resp.usage.output_tokens

        if resp.stop_reason != "tool_use":
            brief = "".join(b.text for b in resp.content if b.type == "text").strip()
            if resp.stop_reason == "max_tokens":
                print("WARNING: the brief was cut off because it hit the length limit. "
                      "Raise max_tokens in agent.py and run again.")
            break

        # Run each tool the agent asked for and send the results back
        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type == "tool_use":
                preview = block.input.get("query", "")
                print(f"  -> {block.name} {preview[:90]}")
                results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": call_tool(block.name, block.input),
                })
        messages.append({"role": "user", "content": results})

    if not brief:
        sys.exit("The agent hit its step limit without finishing. Try running again.")

    os.makedirs(BRIEFS_DIR, exist_ok=True)
    path = os.path.join(BRIEFS_DIR, f"brief_{date.today().isoformat()}.md")
    with open(path, "w") as f:
        f.write(brief + "\n")

    print("\n" + brief)
    print(f"\nSaved to {path}")
    print(f"Tokens used: {total_in:,} in / {total_out:,} out "
          "(check the cost under Usage in the Claude Console)")


if __name__ == "__main__":
    main()
