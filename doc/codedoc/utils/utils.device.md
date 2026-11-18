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
| `available()` | whether PyTorch can be imported |
| `resolve_device("auto")` | `cuda` if available, else `mps`, else `cpu`; any other value is returned unchanged |
| `default_device()` | `auto` when PyTorch and a GPU are present, else `numpy` (what the CLIs use without `--device`) |

## How it works

Moved out of `batch_torch` so the CLIs and the viewer's policy mode can choose a device without importing the GPU code. `engine.batch_torch` re-exports the three functions. Only `resolve_device` imports torch, and only when called.

## Tests

`tests/test_rhplan.py` (torch vs numpy, skipped without PyTorch).

## Related

[engine.batch_torch](../engine/engine.batch_torch.md), [rhplan.cli](../rhplan/rhplan.cli.md).
