---
tags: [codedoc, planner]
source: src/planners/planner/weather.py
---

# planner.weather

Part of [planner](planner.md).

## Purpose

The regional weather state of the MDP and its Markov chain P_W, and the chain-sampled weather used in evaluation level (b).

## Public API

| Name | Meaning |
|---|---|
| `LEVELS` | `("calm", "building", "storm")` |
| `WeatherSpace(sectors=1)` | `n = 3 · sectors` states, `w = level · sectors + sector`; `level(w)`, `name(w)` |
| `regional_levels(env, water, thresholds)` | level per hour from the max over water cells of gusts and wave height |
| `regional_sectors(env, water, sectors)` | sector of the map-mean wind direction (where it comes **from**), sector 0 centred on north |
| `weather_states(env, water, thresholds, space)` | the state per hour |
| `period_mask(env.times, (start, end))` | moved to [utils.timeutil](../utils/utils.timeutil.md) |
| `fit_chain(states, mask, lag_h, space)` | `WeatherChain(P, counts, lag_h, occupancy, space)`; `sample_path(w0, n, rng)` |
| `block_starts(states, mask, length_h, n)` | per state, hours whose next `length_h` hours are all in the mask |
| `chain_weather(ds, states, mask, chain, w0, n_steps, rng)` | a map of n steps whose state sequence follows the chain, made of copied training blocks; returns `(dataset, path)` |

## How it works

- Level: storm if max gust ≥ `storm_gust_mps` or max Hs ≥ `storm_wave_m`, else building with the lower thresholds, else calm. The storm thresholds equal the Saildrone's damage limits.
- Wind sector: from the mean of the "from" vector components (never averages angles, [conventions › Directions](../reference/conventions.md#directions)).
- P_W counts h → h + Δ for hour pairs inside the training mask. A state with no observed transitions takes the pooled row of its level (other sectors); a level never seen keeps P[w, w] = 1.

## Gotchas

- The chain is Markov in the weather state only. With three levels it forgets the wind direction, and block resampling in `chain_weather` breaks the persistence of real weather. That is why evaluation level (c) can be much harsher than (b); `wind_sectors = 4` keeps part of it.
- Blocks are joined without smoothing, so conditions can jump at step boundaries in level (b).

## Tests

`test_fit_chain_counts_and_pooling`, `test_sectors_follow_the_wind`, `test_chain_weather_follows_the_path`. See [testing](../reference/testing.md).

## Related

[planner.estimate](planner.estimate.md) · [planner.evaluate](planner.evaluate.md)
