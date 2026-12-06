---
tags: [codedoc, rhplan]
source: src/planners/rhplan/base/planner.py
---

# rhplan.base.planner

Part of [rhplan](rhplan.md).

## Purpose

The window MDPs by (issue time, drone cell), cached, and one window's synthesis.

## Public API

### ModelStore

`ModelStore(forecaster, rs, sc, cache_dir=None, with_zero=False, keep=4, log=None, device="numpy")`: `get(when, origin)` returns the window MDP for the forecast issued at `when` over the states reachable from cell `origin` ([rhplan.base.abstraction › Reachable states only](rhplan.base.abstraction.md#reachable-states-only)), coarse after the executed part with `coarsen` ([rhplan.extensions.coarse](rhplan.extensions.coarse.md)). It comes from memory (LRU of `keep`), from `cache_dir/<kind>_<hash>/<YYYYMMDDTHH>_c<cell>.npz`, or is built. The hash covers every setting the model depends on (`settings()`, including `late_step_hours` and `late_est_dt_s` when set, the `naive_navigation` controller's settings as `nav` when set, and `damage` when not empty; `true_damage` is not in the key, since the model does not use it), not δ, the budget, γ or θ; for synthetic and archived forecasts it includes the version of the synthetic draws (`planners.utils.forecast.SYNTHETIC_DRAWS`), so models built from older draws are rebuilt. `settings()` always holds `reachable: True`, the key of the former `reachable_only` setting, so caches of runs that had it on stay valid. `forecast(when)` returns the forecast dataset (window + one step).

`device` is passed to `build_window` ([engine.batch_torch](../engine/engine.batch_torch.md)); in a worker process (fork or spawn) the store builds with numpy, because a GPU context does not survive fork. Pickled for spawned workers, the store leaves its memory LRU behind (`__getstate__`); the worker reloads models from the disk cache.

`time_key(when)`: an issue time as a file-name key.

### RHPlanner

`RHPlanner(store, rs, sc, cell_km)`: `prog` ([rhplan.base.synth › Mission automaton and terminal value](rhplan.base.synth.md#mission-automaton-and-terminal-value)); `plan(when, s0, delta)` (`synthesize` or, with `method = "lp"`, [rhplan.extensions.lp](rhplan.extensions.lp.md) with the shield), on the model of the drone's cell s0[2]; `safe_plan(when, s0, delta, reason)` (V_safe and π_safe only, after an abort). `progress(s0)` is the progress the window optimises (`prog`, or with `progress_mode = "subgoal"` `prog.for_window` of s0); `with_progress(model, plan)` sets `plan.pr_progress` (Pr(the window's progress state or the next checkpoint by its end), [rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)) and `plan.pr_progress_exec` (the same by the next replan, `replan_steps`); `plan` and `safe_plan` return plans with both. `goal(s0, when)` is the progress state of a window from s0 issued at `when` (bool [C]), also stored as `plan.goal`. `window_dist(when)` gives the distances progress states are measured in: `prog.dist`, or with `subgoal_risk_km` > 0 the weather-aware ones of the forecast issued at `when` (cached per issue time; [rhplan.base.synth › Progress states](rhplan.base.synth.md#progress-states)). `progress(s0, when)` and `with_progress(model, plan, when)` take the issue time for it.

## Gotchas

- The models depend on the drone's cell, so they are built during the missions (in the worker processes, numpy only). To build them on the GPU, run with `--workers 1`.
- The disk cache is safe for concurrent writers: a model is saved to a temporary file per process (`<key>.<pid>.tmp.npz`) and renamed, so workers that build the same model at the same time (e.g. `eval-policy --workers N`) do not trip over each other. On Windows the rename fails (PermissionError) when another worker saved the same model and has the file open; the store then drops its temporary file and keeps its own copy in memory.
- Missions share a model only when they replan at the same time in the same cell; mission start times must lie on the replanning lattice of the other missions (`start_every_h` a multiple of `replan_hours`) for that.

## Tests

`test_subgoal_mode_plans_and_reports_progress`, `test_weather_aware_progress_state_counts_storms_as_detours`, `test_store_keys_reachable_models_by_cell`, `test_coarse_settings_are_checked_and_key_the_store`, `test_window_model_save_load`, `test_damage_overrides_change_the_model_and_its_cache_key`, `test_store_keeps_its_model_when_another_process_saved_it`. See [testing](../reference/testing.md).

## Related

[rhplan.base.abstraction](rhplan.base.abstraction.md) · [rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.runner](rhplan.base.runner.md)
