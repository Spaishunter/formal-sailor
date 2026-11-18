---
tags: [codedoc, planner]
source: src/planners/planner/scenario.py
---

# planner.scenario

Part of [planner](planner.md).

## Purpose

The mission and the MDP settings, independent of the grid resolution: positions are km from the map centre and are resolved to cells of whatever map the planner runs on.

## Public API

### Scenario

Frozen dataclass, loaded from JSON with `Scenario.load(path)` (`from_dict`, `to_dict`). A `comment` key in the JSON is ignored.

| Field | Default | Meaning |
|---|---|---|
| `base_xy_km` | – | base position |
| `checkpoints` | – | `Checkpoint(x_km, y_km, open_h, close_h)`, windows in hours after departure |
| `checkpoint_radius_km` | 0 | cells within this distance count as the checkpoint (0: the cell containing the point) |
| `checkpoint_square` | 0 | side in cells of a square block centred on the checkpoint's cell that counts as the checkpoint (3 = 3 × 3); combined with the others, water cells only |
| `checkpoint_pass_km` | 0 | a cell counts as the checkpoint if any part of it lies within this distance of the coordinate (the drone can pass that close while in it): 1 cell for a point mid-cell, 2 on an edge, 4 on a corner. The demos and Florida use 1 km (radius and square 0); combined with the others |
| `step_hours` | 3 | MDP step Δ |
| `horizon_days` | 14 | horizon; `horizon_steps` = days · 24 / Δ |
| `n_headings` | 8 | K compass headings (`headings_deg`) |
| `p` | 0.95 | return threshold that is checked |
| `synth_p` | None | threshold used for synthesis (a margin above p); None = p |
| `min_mission` | 0.001 | the planner departs only above this constrained Pr(mission) |
| `weather` | 15 / 3 / 22 / 5 | `WeatherThresholds`: building and storm thresholds on gusts (m/s) and wave height (m) |
| `tie_eps` | 0 | near-tie tolerance of the synthesis; > 0 ranks near-equal actions by distance to the next goal ([planner.solve › Near-tie breaking](planner.solve.md#near-tie-breaking)) |
| `wind_sectors` | 1 | wind-direction sectors in the weather state ([planner.weather](planner.weather.md)) |
| `train`, `test` | ("", "") | inclusive ISO date ranges; "" = open end |
| `vessel` | `saildrone` | key in `VESSELS` |
| `dt_s` | 60 | simulator step for estimation and evaluation |

`windows_steps()` turns the windows into step indices: a checkpoint counts at step t if `ceil(open/Δ) <= t <= floor(close/Δ)`.

### ResolvedScenario

`scenario.resolve(env)`: `water` (bool [y, x]: not land and complete marine data), `cells` ([C, 2] of (iy, ix)), `index` ([y, x] → MDP cell or −1), `base`, `base_cell`, `checkpoint_cells` (bool [C] per checkpoint), `notes`.

## Gotchas

- A base or checkpoint on land (or on a cell without marine data) is moved to the nearest water cell, and a note says so. Check `notes` (they are printed and go into the report).
- Sea cells with any NaN marine value are impassable for the MDP, even if the simulator could sail there.

## Tests

`test_scenario_resolution_and_windows`. See [testing](../reference/testing.md).

## Related

[planner.solve › Mission](planner.solve.md#mission) · [planner.pipeline](planner.pipeline.md)
