"""Synthetic test maps for ``eval-policy``: eight small maps, each built to test
one sailing behaviour of a policy, with the receding-horizon scenario that
sails it and an evaluation config for all of them.

Each map is an ASCII layout (north at the top, one character per cell) plus
weather fields. Layout characters:

====  ==============================================================
``#``  land
``.``  open water (the map's background weather)
``B``  base (harbour)
``1``  checkpoints, visited in order (``1`` .. ``9``)
``S``  squall: strong gusts all the time (``maze``)
``*``  storm band, gusty while the storm is on (``storm_window``)
====  ==============================================================

=================  ==========================================================  ====================================================
map                tests                                                       good behaviour
=================  ==========================================================  ====================================================
``two_gaps``       choosing the route from the forecast: a calm moves between   north gap, south gap, south gap (departures 1, 2, 3)
                   the two gaps of a barrier
``maze``           risk sensitivity: short route with 2 turns through squalls   take the long squall-free route through the rooms
``storm_window``   timing: a storm band that no route avoids                     wait in harbour (start 1), go at once (start 2)
``upwind_channel`` beating to windward in a confined channel with wind shifts   tack inside the channel, use the shifts, run back
``reef_current``   sea room: a cross current sets the drone onto a reef        crab into the current and keep off the reef
``wind_channel``   following a winding, safe strip of good wind between danger  stay in the strip
                   areas and light air
``storm_maze``     risk: finding the way between storm walls with gaps           slalom through the gaps
``turn_back``      replanning: a storm the departure forecast did not show      turn back, carry on, carry on (departures 1, 2, 3)
=================  ==========================================================  ====================================================

``build_all`` writes the maps (``data/maps/eval``), one scenario JSON per map
(``data/scenarios/eval``) and the config (``data/scenarios/eval_testmaps.yaml``,
with the maps' sha256). Command: ``eval-maps``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import xarray as xr
import yaml

from ..utils.angles import bearing_deg
from .maps import sha256_file

CELL_KM = 5.0
START = "2025-06-01T00:00"
ATTRIBUTION = "synthetic data (no Open-Meteo)"

# planner settings shared by every test scenario (those of data/scenarios/rh_synthetic.json)
DEV_SEEDS = "0..4"           # runs per map in the generated (development) config

# a lean planner for development runs: a 2-day window and coarse states after the
# executed part (implies reachable states only); the maps last 2 days or more
PLANNER = dict(checkpoint_pass_km=1.0, step_hours=1, window_days=2, replan_hours=24,
               n_headings=8, samples_side=3, delta=0.05, synth_delta=0.03,
               budget="per_window", forecast={"kind": "synthetic", "seed": 0},
               coarsen=True)


@dataclass
class BehaviourMap:
    name: str
    purpose: str                 # what the map tests
    expected: str                # what a good policy does
    layout: list[str]            # rows, north first
    max_days: int                # mission time limit
    starts: list[str]            # departures (ISO, UTC)
    weather: Callable[[BehaviourMap, np.ndarray], dict]   # hours -> fields [t, y, x]
    seeds: str = "0..3"
    extra: dict = field(default_factory=dict)        # scenario overrides
    cases: list[str] = field(default_factory=list)   # what is right, per departure (shown by --play)
    max_wait_h: float = 0.0      # the best path may wait this long in harbour
    eval_start: int = 0          # the departure the evaluation config sails (the telling case)
    belief: Callable[[BehaviourMap, np.ndarray], dict] | None = None   # weather forecast on a departure day
    learn_h: float = 0.0         # with ``belief``: hours after leaving when the next day's forecast is out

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
        return int(np.ceil(last / 24)) + self.max_days + PLANNER["window_days"] + 1

    @property
    def size(self) -> int:
        return self.grid.shape[0]

    @property
    def km(self) -> np.ndarray:
        return (np.arange(self.size) - (self.size - 1) / 2.0) * CELL_KM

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
        (``playback.best_path``); None where no safe route fits in ``max_days``."""
        from .playback import best_path, informed_path
        if self.belief:
            believed = type(env)(self.dataset(self.belief))
            return [informed_path(env, believed, self.learn_h, self.where("B"), self.checkpoints, s,
                                  self.max_days * 24.0, self.radius_km) for s in self.starts]
        return [best_path(env, self.where("B"), self.checkpoints, s, self.max_days * 24.0, self.radius_km,
                          self.max_wait_h) for s in self.starts]

    # --- outputs ----------------------------------------------------------------------
    def dataset(self, weather=None) -> xr.Dataset:
        hours = self.days * 24 + 1
        tt = np.arange(hours, dtype=float)
        f = (weather or self.weather)(self, tt)
        return _assemble(self, tt, **f)

    def forecast_archive(self) -> xr.Dataset | None:
        """With ``belief``: what the forecasts issued on a departure day say about the days
        after it (dims ``lead_day, time, y, x``, for ``ForecastSpec(kind="archive")``). NaN
        everywhere else, where the planner falls back to its synthetic forecast."""
        if self.belief is None:
            return None
        ds = self.dataset(self.belief)
        day = ds["time"].values.astype("datetime64[D]")
        issued = np.array([s[:10] for s in self.starts], dtype="datetime64[D]")
        leads = np.arange(1, PLANNER["window_days"] + 1)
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
            **{**PLANNER, "max_days": self.max_days,
               "test": [self.starts[0][:10], self.starts[-1][:10]],
               "start_every_h": _spacing(self.starts), **extra})


