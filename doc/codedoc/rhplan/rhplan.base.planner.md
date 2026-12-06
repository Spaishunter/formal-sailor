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

`ModelStore(forecaster, rs, sc, cache_dir=None, with_zero=False, keep=4, log=None, device="numpy")`: `get(when, origin)` returns the window MDP for the forecast issued at `when` over the states reachable from cell `origin` ([rhplan.base.abstraction › Reachable states only](rhplan.base.abstraction.md#reachable-states-only)), coarse after the executed part with `coarsen` ([rhplan.extensions.coarse](rhplan.extensions.coarse.md)). It comes from memory (LRU of `keep`), from `cache_dir/<kind>_<hash>/<YYYYMMDDTHH>_c<cell>.npz`, or is built. The hash is over `settings()`, which holds:

- the scenario's model fields (`scenario`: `RHScenario.model_key()`, every field but `NOT_MODEL`, [rhplan.base.config › Model fields](rhplan.base.config.md#model-fields)), so δ, the budget, γ, θ and `true_damage` are not in it;
- the forecaster's kind;
- the resolved base and checkpoint cells;
- the map's grid, first time and title;
- `with_zero`;
- the `naive_navigation` controller's parameters (`nav`, when set);
- for synthetic and archived forecasts, the version of the synthetic draws (`planners.utils.forecast.SYNTHETIC_DRAWS`), so models built from older draws are rebuilt.

Until 2026-12-05 the key was a hand-written list of settings. That function is kept verbatim as `_legacy_settings()`. When a store's folder does not exist yet, it renames the folder of its legacy key, if there is one, to its own (`_adopt_legacy_cache`, logged), so models cached before keep being used. Remove both once those caches are migrated or deleted.

`forecast(when)` returns the forecast dataset (window + one step).

`device` is passed to `build_window` ([engine.batch_torch](../engine/engine.batch_torch.md)); in a worker process (fork or spawn) the store builds with numpy, because a GPU context does not survive fork. Pickled for spawned workers, the store leaves its memory LRU behind (`__getstate__`); the worker reloads models from the disk cache.

`time_key(when)`: an issue time as a file-name key.

## Gotchas

- The models depend on the drone's cell, so they are built during the missions (in the worker processes, numpy only). To build them on the GPU, run with `--workers 1`.
- The disk cache is safe for concurrent writers: a model is saved to a temporary file per process (`<key>.<pid>.tmp.npz`) and renamed, so workers that build the same model at the same time (e.g. `eval-policy --workers N`) do not trip over each other. On Windows the rename fails (PermissionError) when another worker saved the same model and has the file open; the store then drops its temporary file and keeps its own copy in memory.
- Missions share a model only when they replan at the same time in the same cell; mission start times must lie on the replanning lattice of the other missions (`start_every_h` a multiple of `replan_hours`) for that.

## Tests

`test_store_keys_reachable_models_by_cell`, `test_coarse_settings_are_checked_and_key_the_store`, `test_window_model_save_load`, `test_damage_overrides_change_the_model_and_its_cache_key`, `test_model_cache_key_covers_every_field_but_the_declared_ones`, `test_store_keeps_its_model_when_another_process_saved_it`, `test_store_adopts_the_cache_folder_of_its_legacy_key`. See [testing](../reference/testing.md).

## Related

[rhplan.base.abstraction](rhplan.base.abstraction.md) · [rhplan.base.policy](rhplan.base.policy.md) · [rhplan.base.runner](rhplan.base.runner.md)
