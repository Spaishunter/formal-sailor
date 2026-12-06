"""One sailed mission of an evaluation, an episode: its meta row, its trajectory and the
side files of its plan records, and the store that writes, reads and copies them.

- ``new_meta``: the meta row's schema, with the values of an episode that has not
  sailed yet (``Sailor.sail`` fills them; ``META_OPTIONAL`` are the keys only some
  episodes have).
- ``encode_row`` and ``decode``: the JSON columns of the ``episodes`` table
  (``JSON_COLUMNS``), encoded by ``stats`` and decoded by the report.
- ``record_episode(runner, limit_h)``: sail a mission runner (``viewer.runner.
  MissionRunner``) to its end and give its trajectory and meta fields (``Recording``).
- ``EpisodeStore(root)``: the files of the episodes below ``root``, addressed by the
  trajectory's path ``rel`` below it (``<...>/<start>_s<seed>.parquet``), with the
  side files beside it (``<start>_s<seed>_<kind>.parquet``, ``planrecords.SIDES``).
  An evaluation's ``rollouts/`` (``EvalFolder.store``) and the baseline cache
  (``rollouts.EpisodeCache``) are two stores; ``copy`` moves an episode between
  them (the cache, the history import), side files included.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ..viewer.planrecords import SIDES, PlanRecords
from ..viewer.runner import MissionRunner

#: the meta keys whose values are lists or dicts: JSON strings in the ``episodes`` table
JSON_COLUMNS = ("checkpoints", "base", "events", "plan")
#: meta keys only some episodes have: ``plan`` (a planning agent, ``PlanRecords.summary``),
#: ``pointing_deg`` (episodes that sailed), ``imported_from`` (an earlier policy's, ``history``)
META_OPTIONAL = ("plan", "pointing_deg", "imported_from")


def new_meta(agent: str, map_id: str, start: str | None, seed: int, traj: str) -> dict:
    """The meta row of an episode before it sails: who, where, which run (``start`` None =
    ``"default"``, the policy's own departure), the trajectory ``traj`` (``rel`` of the
    store), and the result fields at their values for an episode that never finished:
    ``status`` (ok / error), ``outcome``, ``raw_outcome``, ``lost_reason``, ``k_final``,
    ``n_checkpoints``, ``hours``, ``steps``, ``departure``, ``checkpoints`` ([[x, y] km]),
    ``base`` ([x, y] km), ``events`` (the last five), ``error`` (traceback), ``wall_s``."""
    return dict(agent=agent, map=map_id, start=start or "default", seed=seed, status="ok",
                outcome="error", raw_outcome="", lost_reason="", k_final=0, n_checkpoints=0,
                hours=float("nan"), steps=0, departure="", checkpoints=[], base=None, events=[],
                error="", traj=traj, wall_s=0.0)


#: the trajectory's columns, one row per engine step (track point): ``hours`` since departure,
#: ``k`` the checkpoints visited by then, ``action`` the controller's label (None without one)
TRAJ_COLUMNS = ("t_s", "hours", "x_km", "y_km", "heading_deg", "speed_mps", "sog_mps", "cog_deg",
                "damage", "twa_deg", "k", "action")
_POINT = ("t_s", "x_km", "y_km", "heading_deg", "speed_mps", "sog_mps", "cog_deg", "damage", "twa_deg")


@dataclass
class Recording:
    """A sailed mission: its ``trajectory`` (``TRAJ_COLUMNS``), the meta fields it sets
    (``outcome``, ``raw_outcome``, ``lost_reason``, ``k_final``, ``n_checkpoints``, ``hours``,
    ``steps``, ``pointing_deg``, ``departure``, ``checkpoints``, ``base``, ``events``) and
    ``hours`` unrounded."""
    trajectory: pl.DataFrame
    meta: dict
    hours: float


def record_episode(runner: MissionRunner, limit_h: float | None = None) -> Recording:
    """Step ``runner`` until its mission is over or ``limit_h`` hours have passed, keeping per
    track point the checkpoints visited and the controller's action. The outcome is
    ``success`` when the runner says the mission was accomplished, ``timeout`` when the limit
    stopped it, else the runner's own (``raw_outcome`` keeps that in every case)."""
    sim = runner.sim
    t0, departure = sim.t_s, str(np.datetime64(sim.time, "m"))
    ks, acts, hit_limit = [], [], False

    def catch_up() -> None:                             # one k and action per track point
        while len(ks) < len(sim.track):
            ks.append(runner.status().visited)
            a = getattr(runner.controller, "action", None)
            acts.append(None if a is None or a == "" else str(a))

    catch_up()
    while runner.step():
        catch_up()
        if limit_h is not None and sim.t_s - t0 >= limit_h * 3600.0:
            hit_limit = True
            break
    catch_up()
    st, geo = runner.status(), runner.geometry()
    outcome = "timeout" if hit_limit else "success" if st.accomplished else st.outcome or "timeout"
    pts = np.array([[getattr(p, c) for c in _POINT] for p in sim.track], dtype=float).reshape(-1, len(_POINT))
    cols = {c: pts[:, j] for j, c in enumerate(_POINT)}
    traj = pl.DataFrame({**cols, "hours": (pts[:, 0] - t0) / 3600.0,
                         "k": pl.Series(ks[:len(pts)], dtype=pl.Int32),
                         "action": pl.Series(acts[:len(pts)], dtype=pl.Utf8)}).select(TRAJ_COLUMNS)
    hours = float(st.hours) if outcome == "success" else (sim.t_s - t0) / 3600.0
    meta = dict(outcome=outcome, raw_outcome=st.outcome, lost_reason=st.lost_reason,
                k_final=int(st.visited), n_checkpoints=int(st.n_checkpoints), hours=round(hours, 4),
                steps=len(pts) - 1, pointing_deg=float(sim.vessel.pointing_angle_deg), departure=departure,
                checkpoints=[[x, y] for x, y in geo.checkpoints_xy_km], base=list(geo.base_xy_km),
                events=[f"t+{(t - t0) / 3600:.1f} h {m}" for t, m in sim.events][-5:])
    return Recording(traj, meta, hours)