def _spacing(starts: list[str]) -> int:
    if len(starts) < 2:
        return 24
    t = np.array([np.datetime64(s, "h") for s in starts]).astype(int)
    return int(np.gcd.reduce(np.diff(t)))


def uv(speed, from_deg):
    """Air motion (east, north) of wind blowing from ``from_deg`` at ``speed``."""
    r = np.radians(from_deg)
    return -speed * np.sin(r), -speed * np.cos(r)


def _assemble(tm: BehaviourMap, tt: np.ndarray, wind_e, wind_n, gusts, current_u=0.0,
              current_v=0.0) -> xr.Dataset:
    shape = (tt.size, tm.size, tm.size)
    e, n = np.broadcast_to(wind_e, shape), np.broadcast_to(wind_n, shape)
    speed = np.hypot(e, n)
    wind_from = bearing_deg(-e, -n)
    gusts = np.maximum(np.broadcast_to(gusts, shape), speed)
    marine = np.where(tm.land[None], np.nan, 1.0)
    hs = 0.3 + 0.0115 * speed ** 2                  # wind sea (as synthetic_season), no lag
    data = {
        "wind_speed": speed, "wind_direction": wind_from, "wind_u": e, "wind_v": n,
        "wind_gusts": gusts,
        "wave_height": hs * marine, "wave_direction": wind_from * marine,
        "wave_period": (3.0 + 1.2 * np.sqrt(hs)) * marine,
        "swell_height": np.full(shape, 0.5) * marine,
        "swell_direction": np.full(shape, 100.0) * marine,
        "swell_period": np.full(shape, 10.0) * marine,
        "current_u": np.broadcast_to(current_u, shape) * marine,
        "current_v": np.broadcast_to(current_v, shape) * marine,
    }
    times = np.datetime64(START, "ns") + tt.astype(int) * np.timedelta64(1, "h")
    ds = xr.Dataset({k: (("time", "y", "x"), np.asarray(v, dtype=np.float32)) for k, v in data.items()},
                    coords={"time": times, "y": tm.km, "x": tm.km})
    ds["current_speed"] = np.hypot(ds.current_u, ds.current_v)
    ds["land_mask"] = (("y", "x"), tm.land)
    ds["land_fraction"] = (("y", "x"), tm.land.astype(np.float32))
    # the content hash in the title keeps the planner's model cache apart per map
    # version (rhplan.runner.ModelStore keys on the title)
    h = hashlib.sha1(b"".join(np.ascontiguousarray(ds[v].values).tobytes()
                              for v in sorted(ds.data_vars))).hexdigest()[:8]
    ds.attrs.update(title=f"formal-sailor test map {tm.name} [{h}]", grid_cell_km=CELL_KM,
                    grid_size=tm.size, grid_centre_lat=0.0, grid_centre_lon=0.0,
                    time_step_hours=1, attribution=ATTRIBUTION,
                    eval_purpose=tm.purpose, eval_expected=tm.expected,
                    eval_layout="\n".join(tm.layout))
    return ds


