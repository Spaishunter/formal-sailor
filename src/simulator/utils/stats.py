"""Confidence intervals for the evaluation metrics."""

from __future__ import annotations

import numpy as np


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials (95 % for z = 1.96)."""
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def week_bootstrap(values: np.ndarray, weeks: np.ndarray, n_boot: int = 2000,
                   seed: int = 0) -> tuple[float, float]:
    """95% interval of the mean, resampling whole start weeks."""
    if values.size == 0:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    uw = np.unique(weeks)
    groups = [values[weeks == w] for w in uw]
    means = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(groups), len(groups))
        v = np.concatenate([groups[j] for j in pick])
        means.append(v.mean())
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))
