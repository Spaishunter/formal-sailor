#!/usr/bin/env bash
# Reproduce results/synthetic, results/synthetic_sectors and results/synthetic_sectors8
# (no network, ~3 h on 6 cores with 16 headings; keep the machine awake).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
WORKERS=${WORKERS:-6}
$PY -m simulator.planner.cli synth-season data/maps/synthetic_season.nc --size 20 --days 183 --seed 3
for name in synthetic synthetic_sectors synthetic_sectors8; do
  $PY -m simulator.planner.cli run data/maps/synthetic_season.nc --scenario "scenarios/$name.json" \
    --out "results/$name" --samples 100 --missions-b 100 --every-h 24 --workers "$WORKERS"
done
