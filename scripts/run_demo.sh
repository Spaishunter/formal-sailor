#!/usr/bin/env bash
# Reproduce results/synthetic and results/synthetic_sectors (no network, ~1.5 h on 6 cores with 16 headings).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
WORKERS=${WORKERS:-6}
$PY -m simulator.planner.cli synth-season data/maps/synthetic_season.nc --size 20 --days 183 --seed 3
for name in synthetic synthetic_sectors; do
  $PY -m simulator.planner.cli run data/maps/synthetic_season.nc --scenario "scenarios/$name.json" \
    --out "results/$name" --samples 100 --missions-b 100 --every-h 24 --workers "$WORKERS"
done
