"""eval-policy (simulator.evaluation): config validation, metrics, statistics,
map resolution and one end-to-end run on a tiny synthetic map with a test
policy source (no planner, no network)."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import responses
import yaml

from simulator.engine import VESSELS
from simulator.engine.environment import synthetic_map
from simulator.engine.simulation import Simulation
from simulator.evaluation import cli
from simulator.evaluation.config import ConfigError, load_config, parse_config
from simulator.evaluation.maps import MapError, resolve_map, sha256_file
from simulator.evaluation.metrics import REGISTRY, Episode, evaluate, metric
from simulator.evaluation.stats import mean_ci, paired_test
from simulator.utils.angles import bearing_deg

SHA = "0" * 64


# --- a test planner: sails straight at each checkpoint ------------------------------
class _Ctl:
    name = "straight"

    def __init__(self):
        self.action = None


class StraightRunner:
    """The duck-typed runner of simulator.viewer.policies, minimal."""

    def __init__(self, env, cps, base, seed, crash_seed=None, wobble=0.0):
        self.sim = Simulation(env, VESSELS["saildrone"](heading_deg=225.0), start_xy=base,
                              dt_s=300, seed=seed)
        self.rs = SimpleNamespace(scenario=SimpleNamespace(
            checkpoints=[SimpleNamespace(x_km=x, y_km=y) for x, y in cps], base_xy_km=base))
        self.cps, self.k, self.done = cps, 0, False
        self.mission = SimpleNamespace(n_cp=len(cps))
        self.controller = _Ctl()
        self.result = SimpleNamespace(outcome="timeout", mission=False, hours=0.0, lost_reason="")
        self.crash = crash_seed == seed
        self.wobble = wobble * (1 + seed % 3)
        self.t0 = self.sim.t_s

    def step(self) -> bool:
        if self.done:
            return False
        sim = self.sim
        if self.crash and sim.t_s - self.t0 > 3600:
            raise RuntimeError("injected crash")
        x, y = self.cps[self.k]
        if math.hypot(x - sim.x_km, y - sim.y_km) < 3.0:
            self.k += 1
            if self.k == len(self.cps):
                return self._finish("success", True)
            x, y = self.cps[self.k]
        h = float(bearing_deg(x - sim.x_km, y - sim.y_km)) + self.wobble
        sim.vessel.set_control("heading", h)
        self.controller.action = f"head {h:.0f}"
        sim.step()
        if not sim.running:
            return self._finish("lost" if sim.status.value != "end of data" else "timeout", False,
                                sim.status.value)
        return True

    def _finish(self, outcome, ok, reason=""):
        r = self.result
        r.outcome, r.mission, r.lost_reason = outcome, ok, reason
        r.hours = (self.sim.t_s - self.t0) / 3600
        self.done = True
        return False


class StraightSource:
    name = "test-straight"
    comparisons = ("wobbly",)

    def matches(self, folder: Path) -> bool:
        return (folder / "straight.json").exists()

    def runner_factory(self, folder, env, opts, controller=None):
        p = json.loads(((opts.scenario and Path(opts.scenario)) or folder / "straight.json").read_text())
        cps = [(c["x_km"], c["y_km"]) for c in p["checkpoints"]]
        wobble = 25.0 if controller == "wobbly" else 0.0
        return (lambda: StraightRunner(env, cps, tuple(p["base_xy_km"]), opts.seed,
                                       p.get("crash_seed"), wobble)), None


SOURCES = [StraightSource()]


@pytest.fixture
def setup(tmp_path):
    ds = synthetic_map(size=12, cell_km=5.0, hours=48)
    mp = tmp_path / "tiny.nc"
    ds.to_netcdf(mp)
    pol = tmp_path / "pol"
    pol.mkdir()
    scenario = {"base_xy_km": [20.0, 20.0], "checkpoints": [{"x_km": 10.0, "y_km": 8.0},
                                                            {"x_km": 0.0, "y_km": 20.0}],
                "crash_seed": 2}
    (pol / "straight.json").write_text(json.dumps(scenario))
    (pol / "summary.json").write_text(json.dumps({"scenario": scenario}))
    cfg = {"maps": [{"id": "tiny", "source": str(mp), "sha256": sha256_file(mp),
                     "time_limit_h": 30, "seeds": "0..3"}],
           "baselines": [{"name": "wobbly", "controller": "wobbly"}],
           "metrics": ["success_rate", "loss_rate", "time_to_goal", "path_length",
                       "checkpoint_hits", "final_damage", "mean_sog"],
           "report": {"title": "Smoke test", "author": "pytest", "worst_k": 2}}
    cf = tmp_path / "eval.yaml"
    cf.write_text(yaml.safe_dump(cfg))
    return SimpleNamespace(tmp=tmp_path, map=mp, policy=pol, cfg=cfg, config=cf)


def _args(s, *extra):
    return cli.parser().parse_args(["--policy", str(s.policy), "--config", str(s.config),
                                    "--out", str(s.tmp / "out"), "--no-report", *extra])


# --- config ---------------------------------------------------------------------------
def test_config_loads_and_expands_seed_ranges(setup):
    cfg = load_config(setup.config)
    assert cfg.maps[0].seeds == [0, 1, 2, 3]
    assert cfg.report.notes_space == "after_section"
    assert len(cfg.config_hash()) == 64 and cfg.config_hash() == load_config(setup.config).config_hash()


@pytest.mark.parametrize("patch, where", [
    (lambda c: c["maps"].append(dict(c["maps"][0])), "map ids repeat"),
    (lambda c: c["maps"][0].update(sha256="xyz"), "maps.0.sha256"),
    (lambda c: c["metrics"].append("speed_of_light"), "unknown metric"),
    (lambda c: c["baselines"][0].update(policy="."), "exactly one of"),
    (lambda c: c["maps"][0].update(seeds="5..1"), "maps.0.seeds"),
    (lambda c: c["maps"][0].update(starts=["yesterday"]), "not an ISO time"),
    (lambda c: c["maps"][0].update(colour="red"), "maps.0.colour"),
    (lambda c: c["baselines"].append({"name": "policy", "controller": "x"}), "reserved"),
])
def test_config_errors_name_the_field(setup, patch, where):
    c = json.loads(json.dumps(setup.cfg))
    patch(c)
    with pytest.raises(ConfigError, match=where.replace(".", r"\.")):
        parse_config(c)


def test_missing_config_and_unknown_map_filter(setup):
    with pytest.raises(ConfigError, match="does not exist"):
        load_config(setup.tmp / "nope.yaml")
    with pytest.raises(ConfigError, match="unknown map id"):
        load_config(setup.config).select_maps(["atlantis"])


# --- metrics --------------------------------------------------------------------------
def _ep(outcome="success", hours=10.0, k=2, n=2, xs=(0, 3, 3), ys=(0, 0, 4), dmg=(0, 0, 0.5)):
    traj = pl.DataFrame({"x_km": list(map(float, xs)), "y_km": list(map(float, ys)),
                         "damage": list(map(float, dmg)), "sog_mps": [0.0, 1.0, 2.0]})
    return Episode(dict(outcome=outcome, hours=hours, k_final=k, n_checkpoints=n), traj)


def test_builtin_metrics_on_a_known_track():
    v = evaluate(list(REGISTRY), _ep())
    assert v["success_rate"] == 1 and v["loss_rate"] == 0
    assert v["time_to_goal"] == 10 and v["path_length"] == pytest.approx(7.0)
    assert v["checkpoint_hits"] == 2 and v["final_damage"] == 0.5
    assert v["mean_sog"] == pytest.approx(1.5)                  # moored first point left out
    lost = evaluate(["success_rate", "loss_rate", "time_to_goal", "checkpoint_hits"],
                    _ep(outcome="lost", k=1))
    assert lost["loss_rate"] == 1 and math.isnan(lost["time_to_goal"]) and lost["checkpoint_hits"] == 1


def test_new_metric_registers_with_a_decorator():
    @metric("max_damage_test", higher_is_better=False)
    def max_damage(ep):
        return float(ep.traj["damage"].max())
    try:
        assert evaluate(["max_damage_test"], _ep()) == {"max_damage_test": 0.5}
        with pytest.raises(ValueError, match="twice"):
            metric("max_damage_test")(max_damage)
    finally:
        del REGISTRY["max_damage_test"]


# --- statistics -----------------------------------------------------------------------
def test_intervals_and_paired_tests_are_deterministic():
    n, m, lo, hi = mean_ci(np.array([1, 1, 0, 1, np.nan]), binary=True)
    assert (n, m) == (4, 0.75) and 0.2 < lo < 0.75 < hi <= 1
    v = np.arange(20, dtype=float)
    assert mean_ci(v, False) == mean_ci(v, False)
    _, mean, lo, hi = mean_ci(v, False)
    assert lo < mean == 9.5 < hi
    assert paired_test(np.ones(10), np.zeros(10), True) == (10, pytest.approx(2 * 0.5 ** 10))
    assert paired_test(v, v, False) == (20, 1.0)
    pairs, p = paired_test(v, v + 1 + 0.01 * v, False)
    assert pairs == 20 and p < 0.01


# --- maps -----------------------------------------------------------------------------
def test_map_checksum_and_download(setup, tmp_path):
    cfg = load_config(setup.config)
    assert resolve_map(cfg.maps[0], tmp_path / "cache") == setup.map
    bad = cfg.maps[0].model_copy(update={"sha256": SHA})
    with pytest.raises(MapError, match="sha256"):
        resolve_map(bad, tmp_path / "cache")
    body = setup.map.read_bytes()
    url = cfg.maps[0].model_copy(update={"source": "https://example.org/tiny.nc"})
    with responses.RequestsMock() as rs:
        rs.add(responses.GET, "https://example.org/tiny.nc", body=body)
        got = resolve_map(url, tmp_path / "cache", log=lambda m: None)
    assert got.name == f"{hashlib.sha256(body).hexdigest()}.nc"
    assert resolve_map(url, tmp_path / "cache", log=lambda m: None) == got   # cached, no request


# --- end to end -----------------------------------------------------------------------
@pytest.mark.parametrize("workers", [1, 2])
def test_pipeline_end_to_end(setup, workers):
    out = setup.tmp / "out"
    assert cli.run(_args(setup, "--workers", str(workers)), registered=SOURCES) == 0
    eps = pl.read_parquet(out / "metrics" / "episodes.parquet")
    assert eps.height == 8                                     # 2 agents x 4 seeds
    crashed = eps.filter(pl.col("status") == "error")
    assert crashed.height == 2 and "injected crash" in crashed["error"][0]   # seed 2 of both
    traj = pl.read_parquet(out / "rollouts" / "policy" / "tiny" / "default_s0.parquet")
    assert {"t_s", "x_km", "y_km", "damage", "k", "action"} <= set(traj.columns)
    assert traj["hours"].max() <= 30 + 1e-9
    summary = pl.read_parquet(out / "metrics" / "summary.parquet")
    assert set(summary["agent"]) == {"policy", "wobbly"}
    first = (out / "metrics" / "summary.parquet").read_bytes()
    run = json.loads((out / "run.json").read_text())
    assert run["status"] == "ok" and run["counts"]["errors"] == 2

    # --skip-run recomputes the same numbers from the saved trajectories
    assert cli.run(_args(setup, "--skip-run"), registered=SOURCES) == 0
    assert pl.read_parquet(out / "metrics" / "summary.parquet").equals(pl.read_parquet(
        __import__("io").BytesIO(first)))

    # a second run sails the policy again but reuses the unchanged baseline
    lines = []
    from simulator.evaluation.rollouts import run_rollouts
    from simulator.evaluation.maps import resolve_maps
    cfg = load_config(setup.config)
    counts = run_rollouts(cfg, setup.policy, resolve_maps(cfg, out, log=lines.append), out,
                          log=lines.append, registered=SOURCES)
    assert counts["reused"] == 1 and counts["ran"] == 4
    assert pl.read_parquet(out / "metrics" / "summary.parquet").equals(pl.read_parquet(
        __import__("io").BytesIO(first)))


def test_required_failures_exit_non_zero(setup):
    bad = dict(setup.cfg, maps=[dict(setup.cfg["maps"][0], sha256=SHA)])
    setup.config.write_text(yaml.safe_dump(bad))
    assert cli.run(_args(setup), registered=SOURCES) == 1          # checksum mismatch
    assert cli.run(_args(setup, "--skip-run"), registered=SOURCES) == 1   # nothing saved yet


@pytest.mark.skipif(shutil.which("quarto") is None, reason="quarto not installed")
def test_report_renders_to_pdf(setup):
    args = cli.parser().parse_args(["--policy", str(setup.policy), "--config", str(setup.config),
                                    "--out", str(setup.tmp / "out")])
    assert cli.run(args, registered=SOURCES) == 0
    pdf = setup.tmp / "out" / "report" / "report.pdf"
    assert pdf.exists() and pdf.read_bytes()[:4] == b"%PDF"
    qmd = (setup.tmp / "out" / "report" / "report.qmd").read_text()
    assert qmd.count("#notes-block()") == 6
