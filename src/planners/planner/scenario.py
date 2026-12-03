"""Mission scenario: base, checkpoints with time windows, MDP settings.

A scenario is a small JSON file (see ``data/scenarios/``) and is independent of the
grid resolution: positions are km from the map centre and are resolved to
cells of whatever map the planner runs on (``Scenario.resolve``).
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment


@dataclass(frozen=True)
class Checkpoint:
    x_km: float
    y_km: float
    open_h: float        # window opens, hours after departure
    close_h: float       # window closes, hours after departure


@dataclass(frozen=True)
class WeatherThresholds:
    """Regional weather level from the map-wide maximum gusts and wave height."""

    building_gust_mps: float = 15.0
    building_wave_m: float = 3.0
    storm_gust_mps: float = 22.0
    storm_wave_m: float = 5.0


@dataclass(frozen=True)
class Scenario:
    base_xy_km: tuple[float, float]
    checkpoints: tuple[Checkpoint, ...]
    #: cells whose centre is within this distance of a checkpoint count as
    #: "in the checkpoint"; 0 = only the cell containing the point
    checkpoint_radius_km: float = 0.0
    #: side, in cells, of a square block centred on the checkpoint's cell that
    #: counts as "in the checkpoint" (3 = 3 x 3 cells); 0 = off. Combined with
    #: the radius (union); only water cells count
    checkpoint_square: int = 0
    #: a cell counts as "in the checkpoint" if any part of it lies within this
    #: distance (km) of the checkpoint's coordinate, i.e. the drone can pass
    #: that close while in the cell; 0 = off. Combined with the others (union)
    checkpoint_pass_km: float = 0.0
    step_hours: int = 3                 # MDP time step Delta
    horizon_days: float = 14.0
    n_headings: int = 8                 # K compass headings
    p: float = 0.95                     # return-probability threshold
    #: synthesise with this threshold (a margin above p, e.g. 0.97); None = p
    synth_p: float | None = None
    #: the planner departs only if the constrained Pr(mission) exceeds this
    min_mission: float = 1e-3
    #: near-tie tolerance of the synthesis: actions within this of the best
    #: objective are ranked by expected distance to the next goal (0 = off)
    tie_eps: float = 0.0
    weather: WeatherThresholds = field(default_factory=WeatherThresholds)
    #: wind-direction sectors in the weather state (1 = the proposal's three
    #: levels only; 4 = level x N/E/S/W)
    wind_sectors: int = 1
    #: training and test periods, ISO dates, inclusive ("" = whole map)
    train: tuple[str, str] = ("", "")
    test: tuple[str, str] = ("", "")
    vessel: str = "saildrone"
    dt_s: float = 60.0                  # simulator step for estimation and evaluation

    # --- derived --------------------------------------------------------------
    @property
    def horizon_steps(self) -> int:
        return int(round(self.horizon_days * 24 / self.step_hours))

    @property
    def headings_deg(self) -> np.ndarray:
        return np.arange(self.n_headings) * 360.0 / self.n_headings

    def windows_steps(self) -> list[tuple[int, int]]:
        """Windows as MDP step indices: visited at step t if open <= t <= close."""
        return [(int(np.ceil(c.open_h / self.step_hours - 1e-9)),
                 int(np.floor(c.close_h / self.step_hours + 1e-9))) for c in self.checkpoints]

    # --- I/O -------------------------------------------------------------------
    @classmethod
    def from_dict(cls, d: dict) -> Scenario:
        d = dict(d)
        d["base_xy_km"] = tuple(d["base_xy_km"])
        d["checkpoints"] = tuple(Checkpoint(**c) for c in d["checkpoints"])
        if "weather" in d:
            d["weather"] = WeatherThresholds(**d["weather"])
        for k in ("train", "test"):
            if k in d:
                d[k] = tuple(d[k])
        d.pop("comment", None)
        return cls(**d)

    @classmethod
    def load(cls, path: str | Path) -> Scenario:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    def to_dict(self) -> dict:
        return asdict(self)

    def resolve(self, env: Environment) -> ResolvedScenario:
        return ResolvedScenario.build(self, env)


@dataclass
class ResolvedScenario:
    """A scenario placed on a map: cell indices instead of km."""

    scenario: Scenario
    water: np.ndarray            # bool [y, x]: cells the MDP uses
    cells: np.ndarray            # int [C, 2]: (iy, ix) of each MDP cell
    index: np.ndarray            # int [y, x]: MDP cell index or -1
    base: int                    # MDP index of the base cell
    checkpoint_cells: list[np.ndarray]   # bool [C] per checkpoint
    notes: list[str]

    @property
    def n_cells(self) -> int:
        return int(self.cells.shape[0])

    @property
    def base_cell(self) -> tuple[int, int]:
        iy, ix = self.cells[self.base]
        return int(iy), int(ix)

    @classmethod
    def build(cls, sc: Scenario, env: Environment) -> ResolvedScenario:
        notes: list[str] = []
        marine_ok = np.isfinite(env.wave_height).all(axis=0) & np.isfinite(env.current_u).all(axis=0)
        water = ~env.land & marine_ok
        if (~env.land & ~marine_ok).any():
            notes.append(f"{int((~env.land & ~marine_ok).sum())} sea cells without complete "
                         "marine data are treated as impassable")
        cells = np.argwhere(water)
        index = np.full(water.shape, -1, dtype=int)
        index[water] = np.arange(cells.shape[0])
        cx, cy = env.x_km[cells[:, 1]], env.y_km[cells[:, 0]]

        def nearest(x: float, y: float, what: str) -> int:
            iy, ix, inside = env.cell_of(x, y)
            if inside and water[iy, ix]:
                return int(index[iy, ix])
            i = int(np.argmin((cx - x) ** 2 + (cy - y) ** 2))
            notes.append(f"{what} at ({x:.1f}, {y:.1f}) km is not a water cell; "
                         f"moved to the nearest one at ({cx[i]:.1f}, {cy[i]:.1f}) km")
            return i

        base = nearest(*sc.base_xy_km, "base")
        cps = []
        for i, c in enumerate(sc.checkpoints, 1):
            k = nearest(c.x_km, c.y_km, f"checkpoint {i}")
            m = np.zeros(cells.shape[0], dtype=bool)
            m[k] = True
            if sc.checkpoint_radius_km > 0:
                m |= (cx - c.x_km) ** 2 + (cy - c.y_km) ** 2 <= sc.checkpoint_radius_km ** 2
            if sc.checkpoint_square > 0:
                h = sc.checkpoint_square // 2
                iy0, ix0 = cells[k]
                m |= (np.abs(cells[:, 0] - iy0) <= h) & (np.abs(cells[:, 1] - ix0) <= h)
            if sc.checkpoint_pass_km > 0:
                half = env.cell_km / 2                      # distance from the point to the cell square
                gx = np.maximum(np.abs(cx - c.x_km) - half, 0.0)
                gy = np.maximum(np.abs(cy - c.y_km) - half, 0.0)
                m |= gx ** 2 + gy ** 2 <= sc.checkpoint_pass_km ** 2
            if m[base]:
                notes.append(f"checkpoint {i} includes the base cell")
            cps.append(m)
        return cls(sc, water, cells, index, base, cps, notes)
