---
tags: [codedoc, planner]
source: src/simulator/planner/batch.py
---

# planner.batch

Part of [[planner]].

## Purpose

A vectorised copy of the engine's physics. Estimating P_CD needs millions of runs of one MDP step; the one-vessel [[engine.simulation]] (about 33 µs per step) would take days, `BatchSim` takes minutes.

## Public API

`BatchSim(env, vessel_cls, water, base_cell=None, dt_s=60)`

`run(t0_s, x0_km, y0_km, heading_deg, damage0, duration_s, rng, speed0=None) -> BatchResult` runs N particles. `heading_deg` NaN means **wait**: point into the wind, moored in the base cell. `speed0=None` starts each particle at its target speed (already under way).

`BatchResult`: `x_km, y_km, iy, ix, damage, status, events, hazard_seen` and `lost`. Status: `ALIVE`, `DESTROYED`, `OUT_OF_BOUNDS`, `GROUNDED` (a cell outside `water`).

## How it works

Same rules as [[engine.simulation#How it works]]: nearest cell in space and linear in time, directions from components, speed polar with no-go cone, wave and swell drag, damage factor, first-order speed lag, one Bernoulli damage roll per step with `hazard_rate` (including the beam-sea factor), no damage and repair in the base cell, moored when waiting in the base cell or after sailing into it (harbour). Particles that stop are dropped from the active set.

## Gotchas

- Only class attributes of the vessel are read. A vessel that overrides `polar_speed`, `wave_factor` or `hazard_rate` needs the same change here, otherwise the MDP and the simulator disagree.
- The heading is held exactly (an autopilot already on course); the engine's turn rate is ignored. A full turn takes 90 s, negligible against Δ.
- `hazard_seen` marks paths where a weather hazard was positive; [[planner.estimate]] uses it for the supports of the almost-sure analysis.

## Tests

`test_batch_matches_simulation` (identical positions to `Simulation` over 50 steps), `test_batch_wait_drifts_with_current`, `test_batch_damage_and_loss_in_a_storm`. See [[testing]].

## Related

[[engine.vessel]] · [[planner.estimate]]
