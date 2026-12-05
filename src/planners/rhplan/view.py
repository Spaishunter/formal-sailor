"""``sailor-sim view --policy`` support for ``sailor-rhplan run`` folders.

The receding-horizon planner replans live every day, reusing the window MDPs
cached in ``<folder>/models`` (or building missing ones). The baseline
policies (``planners.baselines``) can sail beside it (``--baselines``),
GWeatherRouting's router among them when its optional package is installed and
OpenCPN's when ``OPENCPN_HOME`` and ``OPENCPN_PROFILE`` are set up
(``Policy.available()``). Registered as the ``rhplan`` entry of
``sailor_sim.policies`` (see ``simulator.viewer.policies``).
"""

from __future__ import annotations

import multiprocessing
from dataclasses import replace
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from simulator.utils.device import default_device
from simulator.utils.jsonio import read_json
from simulator.viewer.policies import RunOptions


def runner_device() -> str:
    """Device for the window-MDP rollouts of a runner: the GPU (``default_device``)
    in the main process, numpy in a worker process. ``eval-policy --workers N``
    builds a runner in each of N worker processes; on the GPU they would all
    allocate on one device and run out of its memory."""
    return "numpy" if multiprocessing.parent_process() is not None else default_device()


class RHPolicies:
    name = "sailor-rhplan"
    comparisons_scenario_only = True     # they read the forecasts and the map, never the window MDPs

    @property
    def comparisons(self) -> tuple[str, ...]:
        """The baseline policies that can run here (``planners.baselines``, in their
        order; the third-party routers only when their package or program is set up)."""
        from ..baselines import BASELINES, POLICIES
        return tuple(n for n in BASELINES if POLICIES[n].available())

    def matches(self, folder: Path) -> bool:
        f = folder / "summary.json"
        return f.exists() and "window_days" in read_json(f).get("scenario", {})

    def runner_factory(self, folder: Path, env: Environment, opts: RunOptions,
                       controller: str | None = None):
        from ..baselines import make_policy
        from ..utils.forecast import make_forecaster
        from .base.config import RHScenario
        from .base.planner import ModelStore, RHPlanner
        from .base.policy import RHPolicy
        from .base.runner import RHMissionRunner

        summary = read_json(folder / "summary.json")
        sc = (RHScenario.load(opts.scenario) if opts.scenario
              else RHScenario.from_dict(summary["scenario"]))
        if opts.forecast_seed is not None and sc.forecast.kind in ("synthetic", "archive"):
            # another draw of the synthetic errors (for an archive: of its fallback)
            sc = sc.replace(forecast=replace(sc.forecast, seed=opts.forecast_seed))
        rs = sc.resolve(env)
        store = ModelStore(make_forecaster(env.ds, sc.forecast), rs, sc,
                           cache_dir=folder / "models", log=lambda m: print(m, flush=True),
                           device=runner_device())
        planner = RHPlanner(store, rs, sc, env.cell_km)
        start = np.datetime64(opts.start or summary.get("starts", [sc.test[0]])[0], "h")

        record = getattr(opts, "record_plans", False)
        if controller is None:
            def make():
                return RHPolicy(seed=opts.seed, record_plans=record)
        else:
            if controller not in self.comparisons:
                raise ValueError(f"{self.name} has no comparison {controller!r} here; "
                                 f"available: {', '.join(self.comparisons)}")

            def make():
                return make_policy(controller)

        def new_runner() -> RHMissionRunner:
            return RHMissionRunner(env, rs, sc, make(), store, planner, start, seed=opts.seed)
        return new_runner


SOURCE = RHPolicies()