def _ramp(tt: np.ndarray, on_h: float, off_h: float, ramp_h: float = 2.0) -> np.ndarray:
    """0 before ``on_h``, 1 from ``on_h + ramp_h`` to ``off_h - ramp_h``, 0 after ``off_h``."""
    return np.clip(np.minimum((tt - on_h) / ramp_h, (off_h - tt) / ramp_h), 0.0, 1.0)


# --- 1. two gaps: choose the route from the forecast --------------------------------------
# 150 x 150 km. The barrier has two gaps of 30 km, about one 3 h planner step, so the
# planner can resolve them; the southern way is the shorter one.
_WALL, _TIP, _SEA = "." * 13 + "#" * 4 + "." * 13, "." * 14 + "#" * 2 + "." * 14, "." * 30
TWO_GAPS = ([_WALL] * 3 + [_SEA] * 6 + [_TIP] + [_WALL] * 4
            + ["...B" + "." * 9 + "#" * 4 + "." * 9 + "1..."]
            + [_WALL] * 2 + [_TIP] + [_SEA] * 6 + [_WALL] * 6)
CALM_N, CALM_S = 45.0, -30.0                # km north: the calm's centre in front of each gap
#: (hours after the map start, km north): the calm's centre, linear in between. It lies on the
#: south gap for departure 1 (0 h), on the north gap for departure 2 (96 h), and for departure 3
#: (192 h) it starts on the south gap and reaches the north gap before the drone gets there
CALM_TRACK = [(0, CALM_S), (76, CALM_S), (90, CALM_N), (172, CALM_N), (186, CALM_S),
              (193, CALM_S), (199, CALM_N)]
CALM_KM = 28.0


