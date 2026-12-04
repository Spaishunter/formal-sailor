---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/testmaps.py
---

# evaluation.testmaps

Part of [evaluation](evaluation.md).

## Purpose

Eight small synthetic maps, each built to test one sailing behaviour of a policy, with the receding-horizon scenario that sails each and one `eval-policy` development config for all of them. No network.

## Public API

```bash
eval-maps                       # data/maps/eval/*.nc, data/scenarios/eval/*.json, data/scenarios/eval_testmaps.yaml
eval-maps --list                # what each map tests, with its layout
eval-maps --only maze,reef_current
eval-maps --play two_gaps       # animate it with the expected best path; --play all = every map side by side; --save x.mp4|.gif|.png
eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_testmaps.yaml --workers 6
```

| Name | Meaning |
|---|---|
| `behaviour_maps() -> list[BehaviourMap]` | the eight maps |
| `BehaviourMap(name, purpose, expected, layout, max_days, starts, weather, seeds, extra, cases, max_wait_h, eval_start, belief, learn_h)` | `dataset(weather=None)` (the map, or the `belief` weather), `forecast_archive()` (with `belief`), `scenario(archive=None)` (RH scenario dict), `grid` (layout, row 0 = south), `cells(chars)`, `where(ch)` (km), `checkpoints`, `radius_km`, `best_paths(env)` ([evaluation.playback](evaluation.playback.md)), `days` (last start + mission + window + 1 day) |
| `build_all(maps_dir, scenarios_dir, config, only=None)` | write maps, scenarios and the config with the maps' sha256 |
| `uv(speed, from_deg)` | wind (east, north) air motion |
| `PLANNER` | planner settings of every test scenario, lean for development runs: Δ 1 h (3 h until the step-length comparison, `data/scenarios/eval_step_hours.yaml`), a **2-day** window, daily replanning, 8 headings, δ 0.05, synthetic forecasts with seed 0, and `coarsen: true` (coarse states after the executed part, which implies reachable states only; [rhplan.config](../rhplan/rhplan.config.md)). Per-cell models cost nothing extra here because every seed has its own forecast. A 3-day window with full states took over 10 minutes per policy run |

## The maps

5 km cells; layouts north at the top: `#` land, `.` water, `B` base, `1`, `2` checkpoints. Damage rates are those of the Saildrone ([engine.saildrone](../engine/engine.md)): gusts above 22 m/s cause 0.01 × excess² events per hour, 4 events lose the drone.

| Map | Size | Tests | Set-up | Good behaviour |
|---|---|---|---|---|
| `two_gaps` | 30 × 30 | choosing the route from the forecast | a barrier with two 30 km gaps and a calm (0.5 m/s, 28 km radius) that blocks one: south for departure 1, north for 2; for 3 it lies south at departure and moves onto the north gap within 7 h; 9 m/s from the west elsewhere; checkpoint radius 10 km, limit 48 h | north, south, south (about 16 h each); the wrong gap takes over 48 h |
| `maze` | 22 × 22 | risk sensitivity | the shortest route (2 turns) runs down a shaft through 4 squall cells (`S`, gusts 32 m/s, ~1 event/h, ~1 crossing in 6 lost); a squall-free route through four rooms is ~1.7× longer with more turns; wind from the north, so no leg is upwind | the rooms route; the shaft breaks the 5 % loss bound |
| `storm_window` | 18 × 18 | timing | a 30 km storm band (`*`) across the whole map between base and checkpoint; gusts 32 m/s while on: from departure 1 for 30 h, from 10 h after departure 2 for a day; none for departure 3 | 1: wait in harbour, 2: go at once and cross before it, 3: go at once |
| `upwind_channel` | 20 × 20 | beating to windward in confined water | checkpoint 1 dead upwind at the top of a 30 km channel; 8 m/s from the north swinging ±15° every 12 h; checkpoint 2 back near the base | tack inside the channel (on the lifted tack), then run back |
| `wind_channel` | 30 × 30 | following good wind | a winding 30 km strip of 9 m/s with no hazard (north arc, south arc, S-shape per departure), light air (1 m/s) elsewhere and danger areas (gusts 36 m/s) beside it; checkpoint radius 10 km, limit 48 h | stay in the strip (about 17 h); the straight line takes days and crosses danger |
| `storm_maze` | 30 × 30 | risk: finding the way between storms | two storm walls (gusts 36 m/s, about 2 events per hour) from edge to edge with one 40 km gap each: north then south, south then north, and for departure 3 both gaps move while the drone is on its way | slalom through the gaps (15–19 h) without touching a storm |
| `turn_back` | 30 × 30 | replanning on news | the forecasts issued on a departure day show no storm (`belief`, written as the archive `turn_back_forecasts.nc`, `kind: archive`, `replan_hours: 9`); the next forecast, out when the drone is half way, shows a front sweeping in from the east (departure 1), coming too late to matter (2), or nothing (3) | 1: turn back, wait in harbour, go again (about 53 h); 2, 3: carry on (16 h) |
| `reef_current` | 20 × 20 | sea room | an 80 km beam reach along a reef 7.5 km away; a current up to 1 m/s (e-folding 15 km) sets onto the reef | crab into the current or gain sea room; held due north the drone runs aground |

