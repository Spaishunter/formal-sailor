"""What the two planners' mission runners share (``planner.execute.MissionRunner``,
``rhplan.base.runner.RHMissionRunner``): the drone's simulation departing from the
base cell, the step counters, the recorded track, the viewer's grid and log lines,
the mission runner interface of ``simulator.viewer.runner`` (``status``,
``geometry``), and running a mission to its end. Each runner keeps its own ``step``,
mission automaton and result."""

from __future__ import annotations

import numpy as np

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.engine.simulation import Simulation
from simulator.utils.plotting import cell_grid
from simulator.viewer.runner import MissionGeometry, MissionStatus


class MissionRunnerBase:
    """Base of a mission runner (``simulator.viewer.runner.MissionRunner``). A child sets
    ``rs``, ``ctx``, ``controller``, ``result`` (``outcome``, ``mission``, ``lost_reason``,
    ``hours``) and ``done``, calls ``_start`` in its ``__init__``, sets the checkpoint
    automaton's state with ``_set_k``, and defines ``step()`` (advance one engine step;
    False once the mission is over). A ``k`` above ``n_cp`` is a failed mission (a missed
    time window): ``visited`` keeps the count from before."""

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
        self.n_cp = len(rs.checkpoint_cells)
        self.k = self.visited = 0
        return sim

    def _set_k(self, k: int) -> None:
        """The checkpoint automaton's state: ``k`` checkpoints visited (``n_cp + 1``: failed)."""
        self.k = int(k)
        if self.k <= self.n_cp:
            self.visited = max(self.visited, self.k)

    # --- simulator.viewer.runner.MissionRunner -------------------------------------------
    def status(self) -> MissionStatus:
        r = self.result
        return MissionStatus(visited=self.visited, n_checkpoints=self.n_cp,
                             hours=float(r.hours) if self.done else self.hours, done=bool(self.done),
                             outcome=str(r.outcome) if self.done else "",
                             accomplished=bool(self.done and r.mission),
                             lost_reason=str(r.lost_reason) if self.done else "", failed=self.k > self.n_cp)

    def geometry(self) -> MissionGeometry:
        sc, rs = self.rs.scenario, self.rs
        return MissionGeometry(
            base_xy_km=(float(sc.base_xy_km[0]), float(sc.base_xy_km[1])),
            checkpoints_xy_km=tuple((float(c.x_km), float(c.y_km)) for c in sc.checkpoints),
            base_cell=(int(rs.base_cell[0]), int(rs.base_cell[1])),
            checkpoint_cells=tuple(np.asarray(rs.cells[m]) for m in rs.checkpoint_cells))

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
