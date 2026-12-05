---
tags: [codedoc, baselines]
source: src/planners/baselines/base.py
---

# baselines.base

Part of [baselines](baselines.md).

## Purpose

The parent of every policy, what a policy sees of its mission, and the registry of policy names.

## Public API

### Policy

| Member | Meaning |
|---|---|
| `name` | the name the command lines use (`waypoint`, `rh-policy`, ...) |
| `action` | what the policy does now, as text (the viewer and `eval-policy` show it) |
| `reset()` | forget the last mission (the runners call it before departure) |
| `start(ctx, sim, s) -> bool` | at departure; False refuses the mission (the first planner's policy) |
| `replan(ctx, s)` | a new forecast is in force (`ctx.issue`) |
| `act(ctx, sim, s)` | steer: at every MDP step boundary and every decision interval |
| `aborted` | the policy gave up the mission and only keeps the drone safe |
| `require()`, `available()` (class methods) | a third-party package or program is set up; `require` raises with the setup hint |
| `steer(sim, heading, action=None)` | sail on a compass heading (casts off when moored) |
| `hold(sim, action=None)` | heave to into the wind ([utils.navigation](../utils/utils.navigation.md)); moored in the harbour |
| `finished(ctx, sim, s) -> bool` | all checkpoints visited: hold and return True |

### State

`State(step, boundary, k, d, c, t_window=0, w=None)`: MDP steps since departure, at a step boundary, checkpoints visited, damage level, MDP cell (−1 outside), and for the planners that need them the steps since the last replan (`rhplan`) and the regional weather level (`planner`; None under `rhplan`).

### Context

`Context(*, rs, log=[], issue=None, base_repair=True, time_limit_h=240)` (keyword-only dataclass): the resolved scenario and the mission log; the planners extend it (`RHContext` in [rhplan.base.runner](../rhplan/rhplan.base.runner.md), `PlannerContext` in [planner.execute](../planner/planner.execute.md)).

| Member | Meaning |
|---|---|
| `n_cp`, `checkpoints_xy` | number of checkpoints, their positions (km) from `rs.scenario` |
| `base_xy(env)` | centre of the base cell |
| `forecast_env()` | the forecast issued at `issue` as an `Environment`; None in the base class (no forecasts) |
| `weather_at(sim, x, y)` | the weather a policy expects at (x, y) now: the forecast in force, or the simulated weather where there is none |

### Registry

`POLICIES` (name → class), `BASELINES` (baseline names in registration order), `register` (class decorator; `register(baseline=False)` for a planner's own policy), `make_policy(name, **kw)`.

## How it works

The planners' mission runners own the loop; a policy only decides. `weather_at` is why one `ThresholdPolicy` serves both planners: under `rhplan` it reads the day's forecast, under `planner` (no forecasts) the simulated weather.

## Gotchas

- `Context` is keyword-only; build it as `RHContext(rs=..., sc=..., planner=..., store=...)`.
- Registering a second class under a taken name raises `ValueError`.

## Tests

Through the policies: `test_controllers_and_levels_run`, `test_controllers_run_missions`. See [testing](../reference/testing.md).

## Related

[baselines](baselines.md) · [rhplan.base.policy](../rhplan/rhplan.base.policy.md)
