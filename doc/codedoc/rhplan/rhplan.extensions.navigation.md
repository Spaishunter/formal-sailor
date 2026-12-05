---
tags: [codedoc, rhplan]
source: src/planners/rhplan/extensions/navigation.py
---

# rhplan.extensions.navigation

Part of [rhplan](rhplan.md).

## Purpose

Naive navigation: the policy sets a **pointer** (the direction to make progress in), and a naive controller sails it, instead of the policy holding a compass heading for a whole step. A held heading stalls when the wind turns: once it falls into the no-go cone the drone has no speed and only drifts with the current until the next step (3 h by default). A controller turns the pointer into a heading every engine step from the wind where the drone is: close-hauled, tacking, at the best VMG angle, or following the pointer's line.

Switched on by the scenario key `naive_navigation` ([rhplan.base.config](rhplan.base.config.md)) or `sailor-rhplan plan|run|pareto ... --naive_navigation [CONTROLLER]` ([rhplan.cli](rhplan.cli.md)). Off (`""`) the planner is unchanged.

## Public API

### Controllers (parent class)

`Controllers(margin_deg=5.0)`: the parent class of the naive controllers. Array-agnostic: every method works on numpy arrays and on PyTorch tensors, so one class steers the numpy rollouts, the GPU rollouts and the executed drone.

| Member | Meaning |
|---|---|
| `name` | short name (`direct`, `tacking`, `vmg`, `line`); the class name works too |
| `start(t_s, x_km, y_km) -> state` | per-particle state at a step boundary (dict of arrays shaped like `t_s`; `{}` when stateless) |
| `steer(pointer, wind_from, t_s, x_km, y_km, state, vessel) -> (heading, state)` | compass degrees; `wind_from` where the wind comes from; the position in km (x east, y north); `vessel` the vessel **class** (`pointing_angle_deg`, polar) |
| `close_deg(vessel)` | `pointing_angle_deg + margin_deg`: the close-hauled angle |
| `settings()` | class name and parameters: part of the model cache key and of `WindowModel.meta["navigation"]` |

### Child classes (the naive policies)

