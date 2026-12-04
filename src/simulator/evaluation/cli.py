"""``eval-policy``: evaluate a planner policy against baselines on several maps.

    eval-policy --policy data/results/rh_synthetic --config data/scenarios/eval_synthetic.yaml

Exit status 0 when every stage ran (single crashed episodes are reported, not
fatal), 1 when a required stage failed (config, maps, rollouts, metrics, report).
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ..viewer.policies import PolicySource, find_source
from .config import ConfigError, EvalConfig, load_config
from .maps import MapError, load_resolved, resolve_maps
from .report import ReportError, render, write_qmd
from .rollouts import ENGINE_DIR, code_hash, package_version, run_rollouts
from .stats import compute_metrics, compute_stats

log_ = logging.getLogger("eval-policy")

PDF_DIR = Path("doc/reports/policyreport")     # relative to the repo root, like data/results/eval


def _git() -> dict:
    def g(*a: str) -> str:
        try:
            return subprocess.run(["git", *a], capture_output=True, text=True, check=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            return ""
    return {"commit": g("rev-parse", "HEAD") or "unknown",
            "dirty": bool(g("status", "--porcelain", "--untracked-files=no"))}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="eval-policy",
        description="Evaluate a planner policy against baselines on several maps; "
                    "writes trajectories, metrics and a PDF report.")
    p.add_argument("--policy", required=True, type=Path,
                   help="policy folder (output of sailor-plan run / sailor-rhplan run)")
    p.add_argument("--config", required=True, type=Path, help="evaluation config (YAML)")
    p.add_argument("--out", type=Path, help="output folder (default data/results/eval/<config name>)")
    p.add_argument("--pdf-dir", type=Path, default=PDF_DIR,
                   help=f"folder of the PDF report, named after the output folder (default {PDF_DIR.as_posix()})")
    p.add_argument("--skip-run", action="store_true",
                   help="reuse the saved rollouts; only recompute metrics and the report")
    p.add_argument("--maps", help="comma-separated map ids: evaluate only these")
    p.add_argument("--workers", type=int, default=1, help="worker processes for the rollouts")
    p.add_argument("--no-report", action="store_true", help="stop after the metrics (no Quarto)")
    return p


def run(args: argparse.Namespace, registered: list[PolicySource] | None = None) -> int:
    t_all = time.perf_counter()
    stage_s: dict[str, float] = {}
    try:
        cfg: EvalConfig = load_config(args.config)
        if args.maps:
            cfg = cfg.select_maps([m.strip() for m in args.maps.split(",") if m.strip()])
        if not args.policy.is_dir():
            raise ConfigError(f"--policy {args.policy} is not a folder")
        src = find_source(args.policy, registered)
    except (ConfigError, ValueError) as e:
        log_.error("%s", e)
        return 1
    out: Path = args.out or Path("data/results/eval") / args.config.stem
    out.mkdir(parents=True, exist_ok=True)
    (out / "config.resolved.yaml").write_text(yaml.safe_dump(cfg.dump(), sort_keys=False),
                                              encoding="utf-8")
    run_info = dict(
        policy=str(args.policy.resolve()), source=src.name, config_path=str(args.config),
        config_hash=cfg.config_hash(), git=_git(), version=package_version(),
        code_hash=code_hash([ENGINE_DIR, Path(sys.modules[type(src).__module__].__file__).parent]),
        python=platform.python_version(), platform=platform.platform(),
        date_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        workers=args.workers, skip_run=args.skip_run, stage_s=stage_s, counts={}, status="running")

    def save() -> None:
        (out / "run.json").write_text(json.dumps(run_info, indent=2), encoding="utf-8")

    def stage(name: str, fn):
        log_.info("== %s", name)
        t = time.perf_counter()
        try:
            return fn()
        finally:
            stage_s[name] = round(time.perf_counter() - t, 2)
            save()

    info = log_.info
    try:
        if args.skip_run:
            prev = json.loads((out / "run.json").read_text(encoding="utf-8")) if (out / "run.json").exists() else {}
            run_info["counts"] = prev.get("counts", {})
            # the report names the commit and date of the rollouts, not of this re-render
            run_info["report_date_utc"] = run_info["date_utc"]
            run_info.update({k: prev[k] for k in ("git", "version", "code_hash", "python", "platform",
                                                  "date_utc", "workers") if k in prev})
            stage("maps", lambda: load_resolved(out))
        else:
            maps = stage("maps", lambda: resolve_maps(cfg, out, log=info))
            run_info["counts"] = stage("rollouts", lambda: run_rollouts(
                cfg, args.policy, maps, out, args.workers, log=info, registered=registered))
        stage("metrics", lambda: compute_metrics(out, cfg))
        stage("stats", lambda: compute_stats(out, cfg))
        if not args.no_report:
            qmd = stage("report", lambda: write_qmd(out, cfg))
            pdf = stage("render", lambda: render(qmd, args.pdf_dir / f"{out.resolve().name}.pdf", log=info))
            info("report: %s", pdf)
    except (MapError, ReportError, FileNotFoundError, RuntimeError) as e:
        run_info["status"] = f"failed: {e}"
        save()
        log_.error("%s", e)
        return 1
    run_info["status"] = "ok"
    stage_s["total"] = round(time.perf_counter() - t_all, 2)
    save()
    errors = run_info["counts"].get("errors", 0)
    info("done in %.0f s -> %s%s", stage_s["total"], out,
         f" ({errors} episode(s) crashed: see the report)" if errors else "")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S",
                        stream=sys.stdout)
    return run(parser().parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
