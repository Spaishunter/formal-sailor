"""Test map ``wind_channel``: how far to cut the bends."""

from __future__ import annotations

import numpy as np

from .base import PLANNER, BehaviourMap, day, uv, wind_sea

OPEN_SEA = ["." * 30] * 14 + ["...B" + "." * 22 + "1..."] + ["." * 30] * 15
CHANNEL_KM = 15.0                           # half width of the safe strip
RISK_RAMP_KM = 20.0                         # from the strip's edge to the full gusts
STRIP_WIND, RISK_WIND = 7.0, 6.0            # m/s in the strip; extra wind at full risk
EDGE_GUST, STORM_GUST = 27.0, 36.0          # gusts just outside the strip and at full risk
X_END = 57.5                                # base and checkpoint at x = -+ this


def channel_y(x: np.ndarray, k: int) -> np.ndarray:
    """The strip's centre line (km north) for departure ``k``: north arc, south arc, S."""
    s = np.clip(x / X_END, -1.0, 1.0)
    return 2.5 + (40.0 * np.cos(np.pi * s / 2), -40.0 * np.cos(np.pi * s / 2), 45.0 * np.sin(np.pi * s))[k]


def risk_level(tm: BehaviourMap, k: int) -> np.ndarray:
    """[y, x] in 0..1 for departure ``k``: 0 in the safe strip, rising linearly over
    ``RISK_RAMP_KM`` from its edge to 1 (full gusts)."""
    xs = np.linspace(-90.0, 90.0, 361)
    X, Y = np.meshgrid(tm.km, tm.km)
    d = np.sqrt(((X[..., None] - xs) ** 2 + (Y[..., None] - channel_y(xs, k)) ** 2).min(axis=-1))
    return np.clip((d - CHANNEL_KM) / RISK_RAMP_KM, 0.0, 1.0)


def _wind_channel(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # wind from the west everywhere. The winding strip has 7 m/s gusting 9.1, no hazard. Away
    # from it wind and risk grow with r = risk_level: 7 + 6 r m/s gusting 27 + 9 r, so
    # 0.01 x (5 + 9 r)^2 damage events per hour, from 0.25 at the strip's edge to 2 at full
    # risk. The safe strip is the long, slow way; the straight line is short and fast but
    # loses the drone most of the time; how deep to cut the bends is a fine-grained trade of
    # time against risk (playback.risk_paths). A new strip for every departure
    r = np.stack([risk_level(tm, k) for k in range(3)])[np.clip((tt + 12) // 96, 0, 2).astype(int)]
    speed = STRIP_WIND + RISK_WIND * r
    e, n = uv(speed, 270.0)
    return wind_sea(tm, tt, wind_e=e, wind_n=n,
                    gusts=np.where(r > 0, EDGE_GUST + (STORM_GUST - EDGE_GUST) * r, 1.3 * speed))


def behaviour_map() -> BehaviourMap:
    return BehaviourMap("wind_channel", "trading time for risk: a winding 30 km strip of 7 m/s without any "
            "hazard; away from it the wind and the gusts grow steadily (gusts 27 to 36 m/s), so a "
            "deeper cut of a bend is shorter and faster but riskier; a different strip for each departure",
            "cut the bends only as deep as the loss bound of 0.05 allows: departures 1, 2 (deep arcs): "
            "trim the bend a little; departure 3 (S): cut both bends, about 3 h faster than the strip; "
            "the straight line loses the drone most of the time",
            OPEN_SEA, 2, [day(0), day(4), day(8)],
            _wind_channel, seeds="0..0", eval_start=2, extra=dict(checkpoint_radius_km=10.0),
            delta=PLANNER["delta"],
            cases=["deep arc north, trim it", "deep arc south, trim it", "S-shape, cut both bends"])
