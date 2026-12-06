"""Earlier policies: the own policies that other evaluations sailed, absorbed into this one.

``History.absorb`` scans the sibling folders of the output folder (by default every
``data/results/eval/*/``) for finished evaluations, takes each policy folder they
sailed (the evaluated policy and the ``--compare`` configurations, never a baseline:
those sail here from the cache) and copies its episodes on the maps and runs this
evaluation shares with it into ``out/rollouts/<label>/<map>/``. Nothing is sailed
again, so an earlier policy keeps the result its own code gave; its label carries the
commit (``fine@1a2b3c4``). ``out/history.json`` lists what was absorbed and what was
skipped, with the reason; ``EvalFolder.agents`` reads the earlier policies from it.
``History.forget`` removes what an earlier run of this evaluation absorbed.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

from ..utils.jsonio import read_json, stable_hash, write_json
from .agents import POLICY, Agent, Origin
from .config import EvalConfig
from .folder import EvalFolder

SKIP_DIRS = ("_baselines", "_drafts", "_bestpaths")


@dataclass(frozen=True)
class Candidate:
    """An own policy that another evaluation sailed: the agent there, the evaluation, the
    date and code of its run, and the sha256 of each of its maps."""
    agent: Agent
    eval: EvalFolder
    date: str
    commit: str
    dirty: bool
    maps: dict[str, str]

    @property
    def key(self) -> tuple:
        """One entry per configuration (policy folder and settings) and code."""
        return (_config_key(self.agent), self.commit, self.dirty)

    def skip(self, reason: str) -> dict:
        return dict(folder=str(self.eval.root), agent=self.agent.name, reason=reason)


def _config_key(a: Agent) -> str:
    """The configuration of a policy: its folder and its settings."""
    return stable_hash(dict(folder=str(a.folder), settings=a.settings or {}), 12, "sha1", default=str)


class History:
    """Absorb the earlier policies of the evaluations under ``root`` (default: the parent of
    ``folder``) into ``folder``, for the agents ``current`` that sail now."""

    def __init__(self, cfg: EvalConfig, folder: EvalFolder, current: list[Agent], commit: dict,
                 root: Path | None = None, log: Callable[[str], None] = print):
        self.cfg, self.folder, self.current, self.commit, self.log = cfg, folder, current, commit, log
        self.root = Path(root) if root is not None else folder.root.resolve().parent

    # --- what there is -------------------------------------------------------------
    def candidates(self) -> tuple[list[Candidate], list[dict]]:
        """(candidates, skipped): one per own policy of an evaluation under ``root`` (its
        ``run.json``, ``maps/resolved.json`` and ``agents.json`` present), and the folders left out."""
        found, skipped = [], []
        here = self.folder.root.resolve()
        if not self.root.is_dir():
            return found, skipped
        for d in sorted(p for p in self.root.iterdir() if p.is_dir()):
            if d.name in SKIP_DIRS or d.resolve() == here:
                continue
            f = EvalFolder(d)
            if not (f.run_file.is_file() and f.maps_file.is_file() and f.agents_file.is_file()):
                skipped.append(dict(folder=str(d), reason="not an evaluation (no run.json, maps or agents)"))
                continue
            try:
                run, maps, agents = f.run_info(), read_json(f.maps_file), f.sailed_agents()
            except (OSError, ValueError, TypeError, KeyError) as e:
                skipped.append(dict(folder=str(d), reason=f"unreadable: {e}"))
                continue
            git = run.get("git", {})
            found += [Candidate(a, f, run.get("date_utc", ""), git.get("commit", "unknown"), bool(git.get("dirty")),
                                {k: v.get("sha256") for k, v in maps.items()})
                      for a in agents if a.is_own]          # baselines sail here, from the cache
        return found, skipped

    # --- absorb ----------------------------------------------------------------------
    def forget(self) -> None:
        """Remove what an earlier run of this evaluation absorbed (every agent folder in
        ``rollouts/`` not sailed now, and ``history.json``): a map that changed since (another
        sha256) must not keep its old episodes under an earlier policy."""
        taken = {a.name for a in self.current}
        if self.folder.rollouts.is_dir():
            for d in self.folder.rollouts.iterdir():
                if d.is_dir() and d.name not in taken:
                    shutil.rmtree(d)
        self.folder.history_file.unlink(missing_ok=True)

    def absorb(self) -> list[Agent]:
        """Copy the matching episodes of every earlier policy into ``folder`` (after ``forget``);
        returns the earlier agents (newest run first) and writes ``history.json``."""
        found, skipped = self.candidates()
        now = {(_config_key(a), self.commit.get("commit"), bool(self.commit.get("dirty")))
               for a in self.current if a.is_own}
        newest: dict[tuple, Candidate] = {}                 # one per configuration and code
        for c in sorted(found, key=lambda c: c.date, reverse=True):
            if c.key in now:
                skipped.append(c.skip("same configuration and code as a policy sailed now"))
            elif c.key in newest:
                skipped.append(c.skip(f"a newer run of the same configuration: {newest[c.key].eval.root.name}"))
            else:
                newest[c.key] = c
        taken = {a.name for a in self.current}
        out, absorbed = [], []
        for c in newest.values():
            label = self._label(c, taken)
            n, maps = self._copy(c, label)
            if n == 0:
                skipped.append(c.skip("no episode on the maps and runs of this evaluation"))
                continue
            taken.add(label)
            origin = Origin(str(c.eval.root), c.agent.name, c.commit, c.dirty, c.date)
            out.append(Agent(label, c.agent.folder, None, c.agent.settings, origin))
            absorbed.append(dict(agent=label, folder=str(c.agent.folder), settings=c.agent.settings,
                                 **asdict(origin), episodes=n, maps=maps))
            self.log(f"  earlier policy {label}: {n} episodes on {len(maps)} maps from {c.eval.root.name}")
        write_json(self.folder.history_file, dict(root=str(self.root), absorbed=absorbed, skipped=skipped))
        return out

    @staticmethod
    def _label(c: Candidate, taken: set[str]) -> str:
        """``<name>@<commit7>`` (``+``: uncommitted changes); the evaluated policy of an earlier
        run is named after its folder; ``-2``, ``-3``, ... when the label is taken."""
        name = c.agent.folder.name if c.agent.name == POLICY else c.agent.name
        base = re.sub(r"[^A-Za-z0-9_.-]", "-", name) + f"@{c.commit[:7]}" + ("+" if c.dirty else "")
        label, i = base, 2
        while label in taken:
            label, i = f"{base}-{i}", i + 1
        return label

    def _copy(self, c: Candidate, label: str) -> tuple[int, list[str]]:
        """Copy the episodes of ``c`` that this evaluation sails (same map sha256, same
        (start, seed)) as agent ``label``; (episodes, maps)."""
        src, name = c.eval, c.agent.name
        n, maps = 0, []
        for spec in self.cfg.maps:
            if c.maps.get(spec.id) != spec.sha256:
                continue
            runs = {(s or "default", seed) for s, seed in spec.episodes()}
            rows = [m for m in src.read_group(name, spec.id) or [] if (m.get("start"), m.get("seed")) in runs]
            if not rows:
                continue
            group = self.folder.group(label, spec.id)
            if group.exists():
                shutil.rmtree(group)
            group.mkdir(parents=True)
            metas = []
            for m in rows:
                start = None if m["start"] == "default" else m["start"]
                rel = self.folder.trajectory_rel(label, spec.id, start, m["seed"])
                if m.get("traj") and not src.store.copy(m["traj"], self.folder.store, rel):
                    continue                    # its trajectory is gone
                metas.append({**m, "agent": label, "traj": rel if m.get("traj") else "",
                              "imported_from": str(src.root)})
            if not metas:
                continue
            self.folder.write_group(label, spec.id, metas)
            n += len(metas)
            maps.append(spec.id)
        return n, maps
