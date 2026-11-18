#!/usr/bin/env bash
# Reproduce data/results/synthetic, data/results/synthetic_sectors, data/results/synthetic_sectors8 and
# data/results/synthetic_sectors8_tie (no network, ~3.5 h on 6 cores with 16 headings; keep the
# machine awake, e.g. `caffeinate -i scripts/run_demo.sh` on macOS).
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PY:-.venv/bin/python}
WORKERS=${WORKERS:-6}
$PY -m planners.planner.cli synth-season data/maps/synthetic_season.nc --size 20 --days 183 --seed 3
for name in synthetic synthetic_sectors synthetic_sectors8 synthetic_sectors8_tie; do
  if [ "$name" = synthetic_sectors8_tie ]; then
    # same transition models as synthetic_sectors8: reuse them instead of estimating again
    mkdir -p "data/results/$name"
    cp data/results/synthetic_sectors8/model.npz data/results/synthetic_sectors8/model_as.npz "data/results/$name/"
  fi
  $PY -m planners.planner.cli run data/maps/synthetic_season.nc --scenario "data/scenarios/$name.json" \
    --out "data/results/$name" --samples 100 --missions-b 100 --every-h 24 --workers "$WORKERS"
done
