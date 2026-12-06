"""Test map ``two_gaps``: choose the route from the forecast."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, uv, wind_sea

# 150 x 150 km. The barrier has two gaps of 30 km, about one 3 h planner step, so the
# planner can resolve them; the southern way is the shorter one.
_WALL, _TIP, _SEA = "." * 13 + "#" * 4 + "." * 13, "." * 14 + "#" * 2 + "." * 14, "." * 30
TWO_GAPS = ([_WALL] * 3 + [_SEA] * 6 + [_TIP] + [_WALL] * 4
            + ["...B" + "." * 9 + "#" * 4 + "." * 9 + "1..."]
            + [_WALL] * 2 + [_TIP] + [_SEA] * 6 + [_WALL] * 6)
CALM_N, CALM_S = 45.0, -30.0                # km north: the calm's centre in front of each gap
#: (hours after the map start, km north): the calm's centre, linear in between. It lies on the
#: south gap for departure 1 (0 h), on the north gap for departure 2 (96 h), and for departure 3
#: (192 h) it starts on the south gap and reaches the north gap before the drone gets there
CALM_TRACK = [(0, CALM_S), (76, CALM_S), (90, CALM_N), (172, CALM_N), (186, CALM_S),
              (193, CALM_S), (199, CALM_N)]
CALM_KM = 28.0


def _two_gaps(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # steady 9 m/s from the west outside the calm, 0.5 m/s inside (about 0.1 m/s of boat
    # speed): the wrong gap takes about 55 h, past the 48 h limit; the right one 16 h
    cy = np.interp(tt, *np.array(CALM_TRACK, dtype=float).T)[:, None, None]
    d = np.hypot(tm.km[None, None, :], tm.km[None, :, None] - cy)
    speed = 9.0 - 8.5 * np.exp(-(d / CALM_KM) ** 6)
    e, n = uv(speed, 270.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=1.3 * speed)


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("two_gaps", "choosing the route from the forecast: a barrier with two 30 km gaps "
            "and a calm that blocks one of them, a different one for each departure",
            "departure 1: north gap (the shorter south way is becalmed); departure 2: south gap; "
            "departure 3: south gap, although it is becalmed at departure, because the calm "
            "moves onto the north gap before the drone gets there",
            TWO_GAPS, 2, [day(0), day(4), day(8)], _two_gaps, seeds="0..0", eval_start=2,
            extra=dict(checkpoint_radius_km=10.0),
            cases=["calm stays south, go north", "calm stays north, go south",
                   "calm moves north, go south"])
