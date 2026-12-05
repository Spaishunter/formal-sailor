"""Naive navigation (``planners.rhplan.extensions.navigation``): the policy's heading
actions as pointers that a naive controller sails, in the rollouts and in the
executed missions."""

from __future__ import annotations

import json

import numpy as np
import pytest

from simulator.engine import VESSELS
from simulator.engine.batch import BatchSim
from simulator.engine.environment import Environment
from simulator.mapgen.synthetic import synthetic_map, synthetic_season
from simulator.utils.angles import angle_diff, to_components
from planners.rhplan.base.config import RHScenario
from planners.utils.forecast import ForecastSpec, make_forecaster
from planners.rhplan.extensions.navigation import (NAVIGATION, Controllers, DirectController, LineController,
                                        TackingController, VMGController, make_navigation)
from planners.rhplan.base.planner import ModelStore, RHPlanner
from planners.rhplan.base.policy import RHPolicy
from planners.rhplan.base.runner import RHMissionRunner

V = VESSELS["saildrone"]
POINTERS = np.arange(0.0, 360.0, 7.5)


@pytest.fixture(scope="module")
def season():
    return synthetic_season(size=8, cell_km=6.0, days=24, seed=4)


# --- the controllers --------------------------------------------------------------------------
@pytest.mark.parametrize("cls", list(NAVIGATION.values()))
def test_controllers_never_steer_into_the_no_go_cone(cls):
    c = cls()
    assert isinstance(c, Controllers)
    wind = np.full(POINTERS.size, 20.0)
    t = z = np.zeros(POINTERS.size)
    h, _ = c.steer(POINTERS, wind, t, z, z, c.start(t, z, z), V)
    assert (angle_diff(h, wind) >= V.pointing_angle_deg - 1e-9).all()
    # the heading makes progress along the pointer (never more than 90 deg off it)
    assert (angle_diff(h, POINTERS) < 90.0).all()


def test_direct_and_tacking_steer_a_sailable_pointer_and_close_haul_an_upwind_one():
    wind = np.zeros(4)
    t = z = np.zeros(4)
    pointer = np.array([90.0, 200.0, 20.0, 340.0])
    for c in (DirectController(), TackingController(), LineController()):    # on the line: e = 0
        h, _ = c.steer(pointer, wind, t, z, z, c.start(t, z, z), V)
        close = V.pointing_angle_deg + c.margin_deg
        np.testing.assert_allclose(h, [90.0, 200.0, close, 360.0 - close])   # tack nearer the pointer


def test_tacking_alternates_on_a_timer_and_starts_fresh_off_the_wind():
    c = TackingController(tack_hours=2.0)
    one = lambda v: np.array([float(v)])  # noqa: E731
    z = one(0.0)
    st = c.start(z, z, z)
    sides = []
    for hour in np.arange(0, 7, 0.5):
        _, st = c.steer(z, z, one(hour * 3600), z, z, st, V)
        sides.append(float(st["side"][0]))
    assert sides[:4] == [1.0] * 4 and sides[4:8] == [-1.0] * 4 and sides[8:12] == [1.0] * 4
    _, st = c.steer(one(90.0), z, one(8 * 3600), z, z, st, V)     # off the wind: not beating
    assert st["side"][0] == 0.0


def test_line_controller_is_the_jaulin_le_bars_law_on_the_pointer_line():
    from planners.baselines.routing import line_following_heading
    c = LineController(corridor_km=2.5)
    rng = np.random.default_rng(3)
    zeta = V.pointing_angle_deg + c.margin_deg
    for _ in range(300):
        p, w = rng.uniform(0, 360, 2)
        x0, y0, x, y = rng.uniform(-10, 10, 4)
        q = float(rng.choice([-1.0, 1.0]))
        one = lambda v: np.array([float(v)])  # noqa: E731
        st = dict(c.start(one(0), one(x0), one(y0)), q=one(q))
        h, st = c.steer(one(p), one(w), one(0), one(x), one(y), st, V)
        ux, uy = to_components(p)
        ref, q_ref = line_following_heading((x, y), (x0, y0), (x0 + 10 * ux, y0 + 10 * uy), w,
                                            c.corridor_km, zeta, int(q), c.gamma_inf_deg)
        assert angle_diff(h[0], ref) < 1e-6 and st["q"][0] == q_ref


