"""Opt-in test map ``heavy_sea``: the wave terms of the damage hazard (waves above the
limit, beam seas). Not one of the twelve maps of ``eval-maps``: ``eval-maps --only heavy_sea``.

An island splits the way from the base (south) to the checkpoint (north). Across the island's
latitudes runs a heavy-sea band of the same height on both sides: west of the island the waves
come from the west, so the short route, heading north, takes them on the beam; in the east
passage they come from the south, so the long route takes them astern. The wind (10 m/s from
the east, gusting 13) stays far below the gust limit, so only the wave terms matter. The wave
height of the band grows from departure to departure (4, 6, 6.5, 7 m against the Saildrone's
5 m limit): with 4 m there is no hazard, with 7 m the beam route breaks the loss bound and
the stern route does not.
"""

from __future__ import annotations

import numpy as np

from .base import PLANNER, BehaviourMap, day, uv, wind_sea
from ..synthetic import wind_sea_period_s

_SEA = "." * 30
_ISLAND = "." * 10 + "#" * 15 + "." * 5          # west passage 50 km, east passage 25 km
HEAVY_SEA = ([_SEA] * 3 + ["." * 12 + "1" + "." * 17] + [_SEA] * 6 + [_ISLAND] * 10
             + [_SEA] * 6 + ["." * 12 + "B" + "." * 17] + [_SEA] * 3)
BAND_ROWS = (10, 20)            # rows from the top (north) of the heavy-sea band: the island's
SPLIT_COL = 17                  # waves from the west left of this column, from the south right of it
WAVE_M = (4.0, 6.0, 6.5, 7.0)   # band wave height per departure
WIND, GUST = 10.0, 13.0         # m/s, from the east, everywhere
DEPARTURE_DAYS = 4              # days between departures; the weather is steady during each


def departure_of(tt: np.ndarray) -> np.ndarray:
    """The departure whose weather holds at hour ``tt`` (switches half way between two)."""
    return np.clip((tt + 12) // (24 * DEPARTURE_DAYS), 0, len(WAVE_M) - 1).astype(int)


def band(tm: BehaviourMap) -> np.ndarray:
    """bool [y, x]: the heavy-sea band (row 0 = south)."""
    rows = np.zeros(tm.size, bool)
    rows[tm.size - BAND_ROWS[1]:tm.size - BAND_ROWS[0]] = True
    return np.broadcast_to(rows[:, None], (tm.size, tm.size))


def _heavy_sea(tm: BehaviourMap, tt: np.ndarray) -> dict:
    e, n = uv(WIND, 90.0)
    data = wind_sea(tm, tt, wind_e=e, wind_n=n, gusts=GUST)
    b = band(tm)[None]
    h = np.asarray(WAVE_M)[departure_of(tt)][:, None, None]
    frm = np.where(np.arange(tm.size)[None, :] < SPLIT_COL, 270.0, 180.0)[None]
    data["wave_height"] = np.where(b, h, data["wave_height"])
    data["wave_direction"] = np.where(b, frm, data["wave_direction"])
    data["wave_period"] = wind_sea_period_s(data["wave_height"])
    return data


def behaviour_map() -> BehaviourMap:
    return BehaviourMap(
        "heavy_sea", "wave hazard and beam seas: a heavy-sea band (4, 6, 6.5, 7 m by departure, limit 5 m) "
        "across an island's latitudes; the short route west of the island takes the waves on the beam, the "
        "long route east of it astern; wind 10 m/s gusting 13, below the gust limit",
        "4 and 6 m: the short west route; 7 m: the long east route (stern seas), since the beam route "
        "breaks the loss bound; 6.5 m is the borderline case",
        HEAVY_SEA, 2, [day(DEPARTURE_DAYS * k) for k in range(len(WAVE_M))], _heavy_sea,
        seeds="0..9", extra=dict(checkpoint_radius_km=10.0), delta=PLANNER["delta"],
        planner={**PLANNER, "window_days": 3},
        cases=[f"{h:g} m waves" for h in WAVE_M])
