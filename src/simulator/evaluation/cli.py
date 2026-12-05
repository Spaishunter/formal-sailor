"""``eval-policy``: evaluate a planner policy against baselines on several maps.

    eval-policy --policy data/results/coarse_test/fine --config data/scenarios/eval_maps.yaml \\
        --compare rh-w5h16=data/results/rh_melissa_long --settings "rh-w5h16={window_days: 5, n_headings: 16}" \\
        --baselines waypoint,isochrone

The config file says what to evaluate on (maps, seeds, starts, metrics, report);
the flags say who sails: the policy (``--policy``, with ``--settings policy=...``),
other policy configurations (``--compare NAME=FOLDER`` with ``--settings NAME=...``)
and comparison controllers (``--baselines``), and how much: ``--preset dev`` (the
default, one run per agent and map) or ``--preset full`` (10 runs: the config's
starts in turn, a new seed each). Every policy that earlier evaluations sailed
(the sibling folders of ``--out``) is absorbed as an earlier policy, with its
commit, where its maps and runs match (``history``; ``--no-history`` to leave them
out). ``out/watch.sh`` re-sails every run in the viewer.

Exit status 0 when every stage ran (single crashed episodes are reported, not
fatal), 1 when a required stage failed (config, maps, rollouts, metrics, report).
"""

from __future__ import annotations

import argparse
import logging
import platform
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from ..viewer.policies import PolicySource, find_source
from .agents import Agent, package_version
from .bestpaths import BestPaths
from .config import PRESETS, ConfigError, EvalConfig, MapError
from .folder import EvalFolder
from .history import History
from .report import QuartoReport, ReportError
from .rollouts import Rollouts, code_hash
from .stats import Statistics
from .watch import Watch

log_ = logging.getLogger("eval-policy")

PDF_DIR = Path("doc/reports/policyreport")     # relative to the repo root, like data/results/eval


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="eval-policy",
        description="Evaluate a planner policy against baselines on several maps; "
                    "writes trajectories, metrics and a PDF report.")
    p.add_argument("--policy", required=True, type=Path,
                   help="policy folder (output of sailor-plan run / sailor-rhplan run)")
    p.add_argument("--config", required=True, type=Path,
                   help="evaluation config (YAML): maps, seeds, starts, metrics, report")
    p.add_argument("--compare", action="append", default=[], metavar="NAME=FOLDER",
                   help="another policy (configuration) sailed beside the policy; repeatable")
    p.add_argument("--settings", action="append", default=[], metavar="NAME=MAPPING",
                   help="planner settings laid over each map's scenario for the agent NAME ('policy' "
                        "or a --compare name), as a YAML mapping, e.g. "
                        "\"rh-w5={window_days: 5, late_step_hours: [6, 12]}\"; repeatable")
    p.add_argument("--baselines", default="", metavar="C1,C2|all",
                   help="comparison controllers of the policy's planner (comma-separated, or 'all')")
    p.add_argument("--preset", choices=tuple(PRESETS),
                   help="runs per map: dev (default) one run per agent and map (the first start and "
                        "seed of the config), full 10 runs (the starts in turn, a new seed each), all "
                        "every start x every seed; with --skip-run the preset of the earlier run")
    p.add_argument("--out", type=Path,
                   help="output folder (default data/results/eval/<config name>-<policy folder name>)")
    p.add_argument("--pdf-dir", type=Path, default=PDF_DIR,
                   help=f"folder of the PDF report, named after the output folder (default {PDF_DIR.as_posix()})")
    p.add_argument("--skip-run", action="store_true",
                   help="reuse the saved rollouts; only recompute metrics and the report")
    p.add_argument("--maps", help="comma-separated map ids: evaluate only these")
    p.add_argument("--workers", type=int, default=1, help="worker processes for the rollouts")
    p.add_argument("--no-report", action="store_true", help="stop after the metrics (no Quarto)")
    p.add_argument("--no-history", action="store_true",
                   help="leave out the earlier policies of the other evaluations")
    p.add_argument("--history-root", type=Path,
                   help="where to look for earlier evaluations (default: the folder that holds --out)")
    p.add_argument("--no-best-paths", action="store_true",
                   help="skip the expected best paths of the test maps (cached in _bestpaths beside --out)")
    return p


