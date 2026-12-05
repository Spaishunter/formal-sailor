#!/usr/bin/env bash
# Every receding-horizon configuration on the eval maps (data/scenarios/eval_maps.yaml: the 8 test
# maps and Melissa) against all baselines. The YAML says what to evaluate on; the policies are the
# flags below: edit, add or remove a --compare/--settings pair to change the set.
#
#   scripts/eval_policies.sh            # --preset dev: one run per policy and map (quick look)
#   scripts/eval_policies.sh full       # --preset full: 10 runs per policy and map (the report)
#   scripts/eval_policies.sh full --maps two_gaps,melissa --workers 4   # more eval-policy flags
#
# Output: data/results/eval/eval_maps-<preset>/ and doc/reports/policyreport/eval_maps-<preset>.pdf.
# Watch a run: bash data/results/eval/eval_maps-<preset>/watch.sh MAP_ID RUN
# The settings are complete on purpose: the test-map scenarios set coarsen: true, so a
# configuration without coarse states has to say coarsen: false.
set -euo pipefail
cd "$(dirname "$0")/.."
PRESET=${1:-dev}
shift $(( $# > 0 ? 1 : 0 ))
if [ -z "${PY:-}" ]; then
  if [ -x .venv/Scripts/python.exe ]; then PY=.venv/Scripts/python.exe; else PY=.venv/bin/python; fi
fi
BASE="coarse_growth: 0.5, late_step_hours: [], late_est_dt_s: null"

"$PY" -m simulator.evaluation.cli \
  --config data/scenarios/eval_maps.yaml --preset "$PRESET" \
  --policy data/results/coarse_test/fine \
  --out "data/results/eval/eval_maps-$PRESET" \
  --baselines all --workers "${WORKERS:-1}" \
  --compare rh-w3h8=data/results/coarse_test/fine \
  --settings "rh-w3h8={$BASE, coarsen: false, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-c025=data/results/coarse_test/coarse025 \
  --settings "rh-w3h8-c025={$BASE, coarsen: true, coarse_growth: 0.25, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-c050=data/results/coarse_test/coarse050 \
  --settings "rh-w3h8-c050={$BASE, coarsen: true, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-late6=data/results/coarse_test/late6 \
  --settings "rh-w3h8-late6={$BASE, coarsen: false, late_step_hours: [6], late_est_dt_s: 600.0, window_days: 3, n_headings: 8}" \
  --compare rh-w3h8-late6-12=data/results/coarse_test/late6_12 \
  --settings "rh-w3h8-late6-12={$BASE, coarsen: false, late_step_hours: [6, 12], late_est_dt_s: 600.0, window_days: 3, n_headings: 8}" \
  --compare rh-w2h8=data/results/rh_jamaica_melissa_gfs \
  --settings "rh-w2h8={$BASE, coarsen: false, window_days: 2, n_headings: 8}" \
  --compare rh-w2h8-c050=data/results/rh_jamaica_melissa_gfs \
  --settings "rh-w2h8-c050={$BASE, coarsen: true, window_days: 2, n_headings: 8}" \
  --compare rh-w2h16=data/results/rh_melissa_h16 \
  --settings "rh-w2h16={$BASE, coarsen: false, window_days: 2, n_headings: 16}" \
  --compare rh-w5h16-c050=data/results/rh_melissa_long \
  --settings "rh-w5h16-c050={$BASE, coarsen: true, window_days: 5, n_headings: 16}" \
  "$@"
