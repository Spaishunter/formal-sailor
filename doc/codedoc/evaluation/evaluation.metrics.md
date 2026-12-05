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

```python
from simulator.evaluation.metrics import metric

@metric("max_damage", higher_is_better=False)
def max_damage(ep):
    return float(ep.traj["damage"].max())
```

## How it works

`binary` picks the Wilson interval and McNemar's test in [evaluation.stats](evaluation.stats.md); `higher_is_better` picks the bold best value (`None`: no best). NaN values are left out of means and tests.

## Gotchas

- Register custom metrics before the config is loaded (the config checks names against the registry), e.g. in a module imported by a wrapper script.
- A metric must not read anything but the episode: no simulator, no map file.

## Tests

`test_builtin_metrics_on_a_known_track`, `test_nogo_time_counts_the_steps_inside_the_cone`, `test_new_metric_registers_with_a_decorator`.

## Related

[evaluation.stats](evaluation.stats.md)
