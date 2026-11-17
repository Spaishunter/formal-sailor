---
tags: [codedoc, viewer]
source: src/simulator/viewer/app.py
---

# viewer.app

Part of [[engine]].

## Purpose

Interactive matplotlib window that runs a [[engine.simulation]] live. Switches choose what is drawn on the map, and a manual control area, defined by the vessel, steers it.

## Public API

`Viewer(sim, field="wind", speed_index=2, overlays=None)` builds the figure and draws the first frame. `overlays` is a dict `{name: on}` that overrides the defaults in `OVERLAYS`. It raises `KeyError` for an unknown overlay and `ValueError` for an unknown field. `show()` starts a `FuncAnimation` (50 ms per frame) and opens the window.

| Member | Meaning |
|---|---|
| `press(label)` | run one of the vessel's buttons (what a click does) |
| `set_field(field)` | background field, one of `FIELDS` |
| `set_overlay(name, on)` | switch an overlay; keeps the check box in sync |
| `toggle_pause()`, `faster()`, `slower()`, `toggle_zoom()` | simulation buttons |
| `damage_risk(ti)` | `[y, x]` damage probability per hour for this vessel at time step `ti` (NaN on land) |
| `update(frame, advance=True)`, `on_key(event)` | animation step and key handler (public so tests can drive the viewer headless) |
| `radio`, `checks`, `vessel_buttons`, `sliders`, `sim_buttons` | the widgets, by name or label |

Constants: `SPEEDS = (1, 2, 5, 10, 20, 60)` simulation steps per frame; `FIELDS = ("wind", "waves", "current", "none")`; `OVERLAYS` maps each overlay to its default; `RISK_MIN_PER_H = 1e-3`.

## Layout

- **Map** (left): the background field for the current hour, then the overlays.
- **Speed polar** (top middle): the vessel's flat-water polar at the current wind speed, wind from the top, no-go cone shaded, and a red dot at the current TWA and speed through the water.
- **Info** (top right): position (km and lat/lon), controls, heading, speeds, TWA (flagged in the no-go cone), damage and its probability per hour, conditions, and the last three events.
- **Switches** (bottom middle):
  - *background* (radio buttons): wind, waves, current or none.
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

- **Vessel controls** (bottom right): one button per `ControlButton` in `vessel.buttons` (three per row, the key shown in brackets), one slider per `ControlSpec` in `vessel.controls`, then the simulation buttons pause/resume, slower, faster, zoom.

The title shows the vessel, the UTC time, the status or PAUSED, and the simulated minutes per frame. The dataset's attribution is printed at the bottom right ([[open-meteo#Attribution]]).

## Keys

| Key | Action |
|---|---|
| any `ControlButton.key` | that button, e.g. Saildrone: left/right = heading −/+5°, t = tack; rudder variant: left/right = rudder −/+5°, down = centre |
| space | pause / resume |
| `+` / `-` | faster / slower (`SPEEDS`) |
| `m` | cycle the background field (moves the radio button too) |
| `z` | zoom to ±15 km around the vessel, or back to the whole map |

## How it works

- The vessel defines its own control area ([[engine.vessel#ControlButton]]), so a new vessel needs no viewer change.
- Sliders are re-synced to the vessel's control values every frame with their callbacks suppressed, so buttons, keys and sliders always agree.
- The background mesh and arrows are redrawn only when the hour index or the field changes. The colour scale is 0 to the 99.5th percentile over all times, as in [[mapbuilder.preview]].
- The damage-risk overlay calls `vessel.damage_probability` for every water cell, only when the hour changes and the overlay is on.
- On start, the viewer removes the keys it uses from matplotlib's default `keymap.*` shortcuts (e.g. left/right are "back/forward" by default).
- Lat/lon come from [[mapbuilder.grid#GridSpec]], built from the dataset's `grid_centre_*` attributes.
- Widget references are kept in `self.widgets`. matplotlib widgets stop responding if they are garbage-collected.

## Gotchas

- It needs an interactive matplotlib backend (macOS, TkAgg, Qt). Under `Agg` only `--snapshot` makes sense.
- The layout uses fixed figure coordinates for a 16 × 9 in window. A vessel with many buttons (more than about 12) will push the sliders into the simulation buttons.

## Tests

`tests/test_viewer.py`: keys for heading and rudder vessels; vessel buttons and sliders staying in sync; simulation buttons; overlay check boxes and `set_overlay`; background radio including "none"; the damage-risk overlay (NaN on land, the storm stands out); all under Agg. See [[testing]].

## Related

[[viewer.cli]] · [[engine.vessel#ControlButton]] · [[engine.simulation]]
