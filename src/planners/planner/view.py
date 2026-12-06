"""``sailor-sim view --policy`` support for ``sailor-plan run`` folders.

Registered as the ``planner`` entry of ``sailor_sim.policies`` (see
``simulator.viewer.policies``).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from simulator.engine.environment import Environment
from simulator.utils.jsonio import read_json
from simulator.utils.maps import sha256_file
from simulator.viewer.policies import PolicySource, RunOptions


class PlannerPolicies(PolicySource):
    name = "sailor-plan"

    def matches(self, folder: Path) -> bool:
        return (folder / "plan.npz").exists() and (folder / "summary.json").exists()

    def scenario(self, folder: Path) -> dict | None:
        f = folder / "summary.json"
        return read_json(f).get("scenario") if f.is_file() else None

    def fingerprint(self, folder: Path) -> str | None:
        f = folder / "summary.json"
        return sha256_file(f) if f.is_file() else None

    def runner_factory(self, folder: Path, env: Environment, opts: RunOptions,
                       controller: str | None = None):
        from .execute import MissionRunner, load_policy
        from .scenario import Scenario
        from .solve import Mission

        if controller is not None:
            raise ValueError(f"{self.name} folders have no comparison controllers")
        pol = load_policy(folder, Scenario.load(opts.scenario) if opts.scenario else None)
        if pol.levels.size != env.times.size:
            raise ValueError(f"the policy's weather labels cover {pol.levels.size} hours, the map "
                             f"{env.times.size}: use the map the policy was synthesised on")
        sc = pol.scenario
        rs = sc.resolve(env)
        start = np.datetime64(opts.start or sc.test[0], "h")
        mission = Mission.from_scenario(rs)

        def new_runner() -> MissionRunner:
            return MissionRunner(env, rs, mission, pol.controller, pol.levels, start,
                                 seed=opts.seed, state_names=pol.state_names)
        return new_runner


SOURCE = PlannerPolicies()
