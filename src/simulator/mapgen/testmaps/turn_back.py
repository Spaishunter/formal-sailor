"""Test map ``turn_back``: a storm the forecast did not show."""

from __future__ import annotations

import numpy as np

from .base import START, BehaviourMap, day, uv, wind_sea

HARBOUR = (["##" + "." * 28] * 14 + ["##.B" + "." * 22 + "1..."] + ["##" + "." * 28] * 15)
FRONT_OFF = 85.0                            # km east: the front's west edge while it is off the map
FRONT_WEST = -45.0                          # as far as it comes; the harbour lies west of it
#: hours after departures 1 and 2 (none for 3) at which the front leaves the east edge
FRONT_START = (9.0, 22.0)


def _front_x(tm: BehaviourMap, tt: np.ndarray) -> np.ndarray:
    x = np.full(tt.size, FRONT_OFF)
    for s, on in zip(tm.starts, FRONT_START):
        h = tt - (np.datetime64(s, "h") - np.datetime64(START, "h")).astype(int) - on
        # 8 km/h west, 14 h there, 12 km/h back east
        x = np.minimum(x, np.interp(h, [0.0, 16.0, 30.0, 41.0], [FRONT_OFF, FRONT_WEST, FRONT_WEST, FRONT_OFF]))
    return x


def _storm_front(tm: BehaviourMap, tt: np.ndarray, storm: bool = True) -> dict:
    # 6 m/s from the north: a beam reach both ways at about 6.4 km/h, so the drone is half
    # way when the next day's forecast (00 UTC, 9 h after leaving) first shows the front.
    # Behind its edge: 12 m/s gusting 36, about 2 damage events per hour
    on = (tm.km[None, None, :] > _front_x(tm, tt)[:, None, None]) if storm else False
    speed = np.where(on, 12.0, 6.0) * np.ones((tt.size, tm.size, tm.size))
    e, n = uv(speed, 0.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=np.where(on, 36.0, 1.3 * speed))


def _no_front(tm: BehaviourMap, tt: np.ndarray) -> dict:
    return _storm_front(tm, tt, storm=False)


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("turn_back", "replanning: the forecasts of the departure day show no storm; the next "
            "one, out when the drone is half way, shows a front sweeping in from the east",
            "departure 1: turn back, wait in harbour until the front has gone, go again; departure 2: "
            "the front comes too late, carry on; departure 3: no front, carry on",
            HARBOUR, 3, [day(0, 15), day(5, 15), day(10, 15)], _storm_front, belief=_no_front, learn_h=9.0,
            extra=dict(checkpoint_radius_km=10.0, replan_hours=9),
            cases=["storm blocks the way, turn back", "storm comes late, carry on", "no storm, carry on"])
