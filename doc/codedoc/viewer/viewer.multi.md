---
tags: [codedoc, viewer]
source: src/simulator/viewer/multi.py
---

# viewer.multi

Part of [engine](../engine/engine.md).

## Purpose

Several synthesised policies sailing the same mission in one window, one boat each, so they can be compared directly.

## Public API

`MultiViewer(policies, field="wind", speed_index=4)`: `policies` is a list of `(name, make_runner)`; `make_runner()` returns a fresh mission runner ([viewer.policies](viewer.policies.md)) and is called again on restart. Each boat's block shows its status and checkpoints, the runner's `brief_lines()` (action, monitor, weather), damage, speed over ground and track length. `update(frame, advance=True)` and `on_key(event)` as in [viewer.app](viewer.app.md); `runners`, `boats`, `restarts` for tests.

`COLOURS`: boat colours, in the order of `policies`.

Started by `sailor-sim view MAP --policy A --policy B ...` ([viewer.cli](viewer.cli.md)); `--baselines` adds the receding-horizon baselines. Runners of [planner.execute](../planner/planner.execute.md) and [rhplan.base.runner](../rhplan/rhplan.base.runner.md) can be mixed: a receding-horizon runner has no weather chain, so its block shows the forecast in use instead of a weather state, and no V_ret (ABORTED after an abort).

## Layout

- **Map**: background field, base, the accepted cells of every checkpoint (white, numbered), and per policy a track and a boat in its colour (faded once it has failed).
- **Panel**: mission time; per policy, its name in the boat's colour, then status (next checkpoint, returning, MISSION COMPLETE, LOST (reason), …), checkpoints done, the policy's action, V_ret* and whether the monitor's return policy is in force, weather state, damage, speed over ground and distance sailed.
- **Title**: number of policies, UTC time, RUNNING / PAUSED / ALL DONE, minutes per frame.

## Keys

space pause, `+`/`-` speed, `m` cycle wind/waves/current/risk, `c` current on/off, `h` damage risk on/off ([viewer.app › Risk overlays](viewer.app.md#risk-overlays)), `r` restart every boat. No vessel keys and no zoom.

## How it works

- A subclass of `Viewer` that replaces the figure, `update` and the panel. It reuses `Viewer`'s drawing: `_draw_map` (background field, colour bar, land, arrows, attribution), `_draw_mission` (base and checkpoint cells, white here, red in the single viewer) and `_show_field` (redraw the background when the hour or field changes), as well as the field values, colour scales and risk map. Track lengths come from `utils.navigation.track_length_km`.
- Every frame each runner takes the same number of engine steps, so the boats share one clock and the same weather; a finished runner stops and the clock follows the boats still sailing.
- All runners use the same start time and seed. The checkpoints and base are drawn from the first policy's scenario; the policies are expected to share the mission.

## Gotchas

- Each policy's `plan.npz` is loaded in full (≈ 230 MB for 8 sectors), so several 8-sector policies need a few GB of memory.

## Tests

`tests/test_rhplan.py::test_multi_viewer_sails_the_planner_and_baselines_side_by_side`.

`tests/test_planner.py::test_multi_viewer_sails_policies_in_lockstep`. See [testing](../reference/testing.md).

## Related

[viewer.app](viewer.app.md) · [viewer.cli](viewer.cli.md) · [planner.execute](../planner/planner.execute.md)
