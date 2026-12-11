"""Opt-in test map ``borderline_gust``: gusts around the damage limit. Not one of the twelve
maps of ``eval-maps``: ``eval-maps --only borderline_gust``.

A squall band 60 km wide lies across the direct route from the base (west) to the checkpoint
(east), with 15 km gaps at the north and south edges of the map. Its gusts change from
departure to departure: 18, 22, 24, 26 and 28 m/s against the Saildrone's 22 m/s limit
(0, 0, 0.04, 0.16 and 0.36 damage events per hour). The wind is 10 m/s from the north
everywhere (a beam reach to the east), so the waves stay small. Crossing the band takes
about 5 h: up to 26 m/s the loss risk is about 1 % or less and the direct route is right;
at 28 m/s it is about 10 % and the drone should go round through a gap (about 1.7 times
longer).
"""

from __future__ import annotations

import numpy as np

from .base import PLANNER, BehaviourMap, day, uv, wind_sea
from .wind_channel import OPEN_SEA

BAND_COLS = (9, 21)             # columns of the squall band (west to east)
GAP_ROWS = 3                    # rows of open water north and south of the band
GUSTS = (18.0, 22.0, 24.0, 26.0, 28.0)   # band gusts per departure, m/s
WIND, GUST = 10.0, 13.0         # m/s from the north; gusts outside the band
DEPARTURE_DAYS = 4


def departure_of(tt: np.ndarray) -> np.ndarray:
    """The departure whose weather holds at hour ``tt`` (switches half way between two)."""
    return np.clip((tt + 12) // (24 * DEPARTURE_DAYS), 0, len(GUSTS) - 1).astype(int)


def band(tm: BehaviourMap) -> np.ndarray:
    """bool [y, x]: the squall band."""
    b = np.zeros((tm.size, tm.size), bool)
    b[GAP_ROWS:tm.size - GAP_ROWS, BAND_COLS[0]:BAND_COLS[1]] = True
    return b


def _borderline_gust(tm: BehaviourMap, tt: np.ndarray) -> dict:
    e, n = uv(WIND, 0.0)
    g = np.asarray(GUSTS)[departure_of(tt)][:, None, None]
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=np.where(band(tm)[None], g, GUST))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap(
        "borderline_gust", "gusts around the damage limit: a 60 km squall band across the direct route with "
        "gaps at the map's edges, gusting 18, 22, 24, 26, 28 m/s by departure (limit 22 m/s); wind 10 m/s",
        "cross the band directly up to 26 m/s (loss risk about 1 % or less); at 28 m/s go round "
        "through a gap (loss risk of the crossing about 10 %)",
        OPEN_SEA, 2, [day(DEPARTURE_DAYS * k) for k in range(len(GUSTS))], _borderline_gust,
        seeds="0..9", extra=dict(checkpoint_radius_km=10.0), delta=PLANNER["delta"],
        planner={**PLANNER, "window_days": 3},
        cases=[f"gusts {g:g} m/s" for g in GUSTS])