| Class | `name` | Behaviour |
|---|---|---|
| `DirectController(margin_deg=5)` | `direct` | steer the pointer; inside the no-go cone, close-hauled on the tack nearer to it (dead upwind: wind on port). Stateless |
| `TackingController(tack_hours=2, margin_deg=5)` | `tacking` | the same, but beating towards a pointer in the cone it starts on the nearer tack and tacks every `tack_hours`; when a wind shift takes the pointer out of the cone it steers the pointer again, and the next beat starts fresh. The naive sailor of [baselines.course › NaivePolicy](../baselines/baselines.course.md#naivepolicy) on a pointer. **Default** of the flag |
| `VMGController(margin_deg=0)` | `vmg` | the heading with the best velocity made good along the pointer, `polar_ratio(TWA) · cos(heading − pointer)`, on the pointer's side of the wind: beats at the best VMG angle (55° for the Saildrone, not 45°) and broad-reaches (162°) instead of running dead downwind. Stateless |
| `LineController(corridor_km=2.5, gamma_inf_deg=45, margin_deg=5)` | `line` | line following: the control law of Jaulin & Le Bars (`baselines.routing.line_following_heading`, [baselines.routing › Line following](../baselines/baselines.routing.md#line-following)) on the line along the pointer through the drone's position at the step boundary. With e the signed distance from the line (+ left of it, looking along the pointer) and r = `corridor_km`: it steers `pointer + (2γ∞/π) · atan(e/r)`, back towards the line. If that heading (or, inside the corridor, the pointer) lies within the close-hauled angle of the wind, it beats close-hauled on tack q and **tacks only when it gets more than r off the line** (q = sign(e) once \|e\| > r, the tack that takes it back). The first beat starts on the tack nearer to the pointer. No timer: a beat zig-zags in a corridor 2r wide |

`NAVIGATION` (class name → class), `DEFAULT_NAVIGATION` (`"TackingController"`), `navigation_names()`, `make_navigation(name) -> Controllers | None` (class or short name, case ignored; `""` → None; unknown → `ValueError` listing the choices).

## How it works

- **Rollouts.** `build_window` passes `sc.navigation()` as `steer=` to `BatchSim.run` / `TorchBatchSim.run` ([engine.batch](../engine/engine.batch.md), [engine.batch_torch](../engine/engine.batch_torch.md)). The K heading actions become K pointers, and every rollout engine step (`est_dt_s`) the controller sets the heading from the sampled wind. Wait is unchanged. The hazard (beam seas) and the speed use the steered heading, so the window MDP predicts what the controller does.
- **Execution.** `MDPPolicy` ([rhplan.base.policy › MDPPolicy](rhplan.base.policy.md#mdppolicy)) at a step boundary takes the action's direction as the pointer, starts a fresh controller state (as every rollout starts one) and steers; between boundaries it steers again at every decision (`decision_s`, 600 s). `action` shows `pointer P deg -> heading H deg (name)`.
- **Model cache.** `ModelStore.settings()` adds `nav` (the controller's `settings()`) only when it is on, so caches of held-heading models keep their hash.
- **Level (a)** samples the window MDP, which already contains the controller; nothing changes there.

Effect, one rollout from the veering `synthetic_map` (wind from 23° → 39° over 4 h, pointer 60°, `tests/test_navigation.py`):

| | along the pointer | off the line at the end |
|---|---|---|
| held heading (in irons, only the 0.22 m/s current) | 3.2 km | 0.2 km |
| `TackingController` | 14.5 km | 6.4 km |
| `LineController` | 16.8 km | 0.6 km |
| `DirectController` | 20.6 km | 7.0 km |
| `VMGController` | 25.3 km | 18.7 km |

The others make their progress by drifting off to one side; the line follower stays within its corridor, so a step's rollouts spread less across cells (and towards coasts). One window on the demo map (`rh_synthetic.json`, issue 2025-10-03), J: held 0.9336, tacking 0.9413, direct 0.9426, line 0.9452, VMG 0.9482.

## Gotchas

- The controller state starts fresh at **every step boundary**, in the rollouts and in execution alike, so a `TackingController` restarts its timer and a `LineController` draws a new line through where the drone is every Δ (a line follower does not return to the previous step's line). With `tack_hours` ≥ Δ it never tacks within a step and holds the tack nearer to the pointer; the next step may choose the other tack. Keep `tack_hours` below Δ if beating should alternate within a step.
- Execution steers every `decision_s` (600 s), the rollouts every `est_dt_s` (300 s). The difference is part of the abstraction error measured at level (b).
- `VMGController`'s table is flat water below the speed cap (`max_speed_mps`): in strong wind, where the cap bites, it reaches wider than the true optimum.
- Stateless controllers (`direct`, `vmg`) pick the tack from the side of the wind the pointer is on. A wind that oscillates around a dead-upwind pointer makes them tack at each swing (tacks cost nothing in the physics).
- The baselines ignore `naive_navigation`; it is a property of the window MDP and of the `MDPPolicy` that executes it. The online planner `BRUEPolicy` ([rhplan.extensions.brue](rhplan.extensions.brue.md)) is an `MDPPolicy` over the same models, so it sails pointers too.
- `--naive_navigation` takes an optional value, so put it after the positional map (`run MAP --naive_navigation ...`), otherwise argparse reads the map path as the controller name.

## Tests

`tests/test_navigation.py`: no controller steers into the no-go cone or more than 90° off the pointer; direct, tacking and line (on its line) pass a sailable pointer through and close-haul an upwind one; the tacking timer and the fresh start off the wind; the line controller against `baselines.routing.line_following_heading` (300 random cases) and tacking only once past the corridor while beating dead upwind; the VMG table; names; steered rollouts keep sailing when the wind turns into the pointer while the held heading only drifts; `steer=None` is the held heading; torch against numpy per controller (CPU, exact); the scenario key (checked, round trip, cache key); a mission where the policy sails pointers; the CLI flag (named, default, refused). See [testing](../reference/testing.md).

## Related

[rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.abstraction](rhplan.base.abstraction.md) · [engine.batch](../engine/engine.batch.md) · [engine.vessel › Vessel](../engine/engine.vessel.md#vessel)
