"""The plan records: what a planning mission runner reports about its plans to
``eval-policy`` (``runner.plan_records()``, see ``policies``), typed.

- ``WindowRecord``: one replan: what the plan predicted (``pr_mis``, ``pr_lost``, ...),
  what it cost (the window MDP's size and build time, the synthesis time) and the
  window MDP's shape.
- ``PlanRecords``: one mission's window records and the runtime monitor's steps; with
  ``RunOptions.record_plans`` also where the plans expected the drone
  (``ExpectedCells``) and their value maps (``ValueMaps``).

The module also owns what ``eval-policy`` makes of them: the scalars of the episode meta
``plan`` (``PlanRecords.summary``, measured by ``PLAN_METRICS``), the cut of the value
maps to the weather series' moments (``series_hours``), and the side files beside the
trajectory (``SIDES``, ``PlanRecords.write``, ``read_side``). It needs numpy only at
import: the planners fill the records, and polars is in the optional ``eval`` extra.

The field names are the keys of the side files and of the episode meta ``plan``, so
evaluations written before keep reading.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

import numpy as np

#: the files beside a trajectory (``<episode>_<kind>.parquet``): ``states``, where the plans
#: expected the drone (``ExpectedCells``); ``values``, the plans' value maps at the weather
#: series' moments (``ValueMaps.series``); ``windows``, one row per replan (``WindowRecord``)
SIDES = ("states", "values", "windows")
SERIES_N = 8      # the moments of a mission the report's weather series shows
EXPECTED_FLOOR = 1e-3   # ``ExpectedCells`` keeps the cells a plan puts the drone in with at least this


def series_hours(hours: float, n: int = SERIES_N) -> np.ndarray:
    """The ``n`` moments of the weather series: evenly from departure to the end ``hours``."""
    return np.linspace(0.0, max(float(hours), 0.0), n)


def _cost(metric: str, description: str, unit: str = ""):
    """A cost of the window plan, measured per mission as the mean over its replans."""
    return field(default=None, metadata=dict(metric=metric, unit=unit, description=description))


def _shape():
    """The window MDP's shape (the episode meta ``plan`` takes it from the first replan)."""
    return field(default=None, metadata=dict(shape=True))


@dataclass
class WindowRecord:
    """One replan of a mission. The planner fills it from its plan and the plan's ``cost``
    (``rhplan.base.synth.plan_cost``: ``synth_s`` and ``WindowModel.stats()``)."""
    issue: str = ""                       # issue time of the forecast, ISO minutes
    step: int = 0                         # MDP step of the replan since departure
    k: int = 0                            # checkpoints visited then
    d: int = 0                            # damage level then
    c: int = 0                            # the drone's cell then, -1 outside the MDP cells
    # --- what the plan predicted ---------------------------------------------------------
    delta: float | None = None            # the window's loss bound
    mu: float | None = None               # the Lagrange multiplier the synthesis chose
    pr_mis: float | None = None           # Pr(all checkpoints within the window)
    pr_lost: float | None = None          # Pr(lost within the window)
    pr_lost_exec: float | None = None     # Pr(lost) during the executed part
    lowest_loss: float | None = None      # 1 - V_safe at the start state
    aborted: bool = False                 # the plan is the safest policy (abort)
    value: float | None = None            # J at the start state
    pr_progress: float | None = None      # Pr(the window's progress state or next checkpoint by its end)
    pr_progress_exec: float | None = None # the same by the next replan
    # --- what happened --------------------------------------------------------------------
    progressed: bool | None = None        # alive and in the progress state at the next replan
    # --- what it cost ---------------------------------------------------------------------
    states: int | None = _cost("states_per_window", "distinct states of a window MDP (step, checkpoint "
                               "progress, damage, cell or coarse group), mean over the replans")
    edges: int | None = _cost("edges_per_window", "transitions (nonzero entries of the step matrices) "
                              "of a window MDP, mean over the replans")
    rollouts: int | None = _cost("rollouts_per_window", "simulated rollouts that built a window MDP, "
                                 "mean over the replans")
    matrix_mb: float | None = _cost("matrix_mb", "size of a window MDP's matrices, mean over the replans", "MB")
    build_s: float | None = _cost("build_s_per_window", "seconds to build a window MDP (recorded at the "
                                  "build, also for a cached model), mean over the replans", "s")
    synth_s: float | None = _cost("synth_s_per_window", "seconds to synthesise a window plan, mean over "
                                  "the replans", "s")
    device: str = ""                      # where the window MDP was built
    # --- the window MDP's shape -----------------------------------------------------------
    cells: int | None = _shape()
    window_steps: int | None = _shape()
    step_hours: float | None = _shape()   # the first step's length
    window_h: float | None = _shape()     # all steps
    n_headings: int | None = _shape()
    samples_side: int | None = _shape()   # rollouts per cell: side x side start points
    est_dt_s: float | None = _shape()     # engine step of the rollouts

    def as_dict(self) -> dict:
        return asdict(self)


