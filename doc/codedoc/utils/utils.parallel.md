---
tags: [codedoc, utils]
source: src/simulator/utils/parallel.py
---

# utils.parallel

Part of [utils](utils.md).

## Purpose

Run missions or model builds in worker processes on every platform. The planners' evaluations use it, [planner.evaluate](../planner/planner.evaluate.md) (`sailor-plan run --workers N`) and [rhplan.pipeline](../rhplan/rhplan.pipeline.md) (`sailor-rhplan run --workers N`), and so does [evaluation.rollouts](../evaluation/evaluation.rollouts.md) (`eval-policy --workers N`).

## Public API

| Name | Meaning |
|---|---|
| `shared` | module dict with the setup the workers read (environment, scenario, models, ...) |
| `pool(workers, method=None)` | a `multiprocessing` pool whose workers see `shared`; `method="spawn"` forces spawn |
| `pmap(fn, items, workers=1, log=None, what="tasks", every=None)` | `[fn(x) for x in items]`, in `workers` processes if `workers > 1` (completion order then); logs `what: j/n` every `every` results (default ten times in all) |

`fn` must be a module-level function (spawn pickles it by name).

## How it works

The setup is not pickled with every task: the caller puts it into `shared` before `pmap`, and `fn` reads it from there.

- **fork** (Linux, macOS): the workers inherit `shared` from the parent.
- **spawn** (Windows has no fork): `shared` is pickled **once per worker** and installed by the pool initializer `_init_worker`. Each worker then imports the package fresh.

`pool` uses fork when `multiprocessing.get_all_start_methods()` lists it, otherwise spawn. `method="spawn"` forces spawn where the parent's threads would not survive fork: `eval-policy` uses it because polars has started its thread pool in the parent, and forked workers deadlock.

## Gotchas

- **Large caches.** Under spawn everything in `shared` is pickled for every worker. Objects with big in-memory caches leave them out of the pickle: `rhplan.base.runner.ModelStore.__getstate__` drops its model LRU, and the worker reloads models from the disk cache ([rhplan.base.planner › ModelStore](../rhplan/rhplan.base.planner.md#modelstore)).
- **GPU.** A GPU context does not survive into a worker process. The planners build GPU models in the main process and use numpy in workers ([engine.batch_torch › Gotchas](../engine/engine.batch_torch.md#gotchas)).
- **Memory.** Each spawned worker holds its own copy of the setup: about 0.9 GB per worker on the 60 × 60 Melissa map. Pick `--workers` to fit the RAM.
- `shared` is one dict for the whole process. A pipeline that runs a second evaluation (the δ trade-off) updates it before the next `pmap`, which makes a new pool.

## Tests

`tests/test_utils.py::test_pmap_shares_state_with_the_workers` (fork and spawn, where available); `tests/test_rhplan.py::test_spawned_workers_give_the_serial_missions` (spawned missions equal the serial ones). See [testing](../reference/testing.md).

## Related

[rhplan.pipeline](../rhplan/rhplan.pipeline.md) · [planner.evaluate](../planner/planner.evaluate.md)
