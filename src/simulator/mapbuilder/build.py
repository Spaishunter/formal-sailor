"""Build one self-contained map dataset (NetCDF) from Open-Meteo or Copernicus data."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import requests
import xarray as xr

from ..utils.angles import direction_to_uv
from . import copernicus as C
from . import fetch as F
from .grid import GridSpec
from .interp import Interpolator, fill_nearest
from .landmask import DEFAULT_LAND_THRESHOLD, MASK_SOURCE, land_fraction, land_mask, samples_per_side
from .sources import ATTRIBUTION, SOURCES, Source

DEFAULT_DATA_DIR = Path("data")
FORMAT_VERSION = "3"
#: provider name -> its sources
PROVIDERS: dict[str, tuple[Source, ...]] = {
    "open-meteo": SOURCES,
    "copernicus": C.COPERNICUS_SOURCES,
}


class CoverageError(ValueError):
    """Requested dates are outside what a data source provides."""


@dataclass(frozen=True)
class BuildParams:
    start: date
    end: date
    lat: float
    lon: float
    cell_km: float
    size: int
    step_hours: int = 1
    land_threshold: float = DEFAULT_LAND_THRESHOLD
    size_y: int | None = None           # rows of a rectangular map; None = square

    def as_dict(self) -> dict:
        return {
            "start": self.start.isoformat(), "end": self.end.isoformat(),
            "lat": self.lat, "lon": self.lon, "cell_km": self.cell_km, "size": self.size,
            "step_hours": self.step_hours, "land_threshold": self.land_threshold,
            **({} if self.size_y is None else {"size_y": self.size_y}),
        }

    def default_filename(self) -> str:
        return (f"map_{self.lat:+.2f}_{self.lon:+.2f}_{self.cell_km:g}km_N{self.size}"
                f"{'' if self.size_y is None else f'x{self.size_y}'}_"
                f"{self.start:%Y%m%d}-{self.end:%Y%m%d}_{self.step_hours}h.nc")


def _as_date(d) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    return date.fromisoformat(str(d))


def check_dates(start: date, end: date, today: date | None = None,
                sources: tuple[Source, ...] = SOURCES) -> None:
    """Fail before any network call if a source does not cover [start, end]."""
    today = today or datetime.now(timezone.utc).date()
    if end < start:
        raise CoverageError(f"end date {end} is before start date {start}")
    if end >= today:
        raise CoverageError(
            f"end date {end} is not in the past: the map builder uses archived data "
            f"only, so the last allowed end date is {today - timedelta(days=1)} (UTC)"
        )
    problems = []
    for s in sources:
        if end > today - timedelta(days=s.lag_days):
            names = ", ".join(v.name for v in s.variables)
            problems.append(
                f"  {s.key} ({names}) from model '{s.model}' is available "
                f"{s.coverage_text()}, i.e. up to {today - timedelta(days=s.lag_days)}; "
                f"requested end {end}"
            )
        elif start < s.available_from:
            names = ", ".join(v.name for v in s.variables)
            problems.append(
                f"  {s.key} ({names}) from model '{s.model}' is available "
                f"{s.coverage_text()}; requested start {start}"
            )
    if problems:
        raise CoverageError("requested dates are outside the data coverage:\n" + "\n".join(problems))


def _header(params: BuildParams, grid: GridSpec) -> list[str]:
    lat_min, lat_max, lon_min, lon_max = grid.bbox
    n_days = (params.end - params.start).days + 1
    return [
        "Map build plan",
        f"  grid: {grid.nx} x {grid.ny} cells of {grid.cell_km:g} km = "
        f"{grid.extent_km:g} x {grid.extent_y_km:g} km, centre ({grid.lat0}, {grid.lon0})",
        f"  extent: lat {lat_min:.3f} .. {lat_max:.3f}, lon {lon_min:.3f} .. {lon_max:.3f}",
        f"  time: {params.start} .. {params.end} ({n_days} days), step {params.step_hours} h",
    ]


def _summary(params: BuildParams, grid: GridSpec, plans: list[F.SourcePlan],
             budget: dict) -> list[str]:
    lines = _header(params, grid)
    finer = []
    for p in plans:
        s = p.source
        ratio = grid.cell_km / s.resolution_km
        lines.append(
            f"  {s.key:<8} {s.model:<20} native ~{s.resolution_km:g} km, cell/source = {ratio:.2f}; "
            f"{len(p.lat)} lattice nodes, {p.n_requests} requests ({p.n_cached} cached), "
            f"{p.uncached_weight:.0f} weighted calls to fetch"
        )
        if ratio < 1:
            finer.append(f"{s.key} ~{s.resolution_km:g} km")
    warnings = []
    if finer:
        warnings.append(
            f"  WARNING: cells ({grid.cell_km:g} km) are finer than the source data "
            f"({', '.join(finer)}): several neighbouring cells share each source node, "
            "so the fields are smoother than reality at cell scale."
        )
    total_req = sum(p.n_requests - p.n_cached for p in plans)
    total_w = sum(p.uncached_weight for p in plans)
    lines.append(
        f"  total: {total_req} API requests to send, {total_w:.0f} weighted calls "
        f"(budget {budget.get('minute', 0):.0f}/min, {budget.get('hour', 0):.0f}/h, "
        f"{budget.get('day', 0):.0f}/day; est. >= {F.eta_minutes(total_w, budget):.0f} min of pacing)"
    )
    return lines + warnings


def _resample_time(raw: F.RawField, step: int) -> tuple[np.ndarray, dict[str, np.ndarray]]:
    if step == 1:
        return raw.times, raw.values
    idx = np.arange(0, len(raw.times), step)
    out = {}
    for v in raw.source.variables:
        a = raw.values[v.name]
        if v.kind == "accumulated":
            # total over the hourly values in (t - step h, t]; the first step
            # only has the hour ending at t available.
            c = np.nancumsum(np.nan_to_num(a, nan=0.0), axis=0)
            lo = np.maximum(idx - step, -1)
            prev = np.where(lo[:, None] >= 0, c[np.maximum(lo, 0)], 0.0)
            s = c[idx] - prev
            any_nan = np.array([np.isnan(a[max(i - step + 1, 0):i + 1]).any(axis=0) for i in idx])
            out[v.name] = np.where(any_nan, np.nan, s)
        else:
            out[v.name] = a[idx]
    return raw.times[idx], out


def _interpolate(raw: F.RawField, grid: GridSpec, times_vals) -> dict[str, np.ndarray]:
    times, vals = times_vals
    sx, sy = grid.project(raw.lat, raw.lon)
    xx, yy = np.meshgrid(grid.x_km, grid.y_km)
    ip = Interpolator(np.c_[sx, sy], np.c_[xx.ravel(), yy.ravel()])
    if ip.outside.any() and not raw.source.marine:
        # Atmospheric data exist everywhere; this would be a lattice bug.
        raise F.OpenMeteoError(
            f"{raw.source.key}: {ip.outside.sum()} cells lie outside the fetched lattice")
    shape = (len(times), grid.ny, grid.nx)
    out = {}
    for v in raw.source.variables:
        if v.kind == "categorical":
            a = ip.categorical(vals[v.name])
        elif v.kind == "direction":
            a = ip.direction(vals[v.name], vals[v.magnitude] if v.magnitude else None)
        else:
            a = ip.scalar(vals[v.name])
        out[v.name] = a.reshape(shape)
    return out


def build_map(start, end, lat: float, lon: float, cell_km: float, size: int,
              step_hours: int = 1, *, out: str | Path | None = None,
              data_dir: str | Path = DEFAULT_DATA_DIR, cache_path: str | Path | None = None,
              land_threshold: float = DEFAULT_LAND_THRESHOLD,
              batch_size: int = F.DEFAULT_BATCH_SIZE, budget: dict | None = None,
              session: requests.Session | None = None, dry_run: bool = False,
              log: Callable[[str], None] = print, today: date | None = None,
              provider: str = "open-meteo", cds_client=None,
              cmems_subset: Callable | None = None, size_y: int | None = None,
              ) -> xr.Dataset | None:
    """Build (and save) the map dataset. Same parameters as ``sailor-map build``.

    ``provider`` is ``"open-meteo"`` (point API, rate-limited) or ``"copernicus"``
    (bulk boxes from ERA5 and Copernicus Marine; ``cds_client`` and
    ``cmems_subset`` can be injected for tests). ``size_y`` makes the map ``size``
    cells wide and ``size_y`` high (None: square).
    Returns the dataset, or None for ``dry_run`` (plan printed, nothing fetched).
    """
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r}; choose from {sorted(PROVIDERS)}")
    sources = PROVIDERS[provider]
    params = BuildParams(_as_date(start), _as_date(end), float(lat), float(lon),
                         float(cell_km), int(size), int(step_hours), float(land_threshold),
                         None if size_y is None else int(size_y))
    if params.step_hours < 1:
        raise ValueError("time step must be >= 1 hour")
    check_dates(params.start, params.end, today, sources)
    data_dir = Path(data_dir)
    grid = GridSpec(params.lat, params.lon, params.cell_km, params.size, params.size_y)

    # --- plan ----------------------------------------------------------------
    # Each item yields (source, raw field, metadata) when called.
    fetchers: list[Callable[[], tuple[Source, F.RawField, dict]]] = []
    if provider == "open-meteo":
        budget = dict(F.DEFAULT_BUDGET if budget is None else budget)
        if session is None:
            session = F.make_session(cache_path or data_dir / "cache" / "open_meteo.sqlite")
        plans = [F.plan_source(s, grid, params.start, params.end, batch_size) for s in sources]
        for p in plans:
            F.mark_cached(p, session)
        for line in _summary(params, grid, plans, budget):
            log(line)
        total_w = sum(p.uncached_weight for p in plans)
        if total_w > budget["day"]:
            raise F.BudgetExceeded(
                f"this map needs {total_w:.0f} weighted calls, more than the daily budget of "
                f"{budget['day']:.0f}. Use fewer cells, larger cells or a shorter date range, "
                "split the date range across days (the cache keeps finished parts), "
                "or use --provider copernicus for bulk downloads."
            )
        limiter = F.RateLimiter(budget)

        def om_fetcher(p: F.SourcePlan):
            def run():
                raw = F.fetch_source(p, session, limiter, log)
                s = p.source
                return s, raw, {
                    "endpoint": s.endpoint, "model": s.model, "description": s.description,
                    "native_resolution_km": s.resolution_km,
                    "available_from": s.available_from.isoformat(),
                    "lattice_nodes_requested": int(len(p.lat)),
                    "native_nodes_used": int(len(raw.lat)),
                    "requests": p.n_requests, "weighted_calls": round(p.weight, 1),
                    "raw_fetched_at": F.summarize_stamps(raw.fetched_at), "notes": s.notes,
                }
            return run

        fetchers = [om_fetcher(p) for p in plans]
    else:
        cache_dir = Path(cache_path) if cache_path else data_dir / "cache" / "copernicus"
        downloads = C.plan_downloads(grid, params.start, params.end, cache_dir)
        for line in _header(params, grid) + C.summary(downloads):
            log(line)
        finer = [s for s in sources if grid.cell_km < s.resolution_km]
        if finer:
            log(f"  WARNING: cells ({grid.cell_km:g} km) are finer than the source data ("
                + ", ".join(f"{s.key} ~{s.resolution_km:g} km" for s in finer)
                + "): the fields are smoother than reality at cell scale.")

        def cop_fetcher(s: Source):
            def run():
                mine = [d for d in downloads if d.source is s]
                paths = [C.download(d, cds_client=cds_client, cmems_subset=cmems_subset, log=log)
                         for d in mine]
                raw = C.to_raw(s, paths, params.start, params.end)
                return s, raw, C.source_meta(s, mine, raw)
            return run

        fetchers = [cop_fetcher(s) for s in sources]
    if dry_run:
        return None

    # --- land ---------------------------------------------------------------
    frac = land_fraction(grid)
    land = land_mask(frac, params.land_threshold)
    water = ~land
    xx, yy = np.meshgrid(grid.x_km, grid.y_km)
    cell_xy = np.c_[xx.ravel(), yy.ravel()]

    # --- fetch + interpolate --------------------------------------------------
    fields: dict[str, np.ndarray] = {}
    fill_masks: dict[str, np.ndarray] = {}
    fill_report: dict[str, dict] = {}
    source_meta: dict[str, dict] = {}
    times = None
    for fetch in fetchers:
        s, raw, meta = fetch()
        _check_not_empty(raw, s)
        t, vals = _resample_time(raw, params.step_hours)
        if times is None:
            times = t
        elif not np.array_equal(times, t):
            raise F.OpenMeteoError(f"{s.key}: time axis differs from the weather time axis")
        grid_vals = _interpolate(raw, grid, (t, vals))
        allowed = water if s.marine else np.ones_like(water)
        group_mask = np.zeros_like(water)
        for v in s.variables:
            a = grid_vals[v.name]
            if s.marine:
                a[:, land] = np.nan  # undefined over land
            a, filled, rep = fill_nearest(a, allowed, cell_xy)
            group_mask |= filled
            fill_report[v.name] = rep.as_dict()
            if rep.unfillable_cell_steps:
                log(f"  WARNING: {v.name}: {rep.unfillable_cell_steps} cell-steps left missing "
                    "(no valid data anywhere on the map at those times)")
            fields[v.name] = a
        fill_masks[s.key] = group_mask
        source_meta[s.key] = meta
        worst = max(fill_report[v.name]["cells"] for v in s.variables)
        log(f"  {s.key}: interpolated from {len(raw.lat)} native nodes; "
            f"filled {worst} cells from nearest valid neighbour")

    ds = _assemble(params, grid, times, frac, land, fields, fill_masks, fill_report,
                   source_meta, provider)
    if not out:
        name = params.default_filename()
        if provider != "open-meteo":
            name = name.replace(".nc", f"_{provider}.nc")
        out = data_dir / "maps" / name
    out = Path(out)
    save_map(ds, out)
    log(f"Saved {out}")
    return ds


def _check_not_empty(raw: F.RawField, s: Source) -> None:
    for v in s.variables:
        if np.isnan(raw.values[v.name]).all():
            raise CoverageError(
                f"{v.name} ({s.model}) returned no data at all for this area and period. "
                f"The source is documented as available {s.coverage_text()}"
                + ("; for marine data the whole area may be land." if s.marine else ".")
            )


def _assemble(params, grid, times, frac, land, fields, fill_masks, fill_report, source_meta,
              provider: str = "open-meteo") -> xr.Dataset:
    from .sources import variable as _variable

    sources = PROVIDERS[provider]

    def variable(name: str):
        return _variable(name, sources)

    lat2d, lon2d = grid.centres_latlon
    dims = ("time", "y", "x")
    data_vars = {
        "land_fraction": (("y", "x"), frac.astype("float32"), {
            "units": "1", "long_name": "fraction of the cell covered by land",
            "source": MASK_SOURCE, "samples_per_cell": samples_per_side(grid.cell_km) ** 2}),
        "land_mask": (("y", "x"), land, {
            "long_name": "impassable land cell",
            "rule": f"land_fraction > {params.land_threshold}"}),
    }
    for name, a in fields.items():
        s, v = variable(name)
        attrs = {"units": v.units, "long_name": v.long_name, "source_model": s.model,
                 "api_variable": v.api_name}
        if v.convention:
            attrs["direction_convention"] = (
                "direction the flow comes from" if v.convention == "from" else "direction the flow goes to")
            attrs["interpolation"] = f"vector components weighted by {v.magnitude}"
        elif v.kind == "categorical":
            attrs["interpolation"] = "nearest source node"
        else:
            attrs["interpolation"] = "linear (Delaunay barycentric) on source nodes"
        if s.marine:
            attrs["over_land"] = "NaN (undefined)"
        attrs["filled_cells"] = fill_report[name]["cells"]
        attrs["filled_cell_steps"] = fill_report[name]["cell_steps"]
        dtype = "float32"
        data_vars[name] = (dims, a.astype(dtype), attrs)
        if v.kind == "direction" and name in ("wind_direction", "current_direction"):
            assert v.magnitude is not None and v.convention is not None
            stem = name.split("_")[0]
            u, w = direction_to_uv(fields[v.magnitude], a, v.convention)
            unit = variable(v.magnitude)[1].units
            data_vars[f"{stem}_u"] = (dims, u.astype(dtype), {
                "units": unit, "long_name": f"eastward {stem} velocity",
                "derived_from": f"{v.magnitude}, {name}"})
            data_vars[f"{stem}_v"] = (dims, w.astype(dtype), {
                "units": unit, "long_name": f"northward {stem} velocity",
                "derived_from": f"{v.magnitude}, {name}"})
    for key, m in fill_masks.items():
        data_vars[f"{key}_filled"] = (("y", "x"), m, {
            "long_name": f"cell had {key} values filled from the nearest valid cell at least once"})

    coords = {
        "time": ("time", times.astype("datetime64[ns]"), {"long_name": "valid time (UTC)"}),
        "y": ("y", grid.y_km, {"units": "km", "long_name": "northing from map centre (AEQD)"}),
        "x": ("x", grid.x_km, {"units": "km", "long_name": "easting from map centre (AEQD)"}),
        "lat": (("y", "x"), lat2d, {"units": "degrees_north", "long_name": "cell-centre latitude"}),
        "lon": (("y", "x"), lon2d, {"units": "degrees_east", "long_name": "cell-centre longitude"}),
    }
    attrs = {
        "title": "formal-sailor map",
        "format_version": FORMAT_VERSION,
        "Conventions": "CF-1.10",
        "build_params": json.dumps(params.as_dict()),
        "time_step_hours": params.step_hours,
        "built_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sources": json.dumps(source_meta),
        "fill_report": json.dumps(fill_report),
        "land_mask_source": MASK_SOURCE,
        "uv_convention": "u/v are geographic east/north components of the motion",
        "provider": provider,
        "attribution": ATTRIBUTION if provider == "open-meteo" else C.ATTRIBUTION,
        "license": "CC BY 4.0 (Open-Meteo data)" if provider == "open-meteo" else C.LICENSE,
        **grid.as_attrs(),
    }
    return xr.Dataset(data_vars, coords, attrs)


def save_map(ds: xr.Dataset, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    encoding = {n: {"zlib": True, "complevel": 4} for n, v in ds.data_vars.items() if v.dtype.kind == "f"}
    ds.to_netcdf(path, engine="h5netcdf", encoding=encoding)
    return path