#: the costs ``PlanRecords.summary`` averages over the replans, and the shape it takes from
#: the first one (fields of ``WindowRecord``)
COSTS = tuple(f.name for f in fields(WindowRecord) if "metric" in f.metadata)
SHAPE = tuple(f.name for f in fields(WindowRecord) if f.metadata.get("shape"))


@dataclass(frozen=True)
class PlanMetric:
    """A metric of ``eval-policy`` on the episode meta ``plan`` (``evaluation.metrics``)."""
    name: str
    key: str                          # key of ``PlanRecords.summary``
    higher_is_better: bool | None
    unit: str
    description: str


#: what the plans predicted and what they cost, per mission. NaN for a controller that does
#: not plan and for episodes sailed before the plan records existed
PLAN_METRICS: tuple[PlanMetric, ...] = (
    PlanMetric("pred_loss", "pred_loss", None, "", "loss probability the plans predicted for the parts "
               "they executed: 1 - prod(1 - Pr(lost in the executed part)) over the replans"),
    PlanMetric("replans", "replans", None, "", "replans (window plans) during the mission"),
    PlanMetric("monitor_steps", "monitor_steps", None, "",
               "MDP steps at which the runtime monitor overrode the mission policy (outside R_delta)"),
    PlanMetric("aborted_windows", "aborted_windows", None, "", "windows whose plan aborted to the safest policy"),
    *(PlanMetric(f.metadata["metric"], f.name, False, f.metadata["unit"], f.metadata["description"])
      for f in fields(WindowRecord) if "metric" in f.metadata),
)


@dataclass
class ExpectedCells:
    """Where the plans expected the drone: one row per (replan, MDP cell) with ``p``, the
    highest probability over the window's steps that the plan puts the drone in that cell
    (at least ``EXPECTED_FLOOR``); ``hours`` of the replan since departure."""
    hours: np.ndarray
    iy: np.ndarray
    ix: np.ndarray
    p: np.ndarray

    @classmethod
    def from_peaks(cls, cells: np.ndarray, peaks: list[tuple[float, np.ndarray]]) -> ExpectedCells:
        """From ``cells`` [C, 2] (iy, ix of the MDP cells) and per replan (hours, [C] peak
        probability), keeping the cells at or above ``EXPECTED_FLOOR``."""
        cells = np.asarray(cells)
        keep = [(h, np.flatnonzero(peak >= EXPECTED_FLOOR), peak) for h, peak in peaks]
        return cls(hours=np.concatenate([np.full(c.size, h, float) for h, c, _ in keep]),
                   iy=np.concatenate([cells[c, 0] for _, c, _ in keep]).astype(np.int32),
                   ix=np.concatenate([cells[c, 1] for _, c, _ in keep]).astype(np.int32),
                   p=np.concatenate([peak[c].astype(float) for _, c, peak in keep]))

    def columns(self) -> dict[str, np.ndarray]:
        return dict(hours=self.hours, iy=self.iy, ix=self.ix, p=self.p)


