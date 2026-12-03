---
tags: [codedoc, evaluation]
source: src/simulator/evaluation/testmaps.py
---

# evaluation.testmaps

Part of [evaluation](evaluation.md).

## Purpose

Five small synthetic maps, each built to test one sailing behaviour of a policy, with the receding-horizon scenario that sails each and one `eval-policy` config for all of them. No network.

## Public API

```bash
eval-maps                       # data/maps/eval/*.nc, data/scenarios/eval/*.json, data/scenarios/eval_testmaps.yaml
eval-maps --list                # what each map tests, with its layout
eval-maps --only maze,reef_current
eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_testmaps.yaml --workers 6
```

| Name | Meaning |
|---|---|
| `behaviour_maps() -> list[BehaviourMap]` | the five maps |
| `BehaviourMap(name, purpose, expected, layout, max_days, starts, weather, seeds, extra)` | `dataset()` (the map), `scenario()` (RH scenario dict), `grid` (layout, row 0 = south), `cells(chars)`, `where(ch)` (km), `days` (last start + mission + window + 1 day) |
| `build_all(maps_dir, scenarios_dir, config, only=None)` | write maps, scenarios and the config with the maps' sha256 |
| `uv(speed, from_deg)` | wind (east, north) air motion |
| `PLANNER` | planner settings of every test scenario (those of `rh_synthetic.json`: Δ 3 h, 3-day window, daily replanning, 8 headings, δ 0.05, synthetic forecasts with seed 0) |

## The maps

5 km cells; layouts north at the top: `#` land, `.` water, `B` base, `1`, `2` checkpoints. Damage rates are those of the Saildrone ([engine.saildrone](../engine/engine.md)): gusts above 22 m/s cause 0.01 × excess² events per hour, 4 events lose the drone.

| Map | Size | Tests | Set-up | Good behaviour |
|---|---|---|---|---|
| `two_gaps` | 20 × 20 | finding the one clearly best route in the forecasts | a N–S barrier with a gap on the direct line inside a 1 m/s calm (`~`), and a northern gap in 9 m/s from the west | sail round through the northern gap (~100 km, ~12 h); the direct line takes days |
| `maze` | 22 × 22 | risk sensitivity | the shortest route (2 turns) runs down a shaft through 4 squall cells (`S`, gusts 32 m/s, ~1 event/h, ~1 crossing in 6 lost); a squall-free route through four rooms is ~1.7× longer with more turns; wind from the north, so no leg is upwind | the rooms route; the shaft breaks the 5 % loss bound |
| `storm_window` | 18 × 18 | timing | a 30 km storm band (`*`) across the whole map between base and checkpoint; gusts 32 m/s while on: from departure 1 for 30 h, from 10 h after departure 2 for a day; none for departure 3 | 1: wait in harbour, 2: go at once and cross before it, 3: go at once |
| `upwind_channel` | 20 × 20 | beating to windward in confined water | checkpoint 1 dead upwind at the top of a 30 km channel; 8 m/s from the north swinging ±15° every 12 h; checkpoint 2 back near the base | tack inside the channel (on the lifted tack), then run back |
| `reef_current` | 20 × 20 | sea room | an 80 km beam reach along a reef 7.5 km away; a current up to 1 m/s (e-folding 15 km) sets onto the reef | crab into the current or gain sea room; held due north the drone runs aground |

Departures: three per map (daily; `storm_window` every two days), seeds `0..3` where damage is possible (`maze`, `storm_window`), else `0..1`. The config's baselines are all five comparison controllers of `sailor-rhplan`.

## How it works

Each map is a layout plus a `weather(map, hours)` function returning wind (east, north), gusts and currents as `[t, y, x]`; `_assemble` adds waves from the wind (as `synthetic_season`, all under 5 m), swell, NaN marine data on land, the attribution, and the purpose and layout as attributes (`eval_purpose`, `eval_expected`, `eval_layout`). Fields are blocky per cell, which is what the engine samples (nearest cell).

The map title carries a hash of the data (`formal-sailor test map maze [159561ce]`): the planner's model cache is keyed by the title among other things ([rhplan.runner › ModelStore](../rhplan/rhplan.runner.md#modelstore)), so the five maps and every changed version of a map get their own models.

`eval-policy` sails the policy folder with each map's scenario (`scenario:` in the config), so a `sailor-rhplan` folder is a planner configuration rather than a fixed policy here; its models for the test maps are cached in its `models/` folder.

## Gotchas

- The files are byte-for-byte reproducible, so the sha256 in the config stay valid; after changing a map, rerun `eval-maps` (the config is rewritten).
- `--only` writes a config with just those maps.
- A `sailor-plan` policy cannot be evaluated on these maps: it is synthesised for its own map.

## Tests

`tests/test_testmaps.py`: every map is well formed (square layout, base and checkpoints on water, no NaN at sea, waves below the damage limit, the scenario loads and resolves without moving anything, missions and windows fit in the map); titles differ; and each map's claim: the direct `two_gaps` route is calm and the northern route exists; the `maze` shortest route crosses 4 squall cells with 2 turns, the squall-free route is 1.3–2.5× longer, the squall hazard is ~1 event/h and the crossing loses the drone with 12–30 % probability; the storm band spans the width and is on and off at the stated times; the upwind checkpoint lies in the no-go cone and the wind shifts; a drone held north on the reef map runs aground; `build_all` writes a valid config.

## Related

[evaluation](evaluation.md) · [evaluation.config](evaluation.config.md) · [engine.environment](../engine/engine.environment.md)
