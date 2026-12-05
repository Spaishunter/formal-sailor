---
tags: [codedoc, engine]
source: src/simulator/engine/batch.py
---

# engine.batch

Part of [engine](engine.md); used by both planners ([planner.estimate](../planner/planner.estimate.md), [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md), [baselines.routing](../baselines/baselines.routing.md)). It lives in the simulator, next to the physics it copies.

## Purpose

A vectorised copy of the engine's physics. Estimating P_CD needs millions of runs of one MDP step; the one-vessel [engine.simulation](engine.simulation.md) (about 33 µs per step) would take days, `BatchSim` takes minutes.

## Public API

`BatchSim(env, vessel_cls, water, base_cell=None, dt_s=60)`

`run(t0_s, x0_km, y0_km, heading_deg, damage0, duration_s, rng, speed0=None, roll_damage=True, cell_bits=None, edge_margin_km=0.0, land_margin_km=0.0, margin_exempt=None) -> BatchResult` runs N particles. `heading_deg` NaN means **wait**: point into the wind, moored in the base cell. `speed0=None` starts each particle at its target speed (already under way).

- `roll_damage=False`: no damage rolls (damage stays at `damage0`, `rng` may be None); instead `hazard_int` is the hazard rate integrated along each path outside the base cell (the Poisson mean of the number of damage events) and `weather_hazard_int` its weather part (without `damage_base_per_h`). Used by [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md).
- `cell_bits` (int [y, x]): OR-ed over the start cell and every cell a particle is in after each step (`bits`), e.g. which checkpoints a path passed.
- `edge_margin_km` > 0: a particle that comes this close to the map edge is `OUT_OF_BOUNDS` (a conservative geofence for abstractions; the engine itself uses 0).
- `steer` (an object with `start(t_s, x_km, y_km) -> state` and `steer(pointer, wind_from, t_s, x_km, y_km, state, vessel) -> (heading, state)`, e.g. a [rhplan.extensions.navigation](../rhplan/rhplan.extensions.navigation.md) controller): `heading_deg` becomes a pointer, turned into the heading every step from the wind at the particle; its state follows the active particles. Duck-typed, so the simulator imports no planner. None (default): the heading is held, bit for bit as before.
- `land_margin_km` > 0: a particle that comes this close to a cell that is not water is `GROUNDED`, except inside the `margin_exempt` cells (bool [y, x]). The distance is looked up in `near_land_raster(water, cell_km, margin_km, exempt)`, a raster of `NEAR_LAND_SUB` = 8 sub-cells per cell side. `TorchBatchSim` uses the same raster.

A GPU copy of the `roll_damage=False` path is [engine.batch_torch](engine.batch_torch.md).

`BatchResult`: `x_km, y_km, iy, ix, damage, status, events, hazard_seen` and `lost`; `hazard_int`, `weather_hazard_int`, `bits` (None unless requested). Status: `ALIVE`, `DESTROYED`, `OUT_OF_BOUNDS`, `GROUNDED` (a cell outside `water`).

## How it works

Same rules as [engine.simulation › How it works](engine.simulation.md#how-it-works): nearest cell in space and linear in time, directions from components, speed polar with no-go cone, wave and swell drag, damage factor, first-order speed lag, one Bernoulli damage roll per step with `hazard_rate` (including the beam-sea factor), no damage and repair in the base cell, moored when waiting in the base cell or after sailing into it (harbour). Particles that stop are dropped from the active set.

## Gotchas

- [engine.batch_torch](engine.batch_torch.md) copies this physics again for the GPU: a change here needs the same change there (`test_torch_batch_matches_numpy`).
- Only class attributes of the vessel are read. A vessel that overrides `polar_speed`, `wave_factor` or `hazard_rate` needs the same change here, otherwise the MDP and the simulator disagree.
- The heading is held exactly (an autopilot already on course); the engine's turn rate is ignored. A full turn takes 90 s, negligible against Δ.
- `hazard_seen` marks paths where a weather hazard was positive; [planner.estimate](../planner/planner.estimate.md) uses it for the supports of the almost-sure analysis.

## Tests

`test_batch_matches_simulation` (identical positions to `Simulation` over 50 steps), `test_batch_wait_drifts_with_current`, `test_batch_damage_and_loss_in_a_storm`; `test_batch_integrates_the_hazard_and_records_cells` in `tests/test_rhplan.py`. See [testing](../reference/testing.md).

## Related

[engine.vessel](engine.vessel.md) · [planner.estimate](../planner/planner.estimate.md)
