"""Benchmark map ``bench_channel``: a fast current channel beside an opposing current."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap
from .bench import bench_map, fields


def _weather(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 6 m/s from the west; a 1 m/s current against the direct line (|y| <= 7.5 km)
    # and a 1.5 m/s eastward channel at 10 <= y <= 20 km
    _, yy = np.meshgrid(tm.km, tm.km)
    cu = np.where((yy >= 10.0) & (yy <= 20.0), 1.5, np.where(np.abs(yy) <= 7.5, -1.0, 0.0))
    return fields(tt, tm.size, 6.0, 270.0, 8.0, 0.5, 270.0, cu[None], 0.0)


def behaviour_map() -> BehaviourMap:
    return bench_map("bench_channel", "known optimum: a 1 m/s current against the direct line, a "
                     "1.5 m/s eastward current channel 10 to 20 km north of it",
                     "leave the direct line for the current channel (north of y = 7.5 km) and arrive "
                     "sooner than the waypoint follower", _weather, time_discount=0.95, time_weight=0.2)
