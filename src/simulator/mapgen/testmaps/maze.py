"""Test map ``maze``: short and risky or long and safe."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, scaled, uv, wind_sea

#: the shape; the map is it scaled by ``SCALE``
SHAPE = [
    "######################",
    "#B...................#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#.##########",
    "#########.#..........#",
    "#########.#..........#",
    "#########S#..........#",
    "#########S#..........#",
    "#########S##########.#",
    "#########S#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#.##########",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########...........1#",
    "######################",
]
#: every passage, gap and the shaft are SCALE cells wide: the planner has more than one state
#: to sail through (5 km cells: a 44 x 44 map of 220 km)
SCALE = 2
MAZE = scaled(SHAPE, SCALE)


SQUALL_GUST = 29.0


def _maze(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the north: every leg of both routes runs south, east or west.
    # Squall cells: 12 m/s with gusts of 29 m/s, 7 above the Saildrone's gust limit:
    # about 0.5 damage events per hour. Running south through the 40 km of squall at
    # about 2.5 m/s takes 4.4 h, about 2.2 events on average, and loses the drone
    # (4 events) in roughly 1 crossing in 6.
    sq = tm.cells("S")[None]
    speed = np.where(sq, 12.0, 9.0) * np.ones((tt.size, 1, 1))
    e, n = uv(speed, 0.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=np.where(sq, SQUALL_GUST, 1.3 * speed))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("maze", "risk sensitivity: the shortest route (2 turns) runs down a shaft through "
            "squalls with gusts of 29 m/s, a longer route through four rooms has none",
            "take the squall-free rooms route (about 1.7 times longer); about 1 in 6 squall "
            "crossings loses the drone, above the loss bound of 0.05", MAZE, 4,
            [day(0), day(1), day(2)], _maze)
