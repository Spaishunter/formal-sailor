---
tags: [codedoc, mapgen]
source: src/simulator/mapgen/testmaps/__init__.py
---

# mapgen.testmaps

Part of [mapgen](mapgen.md). A folder: `base.py`, one module per map, `build.py`, `cli.py`.

## Purpose

Twelve small synthetic maps, each built to test one sailing behaviour of a policy: eight behaviour maps and the four known-optimal benchmarks of [rhplan.extensions.benchmark](../rhplan/rhplan.extensions.benchmark.md) (`bench_*`), with the receding-horizon scenario that sails each and one `eval-policy` development config for all of them. No network.

## Public API

```bash
eval-maps                       # data/maps/eval/*.nc, data/scenarios/eval/*.json, data/scenarios/eval_testmaps.yaml
eval-maps --list                # what each map tests, with its layout
eval-maps --only maze,reef_current
eval-maps --play two_gaps       # animate it with the expected best path; --play all = every map side by side; --save x.mp4|.gif|.png
eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_testmaps.yaml --baselines all --workers 6
```

| Module | Name | Meaning |
|---|---|---|
| `__init__` | `behaviour_maps() -> list[BehaviourMap]`, `MODULES` | the eight maps, one per module of `MODULES` |
| `base` | `BehaviourMap(name, purpose, expected, layout, max_days, starts, weather, seeds, extra, cases, max_wait_h, eval_start, belief, learn_h, delta, planner)` | `dataset(weather=None)` (the map, or the `belief` weather), `forecast_archive()` (with `belief`), `scenario(archive=None)` (RH scenario dict), `grid` (layout, row 0 = south), `cells(chars)`, `where(ch)` (km), `checkpoints`, `radius_km`, `best_paths(env)` and `best_path(env, start)` (one departure; [mapgen.paths.search](mapgen.paths.search.md); with `delta` the fastest path within that loss bound, `risk_path`, which needs weather that does not change during a mission; `eval-policy` caches them, [evaluation.bestpaths](../evaluation/evaluation.bestpaths.md)), `days` (last start + mission + window + 1 day); `planner` = the scenario's planner settings (default a copy of `PLANNER`) |
| `wind_channel` | `risk_level(map, k)`, `channel_y(x, k)` | `wind_channel`: `[y, x]` risk level 0..1 of departure `k` (0 in the strip) |
| `build` | `build_all(maps_dir, scenarios_dir, config, only=None)`, `departure_order(tm)`, `EVAL_SEEDS` | write maps, scenarios and the config with the maps' sha256 (`utils.maps.sha256_file`) |
| `base` | `uv(speed, from_deg)`, `ramp(tt, on_h, off_h)`, `day(k, hour=0)`, `scaled(layout, k)`, `wind_sea(tm, tt, wind_e, wind_n, gusts, current_u=0, current_v=0)`, `assemble(tm, tt, data)`, `behaviour_map_name(ds)` | wind (east, north) air motion (`utils.angles.direction_to_uv`); a 0-1-0 time window; a departure date; a layout k times larger with the same shape (each character a k × k block, base and checkpoints single cells at the block's centre, so every passage is k MDP states wide); every weather variable from the wind, gusts and currents (waves a wind sea, a fixed swell); the map dataset from every variable, titled with the map's name and a hash; the name of the test map a dataset was built from (from the title, `TITLE_PREFIX`, `TITLE_RE`), None for another map |
| `cli` | `main` | `eval-maps` |
| `base` | `PLANNER` | planner settings of every test scenario, lean for development runs: Δ 1 h (3 h until the step-length comparison, `data/scenarios/eval_step_hours.yaml`), a **2-day** window, daily replanning, 8 headings, δ 0.05, synthetic forecasts with seed 0, and `coarsen: true` (coarse states after the executed part, which implies reachable states only; [rhplan.base.config](../rhplan/rhplan.base.config.md)). Per-cell models cost nothing extra here because every seed has its own forecast. A 3-day window with full states took over 10 minutes per policy run |

## The maps

5 km cells; layouts north at the top: `#` land, `.` water, `B` base, `1`, `2` checkpoints. Damage rates are those of the Saildrone ([engine.saildrone](../engine/engine.md)): gusts above 22 m/s cause 0.01 × excess² events per hour, 4 events lose the drone.

| Map | Size | Tests | Set-up | Good behaviour |
|---|---|---|---|---|
| `two_gaps` | 30 × 30 | choosing the route from the forecast | a barrier with two 30 km gaps and a calm (0.5 m/s, 28 km radius) that blocks one: south for departure 1, north for 2; for 3 it lies south at departure and moves onto the north gap within 7 h; 9 m/s from the west elsewhere; checkpoint radius 10 km, limit 48 h | north, south, south (about 16 h each); the wrong gap takes over 48 h |
| `maze` | 44 × 44 (`SHAPE`, 22 × 22, scaled by `SCALE` = 2: every passage, gap and the shaft two cells wide, so the planner has more than one state to sail through) | risk sensitivity | the shortest route (2 turns) runs down a shaft through 8 squall cells (`S`, 40 km, gusts 29 m/s, ~0.5 events/h, ~1 crossing in 6 lost); a squall-free route through four rooms is ~1.7× longer with more turns; wind from the north, so no leg is upwind | the rooms route; the shaft breaks the 5 % loss bound |
| `storm_window` | 18 × 18 | timing | a 30 km storm band (`*`) across the whole map between base and checkpoint; gusts 32 m/s while on: from departure 1 for 30 h, from 10 h after departure 2 for a day; none for departure 3 | 1: wait in harbour, 2: go at once and cross before it, 3: go at once |
| `upwind_channel` | 20 × 20 | beating to windward in confined water | checkpoint 1 dead upwind at the top of a 30 km channel; 8 m/s from the north swinging ±15° every 12 h; checkpoint 2 back near the base | tack inside the channel (on the lifted tack), then run back |
| `wind_channel` | 30 × 30 | trading time for risk, finely graded | a winding 30 km strip of 7 m/s with no hazard (north arc and south arc, 40 km deep; S-shape ±45 km, one per departure); away from the strip the risk level r rises linearly over 20 km (`risk_level`): wind 7 + 6 r m/s gusting 27 + 9 r, i.e. 0.25 to 2 damage events per hour, so a deeper cut of a bend is shorter and faster but riskier; checkpoint radius 10 km, limit 48 h; `delta` 0.05 | cut the bends only as deep as δ = 0.05 allows (`risk_paths`). Departure 3 (S): strip 23.1 h, δ 0.01 21.7 h, δ 0.05 19.9 h (P(lost) 0.049), straight line 17.2 h with P(lost) 0.9. Departures 1, 2 (deep arcs): strip 20.4 h, within δ only a slight trim (20.0 h); a real cut loses the drone |
| `storm_maze` | 30 × 30 | risk: finding the way between storms | two storm walls (gusts 36 m/s, about 2 events per hour) from edge to edge with one 40 km gap each: north then south, south then north, and for departure 3 both gaps move while the drone is on its way and settle off the straight line (`FINAL_KM` = 30 km south, then north; the second still moving until +11 h), so no departure lets the drone sail straight through both | slalom through the gaps (16–20 h) without touching a storm |
| `turn_back` | 30 × 30 | replanning on news | the forecasts issued on a departure day show no storm (`belief`, written as the archive `turn_back_forecasts.nc`, `kind: archive`, `replan_hours: 9`); the next forecast, out when the drone is half way, shows a front sweeping in from the east (departure 1), coming too late to matter (2), or nothing (3) | 1: turn back, wait in harbour, go again (about 53 h); 2, 3: carry on (16 h) |
| `reef_current` | 40 × 40 (`SHAPE`, 20 × 20, scaled by `SCALE` = 2: twice the states across the water and along the reef) | sea room | a 160 km beam reach along a reef 12.5 km away; a current up to 1 m/s (e-folding `EFOLD_KM` = 30 km, scaled with the map) sets onto the reef | crab into the current or gain sea room; held due north the drone runs aground |
| `bench_channel` | 13 × 13 | known optimum: currents | 6 m/s from the west; a 1 m/s current against the direct line (\|y\| ≤ 7.5 km) and a 1.5 m/s eastward channel at 10 ≤ y ≤ 20 km | take the channel, faster than the waypoint follower |
| `bench_storm_barrier` | 13 × 13 | known optimum: detour | a stationary storm (radius 12.5 km, gusts 34 m/s, waves 8 m) on the direct line | detour more than 10 km off the line within δ |
| `bench_moving_front` | 13 × 13 | known optimum: waiting | a storm wall (\|x\| ≤ 12.5 km, gusts 34 m/s) across the map until hour 18 | wait in harbour until it clears, then sail |
| `bench_upwind` | 13 × 13 | known optimum: tacking | a steady 7 m/s from the checkpoint | tack outside the 45° no-go cone |

The four benchmarks (`bench.py`: `LAYOUT`, `BENCH_PLANNER`, `fields`, `bench_map`) have the base 20 km west and one checkpoint 20 km east of the centre, one departure (2025-06-01T00:00) and a 3-day limit. Their `weather` sets every variable itself (`bench.fields`: waves included, not a wind sea) and their scenario keeps the benchmarks' planner (`planner=BENCH_PLANNER`: a perfect forecast, `samples_side` 2, no coarse states), so the maps and scenarios are exactly those `rhplan.extensions.benchmark` always used and their optimum stays known; with a perfect forecast the seeds differ only in the damage draws.

Every behaviour map has three departures, one case each (a benchmark one) (`cases`, shown by `--play`). The generated config is a **development benchmark**, not the final evaluation: it lists every departure of a map, the telling case first (`build.departure_order`: `eval_start`, departure 3 on `two_gaps`, `wind_channel` and `storm_maze`, else 1, then the others), with seeds `EVAL_SEEDS` = `0..9` and `forecast_per_seed: true`. `--preset dev` (the default) sails the telling case with seed 0, `--preset full` ten runs over the departures in turn, so each run has its own synthetic forecast errors ([evaluation.config](../evaluation/evaluation.config.md)). The config names no agents: the flags choose them (`--baselines all` for every comparison controller of `sailor-rhplan`, [evaluation.agents](../evaluation/evaluation.agents.md)). `data/scenarios/eval_maps.yaml` holds the same twelve maps plus Hurricane Melissa. Design rule for every new map: passages and checkpoint areas at least as wide as one planner step (1 h, about 8 km; about 25 km with the old 3 h step), or the map tests the grid instead of the decision.

## How it works

Each map is a module: a layout plus a `weather(map, hours)` function returning every weather variable as `[t, y, x]`, and `behaviour_map()`. The behaviour maps build them with `base.wind_sea` from wind (east, north), gusts and currents: waves from the wind (`wind_sea_m`, as `synthetic_season`, all under 5 m) and swell. `base.assemble` adds, through `weather_dataset` ([mapgen.synthetic](mapgen.synthetic.md)) NaN marine data on land, the attribution, and the purpose and layout as attributes (`eval_purpose`, `eval_expected`, `eval_layout`). Fields are blocky per cell, which is what the engine samples (nearest cell).

The map title carries a hash of the data (`formal-sailor test map maze [159561ce]`): the planner's model cache is keyed by the title among other things ([rhplan.base.planner › ModelStore](../rhplan/rhplan.base.planner.md#modelstore)), so the maps and every changed version of a map get their own models.

`eval-policy` sails the policy folder with each map's scenario (`scenario:` in the config), so a `sailor-rhplan` folder is a planner configuration rather than a fixed policy here; its models for the test maps are cached in its `models/` folder.

## Gotchas

- The files are byte-for-byte reproducible, so the sha256 in the config stay valid; after changing a map, rerun `eval-maps` (the config is rewritten).
- `--only` writes a config with just those maps.
- A new map: a module in `mapgen/testmaps/` with a `behaviour_map()` function, listed in `MODULES`; `storm_maze` reuses `OPEN_SEA` and `STORM_GUST` from `wind_channel`.
- A `sailor-plan` policy cannot be evaluated on these maps: it is synthesised for its own map.

## Tests

`tests/test_testmaps.py`: every map is well formed (square layout, base and checkpoints on water, no NaN at sea, waves below the damage limit, the scenario loads and resolves without moving anything, missions and windows fit in the map); titles differ and name their map (`behaviour_map_name`); and each map's claim: the best `two_gaps` routes are north, south, south, the engine confirms their times, and the wrong gap misses the limit; the `maze` shortest route crosses 4 × `SCALE` squall cells with 2 turns, every passage of `SHAPE` is `SCALE` cells wide, the squall-free route is 1.3–2.5× longer, the squall hazard is ~0.5 events/h and the crossing loses the drone with 12–30 % probability; the storm band spans the width and is on and off at the stated times; the `storm_maze` best paths keep clear of the storms, and the straight line is blocked at every moment of every departure; the upwind checkpoint lies in the no-go cone and the wind shifts; the reef map is `SHAPE` scaled by `SCALE`, and a drone held north on it runs aground; on `wind_channel` (departure 3) the safe strip is slowest, each looser loss bound (0.01, 0.05, 1) is faster, δ = 0.05 saves over 2.5 h with real risk (> 0.5 expected events), the fastest route loses the drone with P > 0.5, and the hazard grows in steps from the strip to the straight line (`test_wind_channel_trades_time_for_risk`); `build_all` writes a valid config; the benchmark maps set up their known optimum (`test_bench_maps_set_up_their_known_optimum`: positions, perfect forecast, the channel's currents, the storm on the line, the front clearing at hour 18, the wind dead from the checkpoint). The wave check skips the benchmarks, whose storms have 8 m waves by design.

## Related

[mapgen](mapgen.md) · [mapgen.paths.search](mapgen.paths.search.md) · [mapgen.paths.playback](mapgen.paths.playback.md) · [evaluation.config](../evaluation/evaluation.config.md)
