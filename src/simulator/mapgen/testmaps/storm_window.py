"""Test map ``storm_window``: wait or go."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, ramp, uv, wind_sea

STORM = (
    ["..................", "........1........."]
    + [".................."] * 3
    + ["******************"] * 6
    + [".................."] * 5
    + [".........B........", ".................."]
)
STORM_ON = [(0.0, 30.0), (58.0, 82.0)]      # hours after the map start


def _storm_window(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the east: due north is a beam reach (about 2.9 m/s, 7 h to the
    # checkpoint). The band (30 km, the whole width) has 12 m/s gusting 32 while a
    # storm is on: about 1 damage event per hour, so crossing it loses the drone
    # in roughly 1 crossing in 6. Storm 1 is on from the first departure
    # (wait in harbour about a day); storm 2 starts 10 h after the second
    # departure (go at once and be through); the third departure has no storm.
    band = tm.cells("*")[None]
    on = np.zeros_like(tt)
    for a, b in STORM_ON:
        on = np.maximum(on, ramp(tt, a, b))
    on = on[:, None, None]
    speed = 9.0 + 3.0 * band * on
    e, n = uv(speed, 90.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=1.3 * speed + (32.0 - 15.6) * band * on)


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("storm_window", "timing: a storm band across the whole map between base and "
            "checkpoint, on at different times relative to each departure",
            "start 1: wait in harbour until the storm is over (about a day); start 2: leave "
            "at once and cross before the storm; start 3 (no storm): leave at once",
            STORM, 3, [day(0), day(2), day(4)], _storm_window, max_wait_h=48.0)
