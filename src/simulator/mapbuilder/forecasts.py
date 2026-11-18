"""Archived wind forecasts for an existing map (the forecast layer).

``build_forecasts(map_path)`` fetches, for the map's grid and dates, the wind
that was *forecast* one, two, ... days earlier, from Open-Meteo's Previous Runs
API, and writes a dataset with dims ``(lead_day, time, y, x)`` next to the map.
``rhplan.forecast.ArchivedForecast`` reads it: the receding-horizon planner then
plans on the real forecast and sails through the recorded weather.

Facts verified against the live API on 2026-11-16 (see doc/codedoc/reference/open-meteo.md):

* ``<var>_previous_dayN`` at valid time t is the value forecast by the run
  started about N x 24 h before t.
* ``ecmwf_ifs`` (the 9 km model of the maps) returns only nulls for
  ``_previous_dayN``. ``ecmwf_ifs025`` has wind speed but no gusts.
  ``gfs_seamless`` has wind speed, direction and gusts; its grid near the
  Caribbean is a regular 360/3072 deg (0.1171875 deg) lattice.
* The marine API answers ``wave_height_previous_day1`` and the current
  equivalents with 200 and nulls: there are no archived wave or current
  forecasts, so those stay synthetic in the planner.

Lead days without look-ahead: a forecast issued at 00 UTC on day D for an hour
on day D + L must come from a run started by D 00 UTC. ``_previous_dayN`` at an
hour h of day D + L comes from a run started at about D + L + h/24 - N days, so
lead day L stores ``_previous_day(L + 1)`` (a run of D - 1 + h/24 at the latest).
That is up to a day staler than the newest run, and it leaves time for the
hours a real run takes to be published.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Callable

import numpy as np
import xarray as xr

from . import fetch as F
from .build import _interpolate, _resample_time, load_map, save_map
from .grid import GridSpec
from ..utils.angles import direction_to_uv
from .interp import fill_nearest
from .sources import ATTRIBUTION, Source, Variable, regular_lattice

PREVIOUS_RUNS_URL = "https://previous-runs-api.open-meteo.com/v1/forecast"
GFS_STEP_DEG = 360 / 3072        # gfs_seamless grid spacing, probed live
DEFAULT_MODEL = "gfs_seamless"
FIELDS = ("wind_speed", "wind_direction", "wind_gusts", "wind_u", "wind_v")


def forecast_source(max_lead_day: int = 3, model: str = DEFAULT_MODEL) -> Source:
    """A ``Source`` of wind speed, direction and gusts for lead days 0..max_lead_day
    (API ``_previous_day1`` .. ``_previous_day(max_lead_day + 1)``)."""
    if not 0 <= max_lead_day <= 6:
        raise ValueError("max_lead_day must be 0..6 (the API offers previous_day1..7)")
    if model != DEFAULT_MODEL:
        raise ValueError(f"only {DEFAULT_MODEL} has archived wind forecasts with gusts "
                         "(ecmwf_ifs: none; ecmwf_ifs025: no gusts)")
    vs = []
    for lead in range(max_lead_day + 1):
        n = lead + 1
        vs += [
            Variable(f"wind_speed_10m_previous_day{n}", f"wind_speed_L{lead}", "m s-1",
                     f"wind speed at 10 m forecast for lead day {lead}"),
            Variable(f"wind_direction_10m_previous_day{n}", f"wind_direction_L{lead}", "degree",
                     f"wind direction at 10 m (from) forecast for lead day {lead}",
                     kind="direction", magnitude=f"wind_speed_L{lead}", convention="from"),
            Variable(f"wind_gusts_10m_previous_day{n}", f"wind_gusts_L{lead}", "m s-1",
                     f"wind gusts at 10 m forecast for lead day {lead}"),
        ]
    return Source(
        key="forecast", endpoint=PREVIOUS_RUNS_URL, model=model,
        description="NOAA GFS (Open-Meteo Previous Runs API), wind as forecast 1..7 days earlier",
        resolution_km=13.0, available_from=date(2024, 1, 1), variables=tuple(vs),
        lattice=regular_lattice(GFS_STEP_DEG, 0.0), marine=False,
        extra_params={"wind_speed_unit": "ms", "cell_selection": "nearest"},
        notes="lead day L = _previous_day(L+1): a run started by the issue time (00 UTC of day D)")


def default_path(map_path: str | Path) -> Path:
    p = Path(map_path)
    return p.with_name(p.stem + "_forecasts.nc")


def build_forecasts(map_path: str | Path, *, max_lead_day: int = 3, model: str = DEFAULT_MODEL,
                    out: str | Path | None = None, cache_path: str | Path | None = None,
                    batch_size: int = F.DEFAULT_BATCH_SIZE, budget: dict | None = None,
                    session=None, dry_run: bool = False,
                    log: Callable[[str], None] = print) -> xr.Dataset | None:
    """Fetch the archived wind forecasts for the grid and dates of ``map_path``
    and save them (default ``<map>_forecasts.nc``). None for ``dry_run``."""
    truth = load_map(map_path)
    a = truth.attrs
    grid = GridSpec(float(a["grid_centre_lat"]), float(a["grid_centre_lon"]),
                    float(a["grid_cell_km"]), int(a["grid_size"]))
    bp = json.loads(a["build_params"])
    start, end = date.fromisoformat(bp["start"]), date.fromisoformat(bp["end"])
    step = int(a.get("time_step_hours", 1))
    src = forecast_source(max_lead_day, model)
    if start < src.available_from:
        raise ValueError(f"archived forecasts start {src.available_from}; the map starts {start}")
    budget = dict(F.DEFAULT_BUDGET if budget is None else budget)
    if session is None:
        session = F.make_session(cache_path or Path(map_path).resolve().parents[1] / "cache"
                                 / "open_meteo.sqlite")
    plan = F.plan_source(src, grid, start, end, batch_size)
    F.mark_cached(plan, session)
    log(f"Forecast archive plan for {Path(map_path).name}")
    log(f"  {model}: lead days 0..{max_lead_day} (previous_day1..{max_lead_day + 1}), "
        f"{len(plan.lat)} lattice nodes, {plan.n_requests} requests ({plan.n_cached} cached), "
        f"{plan.uncached_weight:.0f} weighted calls to fetch")
    if plan.uncached_weight > budget["day"]:
        raise F.BudgetExceeded(f"needs {plan.uncached_weight:.0f} weighted calls, more than the "
                               f"daily budget of {budget['day']:.0f}")
    if dry_run:
        return None

    raw = F.fetch_source(plan, session, F.RateLimiter(budget), log)
    times, vals = _resample_time(raw, step)
    if not np.array_equal(times.astype("datetime64[h]"), truth["time"].values.astype("datetime64[h]")):
        raise F.OpenMeteoError("the forecast time axis differs from the map's")
    grid_vals = _interpolate(raw, grid, (times, vals))
    xx, yy = np.meshgrid(grid.x_km, grid.y_km)
    allowed = np.ones((grid.size, grid.size), bool)
    leads = np.arange(max_lead_day + 1)
    shape = (leads.size, times.size, grid.size, grid.size)
    data = {f: np.full(shape, np.nan, np.float32) for f in FIELDS}
    filled = np.zeros(shape[:1] + shape[2:], bool)
    report = {}
    for lead in leads:
        for f in ("wind_speed", "wind_direction", "wind_gusts"):
            arr, mask, rep = fill_nearest(grid_vals[f"{f}_L{lead}"], allowed, np.c_[xx.ravel(), yy.ravel()])
            data[f][lead] = arr
            filled[lead] |= mask
            report[f"{f}_L{lead}"] = rep.as_dict()
            if rep.unfillable_cell_steps:
                log(f"  WARNING: {f} lead day {lead}: {rep.unfillable_cell_steps} cell-steps missing "
                    "(no forecast anywhere on the map at those times); the planner falls back to "
                    "the synthetic forecast there")
        u, v = direction_to_uv(data["wind_speed"][lead], data["wind_direction"][lead], "from")
        data["wind_u"][lead], data["wind_v"][lead] = u, v

    units = {"wind_speed": "m s-1", "wind_direction": "degree", "wind_gusts": "m s-1",
             "wind_u": "m s-1", "wind_v": "m s-1"}
    ds = xr.Dataset(
        {f: (("lead_day", "time", "y", "x"), data[f], {"units": units[f]}) for f in FIELDS}
        | {"forecast_filled": (("lead_day", "y", "x"), filled)},
        coords={"lead_day": leads, "time": truth["time"].values, "y": truth["y"].values,
                "x": truth["x"].values})
    ds["wind_direction"].attrs["convention"] = "direction the wind comes FROM, clockwise from north"
    ds.attrs.update(
        title="formal-sailor archived forecasts", map=Path(map_path).name,
        lead_day_definition=("lead day L at a valid time on day D + L is the forecast available at "
                             "00 UTC of day D: API _previous_day(L + 1)"),
        source=json.dumps({"endpoint": src.endpoint, "model": model, "description": src.description,
                           "native_resolution_km": src.resolution_km,
                           "lattice_nodes_requested": int(len(plan.lat)),
                           "native_nodes_used": int(len(raw.lat)), "requests": plan.n_requests,
                           "weighted_calls": round(plan.weight, 1),
                           "raw_fetched_at": F.summarize_stamps(raw.fetched_at)}),
        fill_report=json.dumps(report), attribution=ATTRIBUTION,
        license="CC BY 4.0", uv_convention=a.get("uv_convention", ""),
        **{k: a[k] for k in a if k.startswith("grid_")})
    out = Path(out) if out else default_path(map_path)
    save_map(ds, out)
    log(f"  interpolated from {len(raw.lat)} native nodes; "
        f"filled {int(filled.any(0).sum())} cells from the nearest valid neighbour")
    log(f"Saved {out}")
    return ds
