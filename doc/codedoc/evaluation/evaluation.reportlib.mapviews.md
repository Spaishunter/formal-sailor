---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/reportlib/mapviews.py
---

# evaluation.reportlib.mapviews

Part of [evaluation.reportlib](evaluation.reportlib.md).

## Purpose

The figures drawn on a map: the route page of each map (paths, wind and current, the weather series with the plans' value maps) and an empty map axis for your own figures.

## Public API

| Method | Returns |
|---|---|
| `route_plot(map_id)` | every figure of a map on one page (7.7 in wide, for the 0.7 cm margins of its page): a small top row with (a) `mission_top` on the `reference_mission`, with the expected best path dashed; (b) the `top_episodes` of the evaluated policy; (c) all its episodes, only when it has more than one on the map (not with `--preset dev`); the legend. Below it the weather series (`weather_series`), and the map credit |
| `static_fields(map_id, tol=None)` | the wind and current fields that hold still while the reference mission is at sea (changes ≤ 0.05 m/s wind, 0.02 m/s current; calm fields left out): `{"wind" / "current": (u, v) [y, x]}`, the direction they move to |
| `wind_field(map_id)`, `current_field(map_id)` | what `route_plot` shades under (a) and (b), with the label: the steady field; on a synthetic map whose wind changes, the wind at departure (so the obstacle shows, e.g. the calm gap of two_gaps); no wind on a real map whose wind changes (Melissa; `mapgen.synthetic.is_synthetic` tells them apart); the current always, white with "no current" where there is none |
| `weather_series(map_id)` | the reference mission at `SERIES_N` = 8 moments (`viewer.planrecords.series_hours`), in rows of four: the `hazard` at that hour, and under it the value map of the plan in force (blank where the window MDP cannot reach), each with the path so far (red) and a yellow cross where the drone took damage (`damage_points`). J is coloured by 1 − J on a log scale (`viridis_r`, ticks labelled in J: 0, 0.9, 0.99, …): with the default `time_discount` 0.995 per step J near the goal differs by only a few tenths of a percent per step, which a linear scale that also shows the risky cells (J ≈ 0) squeezes into one colour |
| `damage_points(trajectory)` | the rows where the damage rose: `hours, x_km, y_km, damage` |
| `hazard(map_id)` | Saildrone damage events per hour `[t, y, x]` from gusts and waves (`SaildroneHull.hazard_grid`, [engine.vessel](../engine/engine.vessel.md), beam term left out) |
| `planned_states(map_id)` | `([y, x], episode)`: per cell the highest probability, over every replan and window step, that the policy's plans put the drone there on the reference mission; None without plans. Not drawn in the report |
| `best_path(map_id, start)` | the expected best path `[n, 2]` km or None |
| `map_axes(map_id, ax=None, title="")` | an axis with land, base and numbered checkpoints, for your own figures |

## How it works

Land, marks and grids come from [utils.plotting](../utils/utils.plotting.md): `draw_land`, `draw_marks` (base and checkpoints, sized by `ms`), `index_grid` (value maps and planned states from cell indices), `credit`; extents from `utils.maps.map_extent`.

## Gotchas

- Every figure carries the map's attribution (`credit`), wrapped below the page.
- The value map of a moment is the last one recorded at or before it (chosen when the episode was sailed, `ValueMaps.series` of [viewer.planrecords](../viewer/viewer.planrecords.md), and found here by the moment's index), so a panel between two decision steps shows the plan still in force; its corner says which. The number of moments is `SERIES_N` on both sides, so the two cannot disagree.

## Tests

`test_route_plot_views_and_weather_series` (`tests/test_evaluation.py`).

## Related

[evaluation.reportlib](evaluation.reportlib.md) · [evaluation.rollouts](evaluation.rollouts.md) · [utils.plotting](../utils/utils.plotting.md)
