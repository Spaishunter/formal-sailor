"""Loading and joining map datasets (the files ``sailor-map build`` writes)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import xarray as xr


def load_map(path) -> xr.Dataset:
    """Load a map fully into memory, with ``land_mask`` as bool (NetCDF stores it
    as an integer)."""
    ds = xr.load_dataset(path)
    if "land_mask" in ds:
        ds["land_mask"] = ds["land_mask"].astype(bool)
    return ds


def concat_maps(maps: list[xr.Dataset]) -> xr.Dataset:
    """Join maps along time. The grids must be identical and the times must
    follow each other at the same step; overlapping hours are taken once."""
    first = maps[0]
    for m in maps[1:]:
        for k in ("x", "y"):
            if not np.array_equal(m[k].values, first[k].values):
                raise ValueError("maps have different grids")
        if not np.array_equal(m.land_mask.values, first.land_mask.values):
            raise ValueError("maps have different land masks")
    static = [v for v in first.data_vars if "time" not in first[v].dims]
    timed = [m.drop_vars(static) for m in maps]
    ds = xr.concat(timed, dim="time", data_vars="minimal", coords="minimal", compat="override",
                   join="override")
    _, keep = np.unique(ds.time.values, return_index=True)
    ds = ds.isel(time=np.sort(keep))
    step = np.diff(ds.time.values)
    if step.size and (step != step[0]).any():
        raise ValueError("the maps leave gaps in time")
    for v in static:
        ds[v] = first[v]
    ds.attrs = dict(first.attrs, title=f"{first.attrs.get('title', 'map')} (joined {len(maps)} maps)")
    return ds


def centred_axis(size: int, cell_km: float) -> np.ndarray:
    """Cell centres (km) of a ``size``-cell axis centred on 0: the ``x`` and ``y`` of a map."""
    return (np.arange(size) - (size - 1) / 2.0) * float(cell_km)


def hourly_times(start, hours) -> np.ndarray:
    """``datetime64[ns]`` times at whole hours from ``start``: ``hours`` steps, or
    the given hour offsets when ``hours`` is an array."""
    offsets = np.arange(hours) if np.ndim(hours) == 0 else np.asarray(hours).astype(int)
    return np.datetime64(start, "ns") + offsets * np.timedelta64(1, "h")


def map_extent(half_extent_km: float, half_extent_y_km: float | None = None) -> list[float]:
    """``[west, east, south, north]`` in km from the centre, for ``imshow(extent=...)``.
    ``half_extent_y_km`` defaults to ``half_extent_km`` (a square map)."""
    h = half_extent_km
    hy = h if half_extent_y_km is None else half_extent_y_km
    return [-h, h, -hy, hy]


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """The sha256 of a file (hex), read in chunks: how the evaluation configs pin a map."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()
