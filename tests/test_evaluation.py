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
from simulator.evaluation.stats import paired_delta
from simulator.evaluation.watch import Watch
from simulator.utils.angles import bearing_deg
from simulator.utils.maps import sha256_file
from simulator.viewer.policies import PolicySource
from simulator.viewer.runner import MissionGeometry, MissionRunner, MissionStatus

SHA = "0" * 64


# --- a test planner: sails straight at each checkpoint ------------------------------
class _Ctl:
    name = "straight"

    def __init__(self):
        self.action = None


class StraightRunner:
    """A minimal ``simulator.viewer.runner.MissionRunner``: heads for each checkpoint in turn."""

    def __init__(self, env, cps, base, seed, crash_seed=None, wobble=0.0):
        self.sim = Simulation(env, VESSELS["saildrone"](heading_deg=225.0), start_xy=base,
                              dt_s=300, seed=seed)
        self.cps, self.base, self.k, self.done = cps, base, 0, False
        self.controller = _Ctl()
        self.end = MissionStatus(0, len(cps), 0.0)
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
        self.end = MissionStatus(self.k, len(self.cps), (self.sim.t_s - self.t0) / 3600, True, outcome, ok, reason)
        self.done = True
        return False

    def status(self) -> MissionStatus:
        return self.end if self.done else MissionStatus(self.k, len(self.cps), (self.sim.t_s - self.t0) / 3600)

    def geometry(self) -> MissionGeometry:
        return MissionGeometry(tuple(self.base), tuple(map(tuple, self.cps)))


class StraightSource(PolicySource):
    name = "test-straight"
    comparisons = ("wobbly",)

    def matches(self, folder: Path) -> bool:
        return (folder / "straight.json").exists()

    def scenario(self, folder: Path) -> dict | None:       # the fingerprint defaults to its hash
        f = folder / "straight.json"
        return json.loads(f.read_text()) if f.is_file() else None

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
    sc = json.loads(agents[0].scenario(EvalConfig.parse(setup.cfg).maps[0], folder, SOURCES[0]).read_text())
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
    f = ag[1].scenario(cfg.maps[0], EvalFolder(setup.tmp / "o"), SOURCES[0])
    sc = json.loads(f.read_text())
    assert sc["crash_seed"] == 7 and sc["base_xy_km"] == [20.0, 20.0]       # the map's scenario, settings laid over
    assert ag[0].scenario(cfg.maps[0], EvalFolder(setup.tmp / "o"), SOURCES[0]) == (setup.policy / "straight.json").resolve()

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


def test_workers_build_on_numpy(setup, monkeypatch):
    """eval-policy --workers N sails in N processes; on a GPU they would all allocate on the
    same device, so the policy sources are asked for numpy there (RunOptions.device)."""
    from simulator.utils import parallel
    seen = []
    real = StraightSource.runner_factory

    def spy(self, folder, env, opts, controller=None):
        seen.append(opts.device)
        return real(self, folder, env, opts, controller)

    class InProcess:                     # the pool, run here so the spy sees the calls
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def imap_unordered(self, fn, tasks):
            return map(fn, tasks)

    monkeypatch.setattr(StraightSource, "runner_factory", spy)
    assert cli.Evaluation(_args(setup), SOURCES).run() == 0
    assert seen and all(d is None for d in seen)                    # one process: the source's default
    seen.clear()
    monkeypatch.setattr(parallel, "pool", lambda *a, **k: InProcess())
    assert cli.Evaluation(_args(setup, "--workers", "2", "--out", str(setup.tmp / "out2")), SOURCES).run() == 0
    assert seen and all(d == "numpy" for d in seen)