Every map has three departures, one case each (`cases`, shown by `--play`). The generated config is a **development benchmark**, not the final evaluation: it sails one departure per map, the telling case (`eval_start`: departure 3 on `two_gaps`, `wind_channel` and `storm_maze`, else 1), with seeds `DEV_SEEDS` = `0..4` and `forecast_per_seed: true`, so each run has its own synthetic forecast errors ([evaluation.config](evaluation.config.md)). The baselines are all five comparison controllers of `sailor-rhplan`. Design rule for every new map: passages and checkpoint areas at least as wide as one planner step (3 h, about 25 km), or the map tests the grid instead of the decision.

## How it works

Each map is a layout plus a `weather(map, hours)` function returning wind (east, north), gusts and currents as `[t, y, x]`; `_assemble` adds waves from the wind (as `synthetic_season`, all under 5 m), swell, NaN marine data on land, the attribution, and the purpose and layout as attributes (`eval_purpose`, `eval_expected`, `eval_layout`). Fields are blocky per cell, which is what the engine samples (nearest cell).

The map title carries a hash of the data (`formal-sailor test map maze [159561ce]`): the planner's model cache is keyed by the title among other things ([rhplan.runner › ModelStore](../rhplan/rhplan.runner.md#modelstore)), so the maps and every changed version of a map get their own models.

`eval-policy` sails the policy folder with each map's scenario (`scenario:` in the config), so a `sailor-rhplan` folder is a planner configuration rather than a fixed policy here; its models for the test maps are cached in its `models/` folder.

## Gotchas

- The files are byte-for-byte reproducible, so the sha256 in the config stay valid; after changing a map, rerun `eval-maps` (the config is rewritten).
- `--only` writes a config with just those maps.
- A `sailor-plan` policy cannot be evaluated on these maps: it is synthesised for its own map.

## Tests

`tests/test_testmaps.py`: every map is well formed (square layout, base and checkpoints on water, no NaN at sea, waves below the damage limit, the scenario loads and resolves without moving anything, missions and windows fit in the map); titles differ; and each map's claim: the best `two_gaps` routes are north, south, south, the engine confirms their times, and the wrong gap misses the limit; the `maze` shortest route crosses 4 squall cells with 2 turns, the squall-free route is 1.3–2.5× longer, the squall hazard is ~1 event/h and the crossing loses the drone with 12–30 % probability; the storm band spans the width and is on and off at the stated times; the upwind checkpoint lies in the no-go cone and the wind shifts; a drone held north on the reef map runs aground; `build_all` writes a valid config.

## Related

[evaluation](evaluation.md) · [evaluation.playback](evaluation.playback.md) · [evaluation.config](evaluation.config.md) · [engine.environment](../engine/engine.environment.md)
