"""Read a map dataset as an environment the simulator can sample at any (t, x, y).

Space: nearest cell (one cell is one future MDP state, and it keeps the land
mask and the NaN-on-land marine fields exact). Time: linear between steps.
Directions are never interpolated as raw angles: they come from components
weighted by the magnitude (wind u/v, height-weighted wave and swell vectors).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import xarray as xr

ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"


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
        return float(np.degrees(np.arctan2(self.current_u, self.current_v)) % 360.0)

    @property
    def has_marine_data(self) -> bool:
        return bool(np.isfinite([self.wave_height, self.swell_height,
                                 self.current_u, self.current_v]).all())


def _from_deg(east: np.ndarray, north: np.ndarray) -> np.ndarray:
    """Compass bearing (deg, clockwise from north) of a vector given as east/north."""
    return np.degrees(np.arctan2(east, north)) % 360.0


class Environment:
    """Wraps a map dataset (see ``dataset-format.md``) for fast point sampling."""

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
        self.wave_e, self.wave_n = self._weighted(self.wave_height, arr("wave_direction"))
        self.swell_height = arr("swell_height")
        self.swell_period = arr("swell_period")
        self.swell_e, self.swell_n = self._weighted(self.swell_height, arr("swell_direction"))
        self.current_u = arr("current_u")
        self.current_v = arr("current_v")

    @staticmethod
    def _weighted(height: np.ndarray, from_deg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        rad = np.radians(from_deg)
        return height * np.sin(rad), height * np.cos(rad)

    # --- geometry ---------------------------------------------------------
    @property
    def half_extent_km(self) -> float:
        return (self.x_km.size * self.cell_km) / 2.0

    @property
    def duration_s(self) -> float:
        """Seconds from the first to the last time step."""
        return float(self.t_s[-1])

    def cell_of(self, x_km: float, y_km: float) -> tuple[int, int, bool]:
        """(iy, ix, in_bounds). Out-of-bounds points are clamped to the edge cell."""
        h = self.half_extent_km
        inside = bool(-h <= x_km <= h and -h <= y_km <= h)
        ix = int(np.clip(np.floor((x_km + h) / self.cell_km), 0, self.x_km.size - 1))
        iy = int(np.clip(np.floor((y_km + h) / self.cell_km), 0, self.y_km.size - 1))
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
            wind_from_deg=float(_from_deg(at(self.wind_from_e), at(self.wind_from_n))),
            wind_gusts=at(self.wind_gusts),
            wave_height=at(self.wave_height),
            wave_from_deg=float(_from_deg(at(self.wave_e), at(self.wave_n))),
            wave_period=at(self.wave_period),
            swell_height=at(self.swell_height),
            swell_from_deg=float(_from_deg(at(self.swell_e), at(self.swell_n))),
            swell_period=at(self.swell_period),
            current_u=at(self.current_u),
            current_v=at(self.current_v),
        )


def synthetic_map(size: int = 30, cell_km: float = 5.0, hours: int = 72,
                  wind_speed: float = 7.0, wind_from_deg: float = 45.0,
                  start: str = "2025-03-01T00:00") -> xr.Dataset:
    """A small made-up map with the same variables as a real one (no network).

    The wind veers 90 degrees and strengthens over the period, a storm with
    high gusts and waves sits in the north-east, and there is a square island
    west of the centre. Used by the tests and by ``sailor-sim view --synthetic``.
    """
    x = (np.arange(size) - (size - 1) / 2.0) * cell_km
    y = x.copy()
    times = np.datetime64(start, "ns") + np.arange(hours) * np.timedelta64(1, "h")
    frac = np.linspace(0.0, 1.0, hours)[:, None, None]
    xx, yy = np.meshgrid(x, y)
    shape = (hours, size, size)

    speed = np.broadcast_to(wind_speed * (1.0 + 0.5 * frac), shape).copy()
    storm = np.exp(-(((xx - x[-1] * 0.6) ** 2 + (yy - y[-1] * 0.6) ** 2)
                     / (2 * (size * cell_km / 8) ** 2)))
    speed += 14.0 * storm[None] * frac
    wdir = np.broadcast_to((wind_from_deg + 90.0 * frac) % 360.0, shape).copy()
    rad = np.radians(wdir)
    land = (np.abs(xx + size * cell_km * 0.25) < 2 * cell_km) & (np.abs(yy) < 2 * cell_km)

    wave_h = 0.5 + 0.12 * speed
    marine = np.where(land[None], np.nan, 1.0)
    data = {
        "wind_speed": speed, "wind_direction": wdir,
        "wind_u": -speed * np.sin(rad), "wind_v": -speed * np.cos(rad),
        "wind_gusts": speed * 1.4,
        "wave_height": wave_h * marine, "wave_direction": wdir * marine,
        "wave_period": np.full(shape, 6.0) * marine,
        "swell_height": np.full(shape, 0.8) * marine,
        "swell_direction": np.full(shape, 100.0) * marine,
        "swell_period": np.full(shape, 10.0) * marine,
        "current_u": np.full(shape, 0.2) * marine,
        "current_v": np.full(shape, 0.1) * marine,
    }
    ds = xr.Dataset(
        {k: (("time", "y", "x"), v) for k, v in data.items()},
        coords={"time": times, "y": y, "x": x},
    )
    ds["current_speed"] = np.hypot(ds.current_u, ds.current_v)
    ds["land_mask"] = (("y", "x"), land)
    ds["land_fraction"] = (("y", "x"), land.astype(float))
    ds.attrs.update(title="formal-sailor synthetic map", grid_cell_km=cell_km,
                    grid_size=size, grid_centre_lat=0.0, grid_centre_lon=0.0,
                    attribution="synthetic data (no Open-Meteo)")
    return ds


def synthetic_season(size: int = 20, cell_km: float = 5.0, days: int = 60, seed: int = 0,
                     start: str = "2025-06-01T00:00", storm_every_days: float = 6.0,
                     coast_cells: int = 2, jet_at: float = 0.7,
                     jet_speed: float = 1.6) -> xr.Dataset:
    """A long made-up map that resembles the proposal's area (no network).

    Land along the western edge (a slightly wavy coast about ``coast_cells``
    wide), a northward jet like the Gulf Stream centred at ``jet_at`` of the
    width (0 = west, 1 = east), trade-like background wind, and storms that
    arrive on average every ``storm_every_days`` days, build up over about a
    day and cross the area. Waves follow the wind with a lag and are higher
    where the wind blows against the jet. Same variables as a real map, seeded,
    float32. Used by the planner's tests and demo; real maps replace it unchanged.
    """
    rng = np.random.default_rng(seed)
    hours = int(days * 24) + 1
    x = (np.arange(size) - (size - 1) / 2.0) * cell_km
    y = x.copy()
    xx, yy = np.meshgrid(x, y)
    half = size * cell_km / 2.0
    tt = np.arange(hours, dtype=float)
    times = np.datetime64(start, "ns") + np.arange(hours) * np.timedelta64(1, "h")

    coast = coast_cells + np.round(0.8 * np.sin(np.arange(size) / 3.0)).astype(int)
    land = np.arange(size)[None, :] < coast[:, None]

    def ou(mean: float, sd: float, tau_h: float) -> np.ndarray:
        """Hourly Ornstein-Uhlenbeck series."""
        a = np.exp(-1.0 / tau_h)
        out = np.empty(hours)
        out[0] = mean
        noise = rng.normal(0.0, sd * np.sqrt(1 - a * a), hours)
        for i in range(1, hours):
            out[i] = mean + a * (out[i - 1] - mean) + noise[i]
        return out

    bg_speed = np.clip(ou(7.0, 2.0, 24.0), 1.0, None)
    bg_from = np.radians(ou(90.0, 40.0, 36.0))
    shape = (hours, size, size)
    e = np.broadcast_to((-bg_speed * np.sin(bg_from))[:, None, None], shape).copy()  # air motion
    n = np.broadcast_to((-bg_speed * np.cos(bg_from))[:, None, None], shape).copy()

    # storms: systems larger than the map with counter-clockwise, slightly inward flow
    t = rng.exponential(storm_every_days * 24.0)
    while t < hours:
        peak = rng.uniform(11.0, 21.0)
        heading = np.radians(rng.uniform(0.0, 360.0))
        vel = rng.uniform(15.0, 35.0)                       # km/h
        radius = rng.uniform(1.0, 2.0) * half
        dt = tt - t
        amp = peak * np.exp(-0.5 * (dt / 18.0) ** 2)
        cx = (dt * vel * np.sin(heading))[:, None, None] + rng.uniform(-half, half)
        cy = (dt * vel * np.cos(heading))[:, None, None] + rng.uniform(-half, half)
        rx, ry = xx[None] - cx, yy[None] - cy
        r = np.hypot(rx, ry) + 1e-6
        w = amp[:, None, None] * np.exp(-0.5 * (r / radius) ** 2)
        e += w * (-ry / r * 0.94 - rx / r * 0.34)
        n += w * (rx / r * 0.94 - ry / r * 0.34)
        t += rng.exponential(storm_every_days * 24.0) + 24.0
    speed = np.hypot(e, n)
    wind_from = np.degrees(np.arctan2(-e, -n)) % 360.0
    gusts = speed * (1.3 + 0.1 * rng.random(shape))

    core = (-half + jet_at * 2 * half) + 6.0 * np.sin(tt / (24 * 5.0))[:, None, None]
    jet = jet_speed * np.exp(-0.5 * ((xx[None] - core) / (0.24 * half)) ** 2)
    cu = np.full(shape, 0.05)
    cv = 0.1 + jet

    target = 0.3 + 0.0115 * speed ** 2
    against = np.clip(np.cos(np.radians(wind_from)), 0.0, None) * np.clip(jet / jet_speed, 0, 1)
    target *= 1.0 + 0.5 * against
    hs = np.empty_like(target)
    hs[0] = target[0]
    a = 1.0 - np.exp(-1.0 / 4.0)
    for i in range(1, hours):
        hs[i] = hs[i - 1] + a * (target[i] - hs[i - 1])
    swell_h = np.broadcast_to((0.8 + 0.3 * np.sin(tt / 50.0))[:, None, None], shape)

    marine = np.where(land[None], np.nan, 1.0)
    data = {
        "wind_speed": speed, "wind_direction": wind_from,
        "wind_u": e, "wind_v": n, "wind_gusts": gusts,
        "wave_height": hs * marine, "wave_direction": wind_from * marine,
        "wave_period": (3.0 + 1.2 * np.sqrt(hs)) * marine,
        "swell_height": swell_h * marine,
        "swell_direction": np.full(shape, 100.0) * marine,
        "swell_period": np.full(shape, 10.0) * marine,
        "current_u": cu * marine, "current_v": cv * marine,
    }
    ds = xr.Dataset({k: (("time", "y", "x"), np.asarray(v, dtype=np.float32))
                     for k, v in data.items()},
                    coords={"time": times, "y": y, "x": x})
    ds["current_speed"] = np.hypot(ds.current_u, ds.current_v)
    ds["land_mask"] = (("y", "x"), land)
    ds["land_fraction"] = (("y", "x"), land.astype(np.float32))
    ds.attrs.update(title="formal-sailor synthetic season", grid_cell_km=cell_km,
                    grid_size=size, grid_centre_lat=0.0, grid_centre_lon=0.0,
                    time_step_hours=1, attribution="synthetic data (no Open-Meteo)")
    return ds
