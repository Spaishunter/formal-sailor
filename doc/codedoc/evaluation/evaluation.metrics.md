---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/metrics.py
---

# evaluation.metrics

Part of [evaluation](evaluation.md).

## Purpose

The metric registry. A metric is a pure function of one saved episode, so new metrics need no change to the pipeline: register it and name it in the config.

## Public API

| Name | Meaning |
|---|---|
| `@metric(name=None, *, higher_is_better=True, binary=False, unit="", description="")` | register `f(ep: Episode) -> float`; NaN = undefined for this episode |
| `REGISTRY` | name → `Metric(name, fn, higher_is_better, binary, unit, description)` |
| `Episode(meta, traj)` | one row of `episodes.jsonl` and the trajectory as a `polars.DataFrame` |
| `evaluate(names, ep)` | `{name: value}` |

Built-in metrics:

| Name | Value | Direction | Kind |
|---|---|---|---|
| `success_rate` | 1 if all checkpoints were reached | higher | binary |
| `loss_rate` | 1 if the drone was lost | lower | binary |
| `time_to_goal` | mission hours of a success, NaN otherwise | lower | |
| `path_length` | km over ground | none | |
| `checkpoint_hits` | checkpoints reached in order | higher | |
| `final_damage` | damage at the end | lower | |
| `mean_sog` | mean speed over ground while under way (m/s) | higher | |
| `nogo_time` | hours sailed inside the no-go cone: steps whose true wind angle (`twa_deg`) is closer to the bow than the vessel's pointing angle (meta `pointing_deg`, 45° for the Saildrone), so the drone makes no headway; moored time in the base is left out. It includes waiting at sea: the receding-horizon runner's `wait` action holds the bow into the wind on purpose. NaN for trajectories saved before `twa_deg` existed | lower | |

What the planner predicted and what it cost, from the episode meta `plan` ([evaluation.rollouts](evaluation.rollouts.md)); NaN for a controller that does not plan and for episodes sailed before the plan records. They are one table, `PLAN_METRICS` of [viewer.planrecords](../viewer/viewer.planrecords.md) (name, key of `plan`, direction, unit, description; the per-window costs derive from the cost fields of `WindowRecord`, which `PlanRecords.summary()` averages), registered here in a loop. [evaluation.stats](evaluation.stats.md) computes every registered metric for every episode, whatever the config lists:

| Name | Value | Direction |
|---|---|---|
| `pred_loss` | loss probability the plans predicted for the parts they executed, 1 − Π(1 − `pr_lost_exec`) | none |
| `replans`, `monitor_steps`, `aborted_windows` | window plans; MDP steps at which the runtime monitor overrode the mission policy; windows that aborted to the safest policy | none |
| `states_per_window`, `edges_per_window`, `rollouts_per_window`, `matrix_mb` | distinct states, edges (nonzero transitions), rollouts and matrix MB of a window MDP, mean over the replans | lower |
| `build_s_per_window`, `synth_s_per_window` | seconds to build a window MDP (recorded at the build, also when it came from the cache) and to solve it, mean over the replans | lower |
| `wall_s` | wall-clock seconds of the episode (short when the window MDPs came from the cache) | lower |

```python
from simulator.evaluation.metrics import metric

@metric("max_damage", higher_is_better=False)
def max_damage(ep):
    return float(ep.traj["damage"].max())
```

## How it works

`binary` marks a 0/1 metric (shown as a rate, a bar, a 0–1 colour scale in the report); `higher_is_better` picks the bold best value (`None`: no best). NaN values are left out of means and paired differences.

## Gotchas

- Register custom metrics before the config is loaded (the config checks names against the registry), e.g. in a module imported by a wrapper script.
- A metric must not read anything but the episode: no simulator, no map file.

## Tests

`test_builtin_metrics_on_a_known_track`, `test_nogo_time_counts_the_steps_inside_the_cone`, `test_new_metric_registers_with_a_decorator`, `test_plan_records_are_saved_and_measured`, `test_paired_delta_and_plan_metrics_without_plans`.

## Related

[evaluation.stats](evaluation.stats.md)
