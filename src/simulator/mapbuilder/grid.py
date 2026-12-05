"""Square map grid on a local azimuthal equidistant (AEQD) projection.

The map is N x N cells of ``cell_km`` each, centred on (lat0, lon0). Cells are
laid out in projected kilometres so that they are exactly square; the lat/lon of
every cell centre comes from the inverse projection.

Index convention (used by every [.., N, N] array in the dataset):
    axis -2 is ``y`` (row 0 = southernmost row, increasing northward)
    axis -1 is ``x`` (column 0 = westernmost column, increasing eastward)
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property

import numpy as np
from pyproj import CRS, Transformer

from ..utils.maps import centred_axis


@dataclass(frozen=True)
class GridSpec:
    lat0: float
    lon0: float
    cell_km: float
    size: int

    def __post_init__(self) -> None:
        if not -90 < self.lat0 < 90:
            raise ValueError(f"centre latitude must be in (-90, 90), got {self.lat0}")
        if not -180 <= self.lon0 <= 180:
            raise ValueError(f"centre longitude must be in [-180, 180], got {self.lon0}")
        if self.cell_km <= 0:
            raise ValueError(f"cell size must be positive, got {self.cell_km} km")
        if self.size < 1:
            raise ValueError(f"map size N must be >= 1, got {self.size}")

    @classmethod
    def from_attrs(cls, attrs, *, cell_km: float | None = None, size: int | None = None,
                   centre: tuple[float, float] | None = None) -> GridSpec:
        """The grid of a map, from its attributes (the inverse of ``as_attrs``).
        ``cell_km`` and ``size`` replace the attributes' values; ``centre`` (lat, lon)
        stands in when the map has none. KeyError when a value is missing."""
        if centre is not None and "grid_centre_lat" not in attrs:
            lat, lon = centre
        else:
            lat, lon = attrs["grid_centre_lat"], attrs["grid_centre_lon"]
        return cls(float(lat), float(lon),
                   float(attrs["grid_cell_km"] if cell_km is None else cell_km),
                   int(attrs["grid_size"] if size is None else size))

    # --- projection -------------------------------------------------------
    @property
    def proj4(self) -> str:
        return (f"+proj=aeqd +lat_0={self.lat0} +lon_0={self.lon0} "
                "+datum=WGS84 +units=m +no_defs")

    @cached_property
    def crs(self) -> CRS:
        return CRS.from_proj4(self.proj4)

    @cached_property
    def _to_xy(self) -> Transformer:
        return Transformer.from_crs("EPSG:4326", self.crs, always_xy=True)

    @cached_property
    def _to_lonlat(self) -> Transformer:
        return Transformer.from_crs(self.crs, "EPSG:4326", always_xy=True)

    def project(self, lat, lon) -> tuple[np.ndarray, np.ndarray]:
        """lat/lon (deg) -> projected x/y (km)."""
        x, y = self._to_xy.transform(np.asarray(lon, float), np.asarray(lat, float))
        return np.asarray(x) / 1000.0, np.asarray(y) / 1000.0

    def unproject(self, x_km, y_km) -> tuple[np.ndarray, np.ndarray]:
        """projected x/y (km) -> lat/lon (deg)."""
        lon, lat = self._to_lonlat.transform(
            np.asarray(x_km, float) * 1000.0, np.asarray(y_km, float) * 1000.0
        )
        return np.asarray(lat), np.asarray(lon)

    # --- geometry ---------------------------------------------------------
    @property
    def extent_km(self) -> float:
        return self.size * self.cell_km

    @cached_property
    def x_km(self) -> np.ndarray:
        """Cell-centre x coordinates (km), shape [N]."""
        return centred_axis(self.size, self.cell_km)

    @property
    def y_km(self) -> np.ndarray:
        """Cell-centre y coordinates (km), shape [N]."""
        return self.x_km

    @cached_property
    def centres_latlon(self) -> tuple[np.ndarray, np.ndarray]:
        """Cell-centre (lat, lon), each shape [N, N] indexed [y, x]."""
        xx, yy = np.meshgrid(self.x_km, self.y_km)
        return self.unproject(xx, yy)

    def subcell_latlon(self, k: int) -> tuple[np.ndarray, np.ndarray]:
        """k x k evenly spaced sample points inside every cell.

        Returns (lat, lon), each shape [N, N, k*k].
        """
        offsets = ((np.arange(k) + 0.5) / k - 0.5) * self.cell_km
        ox, oy = np.meshgrid(offsets, offsets)
        xx, yy = np.meshgrid(self.x_km, self.y_km)
        sx = xx[..., None] + ox.ravel()
        sy = yy[..., None] + oy.ravel()
        return self.unproject(sx, sy)

    @cached_property
    def bbox(self) -> tuple[float, float, float, float]:
        """(lat_min, lat_max, lon_min, lon_max) of the map's outer boundary."""
        half = self.extent_km / 2.0
        t = np.linspace(-half, half, 4 * self.size + 1)
        edge_x = np.concatenate([t, t, np.full_like(t, -half), np.full_like(t, half)])
        edge_y = np.concatenate([np.full_like(t, -half), np.full_like(t, half), t, t])
        lat, lon = self.unproject(edge_x, edge_y)
        lon = _unwrap_lon(lon, self.lon0)
        return float(lat.min()), float(lat.max()), float(lon.min()), float(lon.max())

    def as_attrs(self) -> dict:
        return {
            "grid_projection": "azimuthal equidistant (AEQD), WGS84",
            "grid_crs_proj4": self.proj4,
            "grid_crs_wkt": self.crs.to_wkt(),
            "grid_centre_lat": self.lat0,
            "grid_centre_lon": self.lon0,
            "grid_cell_km": self.cell_km,
            "grid_size": self.size,
            "grid_extent_km": self.extent_km,
            "grid_index_convention": "[y, x]; y increases northward, x eastward",
        }


def _unwrap_lon(lon: np.ndarray, ref: float) -> np.ndarray:
    """Shift longitudes into (ref - 180, ref + 180] so bboxes work across the antimeridian."""
    return (np.asarray(lon) - ref + 180.0) % 360.0 - 180.0 + ref


def wrap_lon(lon):
    """Normalise longitudes to [-180, 180)."""
    return (np.asarray(lon) + 180.0) % 360.0 - 180.0
