"""Metrics: pure functions of one saved episode, in a registry.

A metric sees only what the rollout stage wrote (the trajectory parquet and the
episode's meta data), never the simulator. Register a new one with::

    @metric("max_damage", higher_is_better=False, unit="")
    def max_damage(ep: Episode) -> float:
        return float(ep.traj["damage"].max())

and name it in the config's ``metrics``; nothing else changes. Return NaN when
the metric is undefined for the episode (e.g. time to goal of a failure); NaN
values are left out of means and tests.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import polars as pl


@dataclass(frozen=True)
class Episode:
    meta: dict                       # one row of episodes.jsonl
    traj: pl.DataFrame               # the trajectory (rollouts.TRAJ_COLUMNS)

    @property
    def outcome(self) -> str:
        return self.meta["outcome"]


@dataclass(frozen=True)
class Metric:
    name: str
    fn: Callable[[Episode], float]
    higher_is_better: bool | None = True   # None: no "best" (e.g. path length)
    binary: bool = False                   # values 0/1: Wilson interval, McNemar test
    unit: str = ""
    description: str = field(default="")


REGISTRY: dict[str, Metric] = {}


def metric(name: str | None = None, *, higher_is_better: bool | None = True,
           binary: bool = False, unit: str = "", description: str = ""):
    """Register ``f(ep: Episode) -> float`` under ``name`` (default: its name)."""
    def deco(fn: Callable[[Episode], float]) -> Callable[[Episode], float]:
        key = name or fn.__name__
        if key in REGISTRY:
            raise ValueError(f"metric {key!r} is registered twice")
        REGISTRY[key] = Metric(key, fn, higher_is_better, binary, unit,
                               description or (fn.__doc__ or "").strip())
        return fn
    return deco


def evaluate(names: list[str], ep: Episode) -> dict[str, float]:
    return {n: float(REGISTRY[n].fn(ep)) for n in names}


# --- built-in metrics --------------------------------------------------------------
@metric(binary=True, description="1 if every checkpoint was reached (mission accomplished)")
def success_rate(ep: Episode) -> float:
    return 1.0 if ep.outcome == "success" else 0.0


@metric(binary=True, higher_is_better=False,
        description="1 if the drone was lost (damage, grounding, off the map, no data)")
def loss_rate(ep: Episode) -> float:
    return 1.0 if ep.outcome == "lost" else 0.0


@metric(higher_is_better=False, unit="h", description="mission hours of the successes")
def time_to_goal(ep: Episode) -> float:
    return float(ep.meta["hours"]) if ep.outcome == "success" else float("nan")


@metric(higher_is_better=None, unit="km", description="distance sailed over ground")
def path_length(ep: Episode) -> float:
    x, y = ep.traj["x_km"].to_numpy(), ep.traj["y_km"].to_numpy()
    return float(np.hypot(np.diff(x), np.diff(y)).sum()) if x.size > 1 else 0.0


@metric(description="checkpoints reached, in order")
def checkpoint_hits(ep: Episode) -> float:
    return float(min(ep.meta["k_final"], ep.meta["n_checkpoints"]))


@metric(higher_is_better=False, description="damage at the end (0 intact, 1 lost)")
def final_damage(ep: Episode) -> float:
    return float(ep.traj["damage"][-1]) if ep.traj.height else float("nan")


@metric(unit="m/s", description="mean speed over ground while under way (not moored)")
def mean_sog(ep: Episode) -> float:
    sog = ep.traj.filter(pl.col("sog_mps") > 0)["sog_mps"]
    return float(sog.mean()) if sog.len() else float("nan")
