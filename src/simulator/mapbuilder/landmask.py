"""Land/water mask from the GLOBE 1 km dataset (via ``global-land-mask``).

Mixed-cell rule: every cell is sampled with a k x k grid of points (sample
spacing <= ``MAX_SAMPLE_SPACING_KM``). ``land_fraction`` is the share of samples
that fall on land; a cell is impassable land if
``land_fraction > land_threshold`` (default 0.5, i.e. majority land).
"""

from __future__ import annotations

import math

import numpy as np
from global_land_mask import globe

from .grid import GridSpec, wrap_lon

DEFAULT_LAND_THRESHOLD = 0.5
MAX_SAMPLE_SPACING_KM = 0.5  # half the 1 km GLOBE resolution
MIN_SAMPLES_PER_SIDE = 5
MAX_SAMPLES_PER_SIDE = 40

MASK_SOURCE = "GLOBE 1 km land mask via global-land-mask 1.0.0 (NOAA NGDC)"


def samples_per_side(cell_km: float) -> int:
    k = math.ceil(cell_km / MAX_SAMPLE_SPACING_KM)
    return int(min(max(k, MIN_SAMPLES_PER_SIDE), MAX_SAMPLES_PER_SIDE))


def land_fraction(grid: GridSpec) -> np.ndarray:
    """Fraction of each cell covered by land, shape [N, N], values in [0, 1]."""
    k = samples_per_side(grid.cell_km)
    lat, lon = grid.subcell_latlon(k)
    is_land = globe.is_land(lat.ravel(), wrap_lon(lon.ravel()))
    return is_land.reshape(lat.shape).mean(axis=-1)


def land_mask(fraction: np.ndarray, threshold: float = DEFAULT_LAND_THRESHOLD) -> np.ndarray:
    """True where the cell is land (impassable)."""
    if not 0.0 <= threshold < 1.0:
        raise ValueError(f"land threshold must be in [0, 1), got {threshold}")
    return fraction > threshold


def point_is_land(lat, lon) -> np.ndarray:
    return globe.is_land(np.asarray(lat, float), wrap_lon(np.asarray(lon, float)))
