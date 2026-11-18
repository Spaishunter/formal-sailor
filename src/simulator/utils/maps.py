"""Loading and joining map datasets (the files ``sailor-map build`` writes)."""

from __future__ import annotations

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


def map_extent(half_extent_km: float) -> list[float]:
    """``[west, east, south, north]`` in km from the centre, for ``imshow(extent=...)``."""
    h = half_extent_km
    return [-h, h, -h, h]
