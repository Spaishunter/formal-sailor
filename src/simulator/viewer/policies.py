"""Policy sources for the viewer's ``--policy`` mode.

The viewer knows no planner. A planner makes its output folders viewable by
registering a ``PolicySource`` under the entry-point group
``sailor_sim.policies`` in ``pyproject.toml``::

    [project.entry-points."sailor_sim.policies"]
    rhplan = "planners.rhplan.view:SOURCE"

``sailor-sim view MAP --policy FOLDER`` asks every registered source whether it
``matches`` the folder and lets the one that does build the mission runners.
A runner is duck-typed: ``step() -> bool``, ``sim``, ``done``, ``k``, ``hours``,
``mission`` (``n_cp``), ``rs`` (``scenario.checkpoints``, ``base_cell``, ...),
``controller`` and ``result`` (``outcome``, ``mission``, ``hours``, ``lost_reason``).
What the viewer shows about the planner comes from the runner too, never from its
internals: ``info_lines()``, ``brief_lines()`` and the risk background
(``risk_map()``, ``risk_key()``, ``risk_legend()``), all optional (see
``doc/codedoc/viewer/viewer.policies.md``). ``eval-policy`` reads two more optional
methods: ``planned_states()`` and ``episode_stats()`` (one record per replan with what
the plan predicted and what it cost).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, Protocol

from ..engine.environment import Environment

GROUP = "sailor_sim.policies"


@dataclass
class RunOptions:
    """What the viewer's command line says about the mission to sail."""
    scenario: Path | None = None     # scenario JSON; None = the one stored with the policy
    start: str | None = None         # departure (ISO, UTC); None = the policy's default
    seed: int = 0
    #: seed of the planner's synthetic forecast errors; None = the scenario's
    forecast_seed: int | None = None
    #: ask the runner to record where its plans expect the drone (``planned_states()``);
    #: costs one extra forward pass per plan, so only ``eval-policy`` asks
    record_plans: bool = False


class PolicySource(Protocol):
    name: str
    #: controllers ``--baselines`` sails beside the policy, in this order
    comparisons: tuple[str, ...]
    # optional: ``comparisons_scenario_only = True`` promises that the comparison
    # controllers depend on the scenario only, not on anything else in the folder
    # (``eval-policy`` then shares their cached episodes between policies)

    def matches(self, folder: Path) -> bool:
        """Whether ``folder`` is an output folder of this planner."""

    def runner_factory(self, folder: Path, env: Environment, opts: RunOptions,
                       controller: str | None = None) -> Callable[[], Any]:
        """A factory of fresh mission runners. ``controller`` = one of
        ``comparisons`` sails that controller instead of the folder's policy."""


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
