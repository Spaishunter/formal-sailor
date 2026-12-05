"""Benchmark map ``bench_upwind``: the checkpoint dead upwind."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap
from .bench import bench_map, fields


def _weather(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # a steady 7 m/s from the east: the checkpoint lies in the 45 deg no-go cone
    return fields(tt, tm.size, 7.0, 90.0, 9.0, 0.5, 90.0, 0.0, 0.0)


def behaviour_map() -> BehaviourMap:
    return bench_map("bench_upwind", "known optimum: a steady wind dead from the checkpoint",
                     "tack outside the 45 deg no-go cone instead of waiting or pointing at the goal",
                     _weather, time_discount=0.98)
