---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/session.py
---

# rhplan.base.session

Part of [rhplan](rhplan.md).

## Purpose

One map and one scenario of the receding-horizon planner, with everything planning on them needs. The pipeline, the CLI's `plan` and `pareto`, the benchmarks, the viewer's policy source and the tests build one `RHSession` instead of wiring the environment, the resolved scenario, the forecaster, the model store and the progress automaton by hand.

## Public API

### RHSession

`RHSession(env, sc, *, cache_dir=None, device="numpy", with_zero=False, keep=4, log=None)`. It holds:

- `env`: the weather the missions sail by default;
- `sc`: the `RHScenario` ([rhplan.base.config](rhplan.base.config.md));
- `rs`: `sc.resolve(env)`;
- `store`: a `ModelStore` over `make_forecaster(env.ds, sc.forecast)` ([rhplan.base.planner](rhplan.base.planner.md#modelstore)), which gets the keyword arguments;
- `prog`: `Progress.build(rs, sc, cell_km)` ([rhplan.base.synth › Mission automaton and terminal value](rhplan.base.synth.md#mission-automaton-and-terminal-value)).

| Method | Meaning |
|---|---|
| `s0` | the start state (k, d, c): `prog.start_k`, no damage, the base cell |
| `model(when, origin)` | the window MDP issued at `when` over the states reachable from cell `origin` (`store.get`) |
| `plan(when, s0, delta, values=False)` | the window plan from s0 on the model of the drone's cell s0[2]: `synthesize`, or with `method = "lp"` the LP of [rhplan.extensions.lp](rhplan.extensions.lp.md) with the shield. `values` keeps J over the executed steps (`plan.J_steps`, not with the LP). Sets `plan.cost` (`synth.plan_cost`): the model is fetched first, so `synth_s` times the solve alone |
| `safe_plan(when, s0, delta, reason)` | V_safe and π_safe only, an aborted plan (after an abort), with `pr_lost` from s0 and its `cost` |
| `expected_cells(when, plan)` | `[C]`: the highest probability over the window's steps that `plan` puts the drone in each MDP cell (`forward_eval(..., cells=True)`) |
| `first_window(when, delta=None)` | a `FirstWindow`: the plan from `s0` on a model with its λ0 = 0 part. That is the store's own model with `with_zero`, else one built for this and not cached. `delta` defaults to `sc.plan_delta` |
| `run_mission(controller, start_time, seed=0, *, env=None, decision_s=600, keep_track=False)` | an `RHMissionRunner` ([rhplan.base.runner](rhplan.base.runner.md)) run to the end on `env`: the session's weather by default (level c), or `forecast_truth` (level b) |
| `run_mission_mdp(start_time, seed=0)` | level (a): the receding-horizon loop with `RHPolicy`, each step drawn from the window MDP the plan was made on |
| `with_settings(**changes)` | this session with scenario fields replaced: a settings variant |

`FirstWindow`: `issue`, `model`, `prog`, `s0`, `delta`, `plan`, and the checks:

- `forward`: `forward_eval` gives `mission`, `lost` and `expected_steps`;
- `almost_sure`: `almost_sure_safe(model)`, bool `[H + 1, D, C]`;
- `region`: R_δ, `plan.V_safe >= 1 - delta`.

The first two are computed once, when first read.

## How it works

`with_settings` shares the model store (memory LRU and cache folder) when every changed field is outside the model (`RHScenario.NOT_MODEL`, [rhplan.base.config › Model fields](rhplan.base.config.md#model-fields)): `delta`, `budget`, `time_discount`, `true_damage`, and so on. Otherwise the variant gets its own store with the same options. Either way it resolves the scenario and builds `prog` again, because `progress_mode` and `terminal_weight` are outside the model but shape `Progress`. The pipeline's trade-off over δ is `with_settings(delta=..., synth_delta=None)`, and so it reuses the models of the main run.

Policies reach the session through `RHContext.session` ([rhplan.base.runner](rhplan.base.runner.md#rhcontext)): `RHPolicy` asks it for `plan`, `safe_plan` and `expected_cells`, and `BRUEPolicy` asks for `model` and `prog`. None of them touches the store.

## Gotchas

- The store keeps the scenario it was built with. A variant that shares it has a different `sc` (another δ, say), which is harmless because the store reads only model fields (checked by `test_only_model_fields_reach_the_window_mdp`).
- `first_window` without `with_zero` builds a model that is not cached: the pipeline (whose store has no λ0 = 0 part, to save memory) builds the first window twice. The CLI's `plan` and the benchmarks use `with_zero=True`, so their first window comes from the store.
- Pickled for the pipeline's spawned workers (`parallel.shared["session"]`); the store leaves its memory LRU behind.

## Tests

`test_session_variants_share_the_store_only_outside_the_model`, `test_mission_runner_sails_the_true_damage_model`, `test_controllers_and_levels_run`, `test_spawned_workers_give_the_serial_missions`, `test_cli_plan`. See [testing](../reference/testing.md).

## Related

[rhplan.base.runner](rhplan.base.runner.md) · [rhplan.base.planner](rhplan.base.planner.md) · [rhplan.pipeline](rhplan.pipeline.md) · [refactor plan](../guides/refactor-plan.md)