def test_route_plot_views_and_weather_series(setup):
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
    shown = rep.mission_top(m)                          # (a): the policy first, then at most 5 others
    assert shown[0]["agent"] == "policy" and 1 < len(shown) <= 6
    assert all((e["start"], e["seed"]) == (start, seed) for e in shown)
    # steady fields under (a) and (b): the test map's wind changes, so none is drawn unless it holds still
    env = rep.env(m)
    steady = rep.static_fields(m)
    still = np.allclose(env.wind_from_e, env.wind_from_e[:1]) and np.allclose(env.wind_from_n, env.wind_from_n[:1])
    assert ("wind" in steady) == still and set(steady) <= {"wind", "current"}
    wind = rep.wind_field(m)                                # a synthetic map: its wind is drawn under (a)
    assert wind is not None and wind[1] == ("steady wind" if "wind" in steady else "wind at departure (changes)")
    env.wind_from_e[:] = env.wind_from_e[:1]               # make the wind steady: it is drawn under (a)
    env.wind_from_n[:] = env.wind_from_n[:1]
    assert rep.wind_field(m)[1] == "steady wind"
    (cu, cv), note = rep.current_field(m)                   # the current is always drawn under (b)
    assert note in ("no current", "steady current", "current at departure (changes)") and cu.shape == env.land.shape
    assert note != "no current" or not cu.any()
    u, v = rep.static_fields(m)["wind"]
    assert u.shape == env.land.shape and np.allclose(u, -env.wind_from_e[0])
    import polars as pl                                    # damage points: where the damage rose
    tr = pl.DataFrame(dict(hours=[0.0, 1, 2, 3], x_km=[0.0, 1, 2, 3], y_km=[0.0] * 4, damage=[0.0, 0, 1, 1]))
    assert rep.damage_points(tr)["hours"].to_list() == [2.0]
    fig = rep.route_plot(m)                             # several runs per map: (c) is there; no hazard view
    titles = [ax.get_title(loc="left") for ax in fig.axes]
    assert [t[:3] for t in titles if t[:1] == "("] == ["(a)", "(b)", "(c)"]
    # the series on the same figure: 8 hazard panels, each with a value panel under it
    labels = [t.get_text() for ax in fig.axes for t in ax.texts]
    assert sum(t.startswith("+") for t in labels) == 8
    assert sum(t.startswith("no value map") for t in labels) == 8
    assert rep.value_maps("policy", m, start, seed) is None
    ref = rep.episode("policy", m, start, seed)
    pl.DataFrame({"moment": [0, 0, 1], "hours": [0.0, 0.0, 24.0], "iy": [3, 4, 3], "ix": [5, 6, 5],
                  "value": [0.2, 0.7, 0.4]},
                 schema_overrides={"moment": pl.Int32, "iy": pl.Int32, "ix": pl.Int32, "value": pl.Float32}).write_parquet(
        EvalFolder(setup.tmp / "out").side_file(ref["traj"], "values"))
    assert rep.value_maps("policy", m, start, seed).height == 3
    fig = rep.weather_series(m)
    assert any(t.get_text().startswith("plan value at +0 h") for ax in fig.axes for t in ax.texts)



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
    assert heads[:6] == ["# Summary", "# The configuration", "# How does the policy behave?",
                         "# Compute cost", "# How does it compare with the policies tested before?",
                         "# How the policy works"]
    assert "interval" not in qmd.lower() and "p_value" not in qmd    # no confidence intervals, no tests
    # notes sit inside the section they are about, not in one of their own
    assert "# Notes" not in qmd
    assert (qmd.index("# How does it compare") < qmd.index("include notes/overview.qmd")
            < qmd.index("# How the policy works") < qmd.index("include notes/inside.qmd"))
    assert qmd.index("# Summary") < qmd.index("include notes/change.qmd") < qmd.index("include notes/verdict.qmd")
    body = qmd[:qmd.index("\\appendix")]
    ids = [m["id"] for m in setup.cfg["maps"]]
    for i in ids:
        assert f"include notes/map-{i}.qmd" in body.split(f"## {i}\n")[1].split("\n## ")[0]
    # the notes are the user's: regenerating the report keeps them
    notes = report / "notes" / f"map-{ids[0]}.qmd"
    assert notes.exists()
    notes.write_text("My finding.", encoding="utf-8")
    # your own Python cells in notes/inside.qmd run in the report's kernel, with rep
    (report / "notes" / "inside.qmd").write_text(
        "```{python}\nfrom pathlib import Path\nPath('custom_ran.txt').write_text(str(len(rep.agents)))\n```\n",
        encoding="utf-8")
    args.skip_run = True
    assert cli.Evaluation(args, SOURCES).run() == 0 and notes.read_text(encoding="utf-8") == "My finding."
    assert (report / "custom_ran.txt").read_text() == "2"


