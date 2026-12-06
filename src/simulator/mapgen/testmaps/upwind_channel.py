"""Test map ``upwind_channel``: beat in confined water."""

from __future__ import annotations

import numpy as np

from .base import BehaviourMap, day, uv, wind_sea

CHANNEL = (
    ["#######......#######"] * 1
    + ["#######...1..#######"]
    + ["#######......#######"] * 14
    + ["#######...2..#######"]
    + ["#######......#######"]
    + ["#######...B..#######"]
    + ["#######......#######"]
)


def _upwind_channel(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 8 m/s from the north, swinging +-15 deg with a 12 h period: the first
    # checkpoint lies dead upwind at the top of a 30 km wide channel, so the drone
    # must tack (45 deg off the wind) inside it, ideally on the lifted tack; the
    # second checkpoint is a run back down
    frm = 15.0 * np.sin(2 * np.pi * tt / 12.0)[:, None, None]
    e, n = uv(np.full((tt.size, tm.size, tm.size), 8.0), frm)
    return wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=np.full(e.shape, 10.4))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("upwind_channel", "beating to windward in a 30 km wide channel with wind shifts "
            "of +-15 deg every 12 h, then a run back", "tack inside the channel without "
            "grounding, favouring the lifted tack; reach checkpoint 1, then run to 2",
            CHANNEL, 3, [day(0), day(1), day(2)], _upwind_channel, seeds="0..1")
