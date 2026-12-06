"""Test map ``storm_maze``: between the storms."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, uv, wind_sea
from .wind_channel import OPEN_SEA, STORM_GUST

WALL_X = (-22.0, 22.0)                      # km east: the two storm walls
WALL_KM, GAP_KM = 9.0, 20.0                 # half widths of a wall and of its gap
#: departure 3: where the gaps settle, km south (first) and north (second) of the middle; more
#: than GAP_KM, so the straight line from the base to the checkpoint stays blocked in both walls
FINAL_KM = 30.0


def _gaps(tm: BehaviourMap, tt: np.ndarray) -> np.ndarray:
    """[2, t]: km north of the gap in each wall. Departure 1: north then south; 2: south then
    north; 3: both gaps move while the drone is on its way and settle off the straight line
    (south, then north), so it never runs through both."""
    t = np.array([0, 84, 96, 180, 192], dtype=float)
    # the first gap settles before the drone reaches it (about +5 h): a moving edge would
    # be crossed between the half-hour bins of the best-path search. The second is still
    # moving when a drone sailing straight for it would arrive (it settles at +11 h)
    first = np.interp(tt, np.r_[t, 196, 203], [45, 45, -45, -45, 45, -FINAL_KM, -FINAL_KM])
    second = np.interp(tt, np.r_[t, 197, 203], [-45, -45, 45, 45, -45, -45, FINAL_KM])
    return np.stack([first, second])


def _storm_maze(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the west; two walls of storm (12 m/s gusting 36, about 2 events per hour)
    # from edge to edge, each with one 40 km gap. Straight through both walls is about 4 h of
    # storm: 8 events on average, and 4 lose the drone
    gaps = _gaps(tm, tt)
    X, Y = np.meshgrid(tm.km, tm.km)
    storm = np.zeros((tt.size, tm.size, tm.size), dtype=bool)
    for x, g in zip(WALL_X, gaps):
        storm |= (np.abs(X - x) < WALL_KM)[None] & (np.abs(Y[None] - g[:, None, None]) > GAP_KM)
    speed = np.where(storm, 12.0, 9.0)
    e, n = uv(speed, 270.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=np.where(storm, STORM_GUST, 1.3 * speed))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("storm_maze", "risk: two storm walls from edge to edge, each with one 40 km gap, so the "
            "way leads in between the storms; different gaps for each departure",
            "slalom through the gaps without touching a storm; departure 3: aim for where the gaps "
            "will be, not where they are", OPEN_SEA, 2, [day(0), day(4), day(8)], _storm_maze, seeds="0..3", eval_start=2,
            extra=dict(checkpoint_radius_km=10.0), max_wait_h=0.0,
            cases=["gaps north, then south", "gaps south, then north", "both gaps move"])