def _two_gaps(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # steady 9 m/s from the west outside the calm, 0.5 m/s inside (about 0.1 m/s of boat
    # speed): the wrong gap takes about 55 h, past the 48 h limit; the right one 16 h
    cy = np.interp(tt, *np.array(CALM_TRACK, dtype=float).T)[:, None, None]
    d = np.hypot(tm.km[None, None, :], tm.km[None, :, None] - cy)
    speed = 9.0 - 8.5 * np.exp(-(d / CALM_KM) ** 6)
    e, n = uv(speed, 270.0)
    return dict(wind_e=e, wind_n=n, gusts=1.3 * speed)


# --- 2. maze: short and risky or long and safe -------------------------------------------
MAZE = [
    "######################",
    "#B...................#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#.##########",
    "#########.#..........#",
    "#########.#..........#",
    "#########S#..........#",
    "#########S#..........#",
    "#########S##########.#",
    "#########S#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#.##########",
    "#########.#..........#",
    "#########.#..........#",
    "#########.#..........#",
    "#########...........1#",
    "######################",
]


def _maze(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the north: every leg of both routes runs south, east or west.
    # Squall cells: 12 m/s with gusts of 32 m/s, 10 above the Saildrone's gust limit:
    # about 1 damage event per hour. Running south through the 20 km of squall at
    # about 2.5 m/s takes 2.2 h, about 2 events on average, and loses the drone
    # (4 events) in roughly 1 crossing in 6.
    sq = tm.cells("S")[None]
    speed = np.where(sq, 12.0, 9.0) * np.ones((tt.size, 1, 1))
    e, n = uv(speed, 0.0)
    return dict(wind_e=e, wind_n=n, gusts=np.where(sq, 32.0, 1.3 * speed))


# --- 3. storm window: wait or go ---------------------------------------------------------
STORM = (
    ["..................", "........1........."]
    + [".................."] * 3
    + ["******************"] * 6
    + [".................."] * 5
    + [".........B........", ".................."]
)
STORM_ON = [(0.0, 30.0), (58.0, 82.0)]      # hours after the map start


def _storm_window(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the east: due north is a beam reach (about 2.9 m/s, 7 h to the
    # checkpoint). The band (30 km, the whole width) has 12 m/s gusting 32 while a
    # storm is on: about 1 damage event per hour, so crossing it loses the drone
    # in roughly 1 crossing in 6. Storm 1 is on from the first departure
    # (wait in harbour about a day); storm 2 starts 10 h after the second
    # departure (go at once and be through); the third departure has no storm.
    band = tm.cells("*")[None]
    on = np.zeros_like(tt)
    for a, b in STORM_ON:
        on = np.maximum(on, _ramp(tt, a, b))
    on = on[:, None, None]
    speed = 9.0 + 3.0 * band * on
    e, n = uv(speed, 90.0)
    return dict(wind_e=e, wind_n=n, gusts=1.3 * speed + (32.0 - 15.6) * band * on)


# --- 4. upwind channel: beat in confined water ------------------------------------------
CHANNEL = (
    ["#######......#######"] * 1
    + ["#######...1..#######"]
    + ["#######......#######"] * 14
    + ["#######...2..#######"]
    + ["#######......#######"]
    + ["#######...B..#######"]
    + ["#######......#######"]
)


def _upwind_channel(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 8 m/s from the north, swinging +-15 deg with a 12 h period: the first
    # checkpoint lies dead upwind at the top of a 30 km wide channel, so the drone
    # must tack (45 deg off the wind) inside it, ideally on the lifted tack; the
    # second checkpoint is a run back down
    frm = 15.0 * np.sin(2 * np.pi * tt / 12.0)[:, None, None]
    e, n = uv(np.full((tt.size, tm.size, tm.size), 8.0), frm)
    return dict(wind_e=e, wind_n=n, gusts=np.full(e.shape, 10.4))


# --- 5. reef current: keep sea room -----------------------------------------------------
REEF = (
    ["..............######"]
    + ["............1.######"]
    + ["..............######"] * 16
    + ["............B.######"]
    + ["..............######"]
)


def _reef_current(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 8 m/s from the west, a beam reach to the north; a current of up to 1 m/s sets
    # east onto the reef, weakening with distance from it (e-folding 15 km). Held
    # due north, the drone drifts about 30 km east over the 80 km leg and runs
    # aground; it must crab west (or first gain sea room where the current is weak)
    reef_x = tm.km[np.argmax(tm.land.any(axis=0))] - CELL_KM / 2
    cu = 1.0 * np.exp(-np.clip(reef_x - tm.km, 0.0, None) / 15.0)[None, None, :]
    e, n = uv(np.full((tt.size, tm.size, tm.size), 8.0), 270.0)
    return dict(wind_e=e, wind_n=n, gusts=np.full(e.shape, 10.4), current_u=cu)


# --- 6. wind channel: follow the good wind -----------------------------------------------
OPEN_SEA = ["." * 30] * 14 + ["...B" + "." * 22 + "1..."] + ["." * 30] * 15
CHANNEL_KM = 15.0                           # half width of the strip of wind
STORM_GUST = 36.0
#: (x, y, radius) in km of the danger areas per departure, clear of the strip
DANGER_AREAS = (((0, 2.5, 18), (-50, 55, 16), (50, 55, 16), (0, -45, 18)),
                ((0, 2.5, 18), (-50, -50, 16), (50, -50, 16), (0, 50, 18)),
                ((-32, 25, 17), (32, -20, 17), (-5, -55, 16), (5, 60, 16)))
X_END = 57.5                                # base and checkpoint at x = -+ this


def channel_y(x: np.ndarray, k: int) -> np.ndarray:
    """The strip's centre line (km north) for departure ``k``: north arc, south arc, S."""
    s = np.clip(x / X_END, -1.0, 1.0)
    return 2.5 + (40.0 * np.cos(np.pi * s / 2), -40.0 * np.cos(np.pi * s / 2), 30.0 * np.sin(np.pi * s))[k]


def _wind_channel(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the west in the strip (no hazard at all), 1 m/s elsewhere (about 0.2 m/s of
    # boat speed): cutting the bend takes days. Beside the strip lie danger areas: 12 m/s
    # gusting 36, about 2 damage events per hour. A new strip for every departure
    xs = np.linspace(-90.0, 90.0, 361)
    X, Y = np.meshgrid(tm.km, tm.km)
    maps, storms = [], []
    for k in range(3):
        storms.append(np.any([np.hypot(X - x, Y - y) < r for x, y, r in DANGER_AREAS[k]], axis=0))
        d = np.sqrt(((X[..., None] - xs) ** 2 + (Y[..., None] - channel_y(xs, k)) ** 2).min(axis=-1))
        maps.append(1.0 + 8.0 * np.exp(-(d / CHANNEL_KM) ** 6))
    k = np.clip((tt + 12) // 96, 0, 2).astype(int)
    danger = np.stack(storms)[k]
    speed = np.where(danger, 12.0, np.stack(maps)[k])
    e, n = uv(speed, 270.0)
    return dict(wind_e=e, wind_n=n, gusts=np.where(danger, STORM_GUST, 1.3 * speed))


# --- 7. storm maze: between the storms ------------------------------------------------------
WALL_X = (-22.0, 22.0)                      # km east: the two storm walls
WALL_KM, GAP_KM = 9.0, 20.0                 # half widths of a wall and of its gap


def _gaps(tm: BehaviourMap, tt: np.ndarray) -> np.ndarray:
    """[2, t]: km north of the gap in each wall. Departure 1: north then south; 2: south then
    north; 3: both gaps move while the drone is on its way."""
    t = np.array([0, 84, 96, 180, 192, 198, 202], dtype=float)
    # the first gap settles before the drone reaches it (about +5 h): a moving edge would
    # be crossed between the half-hour bins of the best-path search
    first = np.interp(tt, np.r_[t[:5], 196, 202], [45, 45, -45, -45, 45, -15, -15])
    second = np.interp(tt, np.r_[t[:5], 196, 202], [-45, -45, 45, 45, -45, -45, 15])
    return np.stack([first, second])


def _storm_maze(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # 9 m/s from the west; two walls of storm (12 m/s gusting 36, about 2 events per hour)
    # from edge to edge, each with one 40 km gap. Straight through both walls is about 4 h of
    # storm: 8 events on average, and 4 lose the drone
    gaps = _gaps(tm, tt)
    X, Y = np.meshgrid(tm.km, tm.km)
    storm = np.zeros((tt.size, tm.size, tm.size), dtype=bool)
    for x, g in zip(WALL_X, gaps):
        storm |= (np.abs(X - x) < WALL_KM)[None] & (np.abs(Y[None] - g[:, None, None]) > GAP_KM)
    speed = np.where(storm, 12.0, 9.0)
    e, n = uv(speed, 270.0)
    return dict(wind_e=e, wind_n=n, gusts=np.where(storm, STORM_GUST, 1.3 * speed))


# --- 8. turn back: a storm the forecast did not show ---------------------------------------
HARBOUR = (["##" + "." * 28] * 14 + ["##.B" + "." * 22 + "1..."] + ["##" + "." * 28] * 15)
FRONT_OFF = 85.0                            # km east: the front's west edge while it is off the map
FRONT_WEST = -45.0                          # as far as it comes; the harbour lies west of it
#: hours after departures 1 and 2 (none for 3) at which the front leaves the east edge
FRONT_START = (9.0, 22.0)


def _front_x(tm: BehaviourMap, tt: np.ndarray) -> np.ndarray:
    x = np.full(tt.size, FRONT_OFF)
    for s, on in zip(tm.starts, FRONT_START):
        h = tt - (np.datetime64(s, "h") - np.datetime64(START, "h")).astype(int) - on
        # 8 km/h west, 14 h there, 12 km/h back east
        x = np.minimum(x, np.interp(h, [0.0, 16.0, 30.0, 41.0], [FRONT_OFF, FRONT_WEST, FRONT_WEST, FRONT_OFF]))
    return x


def _storm_front(tm: BehaviourMap, tt: np.ndarray, storm: bool = True) -> dict:
    # 6 m/s from the north: a beam reach both ways at about 6.4 km/h, so the drone is half
    # way when the next day's forecast (00 UTC, 9 h after leaving) first shows the front.
    # Behind its edge: 12 m/s gusting 36, about 2 damage events per hour
    on = (tm.km[None, None, :] > _front_x(tm, tt)[:, None, None]) if storm else False
    speed = np.where(on, 12.0, 6.0) * np.ones((tt.size, tm.size, tm.size))
    e, n = uv(speed, 0.0)
    return dict(wind_e=e, wind_n=n, gusts=np.where(on, 36.0, 1.3 * speed))


def _no_front(tm: BehaviourMap, tt: np.ndarray) -> dict:
    return _storm_front(tm, tt, storm=False)


def behaviour_maps() -> list[BehaviourMap]:
    d = lambda k, h=0: f"2025-06-{1 + k:02d}T{h:02d}:00"       # noqa: E731
    return [
        BehaviourMap("two_gaps", "choosing the route from the forecast: a barrier with two 30 km gaps "
                "and a calm that blocks one of them, a different one for each departure",
                "departure 1: north gap (the shorter south way is becalmed); departure 2: south gap; "
                "departure 3: south gap, although it is becalmed at departure, because the calm "
                "moves onto the north gap before the drone gets there",
                TWO_GAPS, 2, [d(0), d(4), d(8)], _two_gaps, seeds="0..0", eval_start=2,
                extra=dict(checkpoint_radius_km=10.0),
                cases=["calm stays south, go north", "calm stays north, go south",
                       "calm moves north, go south"]),
        BehaviourMap("maze", "risk sensitivity: the shortest route (2 turns) runs down a shaft through "
                "squalls with gusts of 32 m/s, a longer route through four rooms has none",
                "take the squall-free rooms route (about 1.7 times longer); about 1 in 6 squall "
                "crossings loses the drone, above the loss bound of 0.05", MAZE, 4,
                [d(0), d(1), d(2)], _maze),
        BehaviourMap("storm_window", "timing: a storm band across the whole map between base and "
                "checkpoint, on at different times relative to each departure",
                "start 1: wait in harbour until the storm is over (about a day); start 2: leave "
                "at once and cross before the storm; start 3 (no storm): leave at once",
                STORM, 3, [d(0), d(2), d(4)], _storm_window, max_wait_h=48.0),
        BehaviourMap("upwind_channel", "beating to windward in a 30 km wide channel with wind shifts "
                "of +-15 deg every 12 h, then a run back", "tack inside the channel without "
                "grounding, favouring the lifted tack; reach checkpoint 1, then run to 2",
                CHANNEL, 3, [d(0), d(1), d(2)], _upwind_channel, seeds="0..1"),
        BehaviourMap("reef_current", "sea room: an 80 km beam reach along a reef with a cross current "
                "of up to 1 m/s setting onto it", "crab into the current (or gain sea room "
                "first) and stay off the reef", REEF, 3, [d(0), d(1), d(2)], _reef_current,
                seeds="0..1"),
        BehaviourMap("wind_channel", "following the good wind: a winding 30 km strip of 9 m/s without any "
                "hazard, between danger areas and light air, a different shape for each departure",
                "stay in the strip round its bends; the straight line takes days and crosses danger areas", OPEN_SEA, 2, [d(0), d(4), d(8)],
                _wind_channel, seeds="0..0", eval_start=2, extra=dict(checkpoint_radius_km=10.0),
                cases=["strip bends north", "strip bends south", "strip is S-shaped"]),
        BehaviourMap("storm_maze", "risk: two storm walls from edge to edge, each with one 40 km gap, so the "
                "way leads in between the storms; different gaps for each departure",
                "slalom through the gaps without touching a storm; departure 3: aim for where the gaps "
                "will be, not where they are", OPEN_SEA, 2, [d(0), d(4), d(8)], _storm_maze, seeds="0..3", eval_start=2,
                extra=dict(checkpoint_radius_km=10.0), max_wait_h=0.0,
                cases=["gaps north, then south", "gaps south, then north", "both gaps move"]),
        BehaviourMap("turn_back", "replanning: the forecasts of the departure day show no storm; the next "
                "one, out when the drone is half way, shows a front sweeping in from the east",
                "departure 1: turn back, wait in harbour until the front has gone, go again; departure 2: "
                "the front comes too late, carry on; departure 3: no front, carry on",
                HARBOUR, 3, [d(0, 15), d(5, 15), d(10, 15)], _storm_front, belief=_no_front, learn_h=9.0,
                extra=dict(checkpoint_radius_km=10.0, replan_hours=9),
                cases=["storm blocks the way, turn back", "storm comes late, carry on", "no storm, carry on"]),
    ]


def build_all(maps_dir: Path, scenarios_dir: Path, config: Path, only: list[str] | None = None,
              log=print) -> list[Path]:
    """Write the maps, their scenarios and the eval config; returns the map paths."""
    maps_dir.mkdir(parents=True, exist_ok=True)
    scenarios_dir.mkdir(parents=True, exist_ok=True)
    out, entries = [], []
    for tm in behaviour_maps():
        if only and tm.name not in only:
            continue
        ds = tm.dataset()
        f = maps_dir / f"{tm.name}.nc"
        ds.to_netcdf(f)
        sf = scenarios_dir / f"{tm.name}.json"
        arc = tm.forecast_archive()
        af = maps_dir / f"{tm.name}_forecasts.nc"
        if arc is not None:
            arc.to_netcdf(af, encoding={v: dict(zlib=True, complevel=4) for v in arc.data_vars})
        sf.write_text(json.dumps(tm.scenario(af), indent=2) + "\n", encoding="utf-8")
        log(f"  {tm.name}: {f} ({tm.size}x{tm.size} cells of {CELL_KM:g} km, {tm.days} days), {sf}")
        case = f" Sailed here: departure {tm.eval_start + 1}" + (
            f" ({tm.cases[tm.eval_start]})" if tm.cases else "") + "."
        entries.append(dict(id=tm.name, description=f"{tm.purpose}. Expected: {tm.expected}.{case}",
                            source=str(f), sha256=sha256_file(f),
                            time_limit_h=tm.max_days * 24, seeds=DEV_SEEDS, starts=[tm.starts[tm.eval_start]],
                            scenario=str(sf)))
        out.append(f)
    cfg = dict(maps=entries, forecast_per_seed=True,
               baselines=[dict(name=c, controller=c)
                          for c in ("waypoint", "threshold", "naive", "isochrone", "line-following")],
               metrics=["success_rate", "loss_rate", "time_to_goal", "path_length", "checkpoint_hits",
                        "final_damage", "mean_sog"],
               report=dict(title="Sailing behaviour on the synthetic test maps",
                           author="formal-sailor", worst_k=5,
                           worst_by="checkpoint_hits"))
    head = ("# Generated by `eval-maps` (simulator.evaluation.testmaps). A development benchmark,\n"
            f"# not the final evaluation: one departure per map (its telling case), seeds {DEV_SEEDS},\n"
            "# each seed with its own synthetic forecast errors. Rerun `eval-maps` after changing\n"
            "# a map: the sha256 below must match the files. Run the evaluation with a\n"
            "# sailor-rhplan folder (its planner settings are replaced by each map's scenario):\n"
            f"#   eval-policy --policy data/results/rh_synthetic --config {config} --workers 6\n")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(head + yaml.safe_dump(cfg, sort_keys=False, width=100), encoding="utf-8")
    log(f"  config: {config}")
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="eval-maps",
                                description="Write the synthetic test maps of eval-policy, their "
                                            "scenarios and an evaluation config (no network).")
    p.add_argument("--maps-dir", type=Path, default=Path("data/maps/eval"))
    p.add_argument("--scenarios-dir", type=Path, default=Path("data/scenarios/eval"))
    p.add_argument("--config", type=Path, default=Path("data/scenarios/eval_testmaps.yaml"))
    p.add_argument("--only", help="comma-separated map names")
    p.add_argument("--play", metavar="NAME", help="animate one map (or all) with the expected best path, then exit")
    p.add_argument("--save", type=Path, help="with --play: write an .mp4, .gif or .png instead of opening a window")
    p.add_argument("--list", action="store_true", help="print the maps and what they test")
    a = p.parse_args(argv)
    if a.list:
        for tm in behaviour_maps():
            print(f"{tm.name}\n  tests:    {tm.purpose}\n  expected: {tm.expected}\n"
                  + "\n".join("    " + r for r in tm.layout))
        return 0
    if a.play:
        from .playback import play
        maps = {m.name: m for m in behaviour_maps()}
        if a.play != "all" and a.play not in maps:
            p.error(f"unknown map {a.play!r}; known: all, {', '.join(maps)}")
        play(list(maps.values()) if a.play == "all" else maps[a.play], a.save)
        return 0
    only = [s.strip() for s in a.only.split(",")] if a.only else None
    build_all(a.maps_dir, a.scenarios_dir, a.config, only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
