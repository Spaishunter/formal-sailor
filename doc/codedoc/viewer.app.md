---
tags: [codedoc, viewer]
source: src/simulator/viewer/app.py
---

# viewer.app

Part of [[engine]].

## Purpose

Interactive matplotlib window that runs a [[engine.simulation]] live and lets you steer the vessel from the keyboard.

## Public API

`Viewer(sim, field="wind", speed_index=2)` builds the figure and draws the first frame. `show()` starts a `FuncAnimation` (50 ms per frame) and opens the window. `update(frame, advance=True)` and `on_key(event)` are public so tests can drive the viewer headless.

`SPEEDS = (1, 2, 5, 10, 20, 60)` are the simulation steps per frame; `FIELDS = ("wind", "waves", "current")`.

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
| `z` | zoom to ±15 km around the vessel, or back to the whole map |

## How it works

- The background mesh and arrows are redrawn only when the hour index or the field changes. The colour scale is 0 to the 99.5th percentile over all times, as in [[mapbuilder.preview]].
- On start it removes the keys it uses from matplotlib's default `keymap.*` shortcuts (e.g. left/right are "back/forward" by default).
- Lat/lon are computed with [[mapbuilder.grid#GridSpec]] from the dataset's `grid_centre_*` attributes.

## Gotchas

- It needs an interactive matplotlib backend (macOS, TkAgg, Qt). Under `Agg` only `--snapshot` makes sense.

## Tests

`tests/test_viewer.py`: key handling for heading and rudder vessels, pause, sim speed, field cycling and zoom, all under Agg. See [[testing]].

## Related

[[viewer.cli]] · [[engine.vessel#ControlSpec]] · [[engine.simulation]]
