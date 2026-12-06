"""What every test map shares: ``BehaviourMap`` (an ASCII layout plus weather
functions, and what it turns into: the map dataset, its scenario, its forecast
archive, its expected best paths) and the helpers the map modules build their
weather from.

Layout characters (north at the top, one character per cell):

====  ==============================================================
``#``  land
``.``  open water (the map's background weather)
``B``  base (harbour)
``1``  checkpoints, visited in order (``1`` .. ``9``)
``S``  squall: strong gusts all the time (``maze``)
``*``  storm band, gusty while the storm is on (``storm_window``)
====  ==============================================================
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import xarray as xr

from ...utils.angles import direction_to_uv, uv_to_speed_dir
from ...utils.maps import centred_axis, hourly_times
from ..synthetic import ATTRIBUTION, weather_dataset, wind_sea_m, wind_sea_period_s

CELL_KM = 5.0
START = "2025-06-01T00:00"
TITLE_PREFIX = "formal-sailor test map "             # the title of a test map dataset: name, [hash]
TITLE_RE = re.compile(re.escape(TITLE_PREFIX) + r"(\S+) \[[0-9a-f]+\]")

# a lean planner for development runs: a 2-day window and coarse states after the
# executed part (implies reachable states only); the maps last 2 days or more
PLANNER = dict(checkpoint_pass_km=1.0, step_hours=1, window_days=2, replan_hours=24,
               n_headings=8, samples_side=3, delta=0.05, synth_delta=0.03,
               budget="per_window", forecast={"kind": "synthetic", "seed": 0},
               coarsen=True)


def scaled(layout: list[str], k: int) -> list[str]:
    """A layout ``k`` times larger with the same shape: every character becomes a k x k
    block, so each passage is k cells (MDP states) wide. The base and the checkpoints
    ("B", digits) stay single cells, at the block's centre (its lower right for even
    ``k``), with water around them."""
    out = []
    for row in layout:
        for i in range(k):
            line = ""
            for ch in row:
                mark = ch == "B" or ch.isdigit()
                line += "".join(ch if not mark or (i, j) == (k // 2, k // 2) else "." for j in range(k))
            out.append(line)
    return out


def day(k: int, hour: int = 0) -> str:
    """The departure ``k`` days after ``START`` at ``hour`` UTC (ISO)."""
    return f"2025-06-{1 + k:02d}T{hour:02d}:00"


@dataclass
class BehaviourMap:
    name: str
    purpose: str                 # what the map tests
    expected: str                # what a good policy does
    layout: list[str]            # rows, north first
    max_days: int                # mission time limit
    starts: list[str]            # departures (ISO, UTC)
    weather: Callable[[BehaviourMap, np.ndarray], dict]   # hours -> every variable [t, y, x] (``wind_sea``)
    seeds: str = "0..3"
    extra: dict = field(default_factory=dict)        # scenario overrides
    cases: list[str] = field(default_factory=list)   # what is right, per departure (shown by --play)
    max_wait_h: float = 0.0      # the best path may wait this long in harbour
    eval_start: int = 0          # the telling departure: listed first, so --preset dev sails it
    belief: Callable[[BehaviourMap, np.ndarray], dict] | None = None   # weather forecast on a departure day
    learn_h: float = 0.0         # with ``belief``: hours after leaving when the next day's forecast is out
    delta: float | None = None   # the best path may risk losing the drone with this probability
                                 # (the weather must not change during a mission)
    planner: dict = field(default_factory=lambda: dict(PLANNER))   # planner settings of the scenario

    # --- geometry (row 0 of the arrays is the south) ----------------------------------
    @property
    def grid(self) -> np.ndarray:
        rows = [r for r in self.layout]
        if len({len(r) for r in rows}) != 1 or len(rows) != len(rows[0]):
            raise ValueError(f"{self.name}: the layout must be square")
        return np.array([list(r) for r in rows[::-1]])

    @property
    def days(self) -> int:
        """Map length: the last departure, the mission and one forecast window, plus a day."""
        last = (np.datetime64(self.starts[-1], "h") - np.datetime64(START, "h")).astype(int)
        return int(np.ceil(last / 24)) + self.max_days + self.planner["window_days"] + 1

    @property
    def size(self) -> int:
        return self.grid.shape[0]

    @property
    def km(self) -> np.ndarray:
        return centred_axis(self.size, CELL_KM)

    def cells(self, chars: str) -> np.ndarray:
        return np.isin(self.grid, list(chars))

    def where(self, ch: str) -> tuple[float, float]:
        iy, ix = np.argwhere(self.grid == ch)[0]
        return float(self.km[ix]), float(self.km[iy])

    @property
    def land(self) -> np.ndarray:
        return self.cells("#")

    @property
    def checkpoints(self) -> list[tuple[float, float]]:
        return [self.where(c) for c in sorted({c for c in "".join(self.layout) if c.isdigit()})]

    @property
    def radius_km(self) -> float:
        return float(self.extra.get("checkpoint_radius_km", 0.0))

    def best_paths(self, env) -> list:
        """The expected best path per departure, computed on the true weather
        (``paths.search.best_path``, or with ``delta`` ``paths.search.risk_path``: the fastest route
        within the loss bound); None where no safe route fits in ``max_days``."""
        believed = type(env)(self.dataset(self.belief)) if self.belief else None
        return [self.best_path(env, s, believed) for s in self.starts]

    def best_path(self, env, start: str, believed=None):
        """The expected best path of one departure ``start`` (see ``best_paths``); ``believed``,
        the environment of the ``belief`` weather, is built when not given."""
        from ..paths.search import best_path, informed_path, risk_path
        if self.delta is not None:
            return risk_path(env, self.where("B"), self.checkpoints, start, self.max_days * 24.0,
                             self.radius_km, self.delta, static=True)
        if self.belief:
            believed = believed if believed is not None else type(env)(self.dataset(self.belief))
            return informed_path(env, believed, self.learn_h, self.where("B"), self.checkpoints, start,
                                 self.max_days * 24.0, self.radius_km)
        return best_path(env, self.where("B"), self.checkpoints, start, self.max_days * 24.0, self.radius_km,
                         self.max_wait_h)

    # --- outputs ----------------------------------------------------------------------
    def dataset(self, weather=None) -> xr.Dataset:
        hours = self.days * 24 + 1
        tt = np.arange(hours, dtype=float)
        return assemble(self, tt, (weather or self.weather)(self, tt))

    def forecast_archive(self) -> xr.Dataset | None:
        """With ``belief``: what the forecasts issued on a departure day say about the days
        after it (dims ``lead_day, time, y, x``, for ``ForecastSpec(kind="archive")``). NaN
        everywhere else, where the planner falls back to its synthetic forecast."""
        if self.belief is None:
            return None
        ds = self.dataset(self.belief)
        day = ds["time"].values.astype("datetime64[D]")
        issued = np.array([s[:10] for s in self.starts], dtype="datetime64[D]")
        leads = np.arange(1, self.planner["window_days"] + 1)
        use = np.stack([np.isin(day - np.timedelta64(int(k), "D"), issued) for k in leads])
        dims = ("lead_day", "time", "y", "x")
        out = xr.Dataset({v: (dims, np.where(use[:, :, None, None], ds[v].values[None], np.float32(np.nan)))
                          for v in ds.data_vars if ds[v].dims == ("time", "y", "x")},
                         coords=dict(lead_day=leads, time=ds["time"], y=ds["y"], x=ds["x"]))
        out.attrs.update(title=f"forecasts for test map {self.name}", attribution=ATTRIBUTION)
        return out

    def scenario(self, archive: Path | None = None) -> dict:
        cps = sorted({c for c in "".join(self.layout) if c.isdigit()})
        extra = dict(self.extra)
        if self.belief:
            extra["forecast"] = dict(kind="archive", seed=0, archive=(
                archive or Path(f"data/maps/eval/{self.name}_forecasts.nc")).as_posix())
        return dict(
            comment=f"eval-maps test map '{self.name}': {self.purpose}. Expected: {self.expected}.",
            name=f"test map {self.name}", base_xy_km=list(self.where("B")),
            checkpoints=[dict(zip(("x_km", "y_km"), self.where(c))) for c in cps],
            **{**self.planner, "max_days": self.max_days,
               "test": [self.starts[0][:10], self.starts[-1][:10]],
               "start_every_h": _spacing(self.starts), **extra})


def _spacing(starts: list[str]) -> int:
    if len(starts) < 2:
        return 24
    t = np.array([np.datetime64(s, "h") for s in starts]).astype(int)
    return int(np.gcd.reduce(np.diff(t)))


def uv(speed, from_deg):
    """Air motion (east, north) of wind blowing from ``from_deg`` at ``speed``."""
    return direction_to_uv(speed, from_deg, "from")


def ramp(tt: np.ndarray, on_h: float, off_h: float, ramp_h: float = 2.0) -> np.ndarray:
    """0 before ``on_h``, 1 from ``on_h + ramp_h`` to ``off_h - ramp_h``, 0 after ``off_h``."""
    return np.clip(np.minimum((tt - on_h) / ramp_h, (off_h - tt) / ramp_h), 0.0, 1.0)


def wind_sea(tm: BehaviourMap, tt: np.ndarray, wind_e, wind_n, gusts, current_u=0.0, current_v=0.0) -> dict:
    """Every weather variable of ``tm`` at the hours ``tt`` from its wind (air motion), gusts and
    currents: waves are a wind sea without lag, the swell is fixed (what a map's ``weather``
    returns; the benchmark maps set the waves themselves, ``bench.fields``)."""
    shape = (tt.size, tm.size, tm.size)
    e, n = np.broadcast_to(wind_e, shape), np.broadcast_to(wind_n, shape)
    speed, wind_from = uv_to_speed_dir(e, n, "from")
    hs = wind_sea_m(speed)
    data = {
        "wind_speed": speed, "wind_direction": wind_from, "wind_u": e, "wind_v": n,
        "wind_gusts": np.maximum(np.broadcast_to(gusts, shape), speed),
        "wave_height": hs, "wave_direction": wind_from, "wave_period": wind_sea_period_s(hs),
        "swell_height": 0.5, "swell_direction": 100.0, "swell_period": 10.0,
        "current_u": current_u, "current_v": current_v,
    }
    return data


def assemble(tm: BehaviourMap, tt: np.ndarray, data: dict) -> xr.Dataset:
    """The map dataset of ``tm`` from every weather variable (``weather_dataset``), with the
    test-map attributes and a title that carries its name and a hash of the data
    (``behaviour_map_name`` reads the name back)."""
    times = hourly_times(START, tt)
    ds = weather_dataset(data, times, tm.km, tm.km, tm.land, "", CELL_KM, time_step_hours=1,
                         eval_purpose=tm.purpose, eval_expected=tm.expected,
                         eval_layout="\n".join(tm.layout))
    # the content hash in the title keeps the planner's model cache apart per map
    # version (rhplan.base.planner.ModelStore keys on the title)
    h = hashlib.sha1(b"".join(np.ascontiguousarray(ds[v].values).tobytes()
                              for v in sorted(ds.data_vars))).hexdigest()[:8]
    ds.attrs["title"] = f"{TITLE_PREFIX}{tm.name} [{h}]"
    return ds


def behaviour_map_name(ds: xr.Dataset) -> str | None:
    """The name of the test map a map dataset was built from (``assemble``), None for any
    other map."""
    m = TITLE_RE.fullmatch(str(ds.attrs.get("title", "")))
    return m.group(1) if m else None