# --- the review: earlier policies, plan records, paired differences --------------------
def _flags(s, out, *extra):
    return _args(s, "--out", str(out), *extra)


def test_shared_helpers(tmp_path):
    """The JSON-lines files, an eval folder's groups and side files, a map's scenario."""
    from simulator.engine.environment import Environment
    from simulator.evaluation.config import MapSpec
    from simulator.utils.jsonio import read_jsonl, write_jsonl
    write_jsonl(tmp_path / "x.jsonl", [{"b": 1, "a": 2}, {"c": 3}])
    assert read_jsonl(tmp_path / "x.jsonl") == [{"a": 2, "b": 1}, {"c": 3}]
    f = EvalFolder(tmp_path / "eval")
    assert f.read_group("pol", "m") is None
    f.group("pol", "m").mkdir(parents=True)
    f.write_group("pol", "m", [dict(start="b", seed=0), dict(start="a", seed=1)])
    assert [m["start"] for m in f.read_group("pol", "m")] == ["a", "b"]       # sorted by (start, seed)
    rel = f.trajectory_rel("pol", "m", "2025-01-01T00:00", 0)
    assert {f.side_file(rel, k).name for k in f.SIDES} == {
        Path(rel).stem + f"_{k}.parquet" for k in ("states", "values", "windows")}
    with pytest.raises(ValueError):
        f.side_file(rel, "plans")
    mp = tmp_path / "map.nc"
    synthetic_map(size=8, cell_km=5.0, hours=6).to_netcdf(mp)
    assert Environment.from_file(mp).x_km.size == 8
    sc = tmp_path / "sc.json"
    sc.write_text(json.dumps({"delta": 0.02}))
    spec = MapSpec(id="m", source=mp, sha256=sha256_file(mp), seeds=[0], scenario=sc)
    pol = Agent("p", tmp_path, settings={"window_days": 5})            # the folder keeps no scenario
    src = StraightSource()
    assert pol.sailed_scenario(spec, src) == {"delta": 0.02, "window_days": 5}
    bare = MapSpec(id="m", source=mp, sha256=sha256_file(mp), seeds=[0])
    assert pol.sailed_scenario(bare, src) == {"window_days": 5}
    with pytest.raises(ValueError, match="keeps no scenario"):
        pol.scenario(bare, EvalFolder(tmp_path / "out"), src)
    (tmp_path / "straight.json").write_text(json.dumps({"delta": 0.1}))
    assert pol.sailed_scenario(bare, src) == {"delta": 0.1, "window_days": 5}      # the folder's own scenario
    assert pol.sailed_scenario(bare, None) == {"window_days": 5}                     # no planner loads it


