"""Compute device for the optional PyTorch rollouts (``pip install -e ".[gpu]"``).

GPU backends: CUDA (NVIDIA), XPU (Intel Arc and Core Ultra graphics; needs the
XPU build of PyTorch) and MPS (Apple silicon).
"""

from __future__ import annotations


def available() -> bool:
    """Whether PyTorch can be imported. An installed PyTorch that fails to load
    (e.g. an OSError from a DLL that Windows blocks) counts as not available,
    so callers fall back to numpy instead of crashing."""
    try:
        import torch  # noqa: F401
        return True
    except Exception:
        return False


def _xpu_available(torch) -> bool:
    xpu = getattr(torch, "xpu", None)
    try:
        return xpu is not None and bool(xpu.is_available())
    except Exception:                       # broken driver or runtime: treat as absent
        return False


def _mps_available(torch) -> bool:
    mps = getattr(torch.backends, "mps", None)
    return mps is not None and bool(mps.is_available())


def resolve_device(device: str = "auto") -> str:
    """'auto' -> 'cuda' if available, else 'xpu', else 'mps', else 'cpu'.
    Any other value is returned unchanged."""
    import torch
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "cuda"
    if _xpu_available(torch):
        return "xpu"
    if _mps_available(torch):
        return "mps"
    return "cpu"


def supports_float64(device) -> bool:
    """Whether the PyTorch ``device`` computes in float64 natively.

    False on Apple MPS (Metal has no float64) and on Intel GPUs without fp64
    hardware (Arc and Core Ultra integrated graphics); the GPU rollouts then
    run in float32. True on the CPU and CUDA."""
    import torch
    dev = torch.device(device)
    if dev.type == "mps":
        return False
    if dev.type == "xpu":
        try:
            has = getattr(torch.xpu.get_device_properties(dev), "has_fp64", None)
        except Exception:
            return False
        if has is not None:
            return bool(has)
        try:                                # older builds without the property: probe
            x = torch.ones(2, dtype=torch.float64, device=dev)
            return bool((x * 2).sum().item() == 4.0)
        except Exception:
            return False
    return True


def default_device() -> str:
    """'auto' when PyTorch is installed and a GPU (CUDA, XPU or MPS) is present, else 'numpy';
    always 'numpy' in a worker process: N workers (``eval-policy --workers N``) would all
    allocate on the one GPU and run out of its memory."""
    import multiprocessing
    if multiprocessing.parent_process() is not None or not available():
        return "numpy"
    return "auto" if resolve_device("auto") != "cpu" else "numpy"
