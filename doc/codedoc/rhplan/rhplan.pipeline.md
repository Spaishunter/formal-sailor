---
tags: [codedoc, rhplan]
source: src/planners/rhplan/pipeline.py
---

# rhplan.pipeline

Part of [rhplan](rhplan.md). Figures: `src/planners/rhplan/figures.py`.

## Purpose

The updated proposal end to end: forecasts → one window MDP per issue time → missions at evaluation levels a, b, c for the policy and both baselines → metrics, trade-off over δ, figures and a report.

## Public API

`run_rh_pipeline(ds, sc, out_dir, workers=1, levels="abc", controllers=DEFAULT_CONTROLLERS, deltas=(), mdp_runs=20, max_missions=None, device="numpy", log=print) -> dict`

| Name | What it is |
|---|---|
| `CONTROLLERS` | name → class: `rh-policy`, `waypoint`, `threshold`, `naive` ([rhplan.runner](rhplan.runner.md)), `isochrone`, `line-following` ([rhplan.routing](rhplan.routing.md)), `gweatherrouting` ([rhplan.external](rhplan.external.md)), `opencpn` ([rhplan.opencpn](rhplan.opencpn.md)) |
| `DEFAULT_CONTROLLERS` | `("rh-policy", "waypoint", "threshold", "naive", "isochrone", "line-following")`: all but the two third-party routers, which need an optional package or program and are much slower per route |
| `check_controllers(controllers)` | called first by `run_rh_pipeline` (and by `sailor-rhplan run` before it reads the map): `ValueError` for an unknown name; for `gweatherrouting` without `weatherrouting` the `ImportError` with the install hint; for `opencpn` without OpenCPN or its profile the `RuntimeError` with the setup hint. A third-party router that is asked for and missing stops the run before any work rather than being skipped, so a comparison never silently lacks a controller; the default never needs them |

| File in `out_dir` | Content |
|---|---|
| `models/<kind>_<hash>/*.npz` | window MDPs per issue time (gitignored, reused across runs) |
| `missions.csv` | one row per mission, level and controller |
| `windows.csv` | one row per planning window of the policy |
| `summary.json` | every number of the report |
| `report.md` | the results |
| `value_maps.png` | V_safe at the first window's start per damage level, contour 1 − δ |
| `regions.png` | R_δ against the almost-sure region (λ0 = 0) |
| `policy.png` | first-step actions per cell for the first automaton states (red: shield) |
| `tracks.png` | level-c tracks of the first mission for every controller |
| `tradeoff.png` | success, loss and mission time against δ |

Helpers: `mission_tasks(levels, starts, controllers, mdp_runs)` (one task per mission: per run at level a, per controller at b and c), `mission_starts(env, sc, max_missions)` (every `start_every_h` in the test period, with the mission and its last window inside the map), `issue_times`, `summarise(rows)`.

## How it works

1. Resolve the scenario, make the forecaster and the model store; start and issue times.
2. Build every window MDP once: in parallel worker processes with numpy, or one after the other in this process on a GPU (`device`). With `reachable_only` this step is skipped: the models depend on the drone's cell and are built during the missions.
3. The first window in detail: V_safe, R_δ, almost-sure region, forward check, figures.
4. Missions: level a (`mdp_runs` per start), b (stitched forecasts as weather), c (recorded weather), in parallel with one task per mission (`mission_tasks`), so the workers stay busy even with few start times.
5. Trade-off: the policy at level c (or a) for each δ in `deltas`, reusing the models.
6. Metrics per level and controller: success, loss, abort and timeout rates; 95 % intervals (Wilson at level a; resampling whole start weeks at b and c, since runs through the same storm are correlated); median and mean mission hours of the successes; predicted loss; monitor steps. The intervals and the row grouping come from [utils.stats](../utils/utils.stats.md).
7. Write `missions.csv`, `windows.csv`, `summary.json` ([utils.jsonio](../utils/utils.jsonio.md)), `report.md` and the figures (map background from [utils.plotting](../utils/utils.plotting.md)).

## Gotchas

- `workers > 1` runs through [utils.parallel](../utils/utils.parallel.md): fork where the platform has it, spawn on Windows, where the shared state (`utils.parallel.shared`) is pickled once per worker; `ModelStore` leaves its memory cache out of the pickle. Models are built in the workers and shared through the disk cache. Spawned workers take about 0.9 GB each on a 60 × 60 map.
- On Windows, run with `PYTHONUTF8=1` when the output is redirected: the log and `report.md` contain non-ASCII characters (≈, δ, μ) that the default cp1252 encoding cannot write.
- The level (b) map starts at the first mission and ends after the last one; outside it, it is not defined.

## Tests

Pieces are tested in `tests/test_rhplan.py`; the whole pipeline is run by `sailor-rhplan run` on the demo map. See [testing](../reference/testing.md).

## Related

[rhplan.runner](rhplan.runner.md) · [rhplan.cli](rhplan.cli.md)
