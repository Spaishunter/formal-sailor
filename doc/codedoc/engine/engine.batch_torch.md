---
tags: [codedoc, engine]
source: src/simulator/engine/batch_torch.py
---

# engine.batch_torch

Part of [engine](engine.md); used by [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md).

## Purpose

GPU rollouts. `TorchBatchSim` is a PyTorch copy of [engine.batch](engine.batch.md)'s `run(roll_damage=False)` (motion with the hazard integrated along each path, visited-cell bits, the edge margin), with all particles on the device at once. It runs on CUDA, Intel XPU (Arc and Core Ultra graphics, with PyTorch's XPU build), Apple MPS or the CPU.

## Public API

| Name | Meaning |
|---|---|
| `TorchBatchSim(env, vessel, water, base_cell=None, dt_s=60, device="auto", dtype=None)` | same constructor as `BatchSim` plus the device; dtype float64 where the device supports it (`supports_float64`), else float32 (MPS, Intel Arc integrated graphics) |
| `run(t0_s, x0_km, y0_km, heading_deg, damage0, duration_s, rng=None, speed0=None, roll_damage=False, cell_bits=None, edge_margin_km=0, land_margin_km=0, margin_exempt=None, steer=None)` | same arguments and `BatchResult` as `BatchSim.run`; `roll_damage=True` raises `NotImplementedError`. `steer` gets tensors of all particles, stopped ones included (their headings are ignored) |
| `available()`, `resolve_device("auto")`, `default_device()` | re-exported from [utils.device](../utils/utils.device.md) |

PyTorch is optional: `pip install -e ".[gpu]"`.

## How it works

The rules are those of [engine.batch › How it works](engine.batch.md#how-it-works), step by step. Stopped particles stay in the arrays and are frozen with `where(alive, ...)` instead of being dropped. The 12 environment fields are stacked into one [12, T · ny · nx] tensor, so one gather per step samples all of them.

## Gotchas

- This is the **third copy of the engine physics** ([engine.simulation](engine.simulation.md), [engine.batch](engine.batch.md), here). Change one, change all; `test_torch_batch_matches_numpy` must keep passing.
- Update frozen particles with `where`, never by multiplying with `alive`: a particle stopped on land has NaN marine data, and NaN · 0 is NaN.
- Metal has no float64, and Intel Arc / Core Ultra integrated graphics have no fp64 hardware, so those devices run in float32 ([utils.device](../utils/utils.device.md) `supports_float64`). In float32, positions and hazards agree with numpy to about 1e-5 relative; a start point exactly on a cell boundary can land in the neighbouring cell, so a window MDP row can differ by one rollout (1 / `samples_side`², e.g. 0.11). Loss probabilities agreed to 7e-11 on the demo window. With `device="cpu"` (float64) the result is identical to numpy.
- A GPU context does not survive into a worker process (fork or spawn): [rhplan.base.planner › ModelStore](../rhplan/rhplan.base.planner.md#modelstore) builds with numpy in a worker, and [rhplan.pipeline](../rhplan/rhplan.pipeline.md) builds GPU models in the main process ([utils.parallel](../utils/utils.parallel.md)).

## Speed

3-day window on the 20 × 20 demo map, 9 start points per cell, 2.8 M rollouts of 36 steps (M1 Pro): numpy 16.9 s, PyTorch CPU 13.6 s, **MPS 2.6 s** (6.6 ×).

## Tests

`test_torch_batch_matches_numpy[cpu]` (identical to numpy), `[cuda]`, `[xpu]`, `[mps]` (each skipped without that GPU), and `test_device_selection_and_precision` in `tests/test_rhplan.py`; `test_torch_steer_matches_numpy` (each navigation controller, CPU) in `tests/test_navigation.py`. See [testing](../reference/testing.md).

## Related

[engine.batch](engine.batch.md) · [rhplan.base.abstraction](../rhplan/rhplan.base.abstraction.md)
