"""Test map ``reef_current``: keep sea room."""

from __future__ import annotations

import numpy as np

from .base import CELL_KM, BehaviourMap, day, uv

REEF = (
    ["..............######"]
    + ["............1.######"]
    + ["..............######"] * 16
    + ["............B.######"]
    + ["..............######"]
)


def _reef_current(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 8 m/s from the west, a beam reach to the north; a current of up to 1 m/s sets
    # east onto the reef, weakening with distance from it (e-folding 15 km). Held
    # due north, the drone drifts about 30 km east over the 80 km leg and runs
    # aground; it must crab west (or first gain sea room where the current is weak)
    reef_x = tm.km[np.argmax(tm.land.any(axis=0))] - CELL_KM / 2
    cu = 1.0 * np.exp(-np.clip(reef_x - tm.km, 0.0, None) / 15.0)[None, None, :]
    e, n = uv(np.full((tt.size, tm.size, tm.size), 8.0), 270.0)
    return dict(wind_e=e, wind_n=n, gusts=np.full(e.shape, 10.4), current_u=cu)


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("reef_current", "sea room: an 80 km beam reach along a reef with a cross current "
            "of up to 1 m/s setting onto it", "crab into the current (or gain sea room "
            "first) and stay off the reef", REEF, 3, [day(0), day(1), day(2)], _reef_current,
            seeds="0..1")
