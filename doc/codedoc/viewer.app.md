---
tags: [codedoc, viewer]
source: src/simulator/viewer/app.py
---

# viewer.app

Part of [[engine]].

## Purpose

Interactive matplotlib window that runs a [[engine.simulation]] live and lets you steer the vessel from the keyboard, or watch a synthesised policy sail a mission ([[#Policy mode]]).

## Public API

`Viewer(sim, field="wind", speed_index=2, runner=None, state_names=None, restart=None, label="")` builds the figure and draws the first frame. `show()` starts a `FuncAnimation` (50 ms per frame) and opens the window. `label` is shown first in the title and as the window title (`sailor-sim view --policy` passes the policy folder's name, so several policy windows can be told apart). `restart` is a function returning a fresh `Simulation` (or a fresh `MissionRunner` in policy mode); with it, `r` starts the run again and `restarts` counts how often. `update(frame, advance=True)` and `on_key(event)` are public so tests can drive the viewer headless.

`SPEEDS = (1, 2, 5, 10, 20, 60)` are the simulation steps per frame; `FIELDS = ("wind", "waves", "current", "risk")`, plus `"return risk"` in policy mode (`fields`).

## Layout

- **Map** (left): the selected field for the current hour, with unit arrows (downwind, wave travel, current flow), land in brown, the track (red), the vessel (orange arrowhead), the no-go cone (red wedge on the wind side), the commanded heading (yellow dashed, heading control only), and the course over ground (cyan, length ∝ SOG).
- **Speed polar** (top right): the vessel's flat-water polar at the current wind speed, wind from the top, no-go cone shaded, and a red dot at the current TWA and speed through the water.
- **Info** (bottom right): position (km and lat/lon), controls, heading, speed through water and over ground, TWA (flagged in the no-go cone), damage and its probability per hour, wind/waves/swell/current, wave factor, key help, last three events.
- **Title**: vessel, UTC time, status or PAUSED, simulated minutes per frame. The dataset's attribution is printed at the bottom right ([[open-meteo#Attribution]]).

## Keys

| Key | Action |
|---|---|
| from the vessel's `ControlSpec`s | e.g. Saildrone: left/right = target heading −/+5°; rudder variant: left/right = rudder −/+5°, down = centre |
| space | pause / resume |
| `+` / `-` | faster / slower (`SPEEDS`) |
| `m` | cycle the background field |
| `c` | switch the background to the current; again: back to the previous field |
| `h` | risk overlays: damage risk, then (policy mode) return risk, then back to the previous field |
| `r` | restart: a fresh simulation (or mission) from the start; only with a `restart` function, which `sailor-sim view` always passes |
| `z` | zoom to ±15 km around the vessel, or back to the whole map |

## Risk overlays

- **risk** (`damage_risk(ti)`): probability of a damage event within one hour in every cell, 1 − exp(−λ), with λ from the vessel's hazard model ([[engine.vessel]]: base rate, gusts above the limit, waves above the limit) for beam seas, the worst heading. Colour scale 0 to the largest value of the map. No arrows.
- **return risk** (`return_risk()`, policy mode only): 1 − V_ret*(t, w, d, c) of the planner for the drone's current MDP step, weather state and damage, i.e. the probability of not getting home from each cell under the return policy. Scale 0 to 2(1 − p), so the runtime monitor's threshold 1 − p is mid-scale: darker cells are where the monitor would switch to the return policy. Redrawn when the step, weather state or damage level changes.

## Policy mode

With `runner` (a [[planner.execute#MissionRunner]]) the viewer steps the runner instead of the simulation, so the runner's controller sails the drone; `sim` is taken from the runner and the vessel's control keys are off. Extra drawing:

- the base cell (black square) and, per checkpoint, the cells that count as visiting it (`ResolvedScenario.checkpoint_cells`, e.g. a 3 × 3 block), numbered and shaded: green = visited, yellow = next, red = later, grey = a window was missed (automaton failed);
- in the info panel: mission time and MDP step, the goal (next checkpoint and its window, or return), the weather state (`state_names`), the policy action, the V_ret* monitor value against p and whether the return policy is in force, the predicted Pr(mis) and Pr(ret), and the last three mission-log lines;
- in the title: MISSION COMPLETE, or the outcome and checkpoints reached, once the runner is done.

### Receding-horizon planner

With an `rhplan.runner.RHMissionRunner` ([[rhplan.runner#Missions]]) the same mode works through hooks the runner provides: the info panel shows `info_lines()` (mission time and window step, next checkpoint, the forecast in use, the policy action, the monitor: mission policy, safest policy outside R_δ, or ABORTED, and the window plan's Pr(mis) and Pr(lost) against δ); the `return risk` overlay (`h`) shows `risk_map()`, 1 − V_safe of the current window at the drone's damage level, scaled 0 to 2δ so the edge of R_δ is mid-scale. Checkpoints have no windows, so none turns grey.

## How it works

- The background mesh and arrows are redrawn only when the hour index or the field changes. The colour scale is 0 to the 99.5th percentile over all times, as in [[mapbuilder.preview]].
- A restart replays with the same `--seed`, so a policy mission restarted with a fixed seed is identical to the first run; the weather is the map's and never changes.
- On start it removes the keys it uses from matplotlib's default `keymap.*` shortcuts (e.g. left/right are "back/forward" by default).
- Lat/lon are computed with [[mapbuilder.grid#GridSpec]] from the dataset's `grid_centre_*` attributes.

## Gotchas

- It needs an interactive matplotlib backend (macOS, TkAgg, Qt). Under `Agg` only `--snapshot` makes sense.

## Tests

`tests/test_viewer.py`: key handling for heading and rudder vessels, pause, sim speed, field cycling and zoom, all under Agg. Policy mode: `tests/test_planner.py::test_stored_policy_drives_runner_and_viewer`, `tests/test_rhplan.py::test_viewer_sails_a_receding_horizon_mission`. See [[testing]].

## Related

[[viewer.cli]] · [[engine.vessel#ControlSpec]] · [[engine.simulation]] · [[planner.execute]]
