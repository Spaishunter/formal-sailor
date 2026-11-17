"""Bulk provider: ERA5 (Copernicus Climate Data Store) for weather, Copernicus
Marine for waves and currents.

Each dataset is downloaded once per map as one bounding-box NetCDF file (one
file per calendar month for ERA5) and kept in ``data/cache/copernicus/``. The
files are then turned into the same :class:`~.fetch.RawField` the Open-Meteo
path produces, so time resampling, interpolation, coastal fill, fill reports
and the saved dataset are shared with ``build.py``.

Needs ``pip install -e ".[copernicus]"`` and two free accounts:
- CDS: a personal access token in ``~/.cdsapirc`` and the ERA5 licence accepted;
- Copernicus Marine: ``copernicusmarine login``.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import tempfile
import zipfile
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import xarray as xr

from .fetch import RawField
from .grid import GridSpec
from .sources import Source, Variable, variable

CDS_DATASET = "reanalysis-era5-single-levels"
WAVES_DATASET = "cmems_mod_glo_wav_anfc_0.083deg_PT3H-i"
CURRENTS_DATASET = "cmems_mod_glo_phy_anfc_merged-uv_PT1H-i"
ERA5_STEP_DEG = 0.25
CMEMS_STEP_DEG = 1.0 / 12.0

ATTRIBUTION = (
    "Generated using Copernicus Climate Change Service information (ERA5 hourly data on "
    "single levels, doi:10.24381/cds.adbb2d47) and E.U. Copernicus Marine Service "
    "information (global wave and physics analysis and forecast products). "
    "Neither the European Commission nor ECMWF/Mercator Ocean is responsible for any use "
    "of this information."
)
LICENSE = ("Copernicus data licences (C3S licence for ERA5, Copernicus Marine Service "
           "licence); free use with attribution")


class CopernicusError(RuntimeError):
    """A download failed (missing credentials, licence not accepted, service error)."""


def _no_lattice(*_):  # pragma: no cover - bulk sources are downloaded as boxes
    raise NotImplementedError("Copernicus sources are downloaded as bounding boxes")


def _like(name: str, api_name: str, **changes) -> Variable:
    """Reuse the output name, units and long name of the Open-Meteo variable."""
    return replace(variable(name)[1], api_name=api_name, **changes)


ERA5_WEATHER = Source(
    key="weather", endpoint=f"Copernicus CDS: {CDS_DATASET}", model="era5",
    description="ECMWF ERA5 hourly reanalysis on single levels, 0.25 deg",
    resolution_km=27.8, available_from=date(1940, 1, 1),
    variables=(
        _like("wind_speed", "10m_u/v_component_of_wind (u10, v10)"),
        _like("wind_direction", "10m_u/v_component_of_wind (u10, v10)"),
        _like("wind_gusts", "10m_wind_gust_since_previous_post_processing (fg10)",
              long_name="wind gusts at 10 m (maximum over the preceding hour)"),
        _like("pressure_msl", "mean_sea_level_pressure (msl)"),
        _like("precipitation", "total_precipitation (tp)"),
    ),
    lattice=_no_lattice, marine=False, lag_days=6,
    notes="ERA5 has no weather_code; the variable is absent from these maps. "
          "msl converted Pa -> hPa, tp m -> mm.",
)

CMEMS_WAVES = Source(
    key="waves", endpoint=f"Copernicus Marine: {WAVES_DATASET}", model="mfwam (cmems)",
    description="Meteo-France MFWAM global wave analysis, 1/12 deg, 3-hourly",
    resolution_km=9.3, available_from=date(2022, 11, 2),
    variables=(
        _like("wave_height", "VHM0"),
        _like("wave_direction", "VMDR"),
        _like("wave_period", "VTM10"),
        _like("swell_height", "VHM0_SW1"),
        _like("swell_direction", "VMDR_SW1"),
        _like("swell_period", "VTM01_SW1"),
    ),
    lattice=_no_lattice, marine=True,
    notes="3-hourly values interpolated linearly in time to hourly (directions via "
          "height-weighted vector components); wave_period is VTM10, the swell is the "
          "primary swell partition.",
)

CMEMS_CURRENTS = Source(
    key="currents", endpoint=f"Copernicus Marine: {CURRENTS_DATASET}",
    model="smoc (cmems)",
    description="Mercator SMOC surface currents (total: Eulerian + tide + Stokes drift), "
                "1/12 deg, hourly",
    resolution_km=9.3, available_from=date(2020, 11, 1),
    variables=(
        _like("current_speed", "utotal, vtotal"),
        _like("current_direction", "utotal, vtotal"),
    ),
    lattice=_no_lattice, marine=True,
)

COPERNICUS_SOURCES: tuple[Source, ...] = (ERA5_WEATHER, CMEMS_WAVES, CMEMS_CURRENTS)


# --- planning -----------------------------------------------------------------
@dataclass(frozen=True)
class Download:
    """One file to download: an ERA5 month or a Copernicus Marine subset."""

    source: Source
    service: str            # "cds" or "cmems"
    request: dict
    path: Path
    est_mb: float

    @property
    def cached(self) -> bool:
        return self.path.exists()


def _box(grid: GridSpec, step: float) -> tuple[float, float, float, float]:
    """Grid bbox padded by two native steps and snapped outward to the native grid."""
    lat_min, lat_max, lon_min, lon_max = grid.bbox
    s = np.floor((lat_min - 2 * step) / step) * step
    n = np.ceil((lat_max + 2 * step) / step) * step
    w = np.floor((lon_min - 2 * step) / step) * step
    e = np.ceil((lon_max + 2 * step) / step) * step
    if w < -180 or e > 180:
        raise ValueError("maps crossing the antimeridian are not supported by the "
                         "Copernicus provider")
    return float(max(s, -90)), float(min(n, 90)), float(w), float(e)


def _name(prefix: str, request: dict) -> str:
    h = hashlib.sha1(json.dumps(request, sort_keys=True).encode()).hexdigest()[:12]
    return f"{prefix}_{h}.nc"


def _months(start: date, end: date):
    d = date(start.year, start.month, 1)
    while d <= end:
        last = date(d.year, d.month, calendar.monthrange(d.year, d.month)[1])
        yield max(d, start), min(last, end)
        d = last + timedelta(days=1)


def plan_downloads(grid: GridSpec, start: date, end: date, cache_dir: Path) -> list[Download]:
    cache_dir = Path(cache_dir)
    out: list[Download] = []

    s, n, w, e = _box(grid, ERA5_STEP_DEG)
    pts = ((n - s) / ERA5_STEP_DEG + 1) * ((e - w) / ERA5_STEP_DEG + 1)
    for lo, hi in _months(start, end):
        req = {
            "product_type": ["reanalysis"],
            "variable": ["10m_u_component_of_wind", "10m_v_component_of_wind",
                         "10m_wind_gust_since_previous_post_processing",
                         "mean_sea_level_pressure", "total_precipitation"],
            "year": [f"{lo.year}"], "month": [f"{lo.month:02d}"],
            "day": [f"{d:02d}" for d in range(lo.day, hi.day + 1)],
            "time": [f"{h:02d}:00" for h in range(24)],
            "data_format": "netcdf", "download_format": "unarchived",
            "area": [n, w, s, e],
        }
        hours = 24 * (hi - lo).days + 24
        out.append(Download(ERA5_WEATHER, "cds", req,
                            cache_dir / _name(f"era5_{lo:%Y%m}", req),
                            pts * hours * 5 * 4 / 1e6))

    s, n, w, e = _box(grid, CMEMS_STEP_DEG)
    pts = ((n - s) / CMEMS_STEP_DEG + 1) * ((e - w) / CMEMS_STEP_DEG + 1)
    days = (end - start).days + 1
    t0 = f"{start:%Y-%m-%d}T00:00:00"
    common = {"minimum_longitude": w, "maximum_longitude": e,
              "minimum_latitude": s, "maximum_latitude": n,
              "start_datetime": t0, "coordinates_selection_method": "outside"}
    waves = {**common, "dataset_id": WAVES_DATASET,
             "variables": [v.api_name for v in CMEMS_WAVES.variables],
             # one extra day so the last hours (after 21:00) are bracketed
             "end_datetime": f"{end + timedelta(days=1):%Y-%m-%d}T00:00:00"}
    out.append(Download(CMEMS_WAVES, "cmems", waves, cache_dir / _name("cmems_waves", waves),
                        pts * (8 * days + 1) * 6 * 4 / 1e6))
    cur = {**common, "dataset_id": CURRENTS_DATASET, "variables": ["utotal", "vtotal"],
           "end_datetime": f"{end:%Y-%m-%d}T23:00:00",
           "minimum_depth": 0.0, "maximum_depth": 1.0}
    out.append(Download(CMEMS_CURRENTS, "cmems", cur, cache_dir / _name("cmems_currents", cur),
                        pts * 24 * days * 2 * 4 / 1e6))
    return out


def summary(downloads: list[Download]) -> list[str]:
    lines = []
    for s in COPERNICUS_SOURCES:
        ds = [d for d in downloads if d.source is s]
        todo = [d for d in ds if not d.cached]
        lines.append(
            f"  {s.key:<8} {s.model:<14} native ~{s.resolution_km:g} km; {len(ds)} file(s) "
            f"({len(ds) - len(todo)} cached), ~{sum(d.est_mb for d in todo):.0f} MB to download")
    total = sum(d.est_mb for d in downloads if not d.cached)
    lines.append(f"  total: {sum(not d.cached for d in downloads)} downloads, ~{total:.0f} MB "
                 "(uncompressed estimate); no per-point quota")
    return lines


# --- downloading ----------------------------------------------------------------
def _cds_client():
    try:
        import cdsapi
    except ImportError as exc:
        raise CopernicusError('ERA5 needs cdsapi: pip install -e ".[copernicus]"') from exc
    try:
        return cdsapi.Client(quiet=True, progress=False)
    except Exception as exc:  # cdsapi raises a bare Exception without a key
        raise CopernicusError(
            "no CDS credentials. Create a free account at https://cds.climate.copernicus.eu, "
            "accept the ERA5 licence on the dataset's download page, and put\n"
            "  url: https://cds.climate.copernicus.eu/api\n  key: <your personal access token>\n"
            f"into ~/.cdsapirc ({exc})") from exc


def _cmems_subset():
    try:
        import copernicusmarine
    except ImportError as exc:
        raise CopernicusError(
            'Copernicus Marine needs copernicusmarine: pip install -e ".[copernicus]"') from exc
    return copernicusmarine.subset


def download(d: Download, *, cds_client=None, cmems_subset: Callable | None = None,
             log: Callable[[str], None] = print) -> Path:
    """Download ``d`` into its cache path unless it is already there."""
    if d.cached:
        return d.path
    d.path.parent.mkdir(parents=True, exist_ok=True)
    tmp = d.path.parent / f"partial_{d.path.name}"
    log(f"  downloading {d.source.key} -> {d.path.name} (~{d.est_mb:.0f} MB)")
    try:
        if d.service == "cds":
            client = cds_client or _cds_client()
            client.retrieve(CDS_DATASET, d.request, str(tmp))
            _merge_zip(tmp)
        else:
            subset = cmems_subset or _cmems_subset()
            subset(**d.request, output_directory=str(tmp.parent), output_filename=tmp.name,
                   overwrite=True, disable_progress_bar=True)
    except CopernicusError:
        raise
    except Exception as exc:
        hint = ("check ~/.cdsapirc and that the ERA5 licence is accepted" if d.service == "cds"
                else "run `copernicusmarine login` once to store your credentials")
        raise CopernicusError(f"{d.source.key} download failed ({hint}): {exc}") from exc
    tmp.rename(d.path)
    return d.path


def _merge_zip(path: Path) -> None:
    """CDS returns a zip when variables have different step types; merge to one file."""
    if not zipfile.is_zipfile(path):
        return
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
        parts = [xr.load_dataset(z.extract(name, tmp), engine="h5netcdf")
                 for name in z.namelist() if name.endswith(".nc")]
    merged = xr.merge(parts, compat="override", join="outer")
    path.unlink()
    merged.to_netcdf(path, engine="h5netcdf")


# --- conversion to RawField ---------------------------------------------------------
def _open(paths: list[Path]) -> xr.Dataset:
    parts = []
    for p in paths:
        ds = xr.load_dataset(p, engine="h5netcdf")
        ren = {k: v for k, v in {"valid_time": "time", "latitude": "lat",
                                 "longitude": "lon"}.items() if k in ds.dims or k in ds.coords}
        ds = ds.rename(ren)
        for dim in ("depth", "number", "expver"):
            if dim in ds.dims:
                ds = ds.isel({dim: 0})
        parts.append(ds.drop_vars([c for c in ("depth", "number", "expver") if c in ds.coords]))
    ds = xr.concat(parts, dim="time") if len(parts) > 1 else parts[0]
    return ds.sortby("time")


def _hourly(src_t: np.ndarray, a: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Linear interpolation in time of a [Ts, P] array onto hourly ``target`` times.

    Targets outside the source times become NaN (never extrapolated).
    """
    ts = (src_t - target[0]) / np.timedelta64(1, "h")
    tt = np.arange(target.size, dtype=float)
    if ts.size == 1:
        out = np.full((tt.size, a.shape[1]), np.nan, np.float32)
        out[tt == ts[0]] = a[0]
        return out
    i0 = np.clip(np.searchsorted(ts, tt, side="right") - 1, 0, ts.size - 2)
    w = ((tt - ts[i0]) / (ts[i0 + 1] - ts[i0]))[:, None]
    out = (a[i0] * (1 - w) + a[i0 + 1] * w).astype(np.float32)
    out[(tt < ts[0]) | (tt > ts[-1])] = np.nan
    return out


