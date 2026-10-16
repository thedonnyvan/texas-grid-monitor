#!/bin/bash
# run_daily.sh
# Runs the full Texas Grid Monitor pipeline once:
#   1. pull new data from EIA  2. export CSVs for Tableau  3. agent writes the brief
# Output for each run is saved in logs/run_YYYY-MM-DD.log

END_DATE="2026-11-16"   # stop running after this date (one month)
PYTHON="/Library/Frameworks/Python.framework/Versions/3.9/bin/python3"

# Always work from the folder this script lives in
cd "$(dirname "$0")" || exit 1

TODAY=$(date +%Y-%m-%d)
if [[ "$TODAY" > "$END_DATE" ]]; then
    echo "Project month is over (ended $END_DATE). Nothing to do."
    exit 0
fi

mkdir -p logs
LOG="logs/run_$TODAY.log"

{
    echo "===== Run started $(date) ====="
    "$PYTHON" pull_data.py && \
    "$PYTHON" export_for_tableau.py && \
    "$PYTHON" agent.py
    STATUS=$?
    echo "===== Run finished $(date) with status $STATUS ====="
} >> "$LOG" 2>&1