def test_history_absorbs_earlier_policies(setup):
    root = setup.tmp / "evals"
    assert cli.Evaluation(_flags(setup, root / "a", "--settings", "policy={crash_seed: 9}"), SOURCES).run() == 0
    assert cli.Evaluation(_flags(setup, root / "b"), SOURCES).run() == 0
    b = EvalFolder(root / "b")
    agents = b.agents()
    assert [a.group for a in agents] == ["policy", "earlier", "baseline"]
    earlier = agents[1]
    assert earlier.name.startswith("pol@") and earlier.settings == {"crash_seed": 9}
    assert earlier.origin.eval == str((root / "a").resolve()) and earlier.label == earlier.name
    assert [g.name for g in b.sailed_agents()] == ["policy", "wobbly"]     # agents.json: sailed here only
    rows = [json.loads(x) for x in (b.group(earlier.name, "tiny") / "episodes.jsonl").read_text().splitlines()]
    assert len(rows) == 4 and all(r["agent"] == earlier.name and r["imported_from"] for r in rows)
    assert all((b.rollouts / r["traj"]).exists() for r in rows if r["traj"])
    h = json.loads(b.history_file.read_text())
    assert [x["agent"] for x in h["absorbed"]] == [earlier.name]
    assert not any(x.get("agent") == "wobbly" for x in h["skipped"])      # baselines are never absorbed
    # the earlier policy counts in the metrics, paired with this policy on the same runs
    em = b.table("episode_metrics")
    assert set(em["agent"].unique()) == {"policy", earlier.name, "wobbly"}
    assert not b.table("paired").filter(pl.col("agent") == earlier.name).is_empty()
    # the same configuration at the same commit as a policy sailed now is not absorbed twice
    assert cli.Evaluation(_flags(setup, root / "c"), SOURCES).run() == 0
    h = json.loads(EvalFolder(root / "c").history_file.read_text())
    assert [x["agent"] for x in h["absorbed"]] == [earlier.name]
    assert any("same configuration and code" in x["reason"] for x in h["skipped"])
    # a changed map (another sha256) shares no episode
    maps = json.loads((root / "a" / "maps" / "resolved.json").read_text())
    maps["tiny"]["sha256"] = SHA
    (root / "a" / "maps" / "resolved.json").write_text(json.dumps(maps))
    assert cli.Evaluation(_flags(setup, root / "d", "--settings", "policy={crash_seed: 5}"), SOURCES).run() == 0
    h = json.loads(EvalFolder(root / "d").history_file.read_text())
    assert any(x.get("agent") == "policy" and "no episode" in x["reason"] for x in h["skipped"])
    # running an evaluation again drops what it imported before: an import from a map that
    # changed since must not stay behind under an earlier policy
    stale = EvalFolder(root / "d").group("gone@0000000", "tiny")
    stale.mkdir(parents=True)
    (stale / "episodes.jsonl").write_text("{}\n")
    assert cli.Evaluation(_flags(setup, root / "d", "--settings", "policy={crash_seed: 5}"), SOURCES).run() == 0
    assert not stale.parent.exists()
    # --no-history leaves them out
    assert cli.Evaluation(_flags(setup, root / "e", "--no-history"), SOURCES).run() == 0
    assert [a.name for a in EvalFolder(root / "e").agents()] == ["policy", "wobbly"]
    # the same configuration sailed at another commit is absorbed, labelled with that commit
    old = EvalFolder(root / "old")
    shutil.copytree(root / "e", old.root)
    run = json.loads(old.run_file.read_text())
    run.update(git=dict(commit="0123abc" + "0" * 33, dirty=False))
    old.run_file.write_text(json.dumps(run))
    assert cli.Evaluation(_flags(setup, root / "f"), SOURCES).run() == 0
    h = json.loads(EvalFolder(root / "f").history_file.read_text())
    other = [x for x in h["absorbed"] if x["eval"] == str(old.root.resolve())]
    assert [x["agent"] for x in other] == ["pol@0123abc"] and other[0]["episodes"] == 4
    # with --no-history a re-render drops the imports of the earlier run too
    assert cli.Evaluation(_flags(setup, root / "b", "--skip-run", "--no-history"), SOURCES).run() == 0
    assert [a.name for a in b.agents()] == ["policy", "wobbly"] and not b.history_file.exists()
    assert not b.group(earlier.name, "tiny").exists()


