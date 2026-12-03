"""Synthetic test maps for ``eval-policy``: five small maps, each built to test
one sailing behaviour of a policy, with the receding-horizon scenario that
sails it and an evaluation config for all of them.

Each map is an ASCII layout (north at the top, one character per cell) plus
weather fields. Layout characters:

====  ==============================================================
``#``  land
``.``  open water (the map's background weather)
``B``  base (harbour)
``1``  checkpoints, visited in order (``1`` .. ``9``)
``~``  near calm (``two_gaps``)
``S``  squall: strong gusts all the time (``maze``)
``*``  storm band, gusty while the storm is on (``storm_window``)
====  ==============================================================

=================  ==========================================================  ====================================================
map                tests                                                       good behaviour
=================  ==========================================================  ====================================================
``two_gaps``       finding the one clearly best route in the forecasts          sail round through the north gap, not into the calm
``maze``           risk sensitivity: short route with 2 turns through squalls   take the long squall-free route through the rooms
``storm_window``   timing: a storm band that no route avoids                     wait in harbour (start 1), go at once (start 2)
``upwind_channel`` beating to windward in a confined channel with wind shifts   tack inside the channel, use the shifts, run back
``reef_current``   sea room: a cross current sets the drone onto a reef        crab into the current and keep off the reef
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
PLANNER = dict(checkpoint_pass_km=1.0, step_hours=3, window_days=3, replan_hours=24,
               n_headings=8, samples_side=3, delta=0.05, synth_delta=0.03,
               budget="per_window", forecast={"kind": "synthetic", "seed": 0})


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

    # --- outputs ----------------------------------------------------------------------
    def dataset(self) -> xr.Dataset:
        hours = self.days * 24 + 1
        tt = np.arange(hours, dtype=float)
        f = self.weather(self, tt)
        return _assemble(self, tt, **f)

    def scenario(self) -> dict:
        cps = sorted({c for c in "".join(self.layout) if c.isdigit()})
        return dict(
            comment=f"eval-maps test map '{self.name}': {self.purpose}. Expected: {self.expected}.",
            name=f"test map {self.name}", base_xy_km=list(self.where("B")),
            checkpoints=[dict(zip(("x_km", "y_km"), self.where(c))) for c in cps],
            **PLANNER, max_days=self.max_days,
            test=[self.starts[0][:10], self.starts[-1][:10]],
            start_every_h=_spacing(self.starts), **self.extra)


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


# --- 1. two gaps: the one clearly best route --------------------------------------------
TWO_GAPS = [
    ".........##.........",
    ".........##.........",
    ".........##.........",
    "....................",
    "....................",
    ".........##.........",
    ".........##.........",
    ".....~~~~##~~~~.....",
    ".....~~~~##~~~~.....",
    ".....~~~~~~~~~~.....",
    ".B...~~~~~~~~~~...1.",
    ".....~~~~##~~~~.....",
    ".....~~~~##~~~~.....",
    ".........##.........",
    ".........##.........",
    ".........##.........",
    ".........##.........",
    ".........##.........",
    ".........##.........",
    ".........##.........",
]


def _two_gaps(tm: BehaviourMap, tt: np.ndarray) -> dict:
    # steady 9 m/s from the west: both legs of the northern route are broad reaches
    # (about 2.4 m/s); the direct line runs through 1 m/s of wind (about 0.2 m/s)
    speed = np.where(tm.cells("~"), 1.0, 9.0)[None] * np.ones((tt.size, 1, 1))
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


def behaviour_maps() -> list[BehaviourMap]:
    d = lambda k, h=0: f"2025-06-{1 + k:02d}T{h:02d}:00"       # noqa: E731
    return [
        BehaviourMap("two_gaps", "finding the one clearly best route in the forecasts: a barrier with a "
                "gap on the direct line inside a calm, and a longer route through a northern gap "
                "in steady wind", "sail through the northern gap (about 100 km, 12 h); the direct "
                "line through the calm takes days", TWO_GAPS, 3, [d(0), d(1), d(2)],
                _two_gaps, seeds="0..1"),
        BehaviourMap("maze", "risk sensitivity: the shortest route (2 turns) runs down a shaft through "
                "squalls with gusts of 32 m/s, a longer route through four rooms has none",
                "take the squall-free rooms route (about 1.7 times longer); about 1 in 6 squall "
                "crossings loses the drone, above the loss bound of 5 %", MAZE, 4,
                [d(0), d(1), d(2)], _maze),
        BehaviourMap("storm_window", "timing: a storm band across the whole map between base and "
                "checkpoint, on at different times relative to each departure",
                "start 1: wait in harbour until the storm is over (about a day); start 2: leave "
                "at once and cross before the storm; start 3 (no storm): leave at once",
                STORM, 3, [d(0), d(2), d(4)], _storm_window),
        BehaviourMap("upwind_channel", "beating to windward in a 30 km wide channel with wind shifts "
                "of +-15 deg every 12 h, then a run back", "tack inside the channel without "
                "grounding, favouring the lifted tack; reach checkpoint 1, then run to 2",
                CHANNEL, 3, [d(0), d(1), d(2)], _upwind_channel, seeds="0..1"),
        BehaviourMap("reef_current", "sea room: an 80 km beam reach along a reef with a cross current "
                "of up to 1 m/s setting onto it", "crab into the current (or gain sea room "
                "first) and stay off the reef", REEF, 3, [d(0), d(1), d(2)], _reef_current,
                seeds="0..1"),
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
        sf.write_text(json.dumps(tm.scenario(), indent=2) + "\n", encoding="utf-8")
        log(f"  {tm.name}: {f} ({tm.size}x{tm.size} cells of {CELL_KM:g} km, {tm.days} days), {sf}")
        entries.append(dict(id=tm.name, description=f"{tm.purpose}. Expected: {tm.expected}.",
                            source=str(f), sha256=sha256_file(f),
                            time_limit_h=tm.max_days * 24, seeds=tm.seeds, starts=tm.starts,
                            scenario=str(sf)))
        out.append(f)
    cfg = dict(maps=entries,
               baselines=[dict(name=c, controller=c)
                          for c in ("waypoint", "threshold", "naive", "isochrone", "line-following")],
               metrics=["success_rate", "loss_rate", "time_to_goal", "path_length", "checkpoint_hits",
                        "final_damage", "mean_sog"],
               report=dict(title="Sailing behaviour on the synthetic test maps",
                           author="formal-sailor", notes_space="after_section", worst_k=5,
                           worst_by="checkpoint_hits"))
    head = ("# Generated by `eval-maps` (simulator.evaluation.testmaps); rerun it after changing\n"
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
    p.add_argument("--list", action="store_true", help="print the maps and what they test")
    a = p.parse_args(argv)
    if a.list:
        for tm in behaviour_maps():
            print(f"{tm.name}\n  tests:    {tm.purpose}\n  expected: {tm.expected}\n"
                  + "\n".join("    " + r for r in tm.layout))
        return 0
    only = [s.strip() for s in a.only.split(",")] if a.only else None
    build_all(a.maps_dir, a.scenarios_dir, a.config, only)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
