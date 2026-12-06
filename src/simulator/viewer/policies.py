"""Policy sources for the viewer's ``--policy`` mode.

The viewer knows no planner. A planner makes its output folders viewable by
registering a ``PolicySource`` under the entry-point group
``sailor_sim.policies`` in ``pyproject.toml``::

    [project.entry-points."sailor_sim.policies"]
    rhplan = "planners.rhplan.view:SOURCE"

``sailor-sim view MAP --policy FOLDER`` asks every registered source whether it
``matches`` the folder and lets the one that does build the mission runners.
A source subclasses ``PolicySource``, which gives every member but ``matches`` and
``runner_factory`` a default. ``eval-policy`` also asks it for the scenario stored
with a folder (``scenario``) and a fingerprint of the folder for its episode cache
(``fingerprint``), so that only the planner reads its own folders.
A runner is a ``runner.MissionRunner`` (``step``, ``sim``, ``done``,
``controller``, ``status()``, ``geometry()``). What the viewer shows about the planner
comes from the runner too, never from its internals: ``info_lines()``,
``brief_lines()`` and the risk background (``risk_map()``, ``risk_key()``,
``risk_legend()``), all optional. ``eval-policy`` reads one more optional method:
``plan_records()``, a ``planrecords.PlanRecords`` or None (see
``doc/codedoc/viewer/viewer.policies.md``).
"""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from types import MappingProxyType
from typing import Any

from ..engine.environment import Environment
from ..utils.jsonio import stable_hash

GROUP = "sailor_sim.policies"


@dataclass
class RunOptions:
    """What the viewer's command line says about the mission to sail."""
    scenario: Path | None = None     # scenario JSON; None = the one stored with the policy
    start: str | None = None         # departure (ISO, UTC); None = the policy's default
    seed: int = 0
    #: seed of the planner's synthetic forecast errors; None = the scenario's
    forecast_seed: int | None = None
    #: ask the runner to record where its plans expect the drone and their value maps
    #: (``plan_records()``); costs extra passes per plan, so only ``eval-policy`` asks
    record_plans: bool = False
    #: where the planner computes ("numpy" or a PyTorch device); None = the source's default
    #: (the GPU if there is one). ``eval-policy`` with several workers sets "numpy": the
    #: workers would all allocate on the one GPU and run out of its memory
    device: str | None = None


class PolicySource:
    """A planner's adapter for its output folders (the parent class of every source).
    Override ``matches`` and ``runner_factory``; the rest have defaults."""
    name: str = ""
    #: controllers ``--baselines`` sails beside the policy, in this order
    comparisons: tuple[str, ...] = ()
    #: True promises that the comparison controllers depend on the scenario only, not on
    #: anything else in the folder (``eval-policy`` then shares their cached episodes
    #: between policies)
    comparisons_scenario_only: bool = False
    #: setting -> one line on what it does, for the configuration table of
    #: ``eval-policy``'s report
    setting_notes: Mapping[str, str] = MappingProxyType({})

    def matches(self, folder: Path) -> bool:
        """Whether ``folder`` is an output folder of this planner."""
        raise NotImplementedError

    def runner_factory(self, folder: Path, env: Environment, opts: RunOptions,
                       controller: str | None = None) -> Callable[[], Any]:
        """A factory of fresh mission runners. ``controller`` = one of
        ``comparisons`` sails that controller instead of the folder's policy."""
        raise NotImplementedError

    def scenario(self, folder: Path) -> dict | None:
        """The scenario stored with the policy in ``folder``, as a dict (what the folder's
        policy sails without a scenario file); None if the folder keeps none."""
        return None

    def fingerprint(self, folder: Path) -> str | None:
        """A hash of what in ``folder`` the policy's episodes depend on: a new one makes
        ``eval-policy`` sail them again. Default: the hash of ``scenario``."""
        sc = self.scenario(folder)
        return None if sc is None else stable_hash(sc)

    def describe_settings(self, settings: dict) -> str:
        """Scenario settings laid over a map's scenario, in a few words (the report's
        configuration table). Default: ``key = value, ...``."""
        return ", ".join(f"{k} = {json.dumps(v)}" for k, v in settings.items())


def sources() -> list[PolicySource]:
    """The registered policy sources (installed entry points)."""
    return [ep.load() for ep in entry_points(group=GROUP)]


def find_source(folder: Path, registered: list[PolicySource] | None = None) -> PolicySource:
    """The one source that recognises ``folder``; ``ValueError`` otherwise."""
    registered = sources() if registered is None else registered
    hits = [s for s in registered if s.matches(folder)]
    if not hits:
        known = ", ".join(s.name for s in registered) or "none installed"
        raise ValueError(f"{folder} is not a policy folder of a known planner ({known})")
    if len(hits) > 1:
        raise ValueError(f"{folder} matches several planners: {[s.name for s in hits]}")
    return hits[0]