def test_plan_records_are_saved_and_measured(setup, monkeypatch):
    windows = [dict(issue="2025-03-01T00:00", pr_mis=0.9, pr_lost=0.02, pr_lost_exec=0.01, value=0.8,
                    aborted=False, states=100, edges=1000, rollouts=5000, matrix_mb=1.5, build_s=2.0,
                    synth_s=0.1, device="numpy", cells=40, window_steps=16, step_hours=3.0, window_h=72.0,
                    n_headings=8, samples_side=2, est_dt_s=300.0),
               dict(issue="2025-03-02T00:00", pr_mis=0.95, pr_lost=0.01, pr_lost_exec=0.02, value=0.85,
                    aborted=False, states=300, edges=3000, rollouts=7000, matrix_mb=2.5, build_s=4.0,
                    synth_s=0.3, device="numpy")]

    from simulator.viewer.planrecords import PlanRecords, WindowRecord

    def records(self):                  # the policy plans, the wobbly baseline does not
        return None if self.wobble else PlanRecords([WindowRecord(**w) for w in windows], monitor_steps=3)
    monkeypatch.setattr(StraightRunner, "plan_records", records, raising=False)
    assert cli.Evaluation(_args(setup), SOURCES).run() == 0
    f = EvalFolder(setup.tmp / "out")
    ep = next(json.loads(x) for x in (f.group("policy", "tiny") / "episodes.jsonl").read_text().splitlines()
              if json.loads(x)["status"] == "ok")
    plan = ep["plan"]
    assert plan["replans"] == 2 and plan["monitor_steps"] == 3 and plan["edges"] == 2000
    assert plan["pred_loss"] == pytest.approx(1 - 0.99 * 0.98)
    assert pl.read_parquet(f.side_file(ep["traj"], "windows")).height == 2
    em = f.table("episode_metrics")
    pol, wob = em.filter(pl.col("agent") == "policy"), em.filter(pl.col("agent") == "wobbly")
    assert (pol["edges_per_window"] == 2000).all() and (pol["synth_s_per_window"] - 0.2).abs().max() < 1e-9
    assert wob["edges_per_window"].is_nan().all() and wob["wall_s"].is_not_nan().all()
    # the window MDP's shape as the plans recorded it, for the compute section of the report
    from simulator.evaluation.reportlib import Report
    rep = Report(setup.tmp / "out")
    assert rep.plan_shape("policy", "tiny")["window_steps"] == 16 and rep.plan_shape("wobbly", "tiny") == {}
    assert "a 3-day window (16 steps), 8 headings, 2 × 2 rollouts per cell" in rep.compute_params()
    assert "numpy" in rep.compute_params()
    row = next(r for r in rep.map_size_table().splitlines() if r.startswith("tiny"))
    assert "& 3 & 3 & 16 &" in row                          # MDP step, window [d], steps


def test_paired_delta_and_plan_metrics_without_plans():
    assert paired_delta(np.array([1.0, 2.0, np.nan]), np.array([2.0, np.nan, 5.0])) == (1, 1.0)
    n, d = paired_delta(np.array([np.nan]), np.array([1.0]))
    assert n == 0 and math.isnan(d)
    ep = Episode({"outcome": "success", "hours": 3.0, "k_final": 1, "n_checkpoints": 1},
                 pl.DataFrame({"t_s": [0.0], "x_km": [0.0], "y_km": [0.0], "damage": [0.0], "sog_mps": [0.0]}))
    for name in ("pred_loss", "edges_per_window", "states_per_window", "build_s_per_window", "monitor_steps"):
        assert math.isnan(REGISTRY[name].fn(ep)), name


