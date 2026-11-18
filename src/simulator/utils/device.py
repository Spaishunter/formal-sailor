"""Compute device for the optional PyTorch rollouts (``pip install -e ".[gpu]"``)."""

from __future__ import annotations


def available() -> bool:
    """Whether PyTorch can be imported."""
    try:
        import torch  # noqa: F401
        return True
    except ImportError:
        return False


def resolve_device(device: str = "auto") -> str:
    """'auto' -> 'cuda' if available, else 'mps', else 'cpu'."""
    import torch
    if device != "auto":
        return device
    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
        return "mps"
    return "cpu"


def default_device() -> str:
    """'auto' when PyTorch is installed and a GPU (CUDA or MPS) is present, else 'numpy'."""
    if not available():
        return "numpy"
    return "auto" if resolve_device("auto") != "cpu" else "numpy"
