"""Earlier policies: the own policies that other evaluations sailed, absorbed into this one.

``History.absorb`` scans the sibling folders of the output folder (by default every
``data/results/eval/*/``) for finished evaluations, takes each policy folder they
sailed (the evaluated policy and the ``--compare`` configurations, never a baseline:
those sail here from the cache) and copies its episodes on the maps and runs this
evaluation shares with it into ``out/rollouts/<label>/<map>/``. Nothing is sailed
again, so an earlier policy keeps the result its own code gave; its label carries the
commit (``fine@1a2b3c4``). ``out/history.json`` lists what was absorbed and what was
skipped, with the reason.

Evaluations from before ``agents.json`` (the agents were then part of the config) are read
too: the evaluated policy is ``run.json`` ``policy``, the other policies are the entries of
``config.resolved.yaml`` ``baselines`` with a ``policy`` folder and no ``controller``.
"""

from __future__ import annotations

import re
import shutil
from collections.abc import Callable
from pathlib import Path

import yaml

from ..utils.jsonio import read_json, stable_hash, write_json
from .agents import POLICY, Agent
from .config import EvalConfig
from .folder import EvalFolder

SKIP_DIRS = ("_baselines", "_drafts", "_bestpaths")


def _agents_of(f: EvalFolder, run: dict) -> list[Agent]:
    """The agents of the evaluation in ``f``: ``agents.json``, or for an evaluation from
    before it, the policies named in ``run.json`` and ``config.resolved.yaml``."""
    if f.agents_file.is_file():
        return f.agents()
    cfg = yaml.safe_load(f.config_file.read_text(encoding="utf-8")) or {}
    out = [Agent(POLICY, Path(run["policy"]))] if run.get("policy") else []
    for b in cfg.get("baselines") or []:
        if b.get("policy") and not b.get("controller"):
            out.append(Agent(str(b["name"]), Path(b["policy"]), None, b.get("settings") or None))
    return out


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
    def candidates(self) -> tuple[list[dict], list[dict]]:
        """(entries, skipped): one entry per own policy of a finished evaluation under
        ``root`` (agent, folder, run info, map sha256), and the folders left out."""
        entries, skipped = [], []
        here = self.folder.root.resolve()
        if not self.root.is_dir():
            return entries, skipped
        for d in sorted(p for p in self.root.iterdir() if p.is_dir()):
            if d.name in SKIP_DIRS or d.resolve() == here:
                continue
            f = EvalFolder(d)
            if not (f.run_file.is_file() and f.maps_file.is_file()
                    and (f.agents_file.is_file() or f.config_file.is_file())):
                skipped.append(dict(folder=str(d), reason="not an evaluation (no run.json, maps or agents)"))
                continue
            try:
                run, maps = f.run_info(), read_json(f.maps_file)
                agents = _agents_of(f, run)
            except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as e:
                skipped.append(dict(folder=str(d), reason=f"unreadable: {e}"))
                continue
            git = run.get("git", {})
            for a in agents:
                if not a.is_own or a.is_earlier:        # baselines sail here; absorbed ones are found at home
                    continue
                entries.append(dict(agent=a, eval=f, date=run.get("date_utc", ""),
                                    commit=git.get("commit", "unknown"), dirty=bool(git.get("dirty")),
                                    maps={k: v.get("sha256") for k, v in maps.items()}))
        return entries, skipped

    # --- absorb ----------------------------------------------------------------------
    def absorb(self) -> list[Agent]:
        """Copy the matching episodes of every earlier policy into ``folder``; returns the
        earlier agents (in the order found, newest configuration first among duplicates)
        and writes ``history.json``."""
        entries, skipped = self.candidates()
        now = {(_config_key(a), self.commit.get("commit"), bool(self.commit.get("dirty")))
               for a in self.current if a.is_own}
        # one entry per configuration and code: the newest run wins
        best: dict[tuple, dict] = {}
        for e in entries:
            key = (_config_key(e["agent"]), e["commit"], e["dirty"])
            if key in now:
                skipped.append(dict(folder=str(e["eval"].root), agent=e["agent"].name,
                                    reason="same configuration and code as a policy sailed now"))
                continue
            if key not in best or e["date"] > best[key]["date"]:
                if key in best:
                    old = best[key]
                    skipped.append(dict(folder=str(old["eval"].root), agent=old["agent"].name,
                                        reason=f"a newer run of the same configuration: {e['eval'].root.name}"))
                best[key] = e
            else:
                skipped.append(dict(folder=str(e["eval"].root), agent=e["agent"].name,
                                    reason=f"a newer run of the same configuration: {best[key]['eval'].root.name}"))
        taken = {a.name for a in self.current}
        # the imports of an earlier run of this evaluation go first: a map that changed since
        # (another sha256) must not keep its old episodes under an earlier policy
        if self.folder.rollouts.is_dir():
            for d in self.folder.rollouts.iterdir():
                if d.is_dir() and d.name not in taken:
                    shutil.rmtree(d)
        out, absorbed = [], []
        for e in sorted(best.values(), key=lambda e: e["date"], reverse=True):
            a: Agent = e["agent"]
            label = self._label(a, e["commit"], e["dirty"], taken)
            n, maps = self._copy(e, label)
            if n == 0:
                skipped.append(dict(folder=str(e["eval"].root), agent=a.name,
                                    reason="no episode on the maps and runs of this evaluation"))
                continue
            taken.add(label)
            origin = dict(eval=str(e["eval"].root), name=a.name, commit=e["commit"], dirty=e["dirty"],
                          date=e["date"])
            out.append(Agent(label, a.folder, None, a.settings, origin))
            absorbed.append(dict(agent=label, **origin, episodes=n, maps=maps))
            self.log(f"  earlier policy {label}: {n} episodes on {len(maps)} maps from {e['eval'].root.name}")
        write_json(self.folder.history_file, dict(root=str(self.root), absorbed=absorbed, skipped=skipped))
        return out

    @staticmethod
    def _label(a: Agent, commit: str, dirty: bool, taken: set[str]) -> str:
        base = a.folder.name if a.name == POLICY else a.name
        base = re.sub(r"[^A-Za-z0-9_.-]", "-", base) + f"@{commit[:7]}" + ("+" if dirty else "")
        label, i = base, 2
        while label in taken:
            label, i = f"{base}-{i}", i + 1
        return label

    def _copy(self, e: dict, label: str) -> tuple[int, list[str]]:
        """Copy the episodes of entry ``e`` that this evaluation sails (same map sha256,
        same (start, seed)) as agent ``label``; (episodes, maps)."""
        src: EvalFolder = e["eval"]
        a: Agent = e["agent"]
        n, maps = 0, []
        for spec in self.cfg.maps:
            if e["maps"].get(spec.id) != spec.sha256:
                continue
            rows = src.read_group(a.name, spec.id)
            if rows is None:
                continue
            runs = {(s or "default", seed) for s, seed in spec.episodes()}
            rows = [m for m in rows if (m.get("start"), m.get("seed")) in runs]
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
                if m.get("traj"):
                    old = src.rollouts / m["traj"]
                    if not old.is_file():
                        continue
                    shutil.copyfile(old, self.folder.rollouts / rel)
                    for kind in src.SIDES:
                        side = src.side_file(m["traj"], kind)
                        if side.is_file():
                            shutil.copyfile(side, self.folder.side_file(rel, kind))
                metas.append({**m, "agent": label, "traj": rel if m.get("traj") else "",
                              "imported_from": str(src.root)})
            if not metas:
                continue
            self.folder.write_group(label, spec.id, metas)
            n += len(metas)
            maps.append(spec.id)
        return n, maps
