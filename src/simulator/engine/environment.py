"""Read a map dataset as an environment the simulator can sample at any (t, x, y).

Space: nearest cell (one cell is one future MDP state, and it keeps the land
mask and the NaN-on-land marine fields exact). Time: linear between steps.
Directions are never interpolated as raw angles: they come from components
weighted by the magnitude (wind u/v, height-weighted wave and swell vectors).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import xarray as xr

from ..mapbuilder.sources import ATTRIBUTION as SOURCES_ATTRIBUTION
from ..utils.angles import bearing_deg, to_components

ATTRIBUTION = SOURCES_ATTRIBUTION    # a map without one: the map builder's Open-Meteo credit


@dataclass(frozen=True)
class EnvSample:
    """Conditions at one point and time. Directions follow ``conventions.md``."""

    time: np.datetime64
    iy: int
    ix: int
    in_bounds: bool
    is_land: bool
    wind_speed: float        # m s-1
    wind_from_deg: float     # where the wind comes FROM, clockwise from north
    wind_gusts: float        # m s-1
    wave_height: float       # m (NaN on land)
    wave_from_deg: float     # where the waves come FROM
    wave_period: float       # s
    swell_height: float      # m
    swell_from_deg: float    # where the swell comes FROM
    swell_period: float      # s
    current_u: float         # m s-1, eastward water motion
    current_v: float         # m s-1, northward water motion

    @property
    def current_speed(self) -> float:
        return float(np.hypot(self.current_u, self.current_v))

    @property
    def current_to_deg(self) -> float:
        """Where the current flows TO, clockwise from north."""
        return float(bearing_deg(self.current_u, self.current_v))

    @property
    def has_marine_data(self) -> bool:
        return bool(np.isfinite([self.wave_height, self.swell_height,
                                 self.current_u, self.current_v]).all())


class Environment:
    """Wraps a map dataset (see ``dataset-format.md``) for fast point sampling."""

    @classmethod
    def from_file(cls, path) -> Environment:
        """The environment of a map file (``utils.maps.load_map``)."""
        from ..utils.maps import load_map
        return cls(load_map(path))

    def __init__(self, ds: xr.Dataset):
        self.ds = ds
        self.times = ds["time"].values.astype("datetime64[ns]")
        if self.times.size < 1:
            raise ValueError("the map has no time steps")
        self.t_s = (self.times - self.times[0]) / np.timedelta64(1, "s")
        self.x_km = ds["x"].values.astype(float)
        self.y_km = ds["y"].values.astype(float)
        if self.x_km.size > 1:
            self.cell_km = float(self.x_km[1] - self.x_km[0])
        else:
            self.cell_km = float(ds.attrs.get("grid_cell_km", 1.0))
        self.land = ds["land_mask"].values.astype(bool)
        self.attribution = str(ds.attrs.get("attribution", ATTRIBUTION))

        def arr(name: str) -> np.ndarray:
            return ds[name].values.astype(float)

        self.wind_speed = arr("wind_speed")
        self.wind_gusts = arr("wind_gusts")
        # u/v are the air motion; the "from" direction is the opposite.
        self.wind_from_e = -arr("wind_u")
        self.wind_from_n = -arr("wind_v")
        self.wave_height = arr("wave_height")
        self.wave_period = arr("wave_period")
        # height-weighted direction vectors: the "from" direction, interpolated as components
        self.wave_e, self.wave_n = to_components(arr("wave_direction"), self.wave_height)
        self.swell_height = arr("swell_height")
        self.swell_period = arr("swell_period")
        self.swell_e, self.swell_n = to_components(arr("swell_direction"), self.swell_height)
        self.current_u = arr("current_u")
        self.current_v = arr("current_v")

    # --- geometry ---------------------------------------------------------
    @property
    def half_extent_km(self) -> float:
        """Half the west-east extent (km); the north-south one is ``half_extent_y_km``
        (the same on a square map)."""
        return (self.x_km.size * self.cell_km) / 2.0

    @property
    def half_extent_y_km(self) -> float:
        return (self.y_km.size * self.cell_km) / 2.0

    @property
    def extent(self) -> list[float]:
        """[x0, x1, y0, y1] (km) of the map's outer edges, for ``imshow(extent=...)``."""
        hx, hy = self.half_extent_km, self.half_extent_y_km
        return [-hx, hx, -hy, hy]

    @property
    def duration_s(self) -> float:
        """Seconds from the first to the last time step."""
        return float(self.t_s[-1])

    def cell_of(self, x_km: float, y_km: float) -> tuple[int, int, bool]:
        """(iy, ix, in_bounds). Out-of-bounds points are clamped to the edge cell."""
        h, hy = self.half_extent_km, self.half_extent_y_km
        inside = bool(-h <= x_km <= h and -hy <= y_km <= hy)
        # plain min/max: np.clip on scalars made this a hot spot of the best-path searches
        ix = min(max(math.floor((x_km + h) / self.cell_km), 0), self.x_km.size - 1)
        iy = min(max(math.floor((y_km + hy) / self.cell_km), 0), self.y_km.size - 1)
        return iy, ix, inside

    def time_at(self, t_s: float) -> np.datetime64:
        return self.times[0] + np.timedelta64(int(round(t_s * 1e3)), "ms")

    def time_index(self, t_s: float) -> int:
        """Index of the time step at or before ``t_s``."""
        return int(np.clip(np.searchsorted(self.t_s, t_s, side="right") - 1,
                           0, self.t_s.size - 1))

    def seconds_since_start(self, when) -> float:
        t = np.datetime64(when, "ns")
        return float((t - self.times[0]) / np.timedelta64(1, "s"))

    # --- sampling ---------------------------------------------------------
    def _time_weights(self, t_s: float) -> tuple[int, int, float]:
        if t_s <= self.t_s[0] or self.t_s.size == 1:
            return 0, 0, 0.0
        if t_s >= self.t_s[-1]:
            n = self.t_s.size - 1
            return n, n, 0.0
        i1 = int(np.searchsorted(self.t_s, t_s, side="right"))
        i0 = i1 - 1
        w = (t_s - self.t_s[i0]) / (self.t_s[i1] - self.t_s[i0])
        return i0, i1, float(w)

    def sample(self, t_s: float, x_km: float, y_km: float) -> EnvSample:
        iy, ix, inside = self.cell_of(x_km, y_km)
        i0, i1, w = self._time_weights(t_s)

        def at(a: np.ndarray) -> float:
            return float(a[i0, iy, ix] * (1.0 - w) + a[i1, iy, ix] * w)

        return EnvSample(
            time=self.time_at(t_s), iy=iy, ix=ix, in_bounds=inside,
            is_land=bool(self.land[iy, ix]),
            wind_speed=at(self.wind_speed),
            wind_from_deg=float(bearing_deg(at(self.wind_from_e), at(self.wind_from_n))),
            wind_gusts=at(self.wind_gusts),
            wave_height=at(self.wave_height),
            wave_from_deg=float(bearing_deg(at(self.wave_e), at(self.wave_n))),
            wave_period=at(self.wave_period),
            swell_height=at(self.swell_height),
            swell_from_deg=float(bearing_deg(at(self.swell_e), at(self.swell_n))),
            swell_period=at(self.swell_period),
            current_u=at(self.current_u),
            current_v=at(self.current_v),
        )
