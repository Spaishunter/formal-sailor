#!/usr/bin/env bash
# Build the proposal's map (29.0 N, 80.25 W, 30 x 30 cells of 5 km) for 2025,
# one month per call, then join the months into data/maps/florida_2025.nc.
#
# One month is about 2800 weighted Open-Meteo calls and the daily budget is
# 5000, so run this once a day: it skips months that are already built, stops
# at the first month that does not fit today's budget, and joins the file once
# all twelve exist. The HTTP cache makes reruns free.
set -uo pipefail
cd "$(dirname "$0")/.."
BIN=${BIN:-.venv/bin}
OUT=data/maps/florida_2025
mkdir -p "$OUT"
for m in 01 02 03 04 05 06 07 08 09 10 11 12; do
  f="$OUT/2025-$m.nc"
  [ -f "$f" ] && continue
  last=$(date -j -v+1m -v-1d -f %Y-%m-%d "2025-$m-01" +%Y-%m-%d 2>/dev/null \
         || date -d "2025-$m-01 +1 month -1 day" +%Y-%m-%d)
  echo "== building 2025-$m"
  if ! "$BIN/sailor-map" build --start "2025-$m-01" --end "$last" --lat 29.0 --lon -80.25 \
        --cell-km 5 --size 30 --out "$f"; then
    echo "stopped at 2025-$m (budget or API error); run again tomorrow"
    exit 1
  fi
done
"$BIN/sailor-plan" concat data/maps/florida_2025.nc "$OUT"/2025-*.nc
echo "next: $BIN/sailor-plan run data/maps/florida_2025.nc --scenario data/scenarios/florida.json --out data/results/florida --workers 6"
