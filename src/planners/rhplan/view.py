"""``sailor-sim view --policy`` support for ``sailor-rhplan run`` folders.

The receding-horizon planner replans live every day, reusing the window MDPs
cached in ``<folder>/models`` (or building missing ones). Its comparison
policies can sail beside it (``--baselines``), GWeatherRouting's router among
them when its optional package is installed and OpenCPN's when ``OPENCPN_HOME``
and ``OPENCPN_PROFILE`` are set up (``opencpn.available()``). Registered as the ``rhplan``
entry of ``sailor_sim.policies`` (see ``simulator.viewer.policies``).
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from simulator.utils.device import default_device
from simulator.viewer.policies import RunOptions


class RHPolicies:
    name = "sailor-rhplan"

    @property
    def comparisons(self) -> tuple[str, ...]:
        from . import external, opencpn
        return (("waypoint", "threshold", "naive", "isochrone", "line-following")
                + (("gweatherrouting",) if external.available() else ())
                + (("opencpn",) if opencpn.available() else ()))

    def matches(self, folder: Path) -> bool:
        f = folder / "summary.json"
        return f.exists() and "window_days" in json.loads(f.read_text(encoding="utf-8")).get("scenario", {})

    def runner_factory(self, folder: Path, env: Environment, opts: RunOptions,
                       controller: str | None = None):
        from .config import RHScenario
        from .external import GWeatherRoutingController
        from .forecast import make_forecaster
        from .opencpn import OpenCPNController
        from .routing import IsochroneController, LineFollowingController
        from .runner import (ModelStore, NaiveController, RHMissionRunner, RHPlanner,
                             RHPolicyController, ThresholdController, WaypointController)

        summary = json.loads((folder / "summary.json").read_text(encoding="utf-8"))
        sc = (RHScenario.load(opts.scenario) if opts.scenario
              else RHScenario.from_dict(summary["scenario"]))
        rs = sc.resolve(env)
        store = ModelStore(make_forecaster(env.ds, sc.forecast), rs, sc,
                           cache_dir=folder / "models", log=lambda m: print(m, flush=True),
                           device=default_device())
        planner = RHPlanner(store, rs, sc, env.cell_km)
        start = np.datetime64(opts.start or summary.get("starts", [sc.test[0]])[0], "h")

        make = {None: lambda: RHPolicyController(seed=opts.seed),
                "waypoint": WaypointController, "threshold": ThresholdController,
                "naive": NaiveController, "isochrone": IsochroneController,
                "line-following": LineFollowingController,
                "gweatherrouting": GWeatherRoutingController, "opencpn": OpenCPNController}[controller]

        def new_runner() -> RHMissionRunner:
            return RHMissionRunner(env, rs, sc, make(), store, planner, start, seed=opts.seed)
        return new_runner, None


SOURCE = RHPolicies()
