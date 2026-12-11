"""Archived ECMWF forecasts (wind, gusts, waves, currents) for an existing map.

``build_ecmwf_forecasts(map_path)`` downloads, for the map's box and dates, the
forecasts of the ECMWF IFS from the ECMWF Open Data archive and writes a
dataset with dims ``(lead_day, time, y, x)``, the same layout as the Open-Meteo
wind archive of ``forecasts.py``. ``planners.utils.forecast.ArchivedForecast``
uses every variable it finds there, so the planner plans on the real wind,
wave and current forecasts.

Facts checked against the live archive on 2026-12-06:

* Every IFS run since 2023-01-18 is archived, in the public buckets
  ``s3://ecmwf-forecasts`` (AWS, throttles bursts with "SlowDown") and
  ``gs://ecmwf-open-data`` (Google, no throttling seen); the paths are
  ``YYYYMMDD/HHz/ifs/0p25/{oper,wave}/YYYYMMDDHH0000-{step}h-{stream}-fc.grib2``
  with a JSON-lines ``.index`` beside each file (``param``, ``_offset``,
  ``_length``), so single fields are fetched with an HTTP Range request.
* 00 and 12 UTC runs: steps every 3 h to 144 h, every 6 h to 360 h.
* Global regular 0.25 degree grid, 1440 x 721, latitude 90 to -90, the first
  longitude 180 (so column i is longitude 180 + 0.25 i, wrapped).
* ``oper`` (atmosphere, coupled ocean): ``10u``, ``10v`` (m/s); the gust as the
  maximum 10 m gust since the previous output step, under two names: ``10fg``
  at steps 0..90 (the last 1 h) and 150.. (the last 6 h), ``10fg3`` at steps
  93..144 (the last 3 h), the same in runs of 2025 and 2026; ``sve``, ``svn``
  (surface current east/north, m/s; about 0 over land, no bitmap, so land is
  masked with ``lsm`` > 0.5 of step 0); ``lsm``. Present in the runs of January
  and September 2025 and January 2026.
* ``wave``: ``swh`` (significant height of wind waves and swell), ``mwd``
  (mean direction, from), ``mwp``/``mp2``/``pp1d`` (periods); land is missing
  (bitmap). No separate swell fields in the open set.

No look-ahead: the forecast issued at 00 UTC of day D (the planner's replan
time) is the 12 UTC run of day D - 1, published in the evening of D - 1. An hour
h of lead day L (valid D + L, h) is that run's step 12 + 24 L + h, linear in time
between the archived steps, gusts too. Up to step 90 (lead day 3, 06 UTC)
the gust is a 1 h maximum, like the map's ERA5 gusts; later a 3 h (to 144 h)
and then a 6 h maximum, so the gusts of lead days 3..7 lean high.

Currents are opt-in (``currents=True``, ``--with-currents``): the maps' currents
are Copernicus SMOC ``utotal`` (ocean current + tides + Stokes drift), the IFS
``sve``/``svn`` the ocean model's current alone. On the Atlantic map in the storm
of 24 Jan 2026 the 12 h forecast had a mean east component of -0.03 m/s where the
map has 0.22 m/s (correlation 0.3), while wind, gusts and wave height matched at
0.98-0.99. By default currents stay synthetic.

Not archived here: the wave period (the maps carry VTM10, Tm-1,0, which the
open set lacks; ``mwp`` is Tm01, a different, lower period) and the swell. The
planner takes those from the synthetic fallback, as before.
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import requests
import xarray as xr

from ..utils.angles import bearing_deg, to_components
from ..utils.maps import load_map
from .build import save_map
from .grid import GridSpec, wrap_lon
from .interp import Interpolator, fill_nearest

BASE_URL = "https://storage.googleapis.com/ecmwf-open-data"
FIRST_RUN = date(2023, 1, 18)
RUN_HOUR = 12                       # the run of the day before the issue day
STEP_3H_UNTIL = 144                 # then every 6 h
NI, NJ, RES = 1440, 721, 0.25       # global grid: column i = lon 180 + 0.25 i, row j = lat 90 - 0.25 j
DEFAULT_MAX_LEAD_DAY = 7
ATTRIBUTION = ("Forecasts: ECMWF IFS Open Data (CC BY 4.0), Copyright European Centre for Medium-Range "
               "Weather Forecasts (ECMWF); https://www.ecmwf.int/en/forecasts/datasets/open-data")
# (stream, param) -> name in the raw store
PARAMS = {("oper", "10u"): "u10", ("oper", "10v"): "v10", ("oper", "10fg"): "gust", ("oper", "10fg3"): "gust",
          ("oper", "sve"): "cur_u", ("oper", "svn"): "cur_v",
          ("wave", "swh"): "swh", ("wave", "mwd"): "mwd"}
FIELDS = ("wind_speed", "wind_direction", "wind_gusts", "wind_u", "wind_v", "wave_height",
          "wave_direction", "current_u", "current_v", "current_speed", "current_direction")
CURRENT_FIELDS = ("current_u", "current_v", "current_speed", "current_direction")
UNITS = {"wind_speed": "m s-1", "wind_direction": "degree", "wind_gusts": "m s-1", "wind_u": "m s-1",
         "wind_v": "m s-1", "wave_height": "m", "wave_direction": "degree", "current_u": "m s-1",
         "current_v": "m s-1", "current_speed": "m s-1", "current_direction": "degree"}


class EcmwfError(RuntimeError):
    pass


def available_steps(max_step: int) -> list[int]:
    """The archived steps (h) from 0 up to the first one at or past ``max_step``."""
    out, s = [], 0
    while True:
        out.append(s)
        if s >= max_step:
            return out
        s += 3 if s < STEP_3H_UNTIL else 6


def default_path(map_path: str | Path) -> Path:
    p = Path(map_path)
    return p.with_name(p.stem + "_forecasts_ecmwf.nc")


# --- the box of global grid nodes around the map ----------------------------------------
def node_box(grid: GridSpec, pad: int = 2) -> tuple[np.ndarray, np.ndarray]:
    """(rows, cols) of the global grid covering the map's bbox plus ``pad`` nodes."""
    lat_min, lat_max, lon_min, lon_max = grid.bbox
    j0 = max(int(np.floor((90 - lat_max) / RES)) - pad, 0)
    j1 = min(int(np.ceil((90 - lat_min) / RES)) + pad, NJ - 1)
    i0 = int(np.floor(((lon_min - 180) % 360) / RES)) - pad
    n = int(np.ceil((lon_max - lon_min) / RES)) + 2 * pad + 1
    return np.arange(j0, j1 + 1), (i0 + np.arange(n)) % NI