def encode_row(meta: dict) -> dict:
    """A meta row for the ``episodes`` table: lists, dicts and None as JSON strings."""
    return {k: (json.dumps(v) if isinstance(v, (list, dict)) or v is None else v) for k, v in meta.items()}


def decode(v):
    """A JSON column of an ``episodes`` row (``JSON_COLUMNS``): parsed if it is a string,
    else as it is."""
    return json.loads(v) if isinstance(v, str) else v


@dataclass(frozen=True)
class EpisodeStore:
    """The episodes' files below ``root`` (see the module)."""
    root: Path

    def path(self, rel: str) -> Path:
        """The trajectory ``rel``."""
        return self.root / rel

    def side_file(self, rel: str, kind: str) -> Path:
        """The ``kind`` file (one of ``SIDES``) beside the trajectory ``rel``."""
        if kind not in SIDES:
            raise ValueError(f"unknown side file {kind!r}; known: {', '.join(SIDES)}")
        f = self.path(rel)
        return f.with_name(f"{f.stem}_{kind}.parquet")

    def has(self, rel: str) -> bool:
        return self.path(rel).is_file()

    def write(self, rel: str, trajectory: pl.DataFrame, records: PlanRecords | None = None,
              hours: float = 0.0) -> None:
        """Write an episode's trajectory and, with ``records``, its side files (the value
        maps cut to the weather series of a mission of ``hours``)."""
        f = self.path(rel)
        f.parent.mkdir(parents=True, exist_ok=True)
        trajectory.write_parquet(f)
        if records is not None:
            records.write(lambda kind: self.side_file(rel, kind), hours)

    def trajectory(self, rel: str, columns: list[str] | None = None) -> pl.DataFrame:
        return pl.read_parquet(self.path(rel), columns=columns)

    def copy(self, rel: str, to: EpisodeStore, to_rel: str) -> bool:
        """Copy the episode ``rel`` (its trajectory and side files) to ``to_rel`` of the store
        ``to``; the side files that ``to_rel`` had and this one lacks are removed. False (and
        nothing copied) if the trajectory is missing."""
        if not self.has(rel):
            return False
        dst = to.path(to_rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        for kind in SIDES:
            side, dside = self.side_file(rel, kind), to.side_file(to_rel, kind)
            if side.is_file():
                shutil.copyfile(side, dside)
            else:
                dside.unlink(missing_ok=True)
        shutil.copyfile(self.path(rel), dst)            # last: an episode is there once it is
        return True
