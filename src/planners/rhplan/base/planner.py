"""The window MDPs: ``ModelStore``, the window MDP per (issue time, drone cell), built
from the forecaster over the states reachable from that cell, cached in memory and
(optionally) on disk. Missions that replan at the same time in the same cell share it.
Their synthesis is ``base.session.RHSession.plan``.
"""

from __future__ import annotations

import os
from collections import OrderedDict
from pathlib import Path

import numpy as np

from simulator.utils.jsonio import stable_hash
from ...utils.forecast import SYNTHETIC_DRAWS, Forecaster
from ...planner.scenario import ResolvedScenario
from .abstraction import WindowModel, build_window
from .config import RHScenario


def time_key(when) -> str:
    """An issue time as a file-name key, e.g. ``20251003T00``."""
    return str(np.datetime64(when, "h")).replace(":", "").replace("-", "")


class ModelStore:
    """Window MDPs by (issue time, origin cell) (memory LRU + optional ``cache_dir``)."""

    def __init__(self, forecaster: Forecaster, rs: ResolvedScenario, sc: RHScenario,
                 cache_dir: str | Path | None = None, with_zero: bool = False,
                 keep: int = 4, log=None, device: str = "numpy"):
        self.fc, self.rs, self.sc, self.with_zero, self.log = forecaster, rs, sc, with_zero, log
        self.device = device                # "numpy" or a PyTorch device ("auto", "mps", ...)
        self._pid = os.getpid()
        self.keep = keep
        self.mem: OrderedDict[str, WindowModel] = OrderedDict()
        self.dir = None
        if cache_dir is not None:
            tag = stable_hash(self.settings(), 10, "sha1", default=str)
            self.dir = Path(cache_dir) / f"{forecaster.kind}_{tag}"
            if not self.dir.exists():
                self._adopt_legacy_cache()
            self.dir.mkdir(parents=True, exist_ok=True)

    def __getstate__(self) -> dict:
        # pickled for spawned workers: they reload models from the disk cache, so
        # the memory LRU (hundreds of MB) is not sent along
        state = self.__dict__.copy()
        state["mem"] = OrderedDict()
        return state

    def settings(self) -> dict:
        """The key of the cached models: the scenario's model fields (``RHScenario.model_key``,
        every field but ``NOT_MODEL``) and what else the models depend on: the map, the
        forecaster, the resolved cells, the navigation controller's parameters."""
        sc = self.sc
        t = self.fc.truth
        return dict(scenario=sc.model_key(),
                    kind=self.fc.kind, base=self.rs.base,
                    cps=[np.flatnonzero(m).tolist() for m in self.rs.checkpoint_cells],
                    grid=[t.sizes["y"], t.sizes["x"], float(t["x"].values[1] - t["x"].values[0])],
                    t0=str(t["time"].values[0]), zero=self.with_zero,
                    title=t.attrs.get("title", ""),
                    **({"nav": sc.navigation().settings()} if sc.naive_navigation else {}),
                    # synthetic draws (also the archive's waves and currents): models
                    # built from older draws are not reused
                    **({"draws": SYNTHETIC_DRAWS} if self.fc.kind in ("synthetic", "archive") else {}))

    # --- caches keyed before 2026-12-05 ---------------------------------------------------
    # The key used to be a hand-written list of settings (``_legacy_settings``, verbatim). A
    # store whose folder does not exist yet takes over the folder of its legacy key, so the
    # models cached before keep being used. Remove both once those caches are migrated or gone.
    def _legacy_settings(self) -> dict:
        sc = self.sc
        t = self.fc.truth
        return dict(forecast=sc.forecast.__dict__ if sc.forecast.kind != "perfect" else "perfect",
                    kind=self.fc.kind, step=sc.step_hours, window=sc.window_steps,
                    headings=sc.n_headings, samples=sc.samples_side, est_dt=sc.est_dt_s, margin=sc.edge_margin_km,
                    land_margin=sc.land_margin_km,
                    vessel=sc.vessel, repair=sc.base_repair, base=self.rs.base,
                    cps=[np.flatnonzero(m).tolist() for m in self.rs.checkpoint_cells],
                    grid=[t.sizes["y"], t.sizes["x"], float(t["x"].values[1] - t["x"].values[0])],
                    t0=str(t["time"].values[0]), zero=self.with_zero,
                    title=t.attrs.get("title", ""),
                    reachable=True,
                    **(dict(coarse=[sc.coarse_after_steps, sc.coarse_growth, sc.coarse_keep_km])
                       if sc.coarsen else {}),
                    **(dict(late=[list(sc.late_step_hours), sc.late_est_dt_s])
                       if sc.late_step_hours else {}),
                    **({"damage": dict(sorted(sc.damage.items()))} if sc.damage else {}),
                    **({"nav": sc.navigation().settings()} if sc.naive_navigation else {}),
                    **({"draws": SYNTHETIC_DRAWS} if self.fc.kind in ("synthetic", "archive") else {}))

    def _adopt_legacy_cache(self) -> None:
        tag = stable_hash(self._legacy_settings(), 10, "sha1", default=str)
        old = self.dir.with_name(f"{self.fc.kind}_{tag}")
        if not old.is_dir():
            return
        try:
            old.rename(self.dir)
        except OSError:
            # another worker took it over (or created the new folder) first: use what is there
            if not self.dir.exists():
                raise
            return
        if self.log:
            self.log(f"model cache {old.name} -> {self.dir.name} (new key)")

    def forecast(self, when):
        return self.fc.issue(when, self.sc.window_hours + self.sc.step_hours)

    def get(self, when, origin: int) -> WindowModel:
        """The window MDP for the forecast issued at ``when`` over the states
        reachable from cell ``origin`` (``build_window``), coarse after the
        executed part with ``coarsen``."""
        key = f"{time_key(when)}_c{int(origin)}"
        if key in self.mem:
            self.mem.move_to_end(key)
            return self.mem[key]
        path = self.dir / f"{key}.npz" if self.dir is not None else None
        if path is not None and path.exists():
            m = WindowModel.load(path)
        else:
            # a worker process cannot use the parent's GPU context (Metal, CUDA, XPU): numpy there
            dev = self.device if os.getpid() == self._pid else "numpy"
            m = build_window(self.forecast(when), self.rs, self.sc, with_zero=self.with_zero,
                             log=self.log, device=dev, origin=origin)
            if path is not None:
                # one temporary file per process: workers that build the same model at
                # once (missions in parallel, eval-policy) each rename a complete file
                tmp = path.with_name(f"{key}.{os.getpid()}.tmp.npz")
                m.save(tmp)
                try:
                    tmp.replace(path)
                except PermissionError:
                    # Windows: another process saved the same model and has it open
                    # (os.replace cannot overwrite an open file); keep ours in memory
                    tmp.unlink(missing_ok=True)
                    if not path.exists():
                        raise
        self.mem[key] = m
        while len(self.mem) > self.keep:
            self.mem.popitem(last=False)
        return m