def test_line_controller_tacks_only_when_out_of_the_corridor():
    """Beating dead upwind (wind from north, pointer north): it holds a tack until
    it is more than ``corridor_km`` off the line, then takes the tack back."""
    c = LineController(corridor_km=2.0)
    one = lambda v: np.array([float(v)])  # noqa: E731
    z = one(0.0)
    st = c.start(z, z, z)
    x, y, qs, xs = 0.0, 0.0, [], []
    for _ in range(600):                       # 10 h at 60 s, 1.5 m/s through the water
        h, st = c.steer(z, z, z, one(x), one(y), st, V)
        qs.append(float(st["q"][0]))
        xs.append(x)                                          # where it decided
        dx, dy = to_components(h[0], 1.5 * 60 / 1000)
        x, y = x + dx, y + dy
    tacks = np.flatnonzero(np.diff(qs)) + 1
    assert len(tacks) >= 4                                    # it zig-zags ...
    assert np.abs(xs).max() < 2.0 + 0.2                       # ... inside the corridor
    for i in tacks:                                           # and tacks only past its edge
        assert abs(xs[i]) > 2.0
    assert y > 15.0                                           # progress upwind


def test_vmg_beats_and_broad_reaches():
    tab = VMGController().table(V)
    assert V.pointing_angle_deg < tab[0] < 70.0          # beating: best VMG angle, not hard on the wind
    assert 130.0 < tab[180] < 180.0                       # running: broad reach instead of dead downwind


def test_make_navigation_takes_class_and_short_names():
    assert make_navigation("") is None
    assert isinstance(make_navigation("TackingController"), TackingController)
    assert isinstance(make_navigation("direct"), DirectController)
    assert isinstance(make_navigation("vmgcontroller"), VMGController)
    assert isinstance(make_navigation("line"), LineController)
    with pytest.raises(ValueError, match="unknown naive navigation"):
        make_navigation("autopilot")


# --- in the batch simulators ------------------------------------------------------------------
def _veering():
    """The wind veers 90 deg over 24 h from north: a pointer of 60 deg is
    sailable at first and inside the no-go cone from about 4 h on."""
    ds = synthetic_map(size=30, hours=24, wind_from_deg=0.0)
    env = Environment(ds)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    return env, BatchSim(env, V, water, None, 300)


def test_steered_rollouts_keep_sailing_when_the_wind_turns_into_the_pointer():
    env, sim = _veering()
    n = 4
    x0, y0 = np.zeros(n), np.full(n, -40.0)
    t0 = np.full(n, 6 * 3600.0)                     # wind from ~23 deg: 60 is inside the cone
    pointer = np.full(n, 60.0)
    ux, uy = to_components(60.0)
    kw = dict(roll_damage=False)
    held = sim.run(t0, x0, y0, pointer, np.zeros(n), 4 * 3600, None, speed0=0.0, **kw)
    gain_held = (held.x_km - x0) * ux + (held.y_km - y0) * uy
    for c in NAVIGATION.values():
        r = sim.run(t0, x0, y0, pointer, np.zeros(n), 4 * 3600, None, speed0=0.0, steer=c(), **kw)
        assert not r.lost.any()
        gain = (r.x_km - x0) * ux + (r.y_km - y0) * uy
        assert (gain > gain_held + 5.0).all(), c.__name__       # km made good along the pointer
    # held in irons: only the current (0.2, 0.1 m/s, 3.2 km along the pointer in 4 h)
    s = env.sample(6 * 3600.0, 0.0, -40.0)
    drift = (s.current_u * ux + s.current_v * uy) * 4 * 3.6
    np.testing.assert_allclose(gain_held, drift, rtol=0.05)


def test_steer_none_is_the_held_heading(season):
    env = Environment(season)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    rng = np.random.default_rng(1)
    cells = np.argwhere(water)[rng.integers(0, int(water.sum()), 50)]
    x, y = env.x_km[cells[:, 1]], env.y_km[cells[:, 0]]
    hd = rng.uniform(0, 360, 50)
    sim = BatchSim(env, V, water, None, 300)
    a = sim.run(np.zeros(50), x, y, hd, np.zeros(50), 3 * 3600, None, roll_damage=False)
    b = sim.run(np.zeros(50), x, y, hd, np.zeros(50), 3 * 3600, None, roll_damage=False, steer=None)
    np.testing.assert_array_equal(a.x_km, b.x_km)