def node_latlon(rows: np.ndarray, cols: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    lat = 90.0 - RES * rows
    lon = wrap_lon(180.0 + RES * cols)
    LON, LAT = np.meshgrid(lon, lat)
    return LAT.ravel(), LON.ravel()


# --- downloading ------------------------------------------------------------------------
def _url(run: datetime, stream: str, step: int) -> str:
    return (f"{BASE_URL}/{run:%Y%m%d}/{run:%H}z/ifs/0p25/{stream}/"
            f"{run:%Y%m%d%H}0000-{step}h-{stream}-fc")


def _get(session, url: str, headers=None, tries: int = 6) -> bytes:
    for k in range(tries):
        try:
            r = session.get(url, headers=headers or {}, timeout=60)
            if r.status_code in (200, 206):
                return r.content
            if r.status_code == 404:
                raise EcmwfError(f"not in the archive: {url}")
        except requests.RequestException:
            pass
        time.sleep(2 ** k)
    raise EcmwfError(f"failed after {tries} tries: {url}")


def decode_grib(data: bytes) -> np.ndarray:
    """One GRIB2 message -> float [721, 1440], NaN where missing (needs ``eccodes``)."""
    try:
        import eccodes
    except ImportError as exc:                                         # pragma: no cover
        raise EcmwfError("decoding ECMWF GRIB needs eccodes: pip install -e '.[ecmwf]'") from exc
    h = eccodes.codes_new_from_message(data)
    try:
        if (eccodes.codes_get(h, "Ni"), eccodes.codes_get(h, "Nj")) != (NI, NJ):
            raise EcmwfError("unexpected grid (not global 0.25 degree)")
        v = eccodes.codes_get_values(h).astype(float)
        if eccodes.codes_get(h, "bitmapPresent"):
            v[v == eccodes.codes_get(h, "missingValue")] = np.nan
    finally:
        eccodes.codes_release(h)
    return v.reshape(NJ, NI)


def fetch_fields(session, run: datetime, stream: str, step: int, params: list[str]) -> dict[str, np.ndarray]:
    """Global [721, 1440] fields of ``params`` from one file (one Range request each).
    A param missing from the index is left out."""
    base = _url(run, stream, step)
    index = [json.loads(line) for line in _get(session, base + ".index").decode().splitlines() if line.strip()]
    out = {}
    for p in params:
        e = next((x for x in index if x.get("param") == p), None)
        if e is None:
            continue
        lo, n = int(e["_offset"]), int(e["_length"])
        out[p] = decode_grib(_get(session, base + ".grib2", {"Range": f"bytes={lo}-{lo + n - 1}"}))
    return out


def fetch_run(session, run: datetime, steps: list[int], rows, cols, cache: Path | None,
              fetch=fetch_fields, workers: int = 8) -> dict[str, np.ndarray]:
    """The run's fields on the node box: name -> float32 [len(steps), rows, cols], NaN
    where missing, plus ``lsm`` [rows, cols]. Cached per run in ``cache`` (npz)."""
    f = None if cache is None else cache / f"{run:%Y%m%d%H}_s{steps[-1]}_r{rows[0]}-{rows[-1]}_c{cols[0]}-{cols[-1]}.npz"
    if f is not None and f.is_file():
        with np.load(f) as z:
            return {k: z[k] for k in z.files}
    shape = (len(steps), rows.size, cols.size)
    out = {name: np.full(shape, np.nan, np.float32) for name in set(PARAMS.values())}
    jobs = [(stream, k, s) for k, s in enumerate(steps) for stream in ("oper", "wave")]

    def one(job):
        stream, k, s = job
        ps = [p for (st, p) in PARAMS if st == stream] + (["lsm"] if stream == "oper" and s == 0 else [])
        return job, fetch(session, run, stream, s, ps)

    lsm = None
    with ThreadPoolExecutor(workers) as pool:
        for (stream, k, s), got in pool.map(one, jobs):
            for p, arr in got.items():
                box = arr[np.ix_(rows, cols)].astype(np.float32)
                if p == "lsm":
                    lsm = box
                else:
                    out[PARAMS[(stream, p)]][k] = box
    if lsm is None:
        raise EcmwfError(f"run {run:%Y-%m-%d %H} UTC: no land-sea mask at step 0")
    out["lsm"] = lsm
    if f is not None:
        f.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(f, **out)
    return out


# --- from run steps to the map's hours ----------------------------------------------------
def _hourly(steps: np.ndarray, a: np.ndarray, hours: np.ndarray) -> np.ndarray:
    """Linear in time from the run's steps to ``hours`` (h after the run): [len(hours), ...]."""
    k = np.clip(np.searchsorted(steps, hours, side="right") - 1, 0, steps.size - 2)
    w = ((hours - steps[k]) / (steps[k + 1] - steps[k])).reshape(-1, *([1] * (a.ndim - 1)))
    return (1 - w) * a[k] + w * a[k + 1]


def run_to_hours(raw: dict[str, np.ndarray], steps: list[int], hours: np.ndarray) -> dict[str, np.ndarray]:
    """Fields of one run at ``hours`` after its start, on the node box: wind u/v and gusts,
    wave height and direction (as height-weighted components), currents u/v (NaN on land)."""
    s = np.asarray(steps, float)
    land = raw["lsm"] > 0.5
    cu = np.where(land, np.nan, raw["cur_u"])
    cv = np.where(land, np.nan, raw["cur_v"])
    we, wn = to_components(raw["mwd"], raw["swh"])
    return {
        "wind_u": _hourly(s, raw["u10"], hours), "wind_v": _hourly(s, raw["v10"], hours),
        "wind_gusts": _hourly(s, raw["gust"], hours),
        "wave_height": _hourly(s, raw["swh"], hours),
        "wave_e": _hourly(s, we, hours), "wave_n": _hourly(s, wn, hours),
        "current_u": _hourly(s, cu, hours), "current_v": _hourly(s, cv, hours),
    }


# --- the archive --------------------------------------------------------------------------
def build_ecmwf_forecasts(map_path: str | Path, *, max_lead_day: int = DEFAULT_MAX_LEAD_DAY,
                          out: str | Path | None = None, cache_dir: str | Path | None = None,
                          session=None, fetch=fetch_fields, workers: int = 8, dry_run: bool = False,
                          currents: bool = False,
                          log: Callable[[str], None] = print) -> xr.Dataset | None:
    """Download the archived ECMWF forecasts for the grid and dates of ``map_path`` and save
    them (default ``<map>_forecasts_ecmwf.nc``). ``currents`` also archives the IFS surface
    currents (a different quantity from the maps' currents, see the module doc). None for
    ``dry_run``."""
    if not 0 <= max_lead_day <= 13:
        raise ValueError("max_lead_day must be 0..13 (the runs reach 360 h)")
    truth = load_map(map_path)
    a = truth.attrs
    grid = GridSpec.from_attrs(a)
    times = truth["time"].values.astype("datetime64[h]")
    days = np.unique(times.astype("datetime64[D]"))
    runs = [(d - np.timedelta64(1, "D")).astype("datetime64[h]") + np.timedelta64(RUN_HOUR, "h") for d in days]
    if runs[0].astype("datetime64[D]").astype(object) < FIRST_RUN:
        raise ValueError(f"the ECMWF open-data archive starts {FIRST_RUN}; the map starts {days[0]}")
    max_step = RUN_HOUR + 24 * (max_lead_day + 1)
    steps = available_steps(max_step)
    rows, cols = node_box(grid)
    n_files = len(runs) * len(steps) * 2
    log(f"ECMWF forecast archive plan for {Path(map_path).name}")
    log(f"  IFS open data ({BASE_URL}), {len(runs)} runs (12 UTC of the day before each map day), "
        f"lead days 0..{max_lead_day}, steps 0..{steps[-1]} h ({len(steps)} each), "
        f"{rows.size} x {cols.size} grid nodes; {n_files} files, {len(runs) * len(steps) * (len(PARAMS) - 1)} "
        f"fields (~1 MB each, only the box is kept)")
    if dry_run:
        return None

    session = session or requests.Session()
    cache = Path(cache_dir) if cache_dir else Path(map_path).resolve().parents[1] / "cache" / "ecmwf_open_data"
    lat, lon = node_latlon(rows, cols)
    sx, sy = grid.project(lat, lon)
    xx, yy = np.meshgrid(grid.x_km, grid.y_km)
    xy = np.c_[xx.ravel(), yy.ravel()]
    ip = Interpolator(np.c_[sx, sy], xy)
    water = ~truth["land_mask"].values.astype(bool)
    allowed = {"wind": np.ones_like(water), "sea": water}
    leads = np.arange(max_lead_day + 1)
    shape = (leads.size, times.size, grid.ny, grid.nx)
    data = {f: np.full(shape, np.nan, np.float32) for f in FIELDS}
    hour_of_day = (times - times.astype("datetime64[D]")).astype(int)
    day_index = np.searchsorted(days, times.astype("datetime64[D]"))
    t0 = time.time()
    for r, run in enumerate(runs):
        raw = fetch_run(session, run.astype(object).replace(tzinfo=None), steps, rows, cols, cache, fetch, workers)
        for lead in leads:
            sel = np.flatnonzero(day_index == r + lead)              # map hours on day D + L
            if sel.size == 0:
                continue
            hours = (RUN_HOUR + 24 * lead + hour_of_day[sel]).astype(float)
            f = run_to_hours(raw, steps, hours)
            T = sel.size
            on = {k: ip.scalar(v.reshape(T, -1)).reshape(T, grid.ny, grid.nx) for k, v in f.items()}
            u, v = on["wind_u"], on["wind_v"]
            data["wind_u"][lead, sel], data["wind_v"][lead, sel] = u, v
            data["wind_speed"][lead, sel] = np.hypot(u, v)
            data["wind_direction"][lead, sel] = bearing_deg(-u, -v)              # from
            data["wind_gusts"][lead, sel] = np.maximum(on["wind_gusts"], np.hypot(u, v))
            data["wave_height"][lead, sel] = on["wave_height"]
            data["wave_direction"][lead, sel] = bearing_deg(on["wave_e"], on["wave_n"])
            cu, cv = on["current_u"], on["current_v"]
            data["current_u"][lead, sel], data["current_v"][lead, sel] = cu, cv
            data["current_speed"][lead, sel] = np.hypot(cu, cv)
            data["current_direction"][lead, sel] = bearing_deg(cu, cv)           # to
        log(f"  run {r + 1}/{len(runs)} {str(run)[:13]}:00 UTC done ({time.time() - t0:.0f} s)")

    filled = np.zeros((leads.size, grid.ny, grid.nx), bool)
    report = {}
    fields = FIELDS if currents else tuple(f for f in FIELDS if f not in CURRENT_FIELDS)
    for f in fields:
        kind = "wind" if f.startswith("wind") else "sea"
        for lead in leads:
            arr, mask, rep = fill_nearest(data[f][lead], allowed[kind], xy)
            data[f][lead] = arr
            filled[lead] |= mask
            report[f"{f}_L{lead}"] = rep.as_dict()
            if rep.unfillable_cell_steps:
                log(f"  WARNING: {f} lead day {lead}: {rep.unfillable_cell_steps} cell-steps missing; the "
                    "planner falls back to the synthetic forecast there")
    ds = xr.Dataset(
        {f: (("lead_day", "time", "y", "x"), data[f], {"units": UNITS[f]}) for f in fields}
        | {"forecast_filled": (("lead_day", "y", "x"), filled)},
        coords={"lead_day": leads, "time": truth["time"].values, "y": truth["y"].values,
                "x": truth["x"].values})
    ds["wind_direction"].attrs["convention"] = "direction the wind comes FROM, clockwise from north"
    ds["wave_direction"].attrs["convention"] = "direction the waves come FROM, clockwise from north"
    if currents:
        ds["current_direction"].attrs["convention"] = "direction the current flows TO, clockwise from north"
    ds["wind_gusts"].attrs["long_name"] = ("ECMWF maximum 10 m gust since the previous output step: 1 h to "
                                           "step 90 (like the map's ERA5 gusts), 3 h to 144, then 6 h")
    ds.attrs.update(
        title="formal-sailor archived forecasts", map=Path(map_path).name,
        lead_day_definition=("lead day L at hour h of day D + L is the 12 UTC run of day D - 1 at step "
                             "12 + 24 L + h (the newest run published by the issue time, 00 UTC of day D)"),
        source=json.dumps({"provider": "ecmwf-open-data", "url": BASE_URL, "model": "IFS 0.25 deg (oper, wave)",
                           "params": [f"{s}:{p}" for s, p in PARAMS], "runs": len(runs),
                           "steps": [steps[0], steps[-1]], "nodes": [int(rows.size), int(cols.size)],
                           "not_archived": "wave_period (map: VTM10), swell" + ("" if currents else ", currents")
                                           + ": synthetic fallback",
                           "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}),
        fill_report=json.dumps(report), attribution=ATTRIBUTION, license="CC BY 4.0",
        **{k: a[k] for k in a if k.startswith("grid_")})
    out = Path(out) if out else default_path(map_path)
    save_map(ds, out)
    log(f"  filled {int(filled.any(0).sum())} cells from the nearest valid neighbour")
    log(f"Saved {out}")
    return ds
