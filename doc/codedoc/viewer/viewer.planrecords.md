---
tags: [codedoc, viewer]
source: src/simulator/viewer/planrecords.py
---

# viewer.planrecords

Part of [engine](../engine/engine.md) (engine and viewer).

## Purpose

The typed plan records: what a planning mission runner reports about its plans to `eval-policy` through the optional `runner.plan_records()` hook ([viewer.policies](viewer.policies.md)). It sits beside the policy seam, as `RunOptions` does, so the planners fill it and the evaluation reads it without either knowing the other. The module also owns everything the evaluation makes of the records: the scalars of the episode meta `plan`, the plan metrics, the cut of the value maps to the weather series, and the side files.

It imports numpy only. polars, which is in the optional `eval` extra, is imported when a side file is written or read.

## Public API

| Name | Meaning |
|---|---|
| `WindowRecord` | one replan. Its position: `issue` (ISO minutes), `step`, `k`, `d`. What the plan predicted: `delta`, `mu`, `pr_mis`, `pr_lost`, `pr_lost_exec`, `lowest_loss`, `aborted`, `value`. What it cost: `states`, `edges`, `rollouts`, `matrix_mb`, `build_s`, `synth_s`, `device`. The window MDP's shape: `cells`, `window_steps`, `step_hours`, `window_h`, `n_headings`, `samples_side`, `est_dt_s`. Every field has a default (None for the numbers), and an unknown keyword is a `TypeError`. `as_dict()` |
| `PlanRecords(windows, monitor_steps, states=None, values=None)` | one mission: the window records, the runtime monitor's override steps, and with `RunOptions.record_plans` the `ExpectedCells` and `ValueMaps` |
| `PlanRecords.summary()` | the episode meta `plan`: `replans`, `monitor_steps`, `aborted_windows`, `pred_loss` = 1 − Π(1 − `pr_lost_exec`), `device` (the first one set), the means over the replans of `COSTS` (None if no replan recorded it) and `SHAPE` of the first replan. None without window records |
| `PlanRecords.write(path_of, hours)` | the side files, one per kind of `SIDES` that has data, to `path_of(kind)`; the value maps cut to the series of a mission of `hours` |
| `ExpectedCells(hours, iy, ix, p)` | where the plans expected the drone, one row per (replan, MDP cell): `p` is the highest probability over the window's steps, at least `EXPECTED_FLOOR` = 1e-3. `from_peaks(cells, [(hours, peak[C]), ...])` builds it |
| `ValueMaps(hours [S], cells [C, 2], values [S, C])` | the value of the plan in force per MDP step (0 where the window MDP cannot reach). `series(hours)` gives columns `moment, hours, iy, ix, value`: for each of the series' moments, the last step at or before it, with the cells that have a value |
| `series_hours(hours, n=SERIES_N)` | the `SERIES_N` = 8 moments of the report's weather series, evenly from departure to the end |
| `SIDES` | `("states", "values", "windows")`: the files `<episode>_<kind>.parquet` beside a trajectory (`EvalFolder.side_file`, [evaluation.folder](../evaluation/evaluation.folder.md)) |
| `read_side(path, kind)` | a side file as a polars DataFrame, or None: no file, or a `values` file from before the series' `moment` column existed. An unknown kind is a `ValueError` |
| `COSTS`, `SHAPE` | the cost and shape field names of `WindowRecord`, from the field metadata |
| `PlanMetric`, `PLAN_METRICS` | the plan metrics (name, key of `summary()`, direction, unit, description) that [evaluation.metrics](../evaluation/evaluation.metrics.md) registers. The four mission counts come first, then one per cost field (`states_per_window`, `edges_per_window`, `rollouts_per_window`, `matrix_mb`, `build_s_per_window`, `synth_s_per_window`) |

## How it works

`rhplan.base.policy.RHPolicy` appends a `WindowRecord` to `ctx.windows` at every replan, from the plan and its `cost` (`synth_s` and `WindowModel.stats()`, [rhplan.base.policy](../rhplan/rhplan.base.policy.md)). `RHMissionRunner.plan_records()` ([rhplan.base.runner](../rhplan/rhplan.base.runner.md)) wraps them in `PlanRecords`, with the expected cells and the value maps when the policy recorded them. The sailor of `eval-policy` ([evaluation.rollouts](../evaluation/evaluation.rollouts.md)) writes the side files and stores `summary()` as the meta row's `plan`. The report reads the side files back with `read_side`.

A cost field declares its metric in its dataclass metadata (`_cost(metric, description, unit)`), so a new cost is one field: `summary()` averages it and `PLAN_METRICS` measures it. A shape field (`_shape()`) is copied from the first replan.

## Gotchas

- The field names are the column names of the `windows` side files and the keys of the meta `plan`. Evaluations written before the typed records keep reading, so don't rename a field without a fallback in the readers.
- The `values` side file holds only the eight series moments, not one map per step. A long mission stays small, and the report finds each map by its `moment` index. `SERIES_N` is shared by the writer and the report, so the two cannot disagree.
- A record field that no replan fills is a column of nulls in the parquet file and None in `summary()`; the metric is then NaN.

## Tests

`tests/test_planrecords.py` (summary, metrics against the fields, expected cells, the series cut, side-file round trip); `test_plan_records_are_saved_and_measured` (`tests/test_evaluation.py`); `test_rh_policy_records_where_the_plans_expected_the_drone` and the plan-cost checks (`tests/test_rhplan.py`). See [testing](../reference/testing.md).

## Related

[viewer.policies](viewer.policies.md) · [evaluation.rollouts](../evaluation/evaluation.rollouts.md) · [evaluation.metrics](../evaluation/evaluation.metrics.md) · [rhplan.base.runner](../rhplan/rhplan.base.runner.md)
