"""eval-policy (simulator.evaluation): config validation, metrics, statistics,
map resolution and one end-to-end run on a tiny synthetic map with a test
policy source (no planner, no network)."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest
import yaml

from simulator.engine import VESSELS
from simulator.mapgen.synthetic import synthetic_map
from simulator.engine.simulation import Simulation
from simulator.evaluation import cli
from simulator.evaluation.agents import Agent
from simulator.evaluation.config import ConfigError, EvalConfig, MapError
from simulator.evaluation.folder import EvalFolder
from simulator.evaluation.metrics import REGISTRY, Episode, evaluate, metric
from simulator.evaluation.reportlib import rank_marks
from simulator.evaluation.rollouts import Rollouts
from simulator.evaluation.stats import mean_ci, paired_test
from simulator.evaluation.watch import Watch
from simulator.utils.angles import bearing_deg
from simulator.utils.maps import sha256_file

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
        return lambda: StraightRunner(env, cps, tuple(p["base_xy_km"]), opts.seed,
                                      p.get("crash_seed"), wobble)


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
           "metrics": ["success_rate", "loss_rate", "time_to_goal", "path_length",
                       "checkpoint_hits", "final_damage", "mean_sog", "nogo_time"],
           "report": {"title": "Smoke test", "author": "pytest", "worst_k": 2}}
    cf = tmp_path / "eval.yaml"
    cf.write_text(yaml.safe_dump(cfg))
    return SimpleNamespace(tmp=tmp_path, map=mp, policy=pol, cfg=cfg, config=cf)


def _agents(s, policy=None, **flags):
    """The agents of ``_args``: the policy and the wobbly baseline (or ``flags``)."""
    return Agent.from_flags(policy or s.policy, SOURCES[0], **({"baselines": "wobbly"} | flags))


def _sail(cfg, out, agents, sources=SOURCES, log=lambda m: None):
    """The maps and rollouts stages of ``cfg`` into ``out``; returns the counts."""
    folder = EvalFolder(out)
    folder.save_maps(cfg, cfg.map_files(log))
    folder.save_agents(agents)
    return Rollouts(cfg, agents, folder, sources, log=log).run()


def _args(s, *extra):
    return cli.parser().parse_args(["--policy", str(s.policy), "--config", str(s.config),
                                    "--out", str(s.tmp / "out"), "--no-report", "--baselines", "wobbly",
                                    "--preset", "all", *extra])


# --- config ---------------------------------------------------------------------------
def test_config_loads_and_expands_seed_ranges(setup):
    cfg = EvalConfig.load(setup.config)
    assert cfg.maps[0].seeds == [0, 1, 2, 3]
    assert len(cfg.config_hash()) == 64 and cfg.config_hash() == EvalConfig.load(setup.config).config_hash()


@pytest.mark.parametrize("patch, where", [
    (lambda c: c["maps"].append(dict(c["maps"][0])), "map ids repeat"),
    (lambda c: c["maps"][0].update(sha256="xyz"), "maps.0.sha256"),
    (lambda c: c["metrics"].append("speed_of_light"), "unknown metric"),
    (lambda c: c["maps"][0].update(seeds="5..1"), "maps.0.seeds"),
    (lambda c: c["maps"][0].update(starts=["yesterday"]), "not an ISO time"),
    (lambda c: c["maps"][0].update(colour="red"), "maps.0.colour"),
    (lambda c: c.update(baselines=[{"name": "wobbly"}]), "baselines"),     # agents come from the flags
])
def test_config_errors_name_the_field(setup, patch, where):
    c = json.loads(json.dumps(setup.cfg))
    patch(c)
    with pytest.raises(ConfigError, match=where.replace(".", r"\.")):
        EvalConfig.parse(c)


def test_missing_config_and_unknown_map_filter(setup):
    with pytest.raises(ConfigError, match="does not exist"):
        EvalConfig.load(setup.tmp / "nope.yaml")
    with pytest.raises(ConfigError, match="unknown map id"):
        EvalConfig.load(setup.config).select_maps(["atlantis"])


def test_agent_flags_choose_policies_settings_and_baselines(setup):
    def flags(**kw):
        return Agent.from_flags(setup.policy, SOURCES[0], **kw)

    pol = setup.policy.resolve()
    assert flags() == [Agent("policy", pol)]
    agents = flags(compare=[f"other={setup.policy}"], baselines="all",
                   settings=["other={crash_seed: 7, w: [6, 12]}", "policy={crash_seed: 9}"])
    assert [(a.name, a.folder, a.controller) for a in agents] == [
        ("policy", pol, None), ("other", pol, None), ("wobbly", pol, "wobbly")]
    assert [a.settings for a in agents] == [{"crash_seed": 9}, {"crash_seed": 7, "w": [6, 12]}, None]
    assert [a.is_own for a in agents] == [True, True, False] and agents[2].label == "wobbly"
    for bad, msg in ((dict(settings=["ghost={a: 1}"]), "no agent"), (dict(settings=["policy=[1]"]), "mapping"),
                     (dict(settings=["policy={}"]), "mapping"), (dict(compare=["nameonly"]), "NAME="),
                     (dict(compare=[f"policy={setup.policy}"]), "unique"),
                     (dict(compare=["x=/no/such/folder"]), "does not exist"),
                     (dict(baselines="teleport"), "unknown controller")):
        with pytest.raises(ConfigError, match=msg):
            flags(**bad)
    # they go to agents.json and back unchanged
    folder = EvalFolder(setup.tmp / "o")
    folder.save_agents(agents)
    back = folder.agents()
    assert back == agents
    # the policy's settings are laid over the map scenario it sails
    setup.cfg["maps"][0]["scenario"] = str(setup.policy / "straight.json")
    sc = json.loads(agents[0].scenario(EvalConfig.parse(setup.cfg).maps[0], folder).read_text())
    assert sc["crash_seed"] == 9 and sc["base_xy_km"] == [20.0, 20.0]


def test_saved_config_reads_back_from_any_folder(setup, monkeypatch):
    monkeypatch.chdir(setup.tmp)
    setup.cfg["maps"][0].update(source="tiny.nc", scenario="pol/straight.json")   # relative to the working directory
    folder = EvalFolder(setup.tmp / "out")
    folder.save_config(EvalConfig.parse(setup.cfg))
    folder.save_run_info({})
    monkeypatch.chdir(setup.tmp / "out")                              # Quarto renders from report/
    back = folder.config()
    assert back.maps[0].scenario.is_absolute() and back.maps[0].source.is_absolute()


def test_presets_choose_the_runs(setup):
    setup.cfg["maps"][0].update(starts=["2025-01-01T00:00", "2025-01-02T00:00"], seeds="0..9")
    cfg = EvalConfig.parse(setup.cfg)
    assert len(cfg.maps[0].episodes()) == 20                          # no preset: every start x seed
    assert cfg.with_preset("dev").maps[0].episodes() == [("2025-01-01T00:00", 0)]
    full = cfg.with_preset("full").maps[0].episodes()
    assert [s for _, s in full] == list(range(10))                    # a new seed each run
    assert [st[9] for st, _ in full] == ["1", "2"] * 5                # the starts in turn
    assert len(cfg.with_preset("all").maps[0].episodes()) == 20
    with pytest.raises(ConfigError, match="choose one of"):
        cfg.with_preset("huge")
    setup.cfg["maps"][0]["seeds"] = "0..3"
    with pytest.raises(ConfigError, match="10 runs need 10 seeds"):
        EvalConfig.parse(setup.cfg).with_preset("full")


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


def test_nogo_time_counts_the_steps_inside_the_cone():
    traj = pl.DataFrame({"t_s": [0.0, 1800.0, 3600.0, 7200.0, 9000.0],
                         "twa_deg": [float("nan"), -30.0, 50.0, 44.0, float("nan")]})   # last: moored
    ep = Episode(dict(outcome="success", hours=2.5, k_final=1, n_checkpoints=1, pointing_deg=45.0), traj)
    assert evaluate(["nogo_time"], ep)["nogo_time"] == pytest.approx(0.5 + 1.0)   # the 30 and 44 deg steps
    assert math.isnan(evaluate(["nogo_time"], _ep())["nogo_time"])       # an old trajectory: undefined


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
def test_map_checksum(setup):
    spec = EvalConfig.load(setup.config).maps[0]
    assert spec.path() == setup.map.resolve()
    with pytest.raises(MapError, match="sha256"):
        spec.model_copy(update={"sha256": SHA}).path()
    with pytest.raises(MapError, match="does not exist"):
        spec.model_copy(update={"source": setup.tmp / "gone.nc"}).path()


# --- end to end -----------------------------------------------------------------------
@pytest.mark.parametrize("workers", [1, 2])
def test_pipeline_end_to_end(setup, workers):
    out = setup.tmp / "out"
    assert cli.Evaluation(_args(setup, "--workers", str(workers)), SOURCES).run() == 0
    eps = pl.read_parquet(out / "metrics" / "episodes.parquet")
    assert eps.height == 8                                     # 2 agents x 4 seeds
    crashed = eps.filter(pl.col("status") == "error")
    assert crashed.height == 2 and "injected crash" in crashed["error"][0]   # seed 2 of both
    traj = pl.read_parquet(out / "rollouts" / "policy" / "tiny" / "default_s0.parquet")
    assert {"t_s", "x_km", "y_km", "damage", "twa_deg", "k", "action"} <= set(traj.columns)
    assert traj["hours"].max() <= 30 + 1e-9
    summary = pl.read_parquet(out / "metrics" / "summary.parquet")
    assert set(summary["agent"]) == {"policy", "wobbly"}
    first = (out / "metrics" / "summary.parquet").read_bytes()
    run = json.loads((out / "run.json").read_text())
    assert run["status"] == "ok" and run["counts"]["errors"] == 2

    # --skip-run recomputes the same numbers from the saved trajectories
    assert cli.Evaluation(_args(setup, "--skip-run"), SOURCES).run() == 0
    assert pl.read_parquet(out / "metrics" / "summary.parquet").equals(pl.read_parquet(
        __import__("io").BytesIO(first)))

    # a second run sails the policy again; the baseline's episodes come from the cache,
    # except the crashed one, which is never cached
    lines = []
    counts = _sail(EvalConfig.load(setup.config), out, _agents(setup), log=lines.append)
    assert (counts["ran"], counts["cached"]) == (5, 3)
    assert pl.read_parquet(out / "metrics" / "summary.parquet").equals(pl.read_parquet(
        __import__("io").BytesIO(first)))


def test_dev_preset_sails_one_run_the_viewer_can_watch(setup):
    from simulator.viewer import cli as viewer_cli
    out = setup.tmp / "out"
    assert cli.Evaluation(_args(setup, "--preset", "dev"), SOURCES).run() == 0
    eps = pl.read_parquet(out / "metrics" / "episodes.parquet")
    assert eps.height == 2 and set(eps["seed"]) == {0}                 # policy and wobbly, run 0
    assert json.loads((out / "run.json").read_text())["preset"] == "dev"
    watch = (out / "watch.sh").read_text(encoding="utf-8")
    assert "sailor-sim view --eval" in watch and "--eval-map tiny --eval-run 0" in watch
    # the viewer re-sails the run: every agent, the same track as the evaluation
    title, agents = Watch(EvalFolder(out)).runners("tiny", 0, registered=SOURCES)
    assert "seed 0" in title and [n for n, _ in agents] == ["policy", "wobbly"]
    runner = agents[0][1]()
    while runner.step() and runner.sim.t_s - runner.t0 < 30 * 3600:
        pass
    saved = pl.read_parquet(out / "rollouts" / "policy" / "tiny" / "default_s0.parquet")
    assert np.allclose([p.x_km for p in runner.sim.track][:saved.height], saved["x_km"].to_numpy())
    with pytest.raises(ValueError, match="runs 0..0"):
        Watch(EvalFolder(out)).runners("tiny", 1, registered=SOURCES)
    with pytest.raises(ValueError, match="the evaluation has tiny"):
        Watch(EvalFolder(out)).runners("ghost", registered=SOURCES)
    assert viewer_cli.main(["view", "--eval", str(out), "--synthetic"]) == 2
    # --skip-run keeps the preset of the run it re-renders
    again = cli.parser().parse_args(["--policy", str(setup.policy), "--config", str(setup.config),
                                     "--out", str(out), "--no-report", "--skip-run"])
    assert cli.Evaluation(again, SOURCES).run() == 0
    assert json.loads((out / "run.json").read_text())["preset"] == "dev"


def test_baselines_are_cached_across_evaluations(setup):
    setup.cfg["maps"][0].update(starts=["2025-01-01T00:00"], seeds=[0, 1])
    setup.config.write_text(yaml.safe_dump(setup.cfg))
    cfg = EvalConfig.load(setup.config)

    def sail(name, cfg, policy=setup.policy, sources=SOURCES, agents=None):
        out = setup.tmp / name
        return out, _sail(cfg, out, agents or _agents(setup, policy), sources)

    _, n = sail("first", cfg)
    assert (n["ran"], n["cached"]) == (4, 0)
    out, n = sail("second", cfg)                              # another evaluation: only the policy sails
    assert (n["ran"], n["cached"]) == (2, 2)
    assert (out / "rollouts" / "wobbly" / "tiny" / "20250101T0000_s0.parquet").exists()
    # one more seed: only the new baseline episode (and the policy) sail; a new name is no new baseline
    more = EvalConfig.parse(dict(setup.cfg, maps=[dict(setup.cfg["maps"][0], seeds=[0, 1, 3])]))
    pol = setup.policy.resolve()
    out, n = sail("third", more, agents=[Agent("policy", pol), Agent("renamed", pol, "wobbly")])
    assert (n["ran"], n["cached"]) == (4, 2)
    rows = [json.loads(x) for x in (out / "rollouts/renamed/tiny/episodes.jsonl").read_text().splitlines()]
    assert [r["seed"] for r in rows] == [0, 1, 3] and {r["agent"] for r in rows} == {"renamed"}
    assert all(r["k_final"] == r["n_checkpoints"] for r in rows if r["outcome"] == "success")
    # another policy: shared only if the source says its controllers depend on the scenario alone
    other = setup.tmp / "other"
    shutil.copytree(setup.policy, other)
    (other / "summary.json").write_text(json.dumps({"scenario": json.loads(
        (setup.policy / "straight.json").read_text()), "note": "another policy"}))
    assert sail("fourth", cfg, other)[1]["cached"] == 0

    class Shared(StraightSource):
        comparisons_scenario_only = True
    assert sail("fifth", cfg, setup.policy, [Shared()])[1]["cached"] == 0      # a new key
    assert sail("sixth", cfg, other, [Shared()])[1]["cached"] == 2


def test_settings_configure_a_policy_baseline_on_the_map_scenario(setup):

    class Shared(StraightSource):
        comparisons_scenario_only = True
    setup.cfg["maps"][0].update(starts=["2025-01-01T00:00"], seeds=[0, 1],
                                scenario=str(setup.policy / "straight.json"))
    cfg = EvalConfig.parse(setup.cfg)
    ag = _agents(setup, compare=[f"other-config={setup.policy}"], settings=["other-config={crash_seed: 7}"])
    f = ag[1].scenario(cfg.maps[0], EvalFolder(setup.tmp / "o"))
    sc = json.loads(f.read_text())
    assert sc["crash_seed"] == 7 and sc["base_xy_km"] == [20.0, 20.0]       # the map's scenario, settings laid over
    assert ag[0].scenario(cfg.maps[0], EvalFolder(setup.tmp / "o")) == (setup.policy / "straight.json").resolve()

    def sail(name, agents):
        return _sail(cfg, setup.tmp / name, agents, [Shared()])
    assert sail("first", _agents(setup))["cached"] == 0
    n = sail("second", ag)                         # the controller comes from the cache, the new config sails
    assert (n["ran"], n["cached"]) == (4, 2)


def test_success_counts_the_last_checkpoint(setup):
    assert cli.Evaluation(_args(setup), SOURCES).run() == 0
    eps = pl.read_parquet(setup.tmp / "out" / "metrics" / "episodes.parquet")
    ok = eps.filter(pl.col("outcome") == "success")
    assert ok.height and (ok["k_final"] == ok["n_checkpoints"]).all()


def test_forecast_per_seed_reaches_the_policy_source(setup, monkeypatch):
    seen = []
    real = StraightSource.runner_factory

    def spy(self, folder, env, opts, controller=None):
        seen.append((opts.seed, opts.forecast_seed))
        return real(self, folder, env, opts, controller)

    monkeypatch.setattr(StraightSource, "runner_factory", spy)
    assert cli.Evaluation(_args(setup), SOURCES).run() == 0
    assert seen and all(f is None for _, f in seen)                 # off by default
    seen.clear()
    setup.config.write_text(yaml.safe_dump(dict(setup.cfg, forecast_per_seed=True)))
    assert cli.Evaluation(_args(setup, "--out", str(setup.tmp / "out2")), SOURCES).run() == 0
    assert seen and all(f == s for s, f in seen)                    # and the episodes sail again


def test_route_plot_has_the_five_views(setup):
    import matplotlib
    matplotlib.use("Agg")
    from simulator.evaluation.reportlib import Report
    assert cli.Evaluation(_args(setup), SOURCES).run() == 0
    rep = Report(setup.tmp / "out")
    m = setup.cfg["maps"][0]["id"]
    start, seed = rep.reference_mission(m)
    assert seed == 0
    top = rep.top_episodes(m)
    assert 0 < len(top) <= 5 and all(e["agent"] == "policy" for e in top)
    assert [e["outcome"] == "success" for e in top] == sorted((e["outcome"] == "success" for e in top), reverse=True)
    assert len(rep.exposure(m)) <= 10
    fig = rep.route_plot(m)
    titles = [ax.get_title(loc="left") for ax in fig.axes]
    assert [t[:3] for t in titles if t[:1] == "("] == ["(a)", "(b)", "(c)", "(d)", "(e)"]
    assert rep.planned_states(m) is None                            # the test source makes no plans
    # with recorded plans, view (e) shows them on the grid: highest p per cell over the replans
    ref = next(e for e in rep._eps(m, "policy") if (e["start"], e["seed"]) == (start, seed))
    pl.DataFrame({"hours": [0.0, 24.0, 24.0], "iy": [3, 3, 4], "ix": [5, 5, 6], "p": [0.2, 0.7, 0.4]}).write_parquet(
        EvalFolder(setup.tmp / "out").states_file(ref["traj"]))
    grid, ep = rep.planned_states(m)
    assert grid[3, 5] == 0.7 and grid[4, 6] == 0.4 and np.isnan(grid[0, 0]) and ep["seed"] == seed
    assert len(rep.route_plot(m).axes) >= 6


def test_table_marks_best_and_second():
    assert rank_marks(["0.50", "0.90", "0.70", "–"], True) == ["", "best", "second", ""]
    assert rank_marks(["2.0", "1.0", "1.0"], False) == ["", "best", "best"]
    assert rank_marks(["1.0", "1.0"], True) == ["", ""] and rank_marks(["1.0", "2.0"], None) == ["", ""]


def test_required_failures_exit_non_zero(setup):
    bad = dict(setup.cfg, maps=[dict(setup.cfg["maps"][0], sha256=SHA)])
    setup.config.write_text(yaml.safe_dump(bad))
    assert cli.Evaluation(_args(setup), SOURCES).run() == 1          # checksum mismatch
    assert cli.Evaluation(_args(setup, "--skip-run"), SOURCES).run() == 1   # nothing saved yet


@pytest.mark.skipif(shutil.which("quarto") is None, reason="quarto not installed")
@pytest.mark.slow                  # Quarto render: run with pytest -m slow
def test_report_renders_to_pdf(setup):
    args = cli.parser().parse_args(["--policy", str(setup.policy), "--config", str(setup.config),
                                    "--out", str(setup.tmp / "out"), "--baselines", "wobbly",
                                    "--pdf-dir", str(setup.tmp / "pdfs")])
    assert cli.Evaluation(args, SOURCES).run() == 0
    report = setup.tmp / "out" / "report"
    pdf = setup.tmp / "pdfs" / "out.pdf"            # named after the output folder
    assert pdf.read_bytes()[:4] == b"%PDF" and not (report / "report.pdf").exists()
    qmd = (report / "report.qmd").read_text(encoding="utf-8")
    heads = [line for line in qmd.splitlines() if line.startswith("# ")]
    assert heads[:2] == ["# Overview", "# Maps"] and "paired" not in qmd.lower()
    # notes sit inside the section they are about, not in one of their own
    assert "# Notes" not in qmd
    assert qmd.index("# Overview") < qmd.index("include notes/overview.qmd") < qmd.index("# Maps")
    body = qmd[:qmd.index("\\appendix")]
    ids = [m["id"] for m in setup.cfg["maps"]]
    for i in ids:
        assert f"include notes/map-{i}.qmd" in body.split(f"## {i}\n")[1].split("\n## ")[0]
    # the notes are the user's: regenerating the report keeps them
    notes = report / "notes" / f"map-{ids[0]}.qmd"
    assert notes.exists()
    notes.write_text("My finding.", encoding="utf-8")
    args.skip_run = True
    assert cli.Evaluation(args, SOURCES).run() == 0 and notes.read_text(encoding="utf-8") == "My finding."
