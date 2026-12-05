"""Benchmark map ``bench_moving_front``: a storm wall that clears at hour 18."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap
from .bench import bench_map, fields


def _weather(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # a north-south storm wall (|x| <= 12.5 km, gusts 34 m/s, waves 8 m) for hours 0..17
    xx, _ = np.meshgrid(tm.km, tm.km)
    wall = (tt[:, None, None] < 18) & (np.abs(xx) <= 12.5)[None]
    return fields(tt, tm.size, 6.0, 180.0, np.where(wall, 34.0, 8.0), np.where(wall, 8.0, 0.5),
                  180.0, 0.0, 0.0)


def behaviour_map() -> BehaviourMap:
    return bench_map("bench_moving_front", "known optimum: a storm wall across the whole map between "
                     "base and checkpoint until hour 18",
                     "wait in harbour until the wall clears at hour 18, then sail", _weather,
                     max_wait_h=24.0, base_repair=True, time_discount=0.98)
