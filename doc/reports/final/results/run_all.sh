#!/usr/bin/env bash
# Overnight runs for the report (Dec 5-6, 2026), one after another. A failed run is
# logged and the next one still starts. Run from anywhere in the repository; results and
# logs (<name>.log, queue.log) go to data/results/report_runs/. PY= picks the python.
cd "$(git rev-parse --show-toplevel)"
export PYTHONUTF8=1 PYTHONUNBUFFERED=1
PY=${PY:-python}
R=data/results/report_runs
POL=data/results/diag/maze
CFG=data/scenarios/eval_step_hours.yaml

run() {   # run NAME CMD...
  local name=$1; shift
  echo "$(date '+%a %H:%M:%S') START $name" >> $R/queue.log
  { echo "$(date)"; "$@"; echo "exit code $?"; date; } > $R/$name.log 2>&1
  echo "$(date '+%a %H:%M:%S') END   $name ($(tail -2 $R/$name.log | head -1))" >> $R/queue.log
}

echo "$(date '+%a %H:%M:%S') queue started" > $R/queue.log

# 1. success, loss and time against the loss bound delta, level c (4 maps x 5 seeds)
run 1_delta_level_c $PY -m simulator.evaluation.cli --policy $POL --config $CFG --preset all \
  --maps wind_channel,maze,storm_window,turn_back --out $R/delta_level_c --workers 5 --no-report \
  --compare d001=$POL --settings "d001={delta: 0.01, synth_delta: 0.01}" \
  --compare d002=$POL --settings "d002={delta: 0.02, synth_delta: 0.02}" \
  --compare d005=$POL --settings "d005={delta: 0.05, synth_delta: 0.05}" \
  --compare d010=$POL --settings "d010={delta: 0.1, synth_delta: 0.1}" \
  --compare d020=$POL --settings "d020={delta: 0.2, synth_delta: 0.2}"

# 2. single-goal benchmarks and Pareto fronts (Krishiv's)
run 2_bench $PY -m planners.rhplan.cli bench --out $R/bench --kind all --pareto

# 3. safety margin and carried risk budget with 1 h steps (8 maps x 5 seeds);
#    policy = the default (delta 0.05, synthesised at 0.03, per-window budget)
run 3_margin_carry $PY -m simulator.evaluation.cli --policy $POL --config $CFG --preset all \
  --out $R/margin_carry --workers 5 --no-report \
  --compare nomargin=$POL --settings "nomargin={synth_delta: 0.05}" \
  --compare carry=$POL --settings "carry={budget: carry}"

# 4. trade-off over delta at level a (predicted vs observed loss), wind_channel and maze
for m in wind_channel maze; do
  run 4_delta_level_a_$m $PY -m planners.rhplan.cli run data/maps/eval/$m.nc \
    --scenario data/scenarios/eval/$m.json --out $R/delta_level_a_$m --levels a \
    --controllers rh-policy --mdp-runs 10 --deltas 0.01,0.02,0.05,0.1,0.2 --workers 5 --device numpy
done

# 5. every departure of every test map, 10 seeds, planner and all baselines
run 5_departures_full $PY -m simulator.evaluation.cli --policy $POL --config data/scenarios/eval_testmaps.yaml \
  --preset full --baselines all --out $R/departures_full --workers 5 --no-report

# 6. Hurricane Erin with GFS forecasts, levels b and c, planner and baselines
run 6_erin_gfs $PY -m planners.rhplan.cli run data/maps/map_+18.40_-64.57_5km_N40_20250810-20250823_1h.nc \
  --scenario data/scenarios/rh_virgin_islands_erin_gfs.json --out $R/erin_gfs --levels bc --workers 1 --device xpu

echo "$(date '+%a %H:%M:%S') queue finished" >> $R/queue.log
