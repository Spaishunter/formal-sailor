"""Test map ``maze``: short and risky or long and safe."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, uv

MAZE = [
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


def _maze(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the north: every leg of both routes runs south, east or west.
    # Squall cells: 12 m/s with gusts of 32 m/s, 10 above the Saildrone's gust limit:
    # about 1 damage event per hour. Running south through the 20 km of squall at
    # about 2.5 m/s takes 2.2 h, about 2 events on average, and loses the drone
    # (4 events) in roughly 1 crossing in 6.
    sq = tm.cells("S")[None]
    speed = np.where(sq, 12.0, 9.0) * np.ones((tt.size, 1, 1))
    e, n = uv(speed, 0.0)
    return dict(wind_e=e, wind_n=n, gusts=np.where(sq, 32.0, 1.3 * speed))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("maze", "risk sensitivity: the shortest route (2 turns) runs down a shaft through "
            "squalls with gusts of 32 m/s, a longer route through four rooms has none",
            "take the squall-free rooms route (about 1.7 times longer); about 1 in 6 squall "
            "crossings loses the drone, above the loss bound of 0.05", MAZE, 4,
            [day(0), day(1), day(2)], _maze)
