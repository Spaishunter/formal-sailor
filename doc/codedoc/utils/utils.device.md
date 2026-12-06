---
tags: [codedoc, utils]
source: src/simulator/utils/device.py
---

# utils.device

Part of [utils](utils.md).

## Purpose

Pick the compute device for the optional PyTorch rollouts ([engine.batch_torch](../engine/engine.batch_torch.md); `pip install -e ".[gpu]"`).

## Public API

| Function | Returns |
|---|---|
| `available()` | whether PyTorch can be imported; an installed PyTorch that fails to load (e.g. Windows blocks one of its DLLs) counts as unavailable, so callers fall back to numpy |
| `resolve_device("auto")` | `cuda` if available, else `xpu` (Intel GPU), else `mps`, else `cpu`; any other value is returned unchanged |
| `supports_float64(device)` | whether the device computes in float64 natively: `True` on `cpu` and `cuda`, `False` on `mps` (Metal has none), and on `xpu` the device's `has_fp64` (`False` on Arc / Core Ultra integrated graphics). [engine.batch_torch](../engine/engine.batch_torch.md) uses float32 where it is `False` |
| `default_device()` | `auto` when PyTorch and a GPU are present, else `numpy` (what the CLIs and the viewer's runners use without `--device`). It does not look at the process: a caller that starts workers chooses their device itself (`eval-policy --workers N` passes `RunOptions.device = "numpy"`, [viewer.policies](../viewer/viewer.policies.md)) |

## How it works

Moved out of `batch_torch` so the CLIs and the viewer's policy mode can choose a device without importing the GPU code. `engine.batch_torch` re-exports the functions. Only `resolve_device` and `supports_float64` import torch, and only when called.

Intel GPUs need PyTorch's XPU build instead of the default wheel that `.[gpu]` installs: `pip install torch --index-url https://download.pytorch.org/whl/xpu`. A broken XPU runtime is treated as no XPU, so `auto` falls back to the next device.

## Tests

`tests/test_rhplan.py`: `test_device_selection_and_precision`, and torch vs numpy per device (skipped without PyTorch or without that GPU).

## Related

[engine.batch_torch](../engine/engine.batch_torch.md), [rhplan.cli](../rhplan/rhplan.cli.md).