def test_review_tables_and_figures(setup):
    import matplotlib
    matplotlib.use("Agg")
    from simulator.evaluation.reportlib import Report
    root = setup.tmp / "evals"
    assert cli.Evaluation(_flags(setup, root / "a", "--settings", "policy={crash_seed: 9}"), SOURCES).run() == 0
    assert cli.Evaluation(_flags(setup, root / "b", "--compare", f"other={setup.policy}",
                                 "--settings", "other={crash_seed: 1}"), SOURCES).run() == 0
    rep = Report(root / "b")
    assert rep.current == ["policy", "other"] and rep.earlier[0].startswith("pol@") and rep.baselines == ["wobbly"]
    for table in (rep.headline_table(), rep.rank_table(), rep.settings_table(), rep.history_table(),
                  rep.safety_table(), rep.paired_table(), rep.paired_map_table(), rep.compute_table(),
                  rep.best_table(), rep.metric_table()):
        assert isinstance(table, str) and table
    assert "crash" in rep.settings_table() and "best earlier policy" in rep.headline_table()
    # compute costs on one map (the largest here, no Melissa): no replans or wall time, its parameters named
    mid = rep.compute_map()
    assert mid in [s.id for s in rep.cfg.maps] and f"**{mid}**" in rep.compute_params()
    assert "Replans" not in rep.compute_table() and "Wall" not in rep.compute_table()
    # the configuration: a few words per policy, vertical heads, a note per setting
    from simulator.evaluation.reportlib import describe_settings, setting_note
    assert describe_settings({}) == "the map scenarios as they are"
    assert describe_settings({"crash_seed": 9}) == "crash_seed = 9"            # a source that does not say
    assert setting_note("crash_seed") == ""
    sizes = rep.map_size_table()                           # resolution and size per map against the cost
    assert "Grid" in sizes and "MDP step" in sizes and all(s.id.replace("_", r"\_") in sizes for s in rep.cfg.maps)
    st = rep.settings_table()
    assert "What it is" in st and "rotatebox{90}{Commit}" in st and "- `crash_seed`" in st
    # the evaluated policy is named by its folder and written in bold, in tables and figures
    name = rep.label("policy")
    assert not name.startswith("policy (") and rep.tlabel("policy") == r"\textbf{" + name + "}"
    assert rep.tlabel("policy") in rep.headline_table()
    ticks = rep.outcome_bars().axes[0].get_yticklabels()
    assert [t.get_fontweight() for t in ticks if t.get_text().startswith(name + " ")] == ["bold"]
    for fig in (rep.outcome_bars(), rep.calibration_plot(), rep.tradeoff_plot(), rep.compute_bars(),
                rep.heatmap(), rep.plan_timelines()):
        assert fig.axes
    start, seed = rep.reference_mission("tiny")
    assert rep.trajectory("policy", "tiny", start, seed).height > 1
    assert rep.windows("policy", "tiny", start, seed) is None        # the test source makes no plans
    assert set(rep.agent_table()["group"]) == {"policy", "earlier", "baseline"}


def test_episode_store_round_trip_through_the_cache_and_the_history(tmp_path):
    """One routine copies an episode, side files included: the baseline cache (save, load)
    and the history import (``EpisodeStore.copy``) give back what was written."""
    from simulator.evaluation.episodes import EpisodeStore, decode, encode_row, new_meta
    from simulator.evaluation.rollouts import EpisodeCache
    from simulator.viewer.planrecords import ExpectedCells, PlanRecords, WindowRecord
    a, b = EvalFolder(tmp_path / "a"), EvalFolder(tmp_path / "b")
    rel = a.trajectory_rel("base", "m", "2025-03-01T00:00", 3)
    traj = pl.DataFrame({"t_s": [0.0, 60.0], "x_km": [0.0, 1.0], "y_km": [0.0, 0.5]})
    rec = PlanRecords([WindowRecord(issue="2025-03-01T00:00", pr_lost=0.01)],
                      states=ExpectedCells(np.array([0.0]), np.array([1], np.int32), np.array([2], np.int32),
                                           np.array([0.5])))
    a.store.write(rel, traj, rec, hours=1.0)
    meta = dict(new_meta("base", "m", "2025-03-01T00:00", 3, rel), outcome="success", plan=rec.summary())

    def same(folder, r):
        assert folder.trajectory(r).equals(traj)
        for kind in ("windows", "states"):
            assert pl.read_parquet(folder.side_file(r, kind)).equals(pl.read_parquet(a.side_file(rel, kind)))
        assert not folder.side_file(r, "values").exists()       # none was written

    cache = EpisodeCache(tmp_path / "cache")
    cache.save({"k": 1}, meta, "2025-03-01T00:00", a)
    got = cache.load({"k": 1}, "renamed", "m", "2025-03-01T00:00", 3, b)
    assert got["agent"] == "renamed" and got["traj"] != rel and got["plan"] == meta["plan"]
    same(b, got["traj"])
    assert cache.load({"k": 2}, "renamed", "m", "2025-03-01T00:00", 3, b) is None   # another key
    # the history's copy, over an episode that had a side file the source lacks
    dst = b.trajectory_rel("old@abc", "m", "2025-03-01T00:00", 3)
    b.store.write(dst, traj.head(1), PlanRecords([WindowRecord()], values=None))
    traj.write_parquet(b.side_file(dst, "values"))          # stale: the source has no value maps
    a.store.write(rel, traj)                                   # no records: the side files stay as they were
    assert a.store.copy(rel, b.store, dst)
    same(b, dst)
    assert not a.store.copy("base/m/missing.parquet", b.store, dst)
    with pytest.raises(ValueError):
        EpisodeStore(tmp_path).side_file(rel, "plans")
    # the JSON columns of the episodes table
    row = encode_row(meta)
    assert isinstance(row["checkpoints"], str) and row["base"] == "null" and row["hours"] != row["hours"]
    assert decode(row["plan"]) == meta["plan"] and decode(row["events"]) == [] and decode(3) == 3