@dataclass
class ValueMaps:
    """The value maps of the plans in force, one per MDP step of the mission: ``hours`` [S]
    since departure, ``cells`` [C, 2] (iy, ix) and ``values`` float32 [S, C], J of the plan
    at that step for the drone's checkpoint progress and damage then (0 where the window
    MDP cannot reach)."""
    hours: np.ndarray
    cells: np.ndarray
    values: np.ndarray

    def series(self, hours: float) -> dict[str, np.ndarray]:
        """The maps the weather series shows: for each of its moments (``series_hours`` of a
        mission of ``hours``) the last step at or before it, as columns ``moment`` (its index
        in the series), ``hours`` (the step's), ``iy``, ``ix``, ``value`` (cells with a value)."""
        h, vals, cells = np.asarray(self.hours, float), np.asarray(self.values), np.asarray(self.cells)
        parts = []
        for m, t in enumerate(series_hours(hours)):
            before = np.flatnonzero(h <= t + 1e-6)
            if not before.size:
                continue
            i = before[-1]
            ok = np.flatnonzero(np.isfinite(vals[i]) & (vals[i] > 0))
            parts.append((np.full(ok.size, m, np.int32), np.full(ok.size, h[i]), cells[ok, 0].astype(np.int32),
                          cells[ok, 1].astype(np.int32), vals[i, ok].astype(np.float32)))
        cols = ("moment", "hours", "iy", "ix", "value")
        if not parts:
            return {}
        return {c: np.concatenate([p[j] for p in parts]) for j, c in enumerate(cols)}


@dataclass
class PlanRecords:
    """What a planning runner did on one mission (see the module)."""
    windows: list[WindowRecord] = field(default_factory=list)
    monitor_steps: int = 0
    states: ExpectedCells | None = None
    values: ValueMaps | None = None

    def summary(self) -> dict | None:
        """The scalars of the episode meta ``plan`` (``PLAN_METRICS``): ``replans``,
        ``monitor_steps``, ``aborted_windows``, ``pred_loss`` (1 - prod(1 - pr_lost_exec)
        over the replans), ``device``, the means over the replans of ``COSTS`` and the window
        MDP's ``SHAPE`` (of the first replan); None without window records."""
        w = self.windows
        if not w:
            return None

        def col(k):
            return np.array([np.nan if getattr(r, k) is None else float(getattr(r, k)) for r in w], dtype=float)

        exec_lost = np.clip(np.nan_to_num(col("pr_lost_exec"), nan=0.0), 0.0, 1.0)
        out = dict(replans=len(w), monitor_steps=int(self.monitor_steps),
                   aborted_windows=int(sum(bool(r.aborted) for r in w)),
                   pred_loss=round(float(1.0 - np.prod(1.0 - exec_lost)), 8),
                   device=next((str(r.device) for r in w if r.device), ""))
        for k in COSTS:
            v = col(k)
            out[k] = None if np.isnan(v).all() else round(float(np.nanmean(v)), 6)
        return {**out, **{k: getattr(w[0], k) for k in SHAPE}}

    def write(self, path_of: Callable[[str], Path], hours: float) -> None:
        """The side files of the episode, one per kind of ``SIDES`` with data, to
        ``path_of(kind)``; the value maps cut to the weather series of a mission of ``hours``."""
        import polars as pl
        tables = {}
        if self.windows:
            tables["windows"] = pl.DataFrame([r.as_dict() for r in self.windows], infer_schema_length=None)
        if self.states is not None:
            tables["states"] = pl.DataFrame(self.states.columns())
        if self.values is not None:
            tables["values"] = pl.DataFrame(self.values.series(hours))
        for kind, df in tables.items():
            if df.height:
                df.write_parquet(path_of(kind))


def read_side(path: Path, kind: str):
    """A side file as a polars DataFrame, or None if there is none (or, for ``values``, one
    written before the weather series' ``moment`` existed)."""
    if kind not in SIDES:
        raise ValueError(f"unknown side file {kind!r}; known: {', '.join(SIDES)}")
    if not Path(path).is_file():
        return None
    import polars as pl
    df = pl.read_parquet(path)
    return None if kind == "values" and "moment" not in df.columns else df
