---
tags: [codedoc, planners-utils]
source: src/planners/utils/sparse.py
---

# planners.utils.sparse

Part of [planners.utils](planners.utils.md).

## Purpose

Store the sparse transition matrices of both planners' models in `.npz` files: `TransitionModel` ([planner.estimate](../planner/planner.estimate.md)) and `WindowModel` ([rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)).

## Public API

| Function | Does |
|---|---|
| `csr_arrays(prefix, m, values=True, dtype=None) -> dict` | the arrays `<prefix>_data`, `_indices`, `_indptr`, `_shape` of the CSR matrix `m`, for `np.savez_compressed(**arrays)`; `values=False` leaves out `_data` (a support pattern), `dtype` converts the values |
| `csr_from(z, prefix)` | the matrix back from an open `.npz`; without `_data` a bool matrix of ones |

## Gotchas

- The array names are the file format of `model.npz` and of the window-model cache (`T{w}`, `S{w}` in the first planner; `T{t}`, `Z{t}` in the receding-horizon one). Renaming them makes old files unreadable.

## Tests

The models' save/load round trips: `test_synthesis_meets_the_constraint_exactly` (`tests/test_planner.py`) and `test_window_model_save_load` (`tests/test_rhplan.py`). See [testing](../reference/testing.md).

## Related

[planner.estimate](../planner/planner.estimate.md) · [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)
