"""Registry of the Open-Meteo data sources used by the map builder.

Each ``Source`` pins one model on one endpoint, so its native grid (and hence
the fetch lattice) and its date coverage are known. To add a source later (e.g.
the forecast layer), add another ``Source`` here.

Facts verified against the API on 2026-11-13:
* ECMWF IFS on archive-api is the O1280 reduced Gaussian grid: rows every
  90/1280 deg of latitude, ring i (counted from the pole) has 4*i + 16 points.
* MeteoFrance MFWAM / SMOC on marine-api use a regular 1/12 deg grid with
  nodes at (k + 0.5)/12 deg. MFWAM is natively 3-hourly; Open-Meteo returns
  it interpolated to hourly.
* The marine API answers out-of-coverage dates with HTTP 200 and all-null
  values, so coverage must be checked here, not inferred from errors.
* ``wind_speed_unit=ms`` also sets the unit of ``ocean_current_velocity``.
* ``cell_selection=nearest`` for every source: the default (``land``) moves sea
  points onto land nodes and ``sea`` moves land points onto sea nodes, both
  creating duplicates. With ``nearest`` each lattice point is its own native
  node; marine nodes the model treats as land come back as nulls (NaN) and are
  handled by the nearest-valid fill.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Literal

import numpy as np

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"

ATTRIBUTION = (
    "Weather and marine data by Open-Meteo.com (https://open-meteo.com/), "
    "licensed under CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/)."
)

Kind = Literal["scalar", "direction", "categorical", "accumulated"]


@dataclass(frozen=True)
class Variable:
    api_name: str
    name: str  # name in the output dataset
    units: str
    long_name: str
    kind: Kind = "scalar"
    # For directions: the output variable whose value weights the direction
    # vector during interpolation, and whether the angle says where the flow
    # comes FROM (meteorological) or goes TO (oceanographic).
    magnitude: str | None = None
    convention: Literal["from", "to"] | None = None


Lattice = Callable[[float, float, float, float], tuple[np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class Source:
    key: str  # dataset group: weather / waves / currents
    endpoint: str
    model: str
    description: str
    resolution_km: float  # nominal native spacing
    available_from: date
    variables: tuple[Variable, ...]
    lattice: Lattice
    marine: bool  # undefined over land
    extra_params: dict = field(default_factory=dict)
    notes: str = ""
    #: newest allowed end date is today minus this many days (archive delay)
    lag_days: int = 1

    def coverage_text(self) -> str:
        last = "yesterday" if self.lag_days == 1 else f"{self.lag_days} days before today"
        return f"{self.available_from.isoformat()} to {last} (UTC)"


# --- native lattices ------------------------------------------------------
def _span(lo: float, hi: float, step: float, offset: float) -> np.ndarray:
    """Nodes offset + k*step covering [lo, hi] plus one node beyond each side."""
    k0 = math.floor((lo - offset) / step) - 1
    k1 = math.ceil((hi - offset) / step) + 1
    return offset + step * np.arange(k0, k1 + 1)


def regular_lattice(step_deg: float, offset_deg: float) -> Lattice:
    def make(lat_min, lat_max, lon_min, lon_max):
        lats = _span(lat_min, lat_max, step_deg, offset_deg)
        lons = _span(lon_min, lon_max, step_deg, offset_deg)
        la, lo = np.meshgrid(lats, lons, indexing="ij")
        return la.ravel(), lo.ravel()

    return make


O1280_DLAT = 90.0 / 1280.0


def o1280_lattice(lat_min, lat_max, lon_min, lon_max):
    """Approximate nodes of the ECMWF O1280 octahedral reduced Gaussian grid."""
    lats, lons = [], []
    for lat in _span(lat_min, lat_max, O1280_DLAT, 90.0 - 0.5 * O1280_DLAT):
        ring = round((90.0 - abs(lat)) / O1280_DLAT + 0.5)
        dlon = 360.0 / (4 * ring + 16)
        row = _span(lon_min, lon_max, dlon, 0.0)
        lats.append(np.full(row.shape, lat))
        lons.append(row)
    return np.concatenate(lats), np.concatenate(lons)


# --- sources ----------------------------------------------------------------
WEATHER = Source(
    key="weather",
    endpoint=ARCHIVE_URL,
    model="ecmwf_ifs",
    description="ECMWF IFS HRES 9 km (Open-Meteo historical weather API)",
    resolution_km=9.0,
    available_from=date(2017, 1, 1),
    lattice=o1280_lattice,
    marine=False,
    extra_params={"wind_speed_unit": "ms", "cell_selection": "nearest"},
    variables=(
        Variable("wind_speed_10m", "wind_speed", "m s-1", "wind speed at 10 m"),
        Variable(
            "wind_direction_10m", "wind_direction", "degree",
            "wind direction at 10 m (direction the wind comes from, clockwise from north)",
            kind="direction", magnitude="wind_speed", convention="from",
        ),
        Variable("wind_gusts_10m", "wind_gusts", "m s-1", "wind gusts at 10 m"),
        Variable("pressure_msl", "pressure_msl", "hPa", "mean sea-level pressure"),
        Variable(
            "precipitation", "precipitation", "mm",
            "precipitation total over the preceding step", kind="accumulated",
        ),
        Variable(
            "weather_code", "weather_code", "1", "WMO weather interpretation code",
            kind="categorical",
        ),
    ),
)

WAVES = Source(
    key="waves",
    endpoint=MARINE_URL,
    model="meteofrance_wave",
    description="Meteo-France MFWAM 0.08 deg (Open-Meteo marine API)",
    resolution_km=9.3,
    available_from=date(2021, 10, 1),
    lattice=regular_lattice(1 / 12, 1 / 24),
    marine=True,
    extra_params={"cell_selection": "nearest"},
    notes="MFWAM is natively 3-hourly; hourly values are interpolated by Open-Meteo.",
    variables=(
        Variable("wave_height", "wave_height", "m", "significant wave height (total sea)"),
        Variable(
            "wave_direction", "wave_direction", "degree",
            "mean wave direction (direction waves come from, clockwise from north)",
            kind="direction", magnitude="wave_height", convention="from",
        ),
        Variable("wave_period", "wave_period", "s", "mean wave period"),
        Variable("swell_wave_height", "swell_height", "m", "significant swell wave height"),
        Variable(
            "swell_wave_direction", "swell_direction", "degree",
            "mean swell direction (direction swell comes from, clockwise from north)",
            kind="direction", magnitude="swell_height", convention="from",
        ),
        Variable("swell_wave_period", "swell_period", "s", "mean swell wave period"),
    ),
)

CURRENTS = Source(
    key="currents",
    endpoint=MARINE_URL,
    model="meteofrance_currents",
    description="Meteo-France SMOC 0.08 deg surface currents (Open-Meteo marine API)",
    resolution_km=9.3,
    available_from=date(2022, 1, 1),
    lattice=regular_lattice(1 / 12, 1 / 24),
    marine=True,
    extra_params={"cell_selection": "nearest", "wind_speed_unit": "ms"},
    notes="Open-Meteo states ocean currents are not suitable for coastal navigation.",
    variables=(
        Variable("ocean_current_velocity", "current_speed", "m s-1", "surface current speed"),
        Variable(
            "ocean_current_direction", "current_direction", "degree",
            "surface current direction (direction the current flows to, clockwise from north)",
            kind="direction", magnitude="current_speed", convention="to",
        ),
    ),
)

SOURCES: tuple[Source, ...] = (WEATHER, WAVES, CURRENTS)


def variable(name: str, sources: tuple[Source, ...] = SOURCES) -> tuple[Source, Variable]:
    for s in sources:
        for v in s.variables:
            if v.name == name:
                return s, v
    raise KeyError(name)