def _speed_dir(u: np.ndarray, v: np.ndarray, convention: str) -> tuple[np.ndarray, np.ndarray]:
    """Speed and compass direction from east/north motion components."""
    speed = np.hypot(u, v)
    sign = -1.0 if convention == "from" else 1.0
    deg = np.degrees(np.arctan2(sign * u, sign * v)) % 360.0
    return speed.astype(np.float32), deg.astype(np.float32)


def to_raw(source: Source, paths: list[Path], start: date, end: date) -> RawField:
    """Convert downloaded files of one source into a RawField on hourly times."""
    ds = _open(paths)
    target = np.arange(np.datetime64(f"{start:%Y-%m-%d}T00", "h"),
                       np.datetime64(f"{end + timedelta(days=1):%Y-%m-%d}T00", "h"))
    lat2d, lon2d = np.meshgrid(ds["lat"].values, ds["lon"].values, indexing="ij")
    src_t = ds["time"].values.astype("datetime64[h]")

    def flat(name: str) -> np.ndarray:
        a = ds[name].transpose("time", "lat", "lon").values.astype(np.float32)
        return a.reshape(a.shape[0], -1)

    values: dict[str, np.ndarray] = {}
    if source is ERA5_WEATHER:
        sel = np.isin(src_t, target)
        if sel.sum() != target.size:
            missing = np.setdiff1d(target, src_t)
            raise CopernicusError(f"ERA5 files lack {missing.size} hours, first {missing[0]}")
        idx = np.searchsorted(src_t, target)
        u, v = flat("u10")[idx], flat("v10")[idx]
        values["wind_speed"], values["wind_direction"] = _speed_dir(u, v, "from")
        values["wind_gusts"] = flat("fg10")[idx]
        values["pressure_msl"] = flat("msl")[idx] / 100.0           # Pa -> hPa
        values["precipitation"] = flat("tp")[idx] * 1000.0          # m -> mm
    elif source is CMEMS_WAVES:
        def interp_dir(dir_name: str, h: np.ndarray) -> np.ndarray:
            rad = np.radians(flat(dir_name))
            east = _hourly(src_t, h * np.sin(rad), target)
            north = _hourly(src_t, h * np.cos(rad), target)
            return (np.degrees(np.arctan2(east, north)) % 360.0).astype(np.float32)

        hs, sw = flat("VHM0"), flat("VHM0_SW1")
        values["wave_height"] = _hourly(src_t, hs, target)
        values["wave_direction"] = interp_dir("VMDR", hs)
        values["wave_period"] = _hourly(src_t, flat("VTM10"), target)
        values["swell_height"] = _hourly(src_t, sw, target)
        values["swell_direction"] = interp_dir("VMDR_SW1", sw)
        values["swell_period"] = _hourly(src_t, flat("VTM01_SW1"), target)
    elif source is CMEMS_CURRENTS:
        u = _hourly(src_t, flat("utotal"), target)
        v = _hourly(src_t, flat("vtotal"), target)
        values["current_speed"], values["current_direction"] = _speed_dir(u, v, "to")
    else:
        raise ValueError(f"not a Copernicus source: {source.key}")

    stamps = [datetime.fromtimestamp(p.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
              for p in paths]
    return RawField(source, target, lat2d.ravel(), lon2d.ravel(), values, stamps)


def source_meta(source: Source, downloads: list[Download], raw: RawField) -> dict:
    """Entry of the dataset's ``sources`` attribute."""
    return {
        "endpoint": source.endpoint, "model": source.model, "description": source.description,
        "native_resolution_km": source.resolution_km,
        "available_from": source.available_from.isoformat(),
        "native_nodes_used": int(len(raw.lat)),
        "files": [d.path.name for d in downloads],
        "raw_fetched_at": (f"{min(raw.fetched_at)} .. {max(raw.fetched_at)}"
                           if raw.fetched_at else ""),
        "notes": source.notes,
    }