@pytest.mark.parametrize("cls", list(NAVIGATION.values()))
def test_torch_steer_matches_numpy(season, cls):
    from simulator.utils.device import available
    if not available():
        pytest.skip("PyTorch is not installed or cannot be loaded")
    from simulator.engine.batch_torch import TorchBatchSim
    env = Environment(season)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    rng = np.random.default_rng(0)
    n = 300
    cells = np.argwhere(water)[rng.integers(0, int(water.sum()), n)]
    x = env.x_km[cells[:, 1]] + rng.uniform(-0.5, 0.5, n) * env.cell_km
    y = env.y_km[cells[:, 0]] + rng.uniform(-0.5, 0.5, n) * env.cell_km
    hd = np.where(rng.random(n) < 0.2, np.nan, rng.uniform(0, 360, n))
    t = rng.uniform(0, 3600 * 20, n)
    kw = dict(roll_damage=False, edge_margin_km=1.0)
    a = BatchSim(env, V, water, None, 300).run(t, x, y, hd, np.zeros(n), 3 * 3600, None, steer=cls(), **kw)
    b = TorchBatchSim(env, V, water, None, 300, device="cpu").run(t, x, y, hd, np.zeros(n), 3 * 3600,
                                                                  steer=cls(), **kw)
    np.testing.assert_array_equal(a.status, b.status)
    np.testing.assert_allclose(b.x_km, a.x_km, atol=1e-9)
    np.testing.assert_allclose(b.hazard_int, a.hazard_int, rtol=1e-9, atol=1e-15)


# --- the planner ------------------------------------------------------------------------------
def _setup(season, nav: str):
    env = Environment(season)
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0), (15.0, 0.0)),
                    window_days=1, replan_hours=12, max_days=3, n_headings=8,
                    forecast=ForecastSpec(kind="synthetic"), naive_navigation=nav)
    rs = sc.resolve(env)
    store = ModelStore(make_forecaster(season, sc.forecast), rs, sc)
    return env, sc, rs, store, RHPlanner(store, rs, sc, env.cell_km)


def test_scenario_key_checks_the_name_and_keys_the_model_cache(season):
    with pytest.raises(ValueError, match="unknown naive navigation"):
        RHScenario.from_dict(dict(base_xy_km=[0, 0], checkpoints=[[1, 1]], naive_navigation="nope"))
    sc = RHScenario.from_dict(dict(base_xy_km=[0, 0], checkpoints=[[1, 1]], naive_navigation="tacking"))
    assert RHScenario.from_dict(json.loads(json.dumps(sc.to_dict()))) == sc
    _, _, _, plain, _ = _setup(season, "")
    _, _, _, tacking, _ = _setup(season, "TackingController")
    _, _, _, vmg, _ = _setup(season, "vmg")
    assert "nav" not in plain.settings()                    # caches of held-heading models keep their hash
    assert tacking.settings()["nav"]["controller"] == "TackingController"
    assert tacking.settings() != vmg.settings()


def test_policy_sails_pointers_with_the_controller(season):
    env, sc, rs, store, pl = _setup(season, "tacking")
    m = store.get(env.times[48], rs.base)
    assert m.meta["navigation"]["controller"] == "TackingController"
    for T in m.T:
        np.testing.assert_allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0, atol=1e-9)
    ctl = RHPolicy(seed=0)
    r = RHMissionRunner(env, rs, sc, ctl, store, pl, env.times[48], seed=2)
    seen = set()
    while r.step():
        seen.add(ctl.mode)
        if ctl.mode == "pointer":
            assert ctl.action.startswith("pointer") and "tacking" in ctl.action
            wind = r.sim.sample().wind_from_deg
            assert angle_diff(r.sim.vessel.get_control("heading"), wind) >= V.pointing_angle_deg
    assert "pointer" in seen
    assert r.result.outcome in ("success", "lost", "aborted", "timeout")


def test_cli_flag_sets_the_controller_and_refuses_unknown_names(season, tmp_path, capsys):
    from planners.rhplan.cli import main
    season.to_netcdf(tmp_path / "m.nc", engine="h5netcdf")
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0),), window_days=1,
                    replan_hours=12)
    (tmp_path / "s.json").write_text(json.dumps(sc.to_dict()))
    args = ["plan", str(tmp_path / "m.nc"), "--scenario", str(tmp_path / "s.json"),
            "--issue", str(season.time.values[48])[:16], "--device", "numpy"]
    assert main(args + ["--naive_navigation", "DirectController"]) == 0
    out = capsys.readouterr().out
    assert "naive navigation: DirectController" in out and "V_safe(s0)" in out
    assert main(args + ["--naive_navigation"]) == 0                     # no name: the default
    assert "TackingController" in capsys.readouterr().out
    with pytest.raises(SystemExit) as e:
        main(args + ["--naive_navigation", "autopilot"])
    assert e.value.code == 2
