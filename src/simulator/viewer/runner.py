"""The mission runner: what a planner's policy source builds (``PolicySource.
runner_factory``) and the viewer and ``eval-policy`` step, as a ``typing.Protocol``.

A runner owns one mission in the simulator. Its interface is small:

- ``sim`` (the ``engine.simulation.Simulation``), ``done``, and ``controller``
  (``name``; an ``action`` label if it has one);
- ``step() -> bool``: one engine step, False once the mission is over;
- ``status() -> MissionStatus``: where the mission stands (checkpoints visited, the
  outcome once done, hours);
- ``geometry() -> MissionGeometry``: the base and the checkpoints (km, and the grid
  cells that count as reaching them).

The status is current after each ``step``: a checkpoint reached in an engine step is
counted at the track point that step recorded. Optional members on top, each looked
up with ``hasattr``: for the viewer ``info_lines()``, ``brief_lines()``, ``risk_map()``,
``risk_key()``, ``risk_legend()``; for ``eval-policy`` ``plan_records()``
(``planrecords.PlanRecords``). See ``doc/codedoc/viewer/viewer.runner.md``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

import numpy as np


@dataclass(frozen=True)
class MissionStatus:
    """Where a mission stands."""
    visited: int                  # checkpoints reached in order so far (never decreases)
    n_checkpoints: int
    hours: float                  # since departure; at the end, the mission's hours
    done: bool = False
    #: "" while under way; once done the runner's own word: success, home, lost, timeout,
    #: aborted, refused
    outcome: str = ""
    accomplished: bool = False    # done and the mission accomplished
    lost_reason: str = ""
    #: a checkpoint's time window was missed (``sailor-plan``): the drone returns without it
    failed: bool = False


@dataclass(frozen=True)
class MissionGeometry:
    """The base and the checkpoints of a mission, in the map's km (x east, y north)."""
    base_xy_km: tuple[float, float]
    checkpoints_xy_km: tuple[tuple[float, float], ...]
    #: (iy, ix) of the base cell, None if the runner does not say
    base_cell: tuple[int, int] | None = None
    #: per checkpoint, the [n, 2] (iy, ix) grid cells that count as reaching it; () if the
    #: runner does not say (the viewer then marks the checkpoints only)
    checkpoint_cells: tuple[np.ndarray, ...] = ()

    @property
    def n_checkpoints(self) -> int:
        return len(self.checkpoints_xy_km)


@runtime_checkable
class MissionRunner(Protocol):
    sim: Any
    done: bool
    controller: Any

    def step(self) -> bool:
        """Advance one engine step; False once the mission is over."""

    def status(self) -> MissionStatus:
        ...

    def geometry(self) -> MissionGeometry:
        ...
