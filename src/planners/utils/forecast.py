"""Forecasts the planners see at decision time (``ForecastSpec`` says which).

The proposal plans on archived forecasts and simulates in the recorded
weather. A forecaster returns, for an issue time, an hourly dataset on the map's
grid with the map's variables, valid from the issue time onward:

- ``PerfectForecast``: the recorded weather itself (no forecast error);
- ``SyntheticForecast``: the recorded weather with errors that grow with lead
  time (wind speed and direction, wave and swell heights, currents, storm
  timing). Used while archived forecasts are not in the dataset, and for the
  variables an archive lacks (the proposal: "recorded data with this noise");
- ``ArchivedForecast``: a dataset of archived forecasts with a ``lead_day``
  dimension (``var[lead_day, time, y, x]`` = the run issued ``lead_day`` days
  before the valid day, as the Open-Meteo Previous Runs API's
  ``*_previous_dayN``). The map builder does not fetch it yet
  (doc/codedoc/guides/roadmap.md#forecast-layer).

The same issue time always gives the same forecast (seeded by issue time), so
every mission that replans on a day sees the same forecast, and the window MDP
of that day can be shared. A shorter forecast is the first part of a longer one
issued at the same time (one random stream per error field), so the level (b)
weather of ``forecast_truth`` is exactly what the planner saw.

Directions are never interpolated as angles: wind from (u, v), waves and swell
from height-weighted components (doc/codedoc/reference/conventions.md).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import xarray as xr

from simulator.utils.angles import bearing_deg, to_components

HOUR = np.timedelta64(1, "h")

#: one random stream per synthetic error field (fixed numbers, never reorder)
_STREAMS = {"timing": 1, "wind_speed": 2, "wind_dir": 3, "wave": 4, "current_u": 5, "current_v": 6}
#: version of the synthetic forecasts' random draws; part of the window-model
#: cache key (``ModelStore.settings``), so models built from older draws are
#: not reused. 2: one stream per field (forecasts are prefixes of longer ones)
SYNTHETIC_DRAWS = 2


@dataclass(frozen=True)
class ForecastSpec:
    """Where the planner's forecast comes from (``forecast.make_forecaster``).

    ``kind``: ``perfect`` (the recorded weather), ``synthetic`` (the recorded
    weather plus errors that grow with lead time), or ``archive`` (archived
    forecasts in a dataset with a ``lead_day`` dimension, ``archive`` = path;
    variables it lacks fall back to ``synthetic``).

    Error sizes are pairs ``(at lead 0, growth per lead day)`` of one standard
    deviation. Speed and height errors are log-factors (0.1 ~ 10 %)."""

    kind: str = "synthetic"
    seed: int = 0
    wind_speed_sd: tuple[float, float] = (0.05, 0.05)
    wind_dir_sd_deg: tuple[float, float] = (5.0, 5.0)
    wave_sd: tuple[float, float] = (0.05, 0.05)
    current_sd_mps: tuple[float, float] = (0.03, 0.03)
    #: storm timing error: forecast valid at lead L shows the truth at
    #: L + eps * L / 24 h, eps ~ N(0, timing_sd_h_per_day)
    timing_sd_h_per_day: float = 2.0
    #: correlation time of the errors along lead time (AR(1)), hours
    corr_h: float = 12.0
    #: weight of a linear spatial gradient in the error field (0 = uniform)
    spatial: float = 0.5
    archive: str = ""


def _time_index(ds: xr.Dataset, when) -> int:
    t = ds["time"].values
    i = int(np.searchsorted(t, np.datetime64(when, "ns")))
    if i >= t.size or t[i] != np.datetime64(when, "ns"):
        raise ValueError(f"issue time {when} is not a time step of the map")
    return i


def _step_h(ds: xr.Dataset) -> float:
    t = ds["time"].values
    return float((t[1] - t[0]) / HOUR) if t.size > 1 else 1.0


class Forecaster:
    kind = "forecast"

    def __init__(self, truth: xr.Dataset):
        self.truth = truth

    def issue(self, when, hours: int) -> xr.Dataset:
        """Forecast issued at ``when`` for ``hours`` hours (``hours + 1`` steps,
        fewer at the end of the map)."""
        raise NotImplementedError

    def _slice(self, when, hours: int) -> tuple[int, int]:
        i0 = _time_index(self.truth, when)
        n = int(round(hours / _step_h(self.truth))) + 1
        return i0, min(n, self.truth.sizes["time"] - i0)

    @staticmethod
    def _stamp(ds: xr.Dataset, when, kind: str) -> xr.Dataset:
        ds.attrs = dict(ds.attrs, forecast_issue=str(np.datetime64(when, "m")), forecast_kind=kind)
        return ds


class PerfectForecast(Forecaster):
    kind = "perfect"

    def issue(self, when, hours: int) -> xr.Dataset:
        i0, n = self._slice(when, hours)
        return self._stamp(self.truth.isel(time=slice(i0, i0 + n)).copy(), when, self.kind)


class SyntheticForecast(Forecaster):
    """Recorded weather plus lead-time-dependent errors (see ``ForecastSpec``).

    Each error is a field sd(L) * (z0(L) + spatial * (z1(L) X + z2(L) Y)) with
    X, Y in [-1, 1] across the map and z an AR(1) process along lead time L
    (correlation time ``corr_h``), drawn per issue time. Storm timing: the
    forecast valid at lead L shows the truth at L + eps * L / 24 hours."""

    kind = "synthetic"

    def __init__(self, truth: xr.Dataset, spec: ForecastSpec | None = None):
        super().__init__(truth)
        self.spec = spec or ForecastSpec()
        self._a = {v: truth[v].values.astype(float) for v in truth.data_vars
                   if truth[v].dims == ("time", "y", "x")}
        ny, nx = truth.sizes["y"], truth.sizes["x"]
        self._X = np.broadcast_to(np.linspace(-1, 1, nx)[None, :], (ny, nx))
        self._Y = np.broadcast_to(np.linspace(-1, 1, ny)[:, None], (ny, nx))
        a = self._a
        for name, h, d in (("wave", "wave_height", "wave_direction"),
                           ("swell", "swell_height", "swell_direction")):
            if h in a and d in a:
                a[f"_{name}_e"], a[f"_{name}_n"] = to_components(a[d], a[h])

    def _field(self, rng, lead_h: np.ndarray, sd: tuple[float, float]) -> np.ndarray:
        """[n, y, x] error field for lead times ``lead_h``."""
        n = lead_h.size
        step = float(lead_h[1] - lead_h[0]) if n > 1 else 1.0
        phi = float(np.exp(-step / max(self.spec.corr_h, 1e-6)))
        z = np.empty((n, 3))
        z[0] = rng.standard_normal(3)
        for i in range(1, n):
            z[i] = phi * z[i - 1] + np.sqrt(1 - phi * phi) * rng.standard_normal(3)
        s = sd[0] + sd[1] * lead_h / 24.0
        g = self.spec.spatial
        norm = np.sqrt(1 + 2 * g * g / 3)                   # keep the field's sd at s
        return (s / norm)[:, None, None] * (z[:, 0, None, None]
                                            + g * (z[:, 1, None, None] * self._X
                                                   + z[:, 2, None, None] * self._Y))

    def _rng(self, t_issue: int, stream: str) -> np.random.Generator:
        """The random stream of one error field for one issue time. Every field
        has its own stream, so its errors do not depend on how many numbers the
        other fields drew: a forecast is a prefix of any longer forecast issued
        at the same time (level (b) cuts each day from the planner's forecast)."""
        return np.random.default_rng([self.spec.seed, t_issue % (2 ** 32), _STREAMS[stream]])

    def issue(self, when, hours: int) -> xr.Dataset:
        i0, n = self._slice(when, hours)
        sp = self.spec
        step = _step_h(self.truth)
        t_issue = int(np.datetime64(when, "h").astype(np.int64))
        lead_h = np.arange(n) * step
        # storm timing: fractional source index into the truth
        eps = (self._rng(t_issue, "timing").normal(0.0, sp.timing_sd_h_per_day)
               if sp.timing_sd_h_per_day > 0 else 0.0)
        src = np.clip(i0 + (lead_h + eps * lead_h / 24.0) / step, 0, self.truth.sizes["time"] - 1)
        j0 = np.floor(src).astype(int)
        j1 = np.minimum(j0 + 1, self.truth.sizes["time"] - 1)
        w = (src - j0)[:, None, None]
        a = self._a

        def at(v: str) -> np.ndarray:
            return a[v][j0] * (1 - w) + a[v][j1] * w

        out = self.truth.isel(time=slice(i0, i0 + n)).copy()
        new: dict[str, np.ndarray] = {}
        # wind: scale and rotate the vector, scale the gusts
        s = self._field(self._rng(t_issue, "wind_speed"), lead_h, sp.wind_speed_sd)
        th = np.radians(self._field(self._rng(t_issue, "wind_dir"), lead_h, sp.wind_dir_sd_deg))
        u, v = at("wind_u"), at("wind_v")
        f = np.exp(s)
        new["wind_u"] = f * (u * np.cos(th) + v * np.sin(th))
        new["wind_v"] = f * (-u * np.sin(th) + v * np.cos(th))
        new["wind_speed"] = f * at("wind_speed")
        new["wind_gusts"] = f * at("wind_gusts")
        if "wind_direction" in a:
            new["wind_direction"] = bearing_deg(-new["wind_u"], -new["wind_v"])
        # waves and swell: scale heights, directions from interpolated components
        hs = np.exp(self._field(self._rng(t_issue, "wave"), lead_h, sp.wave_sd))
        for name, h, d in (("wave", "wave_height", "wave_direction"),
                           ("swell", "swell_height", "swell_direction")):
            if h in a:
                new[h] = at(h) * hs
            if f"_{name}_e" in a:
                new[d] = np.where(np.isfinite(a[d][j0]),
                                  bearing_deg(at(f"_{name}_e"), at(f"_{name}_n")), np.nan)
        for p in ("wave_period", "swell_period"):
            if p in a:
                new[p] = at(p)
        # currents: additive
        cu = at("current_u") + self._field(self._rng(t_issue, "current_u"), lead_h, sp.current_sd_mps)
        cv = at("current_v") + self._field(self._rng(t_issue, "current_v"), lead_h, sp.current_sd_mps)
        new["current_u"], new["current_v"] = cu, cv
        if "current_speed" in a:
            new["current_speed"] = np.hypot(cu, cv)
        for k, arr in new.items():
            if k in out:
                out[k] = (("time", "y", "x"), arr.astype(out[k].dtype))
        return self._stamp(out, when, self.kind)


class ArchivedForecast(Forecaster):
    """Archived forecasts with a ``lead_day`` dimension. Variables or lead days
    the archive lacks come from ``fallback`` (a ``SyntheticForecast``)."""

    kind = "archive"

    def __init__(self, truth: xr.Dataset, archive: xr.Dataset, fallback: Forecaster):
        super().__init__(truth)
        if "lead_day" not in archive.dims:
            raise ValueError("an archived forecast needs a lead_day dimension")
        self.archive, self.fallback = archive, fallback
        self.leads = archive["lead_day"].values.astype(int)

    def issue(self, when, hours: int) -> xr.Dataset:
        out = self.fallback.issue(when, hours)
        t = out["time"].values
        day0 = np.datetime64(when, "D")
        lead = ((t.astype("datetime64[D]") - day0) / np.timedelta64(1, "D")).astype(int)
        at = np.searchsorted(self.archive["time"].values, t)
        ok_t = (at < self.archive.sizes["time"])
        ok_t[ok_t] &= self.archive["time"].values[at[ok_t]] == t[ok_t]
        for v in out.data_vars:
            if v not in self.archive or out[v].dims != ("time", "y", "x"):
                continue
            arr = out[v].values.copy()
            for i in range(t.size):
                if ok_t[i] and lead[i] in self.leads:
                    val = self.archive[v].sel(lead_day=lead[i]).isel(time=at[i]).values
                    arr[i] = np.where(np.isfinite(val), val, arr[i])
            out[v] = (("time", "y", "x"), arr)
        return self._stamp(out, when, self.kind)


def make_forecaster(truth: xr.Dataset, spec: ForecastSpec) -> Forecaster:
    if spec.kind == "perfect":
        return PerfectForecast(truth)
    if spec.kind == "synthetic":
        return SyntheticForecast(truth, spec)
    if spec.kind == "archive":
        if not spec.archive:
            raise ValueError("forecast kind 'archive' needs the archive path")
        return ArchivedForecast(truth, xr.load_dataset(spec.archive), SyntheticForecast(truth, spec))
    raise ValueError(f"unknown forecast kind {spec.kind!r}")


def forecast_truth(fc: Forecaster, issues: list, replan_h: int) -> xr.Dataset:
    """Evaluation level (b): a map in which the hours [issue, issue + replan_h)
    are the forecast issued at ``issue``, so the simulated weather is exactly
    what the planner saw for the part it executes. ``issues`` must be
    consecutive issue times ``replan_h`` apart."""
    parts = []
    for i, when in enumerate(issues):
        ds = fc.issue(when, replan_h)
        if i < len(issues) - 1:
            ds = ds.isel(time=slice(0, -1))            # the next issue starts there
        parts.append(ds)
    out = xr.concat(parts, dim="time", data_vars="minimal", coords="minimal",
                    compat="override", join="override")
    for v in fc.truth.data_vars:
        if "time" not in fc.truth[v].dims:
            out[v] = fc.truth[v]
    out.attrs = dict(fc.truth.attrs, title=f"{fc.truth.attrs.get('title', 'map')} "
                     f"(level b: stitched {fc.kind} forecasts)")
    out.attrs.pop("forecast_issue", None)
    return out
