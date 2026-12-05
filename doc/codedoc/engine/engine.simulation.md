---
tags: [codedoc, engine]
source: src/simulator/engine/simulation.py
---

# engine.simulation

Part of [engine](engine.md).

## Purpose

The time-stepping loop: one vessel on one map, fixed step `dt_s`, seeded random damage.

## Public API

### Simulation

`Simulation(env, vessel, start_xy=(0, 0), start_time=None, dt_s=60, seed=None, base_cell=None)`

- `base_cell`: optional `(iy, ix)` of a safe harbour; raises `ValueError` if it is off the map or on land. See [engine.simulation › Base cell](engine.simulation.md#base-cell).

- `start_xy`: km from the map centre. Raises `ValueError` if it is outside the map or on land.
- `start_time`: anything `np.datetime64` accepts (ISO string), default the first time step. Raises `ValueError` outside the map's time range.
- `seed`: for the damage rolls; the same seed and inputs give the same run.

| Member | Meaning |
|---|---|
| `step() -> VesselOutput or None` | one step; None once the simulation has stopped |
| `run(n_steps) -> int` | up to `n_steps` steps; returns how many ran |
| `sample()` | `EnvSample` at the current position and time ([engine.environment › EnvSample](engine.environment.md#envsample)) |
| `t_s`, `time`, `x_km`, `y_km` | current state (seconds since the map's first step, `datetime64`, km) |
| `sog_mps`, `cog_deg` | speed and course over ground of the last step |
| `status`, `running` | a `Status` |
| `track` | list of `TrackPoint(t_s, x_km, y_km, heading_deg, speed_mps, sog_mps, cog_deg, damage, twa_deg)`, starting with the initial state; `twa_deg` is the signed true wind angle (`Vessel.true_wind_angle`, + starboard) of the step that ended at the point, from the sample the step used; NaN for the first point and for steps held moored in the base. Only recorded, not used by the physics, so `BatchSim` has no copy |
| `events` | list of `(t_s, message)`: damage events, repairs, mooring and the reason for stopping |
| `cell`, `in_base` | current `(iy, ix)`; inside the base cell |
| `moored`, `harbour` | hold position in the base cell; moor automatically on entering it (default True) |
| `dock()` | stop with `HOME`; `ValueError` outside the base cell |

### Status

`RUNNING`, `GROUNDED` (entered a `land_mask` cell), `OUT_OF_BOUNDS`, `LOST` (damage reached 1), `END_OF_DATA` (reached the last time step), `NO_DATA` (NaN marine data at the vessel's cell), `HOME` (docked at the base).

`LOST_STATUSES` (a frozenset: `LOST`, `OUT_OF_BOUNDS`, `GROUNDED`, `NO_DATA`) are the statuses that end a mission with the drone lost; both planners' mission runners read it ([planners.utils.mission](../planners-utils/planners.utils.mission.md)).

### Base cell

The base is a safe harbour, as in the proposal: no damage rolls inside it, a damaged vessel inside it is repaired (damage 0, logged), and `moored = True` keeps the vessel in place (no speed, no drift). With `harbour = True` a vessel that **sails into** the base cell moors by itself; a controller departs by setting `moored = False`. Without the harbour rule a fixed heading would overshoot a 5 km cell and the planner could never count on reaching the base ([planner › Decisions that go beyond the proposal](../planner/planner.md#decisions-that-go-beyond-the-proposal)).

## How it works

Each `step()`:

1. Sample the environment at the current cell and time. If marine data is NaN, stop with `NO_DATA` (never fill silently, [conventions › Missing data](../reference/conventions.md#missing-data)).
2. `vessel.step(sample, dt)` returns heading and speed through the water ([engine.vessel › VesselOutput](engine.vessel.md#vesseloutput)).
3. In the base cell: repair. Elsewhere roll `rng.random() < vessel.damage_probability(sample, dt)`; on a hit call `vessel.apply_damage()` and log an event.
4. Velocity over ground = `speed·(sin h, cos h) + (current_u, current_v)`; move by explicit Euler.
5. Moor if the step entered the base cell (harbour). Record a `TrackPoint`, then stop if the vessel is disabled, off the map, on land, or at the end of the data (in that order).

## Gotchas

- `x`/`y` are treated as east/north (see [engine.environment › Gotchas](engine.environment.md#gotchas)).
- The land check is done on the end point of each step only. At 60 s and ≤ 4 m/s the vessel moves at most 240 m per step, far less than a cell, so it cannot jump over a land cell. Keep `dt_s × max speed` well below `cell_km`.

## Tests

`tests/test_engine.py`: start on land or off the map raises; pure current drift; a beam reach converges to the polar speed with no sideways drift; the track records the true wind angle (`test_track_records_the_true_wind_angle`); grounding; leaving the map; end of data after the expected number of steps; a storm destroys the vessel, reproducibly with a seed. See [testing](../reference/testing.md).

## Related

[engine.vessel](engine.vessel.md) · [engine.environment](engine.environment.md) · [viewer.app](../viewer/viewer.app.md)
