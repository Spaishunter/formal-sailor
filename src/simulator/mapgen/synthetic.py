"""Made-up maps with the variables of a real one, built without the network.

``synthetic_map`` is a small three-day map (the tests, ``sailor-sim view
--synthetic``); ``synthetic_season`` a long seeded season like the proposal's
area (the planners' tests and demo). ``weather_dataset`` turns weather fields
into a map dataset; the test maps (``mapgen.testmaps``) use it too.
"""

from __future__ import annotations

import numpy as np
import xarray as xr

from ..utils.angles import direction_to_uv, uv_to_speed_dir
from ..utils.maps import centred_axis, hourly_times

ATTRIBUTION = "synthetic data (no Open-Meteo)"


def is_synthetic(env) -> bool:
    """Whether a map (an ``Environment`` or a map dataset) was made here, not built from
    weather data: it carries ``ATTRIBUTION`` (``utils.plotting.attribution``)."""
    from ..utils.plotting import attribution
    return attribution(env) == ATTRIBUTION
MARINE = ("wave_height", "wave_direction", "wave_period", "swell_height", "swell_direction",
          "swell_period", "current_u", "current_v")


def wind_sea_m(speed):
    """Significant wave height (m) of a wind sea in equilibrium with ``speed`` (m/s)."""
    return 0.3 + 0.0115 * speed ** 2


def wind_sea_period_s(height_m):
    """Wave period (s) of a wind sea of significant height ``height_m``."""
    return 3.0 + 1.2 * np.sqrt(height_m)


def weather_dataset(data: dict, times, x, y, land: np.ndarray, title: str, cell_km: float,
                    dtype=np.float32, time_step_hours: int | None = None, **attrs) -> xr.Dataset:
    """A map dataset from fields ``[time, y, x]`` (``data``: the weather variables of a
    real map). The marine fields are NaN on ``land``; ``current_speed``, ``land_mask``
    and ``land_fraction`` are added. ``dtype`` None keeps the arrays' own types."""
    marine = np.where(land[None], np.nan, 1.0)
    shape = (len(times), len(y), len(x))
    ds = xr.Dataset({k: (("time", "y", "x"), np.asarray(
        np.broadcast_to(v, shape) * (marine if k in MARINE else 1.0), dtype=dtype))
        for k, v in data.items()}, coords={"time": times, "y": y, "x": x})
    ds["current_speed"] = np.hypot(ds.current_u, ds.current_v)
    ds["land_mask"] = (("y", "x"), land)
    ds["land_fraction"] = (("y", "x"), land.astype(dtype or float))
    ds.attrs.update(title=title, grid_cell_km=cell_km, grid_size=len(x), grid_centre_lat=0.0,
                    grid_centre_lon=0.0)
    if time_step_hours is not None:
        ds.attrs["time_step_hours"] = time_step_hours
    ds.attrs.update(attribution=ATTRIBUTION, **attrs)
    return ds


def synthetic_map(size: int = 30, cell_km: float = 5.0, hours: int = 72,
                  wind_speed: float = 7.0, wind_from_deg: float = 45.0,
                  start: str = "2025-03-01T00:00") -> xr.Dataset:
    """A small made-up map with the same variables as a real one (no network).

    The wind veers 90 degrees and strengthens over the period, a storm with
    high gusts and waves sits in the north-east, and there is a square island
    west of the centre. Used by the tests and by ``sailor-sim view --synthetic``.
    """
    x = centred_axis(size, cell_km)
    y = x.copy()
    times = hourly_times(start, hours)
    frac = np.linspace(0.0, 1.0, hours)[:, None, None]
    xx, yy = np.meshgrid(x, y)
    shape = (hours, size, size)

    speed = np.broadcast_to(wind_speed * (1.0 + 0.5 * frac), shape).copy()
    storm = np.exp(-(((xx - x[-1] * 0.6) ** 2 + (yy - y[-1] * 0.6) ** 2)
                     / (2 * (size * cell_km / 8) ** 2)))
    speed += 14.0 * storm[None] * frac
    wdir = np.broadcast_to((wind_from_deg + 90.0 * frac) % 360.0, shape).copy()
    wind_u, wind_v = direction_to_uv(speed, wdir, "from")
    land = (np.abs(xx + size * cell_km * 0.25) < 2 * cell_km) & (np.abs(yy) < 2 * cell_km)

    wave_h = 0.5 + 0.12 * speed
    data = {
        "wind_speed": speed, "wind_direction": wdir,
        "wind_u": wind_u, "wind_v": wind_v,
        "wind_gusts": speed * 1.4,
        "wave_height": wave_h, "wave_direction": wdir, "wave_period": 6.0,
        "swell_height": 0.8, "swell_direction": 100.0, "swell_period": 10.0,
        "current_u": 0.2, "current_v": 0.1,
    }
    return weather_dataset(data, times, x, y, land, "formal-sailor synthetic map", cell_km, dtype=None)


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
    x = centred_axis(size, cell_km)
    y = x.copy()
    xx, yy = np.meshgrid(x, y)
    half = size * cell_km / 2.0
    tt = np.arange(hours, dtype=float)
    times = hourly_times(start, hours)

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
    bg_e, bg_n = direction_to_uv(bg_speed, ou(90.0, 40.0, 36.0), "from")    # air motion
    shape = (hours, size, size)
    e = np.broadcast_to(bg_e[:, None, None], shape).copy()
    n = np.broadcast_to(bg_n[:, None, None], shape).copy()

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
    speed, wind_from = uv_to_speed_dir(e, n, "from")
    gusts = speed * (1.3 + 0.1 * rng.random(shape))

    core = (-half + jet_at * 2 * half) + 6.0 * np.sin(tt / (24 * 5.0))[:, None, None]
    jet = jet_speed * np.exp(-0.5 * ((xx[None] - core) / (0.24 * half)) ** 2)
    cu = np.full(shape, 0.05)
    cv = 0.1 + jet

    target = wind_sea_m(speed)
    against = np.clip(np.cos(np.radians(wind_from)), 0.0, None) * np.clip(jet / jet_speed, 0, 1)
    target *= 1.0 + 0.5 * against
    hs = np.empty_like(target)
    hs[0] = target[0]
    a = 1.0 - np.exp(-1.0 / 4.0)
    for i in range(1, hours):
        hs[i] = hs[i - 1] + a * (target[i] - hs[i - 1])
    data = {
        "wind_speed": speed, "wind_direction": wind_from,
        "wind_u": e, "wind_v": n, "wind_gusts": gusts,
        "wave_height": hs, "wave_direction": wind_from, "wave_period": wind_sea_period_s(hs),
        "swell_height": (0.8 + 0.3 * np.sin(tt / 50.0))[:, None, None],
        "swell_direction": 100.0, "swell_period": 10.0,
        "current_u": cu, "current_v": cv,
    }
    return weather_dataset(data, times, x, y, land, "formal-sailor synthetic season", cell_km,
                           time_step_hours=1)
