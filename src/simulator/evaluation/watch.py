"""Watch the runs of an evaluation in the viewer.

``eval-policy`` writes ``out/watch.sh``: one ``sailor-sim view --eval out --eval-map
ID --eval-run N`` line per (map, run). The viewer then re-sails every agent of that
run side by side (the policy, the ``--compare`` configurations, the baselines),
each with the scenario, departure, seed and forecast seed it had in the
evaluation, so the boats sail what the report shows (the evaluation's time limit
is not applied).
"""

from __future__ import annotations

import shlex
from collections.abc import Callable

from ..engine.environment import Environment
from ..viewer.policies import PolicySource, RunOptions, find_source
from .config import ConfigError, EvalConfig
from .folder import EvalFolder


class Watch:
    """The runs of the evaluation in ``folder``, for the viewer."""

    def __init__(self, folder: EvalFolder, cfg: EvalConfig | None = None):
        self.folder = folder
        self.cfg = cfg or folder.config()

    def runners(self, map_id: str | None = None, run: int = 0,
                registered: list[PolicySource] | None = None
                ) -> tuple[str, list[tuple[str, Callable]]]:
        """Every agent of run ``run`` on map ``map_id`` (default: the first map), in the
        ``MultiViewer`` format: (title, [(agent name, make_runner)])."""
        try:
            spec = self.cfg.maps[0] if map_id is None else self.cfg.map(map_id)
        except ConfigError as e:
            raise ValueError(f"--eval-map: {e}") from None
        runs = spec.episodes()
        if not 0 <= run < len(runs):
            raise ValueError(f"--eval-run {run}: map {spec.id} has runs 0..{len(runs) - 1}")
        start, seed = runs[run]
        env = Environment.from_file(self.folder.maps()[spec.id])
        found = []
        for a in self.folder.agents():
            if a.is_earlier:                    # recorded with older code: not sailed again
                continue
            opts = RunOptions(a.scenario(spec, self.folder), start, seed,
                              seed if self.cfg.forecast_per_seed else None)
            found.append((a.name, find_source(a.folder, registered).runner_factory(
                a.folder, env, opts, a.controller)))
        return f"{spec.id}, run {run}: start {start or 'default'}, seed {seed}", found

    def write_script(self) -> Path:
        """``watch.sh``: one viewer line per (map, run); ``bash watch.sh MAP_ID [RUN]`` opens one."""
        q = shlex.quote(self.folder.root.as_posix())
        lines = ["#!/usr/bin/env bash",
                 "# Re-sail the runs of this evaluation in the viewer, every agent side by side",
                 "# (written by eval-policy; run one line, or: bash watch.sh MAP_ID RUN).",
                 f'if [ $# -ge 1 ]; then exec sailor-sim view --eval {q} --eval-map "$1" --eval-run "${{2:-0}}"; fi']
        for spec in self.cfg.maps:
            for i, (start, seed) in enumerate(spec.episodes()):
                lines.append(f"# sailor-sim view --eval {q} --eval-map {spec.id} --eval-run {i}"
                             f"    # start {start or 'default'}, seed {seed}")
        lines.append(f"sailor-sim view --eval {q} --eval-map {self.cfg.maps[0].id} --eval-run 0")
        f = self.folder.watch_file
        f.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        return f
