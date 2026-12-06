---
tags: [codedoc, mapgen]
source: src/simulator/mapgen/synthetic.py
---

# mapgen.synthetic

Part of [mapgen](mapgen.md).

## Purpose

Made-up maps with the variables of a real one, without the network, and the dataset builder the generated maps share.

## Public API

### synthetic_map

`synthetic_map(size=30, cell_km=5, hours=72, wind_speed=7, wind_from_deg=45, start=...)` returns a made-up dataset with the same variable names: wind veering 90° and strengthening over the period, a storm (high gusts and waves) in the north-east, a 4 × 4-cell island west of the centre, and a uniform current. Marine values are NaN on the island. Float64. Used by the tests and by `sailor-sim --synthetic`.

### synthetic_season

`synthetic_season(size=20, cell_km=5, days=60, seed=0, start="2025-06-01T00:00", storm_every_days=6, coast_cells=2, jet_at=0.7, jet_speed=1.6)` returns a long made-up map that resembles the proposal's area: a wavy coast along the western edge, a northward jet like the Gulf Stream at `jet_at` of the width, trade-like background wind (Ornstein–Uhlenbeck speed and direction), and storms larger than the map that arrive on average every `storm_every_days` days, build up over about a day and cross with counter-clockwise flow. Waves follow the wind with a 4 h lag and are higher where the wind blows against the jet. Same variables as a real map, float32, seeded. Used by the planner's tests and demo ([planner](../planner/planner.md), `sailor-plan synth-season`).

### Helpers

| Name | Meaning |
|---|---|
| `weather_dataset(data, times, x, y, land, title, cell_km, dtype=float32, time_step_hours=None, **attrs)` | a map dataset from the weather fields in `data` (any shape that broadcasts to `[time, y, x]`): marine fields NaN on `land`, `current_speed`, `land_mask` and `land_fraction` added, grid and attribution attributes; `dtype=None` keeps the arrays' own types |
| `wind_sea_m(speed)` | significant wave height of a wind sea in equilibrium with the wind, 0.3 + 0.0115 v² m |
| `wind_sea_period_s(height_m)` | the period of that wind sea, 3 + 1.2 √H s (the season and the test maps) |
| `ATTRIBUTION` | "synthetic data (no Open-Meteo)", on every generated map |
| `is_synthetic(env)` | whether a map (an `Environment` or a dataset) carries `ATTRIBUTION`: made here, not built from weather data (`eval-policy`'s report draws the changing wind of a synthetic map at departure, not of a real one) |

## How it works

Both generators, the test maps ([mapgen.testmaps](mapgen.testmaps.md)) and the receding-horizon benchmarks ([rhplan.extensions.benchmark](../rhplan/rhplan.extensions.benchmark.md)) build their weather fields and hand them to `weather_dataset`, which owns the dataset layout ([dataset format](../reference/dataset-format.md)). The marine variables (waves, swell, currents) are the ones set to NaN on land. Attribute order is kept (title, grid, `time_step_hours`, attribution, extras), so the files are byte-for-byte what the older code wrote.

## Gotchas

- These maps have no Open-Meteo data, so their attribution says "synthetic".
- They moved here from `engine.environment`; the engine only reads maps.

## Tests

Through `tests/test_engine.py`, `tests/test_viewer.py`, `tests/test_planner.py`, `tests/test_rhplan.py` and `tests/test_evaluation.py`, which build their maps with them.

## Related

[mapgen.testmaps](mapgen.testmaps.md) · [engine.environment](../engine/engine.environment.md) · [reference/testing](../reference/testing.md)
