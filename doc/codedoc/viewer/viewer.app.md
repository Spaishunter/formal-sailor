---
tags: [codedoc, viewer]
source: src/simulator/viewer/app.py
---

# viewer.app

Part of [engine](../engine/engine.md).

## Purpose

Interactive matplotlib window that runs a [engine.simulation](../engine/engine.simulation.md) live. Switches choose what is drawn on the map, and a manual control area, defined by the vessel, steers it. Or a synthesised policy sails a mission ([Policy mode](#policy-mode)).

## Public API

`Viewer(sim, field="wind", speed_index=2, overlays=None, runner=None, restart=None, label="")` builds the figure and draws the first frame. `overlays` is a dict `{name: on}` that overrides the defaults in `OVERLAYS`. It raises `KeyError` for an unknown overlay and `ValueError` for an unknown field. `show()` starts a `FuncAnimation` (50 ms per frame) and opens the window. `label` is shown first in the title and as the window title (`sailor-sim view --policy` passes the policy folder's name). `restart` is a function returning a fresh `Simulation` (or a fresh `MissionRunner` in policy mode); with it, `r` and the restart button start the run again, and `restarts` counts how often.

| Member | Meaning |
|---|---|
| `press(label)` | run one of the vessel's buttons (what a click does) |
| `set_field(field)` | background field, one of `fields`; keeps the radio button in sync |
| `set_overlay(name, on)` | switch an overlay; keeps the check box in sync |
| `toggle_pause()`, `faster()`, `slower()`, `toggle_zoom()` | simulation buttons |
| `damage_risk(ti)` | `[y, x]` probability of a damage event within one hour, beam seas, at time step `ti` (NaN on land) |
| `return_risk()` | policy mode: the planner's risk map ([Risk overlays](#risk-overlays)) |
| `fields` | `FIELDS`, plus `"return risk"` in policy mode |
| `update(frame, advance=True)`, `on_key(event)` | animation step and key handler (public so tests can drive the viewer headless) |
| `radio`, `checks`, `vessel_buttons`, `sliders`, `sim_buttons` | the widgets, by name or label |

Constants: `SPEEDS = (1, 2, 5, 10, 20, 60)` simulation steps per frame; `FIELDS = ("wind", "waves", "current", "risk", "none")`; `RETURN_RISK = "return risk"`; `OVERLAYS` maps each overlay to its default; `RISK_MIN_PER_H = 1e-3`.

## Layout

- **Map** (left): the background field for the current hour, then the overlays.
- **Speed polar** (top middle): the vessel's flat-water polar at the current wind speed, wind from the top, no-go cone shaded, and a red dot at the current TWA and speed through the water.
- **Info** (top right): position (km and lat/lon), controls, heading, speeds, TWA (flagged in the no-go cone), damage and its probability per hour, conditions, and the last three events.
- **Switches** (bottom middle):
  - *background* (radio buttons): wind, waves, current, risk or none; in policy mode also return risk.
  - *overlays* (check boxes):

| Overlay | Default | Shows |
|---|---|---|
| track | on | path so far (red) |
| vessel | on | orange arrowhead at the heading |
| no-go cone | on | red wedge on the wind side, half-angle `pointing_angle_deg` |
| commanded heading | on | yellow dashed ray (only for vessels with `commanded_heading_deg`) |
| course over ground | on | cyan ray, length ∝ SOG |
| field arrows | on | unit arrows: downwind, wave travel, current flow (hidden with field "none") |
| land | on | `land_mask` cells in brown |
| cell grid | off | cell edges (one cell = one future MDP state) |
| damage risk | off | cells where this vessel's damage probability per hour is ≥ `RISK_MIN_PER_H`, red scale 0–0.1 |

- **Vessel controls** (bottom right): one button per `ControlButton` in `vessel.buttons` (three per row, the key shown in brackets), one slider per `ControlSpec` in `vessel.controls`, then the simulation buttons pause/resume, slower, faster, zoom, and restart (with a `restart` function). In policy mode the controller steers, so the vessel buttons and sliders are left out.

The title shows the vessel, the UTC time, the status or PAUSED, and the simulated minutes per frame. The dataset's attribution is printed at the bottom right ([open-meteo › Attribution](../reference/open-meteo.md#attribution)).

## Keys

| Key | Action |
|---|---|
| any `ControlButton.key` | that button, e.g. Saildrone: left/right = heading −/+5°, t = tack; rudder variant: left/right = rudder −/+5°, down = centre |
| space | pause / resume |
| `+` / `-` | faster / slower (`SPEEDS`) |
| `m` | cycle the background field (moves the radio button too) |
| `c` | switch the background to the current; again: back to the previous field |
| `h` | risk backgrounds: damage risk, then (policy mode) return risk, then back to the previous field |
| `r` | restart: a fresh simulation (or mission) from the start; only with a `restart` function, which `sailor-sim view` always passes |
| `z` | zoom to ±15 km around the vessel, or back to the whole map |

## Risk overlays

- **risk** (`damage_risk(ti)`): probability of a damage event within one hour in every cell, 1 − exp(−λ), with λ from the vessel's hazard model (`Vessel.hazard_grid(..., beam=1)`, [engine.vessel](../engine/engine.vessel.md): base rate, gusts above the limit, waves above the limit) for beam seas, the worst heading. Colour scale 0 to the largest value of the map. No arrows.
- **return risk** (`return_risk()`, policy mode, if the runner has `risk_map()`): the runner's risk map, scaled 0 to twice the threshold of its `risk_legend()` so the threshold is mid-scale, redrawn when `risk_key()` changes ([viewer.policies](viewer.policies.md)). For the original planner it is 1 − V_ret*(t, w, d, c) for the drone's MDP step, weather state and damage (threshold 1 − p: darker cells are where the monitor would switch to the return policy); for the receding-horizon planner 1 − V_safe of the current window (threshold δ: the edge of R_δ).

## Policy mode

With `runner` (a [planner.execute › MissionRunner](../planner/planner.execute.md#missionrunner)) the viewer steps the runner instead of the simulation, so the runner's controller sails the drone; `sim` is taken from the runner and the vessel's keys, buttons and sliders are off. Extra drawing:

- the base cell (black square) and, per checkpoint, the cells that count as visiting it (`ResolvedScenario.checkpoint_cells`, e.g. a 3 × 3 block), numbered and shaded: green = visited, yellow = next, red = later, grey = a window was missed (automaton failed);
- in the info panel: the runner's `info_lines()`. For the original planner: mission time and MDP step, the goal (next checkpoint and its window, or return), the weather state name, the policy action, the V_ret* monitor value against p and whether the return policy is in force, the predicted Pr(mis) and Pr(ret), and the last three mission-log lines;
- in the title: MISSION COMPLETE, or the outcome and checkpoints reached, once the runner is done.

### Receding-horizon planner

With an `rhplan.base.runner.RHMissionRunner` ([rhplan.base.runner › Missions](../rhplan/rhplan.base.runner.md#missions)) the same hooks give: the info panel (mission time and window step, next checkpoint, the forecast in use, the policy action, the monitor: mission policy, safest policy outside R_δ, or ABORTED, and the window plan's Pr(mis) and Pr(lost) against δ); the `return risk` overlay (`h`) shows 1 − V_safe of the current window at the drone's damage level, scaled 0 to 2δ so the edge of R_δ is mid-scale. Checkpoints have no windows, so none turns grey.

## How it works

- The vessel defines its own control area ([engine.vessel › ControlButton](../engine/engine.vessel.md#controlbutton)), so a new vessel needs no viewer change.
- Sliders are re-synced to the vessel's control values every frame with their callbacks suppressed, so buttons, keys and sliders always agree.
- The background mesh and arrows are redrawn only when the hour index or the field changes. The colour scale is 0 to the 99.5th percentile over all times, as in [mapbuilder.preview](../mapbuilder/mapbuilder.preview.md).
- The damage risk (background `risk` and the `damage risk` overlay) is computed for the whole grid at once from the hazard model, only when the hour changes and it is shown.
- A restart replays with the same `--seed`, so a policy mission restarted with a fixed seed is identical to the first run; the weather is the map's and never changes.
- On start, the viewer removes the keys it uses from matplotlib's default `keymap.*` shortcuts (e.g. left/right are "back/forward" by default).
- Lat/lon come from [mapbuilder.grid › GridSpec](../mapbuilder/mapbuilder.grid.md#gridspec), built from the dataset's `grid_centre_*` attributes.
- Widget references are kept in `self.widgets`. matplotlib widgets stop responding if they are garbage-collected.

## Gotchas

- It needs an interactive matplotlib backend (macOS, TkAgg, Qt). Under `Agg` only `--snapshot` makes sense.
- The layout uses fixed figure coordinates for a 16 × 9 in window. A vessel with many buttons (more than about 12) will push the sliders into the simulation buttons.

## Tests

`tests/test_viewer.py`: keys for heading and rudder vessels; vessel buttons and sliders staying in sync; simulation buttons; overlay check boxes and `set_overlay`; background radio including "none"; the `c` and `h` keys moving the radio; restart by key and button; the damage-risk overlay (NaN on land, the storm stands out); all under Agg. Policy mode: `tests/test_planner.py::test_stored_policy_drives_runner_and_viewer`, `tests/test_rhplan.py::test_viewer_sails_a_receding_horizon_mission`. See [testing](../reference/testing.md).

## Related

[viewer.cli](viewer.cli.md) · [viewer.multi](viewer.multi.md) · [engine.vessel › ControlButton](../engine/engine.vessel.md#controlbutton) · [engine.simulation](../engine/engine.simulation.md) · [planner.execute](../planner/planner.execute.md)