def test_recorder_sails_any_runner_without_a_map():
    """``record_episode`` needs only the runner interface: a scripted runner with a stand-in
    simulation gives the trajectory (k counted at the track point that reached it), the
    outcome and the mission geometry."""
    from simulator.engine.simulation import TrackPoint
    from simulator.evaluation.episodes import TRAJ_COLUMNS, record_episode

    class Scripted:
        def __init__(self, visits, outcome="success", ok=True):
            self.visits, self.outcome, self.ok = visits, outcome, ok     # visits: k after each step
            self.sim = SimpleNamespace(t_s=0.0, time=np.datetime64("2025-03-01T06:00"), events=[(1800.0, "gust")],
                                       vessel=SimpleNamespace(pointing_angle_deg=45.0), track=[self._pt(0.0)])
            self.controller, self.done, self.i = SimpleNamespace(name="scripted", action="go"), False, 0

        @staticmethod
        def _pt(t):
            return TrackPoint(t, t / 600, 0.0, 90.0, 1.0, 1.0, 90.0, 0.0)

        def step(self):
            if self.i == len(self.visits):
                self.done = True
                return False
            self.sim.t_s += 600.0
            self.sim.track.append(self._pt(self.sim.t_s))
            self.i += 1
            return True

        def status(self):
            k = self.visits[self.i - 1] if self.i else 0
            return MissionStatus(k, 2, self.sim.t_s / 3600, self.done, self.outcome if self.done else "",
                                 self.done and self.ok)

        def geometry(self):
            return MissionGeometry((0.0, 0.0), ((1.0, 0.0), (2.0, 0.0)))

    r = Scripted([0, 1, 1, 2])
    assert isinstance(r, MissionRunner)
    rec = record_episode(r)
    assert rec.trajectory.columns == list(TRAJ_COLUMNS) and rec.trajectory["k"].to_list() == [0, 0, 1, 1, 2]
    assert rec.trajectory["action"].to_list() == ["go"] * 5
    m = rec.meta
    assert (m["outcome"], m["raw_outcome"], m["k_final"], m["n_checkpoints"], m["steps"]) == ("success", "success", 2, 2, 4)
    assert m["hours"] == 0.6667 and rec.hours == pytest.approx(4 / 6) and m["departure"] == "2025-03-01T06:00"
    assert m["checkpoints"] == [[1.0, 0.0], [2.0, 0.0]] and m["base"] == [0.0, 0.0] and m["events"] == ["t+0.5 h gust"]
    lost = record_episode(Scripted([0, 1], "lost", False))
    assert (lost.meta["outcome"], lost.meta["k_final"]) == ("lost", 1)
    capped = record_episode(Scripted([0] * 10, "home", True), limit_h=0.5)    # the time limit stops it
    assert (capped.meta["outcome"], capped.meta["raw_outcome"], capped.meta["steps"]) == ("timeout", "", 3)
