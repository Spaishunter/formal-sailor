"""What the two planners' mission runners share (``planner.execute.MissionRunner``,
``rhplan.base.runner.RHMissionRunner``): the drone's simulation departing from the
base cell, the step counters, the recorded track, the viewer's grid and log lines,
and running a mission to its end. Each runner keeps its own ``step``, mission
automaton and result."""

from __future__ import annotations

import numpy as np

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.engine.simulation import Simulation
from simulator.utils.plotting import cell_grid


class MissionRunnerBase:
    """Base of a mission runner. A child sets ``rs``, ``ctx``, ``controller``,
    ``result`` and ``done``, calls ``_start`` in its ``__init__``, and defines
    ``step()`` (advance one engine step; False once the mission is over)."""

    def _start(self, env: Environment, rs, sc, start_time, seed: int, decision_s: float,
               keep_track: bool, base_cell, moored: bool, vessel_cls=None) -> Simulation:
        """The simulation of a ``sc.vessel`` (or of ``vessel_cls``) in the centre of the
        base cell, and the counters: ``per`` engine steps per MDP step, a decision
        every ``every`` steps."""
        iy, ix = rs.base_cell
        self.sim = sim = Simulation(env, (vessel_cls or VESSELS[sc.vessel])(heading_deg=0.0),
                                    start_xy=(float(env.x_km[ix]), float(env.y_km[iy])),
                                    start_time=start_time, dt_s=sc.dt_s, seed=seed,
                                    base_cell=base_cell)
        sim.moored = moored
        self.t0 = sim.t_s
        self.per = int(round(sc.step_hours * 3600 / sc.dt_s))
        self.every = max(1, int(round(decision_s / sc.dt_s)))
        self.track = [] if keep_track else None
        self.i = 0
        return sim

    @property
    def hours(self) -> float:
        """Mission time since departure."""
        return (self.sim.t_s - self.t0) / 3600.0

    def _advance(self) -> None:
        """One engine step, recording the track at decision steps."""
        self.sim.step()
        if self.track is not None and self.i % self.every == 0:
            self.track.append((self.hours, self.sim.x_km, self.sim.y_km))
        self.i += 1

    def _close(self) -> bool:
        """End the mission: time and track into ``result``; returns False (for ``step``)."""
        self.result.hours = self.hours
        if self.track is not None:
            self.result.track = np.array(self.track)
        self.done = True
        return False

    def cell_map(self, values: np.ndarray) -> np.ndarray:
        """Per-cell values (``rs.cells`` order) on the grid, NaN outside the MDP cells."""
        return cell_grid(self.rs, values)

    def log_lines(self, n: int = 3) -> list[str]:
        """The last ``n`` log messages, for the viewer's info panel."""
        return [f" t+{t:5.1f} h  {msg[:38]}" for t, msg in self.ctx.log[-n:]]

    def run(self):
        """Run the mission to its end; the result."""
        while self.step():
            pass
        return self.result
