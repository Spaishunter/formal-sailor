---
tags: [codedoc, planner, rhplan]
source: src/simulator/planner/batch_torch.py
---

# planner.batch_torch

Part of [[planner]]; used by [[rhplan.abstraction]].

## Purpose

GPU rollouts. `TorchBatchSim` is a PyTorch copy of [[planner.batch]]'s `run(roll_damage=False)` (motion with the hazard integrated along each path, visited-cell bits, the edge margin), with all particles on the device at once. It runs on Apple MPS, CUDA or the CPU.

## Public API

| Name | Meaning |
|---|---|
| `TorchBatchSim(env, vessel, water, base_cell=None, dt_s=60, device="auto", dtype=None)` | same constructor as `BatchSim` plus the device; dtype float32 on MPS, float64 elsewhere |
| `run(t0_s, x0_km, y0_km, heading_deg, damage0, duration_s, rng=None, speed0=None, roll_damage=False, cell_bits=None, edge_margin_km=0, land_margin_km=0, margin_exempt=None)` | same arguments and `BatchResult` as `BatchSim.run`; `roll_damage=True` raises `NotImplementedError` |
| `available()` | PyTorch can be imported |
| `resolve_device("auto")` | CUDA, else MPS, else CPU |
| `default_device()` | `auto` if PyTorch and a GPU are present, else `numpy` (what the CLIs use without `--device`) |

PyTorch is optional: `pip install -e ".[gpu]"`.

## How it works

The rules are those of [[planner.batch#How it works]], step by step. Stopped particles stay in the arrays and are frozen with `where(alive, ...)` instead of being dropped. The 12 environment fields are stacked into one [12, T · ny · nx] tensor, so one gather per step samples all of them.

## Gotchas

- This is the **third copy of the engine physics** ([[engine.simulation]], [[planner.batch]], here). Change one, change all; `test_torch_batch_matches_numpy` must keep passing.
- Update frozen particles with `where`, never by multiplying with `alive`: a particle stopped on land has NaN marine data, and NaN · 0 is NaN.
- Metal has no float64. On MPS, positions and hazards agree with numpy to about 1e-5 relative; a start point exactly on a cell boundary can land in the neighbouring cell, so a window MDP row can differ by one rollout (1 / `samples_side`², e.g. 0.11). Loss probabilities agreed to 7e-11 on the demo window. With `device="cpu"` (float64) the result is identical to numpy.
- A GPU context does not survive `fork`: [[rhplan.runner#ModelStore]] builds with numpy in a forked worker, and [[rhplan.pipeline]] builds GPU models in the main process.

## Speed

3-day window on the 20 × 20 demo map, 9 start points per cell, 2.8 M rollouts of 36 steps (M1 Pro): numpy 16.9 s, PyTorch CPU 13.6 s, **MPS 2.6 s** (6.6 ×).

## Tests

`test_torch_batch_matches_numpy[cpu]` (identical to numpy), `[mps]` (skipped without an Apple GPU) in `tests/test_rhplan.py`. See [[testing]].

## Related

[[planner.batch]] · [[rhplan.abstraction]]
