"""Benchmark map ``bench_storm_barrier``: a stationary storm on the direct line."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap
from .bench import bench_map, fields


def _weather(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # a circular storm of 12.5 km radius at the centre: gusts 34 m/s, waves 8 m
    xx, yy = np.meshgrid(tm.km, tm.km)
    storm = np.hypot(xx, yy) <= 12.5
    return fields(tt, tm.size, 6.0, 270.0, np.where(storm, 34.0, 8.0)[None],
                  np.where(storm, 8.0, 0.5)[None], 180.0, 0.0, 0.0)


def behaviour_map(delta: float = 0.05) -> BehaviourMap:
    return bench_map("bench_storm_barrier", "known optimum: a stationary storm (radius 12.5 km, gusts "
                     "34 m/s) on the direct line between base and checkpoint",
                     "detour around the storm (more than 10 km off the line) within the loss bound",
                     _weather, delta=delta)
