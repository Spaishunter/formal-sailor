"""Confidence intervals and the grouping of mission rows used by both planners'
evaluations (``planner.evaluate.summarise``, ``rhplan.pipeline.summarise``).

A mission row is a dict with at least ``level``, ``controller``, ``start``
(ISO time), ``outcome`` and ``lost_reason``.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval of k successes in n trials (95 % for z = 1.96)."""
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


def by_level_and_controller(rows: list[dict]) -> Iterator[tuple[str, str, list[dict]]]:
    """(level, controller, rows) for every level (sorted) and controller (in order
    of first appearance)."""
    for level in sorted({r["level"] for r in rows}):
        for ctl in dict.fromkeys(r["controller"] for r in rows if r["level"] == level):
            yield level, ctl, [r for r in rows if r["level"] == level and r["controller"] == ctl]


def start_weeks(rows: list[dict]) -> np.ndarray:
    """The ISO week of each row's start, the resampling unit of ``week_bootstrap``
    (missions through the same storm are correlated)."""
    return np.array([np.datetime64(r["start"][:10], "W").astype(int) for r in rows])


def lost_reasons(rows: list[dict]) -> dict[str, int]:
    """How often each ``lost_reason`` occurs among the lost missions."""
    reasons: dict[str, int] = {}
    for r in rows:
        if r["outcome"] == "lost":
            reasons[r["lost_reason"]] = reasons.get(r["lost_reason"], 0) + 1
    return reasons