class Evaluation:
    """One ``eval-policy`` run: the stages maps, rollouts, metrics, stats, report and
    render in order, each timed in ``run.json``, which is saved after every stage."""

    def __init__(self, args: argparse.Namespace, registered: list[PolicySource] | None = None):
        self.args, self.registered = args, registered
        self.stage_s: dict[str, float] = {}
        self.info: dict = {}

    def setup(self) -> None:
        """The config with its preset, the agents, the source and the output folder;
        ``ConfigError`` (or ``ValueError``) when the flags or the config are wrong."""
        a = self.args
        cfg = EvalConfig.load(a.config)
        if a.maps:
            cfg = cfg.select_maps([m.strip() for m in a.maps.split(",") if m.strip()])
        if not a.policy.is_dir():
            raise ConfigError(f"--policy {a.policy} is not a folder")
        self.src = find_source(a.policy, self.registered)
        self.folder = EvalFolder(a.out or Path("data/results/eval") / f"{a.config.stem}-{a.policy.resolve().name}")
        before = self.folder.run_info() if a.skip_run else {}
        if a.skip_run and not (a.compare or a.settings or a.baselines) and self.folder.agents_file.is_file():
            self.agents = self.folder.agents()   # re-render: the agents that sailed the rollouts
        else:
            self.agents = Agent.from_flags(a.policy, self.src, a.compare, a.settings, a.baselines)
        self.agents = [g for g in self.agents if not g.is_earlier]     # absorbed again below
        self.preset = a.preset or before.get("preset") or "dev"
        self.cfg = cfg.with_preset(self.preset)

    def _provenance(self) -> dict:
        def git(*cmd: str) -> str:
            try:
                return subprocess.run(["git", *cmd], capture_output=True, text=True, check=True).stdout.strip()
            except (OSError, subprocess.CalledProcessError):
                return ""
        a = self.args
        return dict(
            policy=str(a.policy.resolve()), source=self.src.name, config_path=str(a.config),
            config_hash=self.cfg.config_hash(),
            git={"commit": git("rev-parse", "HEAD") or "unknown",
                 "dirty": bool(git("status", "--porcelain", "--untracked-files=no"))},
            version=package_version(), code_hash=code_hash(self.src),
            python=platform.python_version(), platform=platform.platform(),
            date_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            preset=self.preset, workers=a.workers, skip_run=a.skip_run, stage_s=self.stage_s, counts={},
            status="running")

    def _stage(self, name: str, fn: Callable):
        log_.info("== %s", name)
        t = time.perf_counter()
        try:
            return fn()
        finally:
            self.stage_s[name] = round(time.perf_counter() - t, 2)
            self.folder.save_run_info(self.info)

    def run(self) -> int:
        """Run every stage; the exit status (0 ok, 1 a required stage failed)."""
        t_all = time.perf_counter()
        try:
            self.setup()
        except (ConfigError, ValueError) as e:
            log_.error("%s", e)
            return 1
        a, cfg, folder, say = self.args, self.cfg, self.folder, log_.info
        if a.skip_run:
            prev = folder.run_info()        # the report names the commit and date of the rollouts
        folder.save_config(cfg)
        folder.save_agents(self.agents)
        self.info = self._provenance()
        try:
            if a.skip_run:
                self.info.update(counts=prev.get("counts", {}), report_date_utc=self.info["date_utc"])
                self.info.update({k: prev[k] for k in ("git", "version", "code_hash", "python", "platform",
                                                       "date_utc", "workers") if k in prev})
                self._stage("maps", folder.maps)
            else:
                self._stage("maps", lambda: folder.save_maps(cfg, cfg.map_files(log=say)))
                self.info["counts"] = self._stage("rollouts", lambda: Rollouts(
                    cfg, self.agents, folder, self.registered, log=say).run(a.workers))
                say("watch the runs in the viewer: %s", Watch(folder, cfg).write_script())
            earlier = [] if a.no_history else self._stage("history", lambda: History(
                cfg, folder, self.agents, self.info.get("git", {}), a.history_root, log=say).absorb())
            own = [g for g in self.agents if g.is_own]
            folder.save_agents(own + earlier + [g for g in self.agents if not g.is_own])
            self.info["counts"] = {**self.info.get("counts", {}), "earlier_policies": len(earlier)}
            if not a.no_best_paths:
                self._stage("best paths", lambda: BestPaths(cfg, folder, log=say).run())
            elif folder.bestpaths_file.exists():
                folder.bestpaths_file.unlink()
            stats = Statistics(cfg, folder)
            self._stage("metrics", stats.episode_metrics)
            self._stage("stats", stats.summarise)
            if not a.no_report:
                report = QuartoReport(cfg, folder)
                self._stage("report", report.write)
                pdf = self._stage("render", lambda: report.render(
                    a.pdf_dir / f"{folder.root.resolve().name}.pdf", log=say))
                say("report: %s", pdf)
        except (MapError, ReportError, FileNotFoundError, RuntimeError) as e:
            self.info["status"] = f"failed: {e}"
            folder.save_run_info(self.info)
            log_.error("%s", e)
            return 1
        self.info["status"] = "ok"
        self.stage_s["total"] = round(time.perf_counter() - t_all, 2)
        folder.save_run_info(self.info)
        errors = self.info["counts"].get("errors", 0)
        say("done in %.0f s -> %s%s", self.stage_s["total"], folder.root,
            f" ({errors} episode(s) crashed: see the report)" if errors else "")
        return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        stream=sys.stdout)
    return Evaluation(parser().parse_args(argv)).run()


if __name__ == "__main__":
    sys.exit(main())
