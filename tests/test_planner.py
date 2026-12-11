"""Planner: engine extensions, weather chain, MDP estimation, synthesis, execution.
No network: everything runs on synthetic maps or hand-built models."""

from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest
import scipy.sparse as sp

from simulator.engine import Environment, Saildrone, Simulation, Status
from simulator.mapgen.synthetic import synthetic_map, synthetic_season
from simulator.engine.environment import EnvSample
from simulator.engine.batch import ALIVE, BatchSim
from planners.planner.estimate import N_DAMAGE, TransitionModel, estimate
from planners.planner.execute import (MissionRunner, PlannerPolicy, ReturnThresholdPolicy,
                                      ReturnWaypointPolicy, load_policy, run_mission)
from planners.planner.scenario import Checkpoint, Scenario
from planners.planner.solve import (Mission, almost_sure_region, forward_eval, simulate_mdp, solve,
                                    solve_return, synthesize, synthesize_all, tradeoff)
from planners.planner.weather import (WeatherSpace, block_starts, chain_weather, fit_chain,
                                      regional_sectors, weather_states)
from simulator.utils.timeutil import period_mask


def calm(ds, wind=0.0, current=(0.0, 0.0), waves=0.0, wind_from=0.0, gusts=None):
    ds = ds.copy(deep=True)
    rad = np.radians(wind_from)
    ds["wind_speed"][:] = wind
    ds["wind_gusts"][:] = wind if gusts is None else gusts
    ds["wind_u"][:] = -wind * np.sin(rad)
    ds["wind_v"][:] = -wind * np.cos(rad)
    sea = ~ds.land_mask.values
    for name, val in [("current_u", current[0]), ("current_v", current[1]),
                      ("wave_height", waves), ("swell_height", 0.0), ("wave_direction", wind_from)]:
        a = ds[name].values
        a[:, sea] = val
        ds[name] = (ds[name].dims, a)
    return ds


def sample(**kw) -> EnvSample:
    base = dict(time=np.datetime64("2025-01-01"), iy=0, ix=0, in_bounds=True, is_land=False,
                wind_speed=10.0, wind_from_deg=0.0, wind_gusts=10.0, wave_height=7.0,
                wave_from_deg=0.0, wave_period=8.0, swell_height=0.0, swell_from_deg=0.0,
                swell_period=10.0, current_u=0.0, current_v=0.0)
    base.update(kw)
    return EnvSample(**base)


# --- engine extensions -----------------------------------------------------------
def test_beam_seas_raise_the_hazard():
    v = Saildrone()
    head = v.hazard_rate(sample(), heading_deg=0.0)
    beam = v.hazard_rate(sample(), heading_deg=90.0)
    assert beam > head
    excess = 7.0 - v.damage_wave_limit_m
    assert beam - head == pytest.approx(v.damage_wave_coeff * v.damage_beam_coeff * excess ** 2)
    assert v.hazard_rate(sample(wave_height=1.0), 90.0) == pytest.approx(v.damage_base_per_h)


@pytest.fixture
def calm_env():
    ds = calm(synthetic_map(size=12, cell_km=5.0, hours=24), wind=7.0, wind_from=90.0)
    return Environment(ds)


def _water_cell(env):
    iy, ix = np.argwhere(~env.land)[len(np.argwhere(~env.land)) // 2]
    return int(iy), int(ix)


def test_base_repairs_moors_and_docks(calm_env):
    env = calm_env
    by, bx = _water_cell(env)
    xy = (float(env.x_km[bx]), float(env.y_km[by]))
    sim = Simulation(env, Saildrone(heading_deg=0), start_xy=xy, dt_s=60, seed=0, base_cell=(by, bx))
    sim.vessel.damage = 0.5
    sim.moored = True
    sim.run(30)
    assert sim.vessel.damage == 0.0
    assert (sim.x_km, sim.y_km) == xy                     # moored: no drift, no motion
    sim.dock()
    assert sim.status is Status.HOME and not sim.running


def test_dock_outside_base_raises(calm_env):
    env = calm_env
    by, bx = _water_cell(env)
    sim = Simulation(env, Saildrone(), start_xy=(float(env.x_km[bx]), float(env.y_km[by])),
                     base_cell=(by, (bx + 3) % env.land.shape[1]) if not env.land[by, (bx + 3) % env.land.shape[1]] else None)
    with pytest.raises(ValueError):
        sim.dock()


def test_harbour_moors_on_entry():
    ds = calm(synthetic_map(size=12, cell_km=5.0, hours=24), wind=7.0, wind_from=0.0)
    env = Environment(ds)
    iy, ix = 9, 8
    assert not env.land[iy, ix] and not env.land[iy, ix - 2]
    start = (float(env.x_km[ix - 2]), float(env.y_km[iy]))
    sim = Simulation(env, Saildrone(heading_deg=90), start_xy=start, seed=0, base_cell=(iy, ix))
    sim.vessel.set_control("heading", 90)
    sim.run(240)
    assert sim.in_base and sim.moored and sim.running
    x = sim.x_km
    sim.run(30)
    assert sim.x_km == x


# --- batch simulator ---------------------------------------------------------------
def test_batch_matches_simulation(calm_env):
    env = calm_env
    by, bx = _water_cell(env)
    x0, y0 = float(env.x_km[bx]), float(env.y_km[by])
    for heading in (0.0, 135.0, 180.0):
        sim = Simulation(env, Saildrone(heading_deg=heading), start_xy=(x0, y0), dt_s=60, seed=0)
        sim.run(50)
        b = BatchSim(env, Saildrone, ~env.land, None, 60).run(
            np.array([0.0]), np.array([x0]), np.array([y0]), np.array([heading]), np.array([0.0]),
            50 * 60, np.random.default_rng(0), speed0=0.0)
        if sim.running:
            assert b.status[0] == ALIVE
            assert b.x_km[0] == pytest.approx(sim.x_km, abs=1e-6)
            assert b.y_km[0] == pytest.approx(sim.y_km, abs=1e-6)


def test_batch_wait_drifts_with_current():
    ds = calm(synthetic_map(size=12, cell_km=5.0, hours=24), wind=7.0, current=(0.3, 0.0))
    env = Environment(ds)
    b = BatchSim(env, Saildrone, ~env.land, None, 60).run(
        np.array([0.0]), np.array([0.0]), np.array([10.0]), np.array([np.nan]), np.array([0.0]),
        3600.0, np.random.default_rng(0))
    assert b.x_km[0] == pytest.approx(0.3 * 3.6, abs=1e-6)
    assert b.y_km[0] == pytest.approx(10.0, abs=1e-6)


def test_batch_damage_and_loss_in_a_storm():
    ds = calm(synthetic_map(size=12, cell_km=5.0, hours=24), wind=10.0, gusts=40.0)
    env = Environment(ds)
    n = 200
    b = BatchSim(env, Saildrone, ~env.land, None, 60).run(
        np.zeros(n), np.zeros(n), np.full(n, 10.0), np.full(n, np.nan), np.zeros(n), 3 * 3600.0,
        np.random.default_rng(0))
    assert (b.status != ALIVE).mean() > 0.9           # hazard 0.01 * 18^2 = 3.2 per hour
    assert b.hazard_seen.all()


# --- weather -----------------------------------------------------------------------
def test_fit_chain_counts_and_pooling():
    states = np.array([0, 0, 1, 2, 2, 0, 0, 0])
    ch = fit_chain(states, np.ones(8, bool), 1)
    assert ch.counts[0, 0] == 3 and ch.counts[0, 1] == 1 and ch.counts[2, 2] == 1
    assert np.allclose(ch.P.sum(axis=1), 1)
    space = WeatherSpace(2)
    ch2 = fit_chain(np.array([0, 1, 2, 0, 1, 0]), np.ones(6, bool), 1, space)
    assert np.allclose(ch2.P[3], ch2.P[2])            # unseen sector: pooled with its level
    got = block_starts(np.array([0, 0, 1, 1]), np.array([1, 1, 1, 0], bool), 1, 2)
    assert [g.tolist() for g in got] == [[0, 1], []]     # hour 2's next hour is outside the mask


def test_sectors_follow_the_wind():
    ds = calm(synthetic_map(size=8, cell_km=5.0, hours=4), wind=8.0, wind_from=90.0)
    env = Environment(ds)
    assert (regional_sectors(env, ~env.land, 4) == 1).all()           # from the east
    st = weather_states(env, ~env.land, Scenario((0, 0), ()).weather, WeatherSpace(4))
    assert (st == 1).all()                                              # calm, east


def test_chain_weather_follows_the_path():
    ds = synthetic_season(size=8, cell_km=5.0, days=20, seed=1)
    env = Environment(ds)
    water = ~env.land
    st = weather_states(env, water, Scenario((0, 0), ()).weather, WeatherSpace())
    ch = fit_chain(st, np.ones(st.size, bool), 3)
    out, path = chain_weather(ds, st, np.ones(st.size, bool), ch, 0, 5, np.random.default_rng(0))
    assert out.sizes["time"] == 5 * 3 + 1
    got = weather_states(Environment(out), water, Scenario((0, 0), ()).weather, WeatherSpace())
    assert got[::3].tolist() == path.tolist()


# --- scenario and automaton -------------------------------------------------------------
def test_scenario_resolution_and_windows(calm_env):
    sc = Scenario(base_xy_km=(-15.0, 0.0), checkpoints=(Checkpoint(10, 10, 3, 10),),
                  checkpoint_radius_km=6.0, step_hours=3)
    rs = sc.resolve(calm_env)
    assert any("base" in n for n in rs.notes)            # (-15, 0) is on the island
    assert rs.water[rs.base_cell]
    assert rs.checkpoint_cells[0].sum() >= 4
    assert sc.windows_steps() == [(1, 3)]
    d = json.loads(json.dumps(sc.to_dict()))
    assert Scenario.from_dict(d) == sc


def test_checkpoint_square_is_a_block_of_water_cells(calm_env):
    import dataclasses
    sc = Scenario(base_xy_km=(-15.0, 0.0), checkpoints=(Checkpoint(10, 10, 3, 10),),
                  checkpoint_square=3)
    rs = sc.resolve(calm_env)
    m = rs.checkpoint_cells[0]
    iy, ix, _ = calm_env.cell_of(10, 10)
    block = rs.cells[m]
    assert m.sum() == 9                                    # open water around (10, 10)
    assert (np.abs(block[:, 0] - iy) <= 1).all() and (np.abs(block[:, 1] - ix) <= 1).all()
    one = dataclasses.replace(sc, checkpoint_square=0).resolve(calm_env)
    assert one.checkpoint_cells[0].sum() == 1


def test_checkpoint_pass_radius_counts_cells_the_drone_can_pass_through(calm_env):
    e = calm_env
    ix, iy = 3 * e.x_km.size // 4, e.y_km.size // 2           # open water east of the island
    xc, yc, h = float(e.x_km[ix]), float(e.y_km[iy]), e.cell_km / 2
    for (x, y), n in (((xc, yc), 1), ((xc + h, yc), 2), ((xc + h, yc + h), 4)):   # centre, edge, corner
        sc = Scenario(base_xy_km=(-15.0, 0.0), checkpoints=(Checkpoint(x, y, 3, 10),),
                      checkpoint_pass_km=1.0)
        assert sc.resolve(e).checkpoint_cells[0].sum() == n, (x, y)


def test_mission_automaton():
    cp = [np.array([False, True, False]), np.array([False, False, True])]
    m = Mission(cp, [(1, 2), (2, 4)], horizon=6)
    assert m.next_k(1, 3)[0].tolist() == [0, 1, 0]       # visit cp1 in its window
    assert m.next_k(0, 3)[0].tolist() == [0, 0, 0]       # too early
    assert m.next_k(3, 3)[0].tolist() == [3, 3, 3]       # cp1's window closed: failed
    assert m.next_k(3, 3)[1].tolist() == [1, 1, 2]
    assert m.next_k(5, 3)[2].tolist() == [2, 2, 2]       # done stays done


# --- solver on a hand-built model ---------------------------------------------------------
def line_model(p_slip: float = 0.0, p_lost: float = 0.0, nw: int = 1) -> TransitionModel:
    """Cells 0 (base), 1, 2 on a line. Actions: 0 east, 1 west, 2 wait. East from 2
    loses the drone. Moving actions slip (stay) with p_slip and are lost with p_lost."""
    C, D, A = 3, N_DAMAGE, 3
    Ts = []
    for _ in range(nw):
        rows, cols, vals = [], [], []
        for a in range(A):
            for d in range(D):
                for c in range(C):
                    r = (a * D + d) * C + c
                    tgt = {0: c + 1, 1: max(c - 1, 0), 2: c}[a]
                    dd = 0 if tgt == 0 else d
                    outs = []
                    if a == 2:
                        outs = [(dd * C + c if c else 0, 1.0)]
                    elif tgt > 2:
                        outs = [(D * C, 1.0)]
                    else:
                        stay = (0 if c == 0 else d) * C + c
                        outs = [(dd * C + tgt, 1 - p_slip - p_lost), (stay, p_slip), (D * C, p_lost)]
                    for col, v in outs:
                        if v > 0:
                            rows.append(r)
                            cols.append(col)
                            vals.append(v)
        Ts.append(sp.coo_matrix((vals, (rows, cols)), shape=(A * D * C, D * C + 1)).tocsr())
    P = np.full((nw, nw), 1.0 / nw)
    return TransitionModel(C, 0, np.array([90.0, 270.0]), 3, P, Ts, np.ones(nw, bool))


def test_return_values_on_a_line():
    m = line_model(p_lost=0.1)
    shield, sol = solve_return(m, horizon=6)
    V = shield.V_ret[0, 0, 0]                            # t 0, w 0, d 0
    assert V[0] == 1.0                                   # dock at once
    assert V[1] == pytest.approx(0.9)                    # one risky step home
    assert V[2] == pytest.approx(0.81)
    assert shield.V_ret[5, 0, 0, 2] == 0.0               # two steps needed, one left


def test_mission_values_and_lagrangian_tradeoff():
    m = line_model(p_lost=0.1)
    cp = [np.array([False, False, True])]
    mission = Mission(cp, [(0, 10)], horizon=8)
    ret, _ = solve_return(m, mission.horizon)
    s = synthesize(m, mission, 0.5, 0, 0, ret)
    assert s.pr_mis == pytest.approx(0.9 ** 4)           # out to 2 and back: four risky steps
    assert s.pr_ret == pytest.approx(0.9 ** 4)
    s = synthesize(m, mission, 0.8, 0, 0, ret)           # 0.656 < 0.8: the mission is given up
    assert s.pr_ret >= 0.8 and s.pr_mis == pytest.approx(0.0) and not s.start
    assert forward_eval(m, s.solution, 0, 0)["home"] == pytest.approx(s.pr_ret)


def _dense_reference(m: TransitionModel, mission: Mission, mu: float):
    """Plain backward induction over explicit states, written independently of solve()."""
    C, D, A, nw = m.n_cells, N_DAMAGE, m.n_actions, m.n_w
    T = [t.toarray() for t in m.T]
    nk = mission.n_k
    Vm = np.zeros((nk, nw, D, C))
    Vr = np.zeros((nk, nw, D, C))
    for t in range(mission.horizon - 1, -1, -1):
        kk = mission.next_k(t + 1, C)
        nVm, nVr = np.zeros_like(Vm), np.zeros_like(Vr)
        for k in range(nk):
            for w in range(nw):
                for d in range(D):
                    for c in range(C):
                        best = None
                        if c == m.base:
                            best = (float(k == mission.n_cp), 1.0)
                        for a in range(A):
                            row = T[w][(a * D + d) * C + c]
                            qm = qr = 0.0
                            for col in np.flatnonzero(row[:-1]):
                                c2, d2 = col % C, col // C
                                for w2 in range(nw):
                                    pr = row[col] * m.P_W[w, w2]
                                    qm += pr * Vm[kk[k, c2], w2, d2, c2]
                                    qr += pr * Vr[kk[k, c2], w2, d2, c2]
                            if best is None or qm + mu * qr > best[0] + mu * best[1] + 1e-12:
                                best = (qm, qr)
                        nVm[k, w, d, c], nVr[k, w, d, c] = best
        Vm, Vr = nVm, nVr
    return Vm, Vr


@pytest.mark.parametrize("mu", [0.0, 0.7, 5.0])
def test_solver_matches_dense_reference(mu):
    m = line_model(p_slip=0.2, p_lost=0.05, nw=2)
    mission = Mission([np.array([False, False, True]), np.array([False, True, False])],
                      [(1, 5), (3, 8)], horizon=9)
    sol = solve(m, mission, mu)
    Vm, Vr = _dense_reference(m, mission, mu)
    J = sol.v0_mis + mu * sol.v0_ret
    assert np.allclose(J, Vm + mu * Vr, atol=1e-9)


def test_solver_matches_pymdptoolbox():
    mdp = pytest.importorskip("mdptoolbox.mdp")
    m = line_model(p_slip=0.2, p_lost=0.05)
    H = 6
    _, sol = solve_return(m, H)
    # flatten (d, c) + home + lost; actions 0..2 move/wait, 3 dock
    C, D = m.n_cells, N_DAMAGE
    S = D * C + 2
    home, lost = D * C, D * C + 1
    P = np.zeros((4, S, S))
    R = np.zeros((S, 4))
    T = m.T[0].toarray()
    for a in range(3):
        for d in range(D):
            for c in range(C):
                row = T[(a * D + d) * C + c]
                P[a, d * C + c, :D * C] = row[:-1]
                P[a, d * C + c, lost] = row[-1]
    for s_ in range(D * C):
        P[3, s_, s_ if s_ % C else home] = 1.0
        if s_ % C == 0:
            R[s_, 3] = 1.0
        else:
            R[s_, 3] = -1.0                              # dock unavailable
    for a in range(4):
        P[a, home, home] = P[a, lost, lost] = 1.0
    fh = mdp.FiniteHorizon(P, R, 1.0, H)
    fh.run()
    ours = sol.V_ret[0, 0, 0].reshape(D * C)
    assert np.allclose(fh.V[:D * C, 0], ours, atol=1e-9)


def test_almost_sure_region_on_a_line():
    assert almost_sure_region(line_model(), 5)[0, 0].all()
    AS = almost_sure_region(line_model(p_lost=0.1), 5)
    assert AS[0, :, 0].all() and not AS[0, :, 1:].any()


# --- end to end on a small synthetic season ----------------------------------------------
@pytest.fixture(scope="module")
def small():
    ds = synthetic_season(size=8, cell_km=6.0, days=24, seed=4)
    env = Environment(ds)
    sc = Scenario(base_xy_km=(-15.0, 3.0),
                  checkpoints=(Checkpoint(3.0, 9.0, 3, 24), Checkpoint(9.0, -9.0, 9, 36)),
                  checkpoint_radius_km=5.0, horizon_days=2,
                  train=("2025-06-01", "2025-06-16"), test=("2025-06-17", "2025-06-25"))
    rs = sc.resolve(env)
    st = weather_states(env, rs.water, sc.weather, WeatherSpace())
    train = period_mask(env.times, sc.train)
    ch = fit_chain(st, train, sc.step_hours)
    model = estimate(env, rs, st, train, ch, n_samples=8, seed=1, log=lambda s: None)
    mission = Mission.from_scenario(rs)
    ret, _ = solve_return(model, mission.horizon)
    return dict(ds=ds, env=env, sc=sc, rs=rs, st=st, ch=ch, model=model, mission=mission, ret=ret)


def test_estimated_rows_are_distributions(small):
    for T in small["model"].T:
        assert np.allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0)


def test_synthesis_meets_the_constraint_exactly(small, tmp_path):
    model, mission, ret = small["model"], small["mission"], small["ret"]
    plans = synthesize_all(model, mission, 0.9, 0, ret)
    for w0, s in plans.items():
        assert s.pr_ret >= 0.9 - 1e-9
        f = forward_eval(model, s.solution, w0, 0)
        assert f["home"] == pytest.approx(s.pr_ret, abs=1e-9)
        assert f["mission"] == pytest.approx(s.pr_mis, abs=1e-9)
    mc = simulate_mdp(model, plans[0].solution, 0, 0, 400, np.random.default_rng(0))
    assert abs(mc["home"] - plans[0].pr_ret) < 0.06
    tr = tradeoff(model, mission, (0.5, 0.99), 0, ret)
    assert (tr[1] <= tr[0] + 1e-9).all()                 # stricter p, no more mission
    model.save(tmp_path / "m.npz")
    again = TransitionModel.load(tmp_path / "m.npz")
    assert again.n_w == model.n_w and (again.T[0] != model.T[0]).nnz == 0


def test_near_tie_breaking_keeps_the_guarantee(small):
    from planners.planner.solve import goal_cost
    model, mission, ret, rs = small["model"], small["mission"], small["ret"], small["rs"]
    g = goal_cost(rs, mission)
    assert g.shape == (mission.n_k, rs.n_cells) and (g >= 0).all()
    assert (g[0][mission.checkpoints[0]] == 0).all() and g[mission.n_cp, rs.base] == 0
    plain = synthesize_all(model, mission, 0.9, 0, ret)
    tied = synthesize_all(model, mission, 0.9, 0, ret, tie=dict(tie_eps=1e-3, goal=g))
    changed = False
    for w0, s in tied.items():
        if s.solution is None:
            continue
        assert s.pr_ret >= 0.9 - 1e-9                          # constraint on the policy actually used
        assert s.pr_mis >= plain[w0].pr_mis - 1e-3 * mission.horizon
        f = forward_eval(model, s.solution, w0, 0)
        assert f["mission"] == pytest.approx(s.pr_mis, abs=1e-9)
        changed |= bool((s.solution.policy != plain[w0].solution.policy).any())
    assert changed


def test_controllers_run_missions(small):
    env, rs, mission, st, ret, model = (small[k] for k in ("env", "rs", "mission", "st", "ret", "model"))
    plans = synthesize_all(model, mission, 0.9, 0, ret)
    ctls = [PlannerPolicy(plans, ret.V_ret, model.headings_deg, 0.9), ReturnWaypointPolicy(),
            ReturnThresholdPolicy()]
    for c in ctls:
        r = run_mission(env, rs, mission, c, st, env.times[24 * 17], seed=0, keep_track=True)
        assert r.outcome in {"home", "lost", "timeout", "refused"}
        assert r.mission == (r.outcome == "home" and r.k_final == mission.n_cp)
        if r.outcome != "refused":
            assert r.track is not None and len(r.track) > 0


def _write_policy(small, out, p=0.9):
    """A results folder in the layout of ``run_pipeline``."""
    model, mission, ret = small["model"], small["mission"], small["ret"]
    plans = synthesize_all(model, mission, p, 0, ret)
    out.mkdir(parents=True, exist_ok=True)
    save = dict(V_ret=ret.V_ret.astype(np.float32), levels=small["st"])
    for w, s in plans.items():
        if s.solution is not None:
            save[f"policy_w{w}"] = s.solution.policy
    np.savez_compressed(out / "plan.npz", **save)
    names = [WeatherSpace().name(w) for w in range(model.n_w)]
    sc = small["sc"].to_dict() | dict(p=p)
    summary = dict(scenario=sc, chain=dict(states=names), synth_p=p, synthesis={
        names[w]: dict(start=s.start, reason=s.reason, pr_mis=s.pr_mis, pr_ret=s.pr_ret)
        for w, s in plans.items()})
    (out / "summary.json").write_text(json.dumps(summary, default=float))
    return plans


def test_stored_policy_drives_runner_and_viewer(small, tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    from simulator.viewer.app import Viewer
    from simulator.viewer.cli import main as sim_main

    env, rs, mission = small["env"], small["rs"], small["mission"]
    _write_policy(small, tmp_path / "res")
    pol = load_policy(tmp_path / "res")
    assert pol.scenario.p == 0.9 and len(pol.state_names) == small["model"].n_w
    t0 = env.times[24 * 17]
    ref = run_mission(env, rs, mission, load_policy(tmp_path / "res").controller, pol.levels, t0,
                      seed=3)
    def new_runner():
        return MissionRunner(env, rs, mission, pol.controller, pol.levels, t0, seed=3,
                             state_names=pol.state_names)
    runner = new_runner()
    v = Viewer(None, runner=runner, restart=new_runner)
    v.update(None)
    v.on_key(SimpleNamespace(key="r"))                       # restart: a fresh mission
    assert v.runner is not runner and v.runner.i == 0 and v.sim is v.runner.sim
    runner = v.runner
    assert v.sim is runner.sim and not v.key_buttons and not v.vessel_buttons  # the policy sails
    while not runner.done:
        v.update(None)
    r = runner.result
    assert (r.outcome, r.k_final, r.mission) == (ref.outcome, ref.k_final, ref.mission)
    assert r.hours == pytest.approx(ref.hours)
    assert "mission time" in v.info.get_text()
    v.on_key(SimpleNamespace(key="h"))
    v.on_key(SimpleNamespace(key="h"))
    assert v.field == "return risk"
    rr = v.return_risk()
    water = rs.index >= 0
    assert np.isnan(rr[~water]).all() and ((rr[water] >= -1e-6) & (rr[water] <= 1 + 1e-6)).all()
    v.on_key(SimpleNamespace(key="h"))
    assert v.field == "wind"

    small["ds"].to_netcdf(tmp_path / "m.nc")
    snap = tmp_path / "v.png"
    assert sim_main(["view", str(tmp_path / "m.nc"), "--policy", str(tmp_path / "res"),
                     "--start", str(t0)[:13], "--steps", "200", "--snapshot", str(snap)]) == 0
    assert snap.exists()


def test_multi_viewer_sails_policies_in_lockstep(small, tmp_path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from simulator.viewer.cli import main as sim_main
    from simulator.viewer.multi import MultiViewer

    env, rs, mission = small["env"], small["rs"], small["mission"]
    _write_policy(small, tmp_path / "a", p=0.9)
    _write_policy(small, tmp_path / "b", p=0.5)
    t0 = env.times[24 * 17]
    pols = []
    for name in ("a", "b"):
        pol = load_policy(tmp_path / name)
        pols.append((name, lambda pol=pol: MissionRunner(env, rs, mission, pol.controller,
                                                         pol.levels, t0, seed=1,
                                                         state_names=pol.state_names)))
    v = MultiViewer(pols)
    assert len(v.runners) == 2 and len(v.boats) == 2
    for _ in range(5):
        v.update(None)
    running = [r for r in v.runners if not r.done]
    assert len({r.sim.t_s for r in running}) <= 1            # same clock for every boat
    v.on_key(SimpleNamespace(key="r"))
    assert v.restarts == 1 and all(r.i == 0 for r in v.runners)
    v.on_key(SimpleNamespace(key="h"))
    assert v.field == "risk"
    plt.close(v.fig)

    small["ds"].to_netcdf(tmp_path / "m.nc")
    snap = tmp_path / "multi.png"
    assert sim_main(["view", str(tmp_path / "m.nc"), "--policy", str(tmp_path / "a"),
                     "--policy", str(tmp_path / "b"), "--start", str(t0)[:13],
                     "--steps", "100", "--snapshot", str(snap)]) == 0
    assert snap.exists()


def test_cli_synth_season(tmp_path):
    from planners.planner.cli import main
    out = tmp_path / "s.nc"
    assert main(["synth-season", str(out), "--size", "6", "--days", "3"]) == 0
    assert out.exists()


def test_concat_rejoins_split_maps():
    from simulator.utils.maps import concat_maps
    ds = synthetic_season(size=6, cell_km=5.0, days=4, seed=0)
    a, b = ds.isel(time=slice(0, 50)), ds.isel(time=slice(49, None))
    out = concat_maps([a, b])
    assert out.sizes["time"] == ds.sizes["time"]
    assert np.allclose(out.wind_speed.values, ds.wind_speed.values)
    assert (out.land_mask.values == ds.land_mask.values).all()
    with pytest.raises(ValueError):
        concat_maps([ds.isel(time=slice(0, 10)), ds.isel(time=slice(20, 30))])


def test_rectangular_map_engine_and_batch_agree():
    """A map wider than high (x 12, y 5): cell lookup, bounds and the batch copy of the
    physics use the north-south extent for y."""
    ds = calm(synthetic_map(size=12, cell_km=5.0, hours=24), wind=7.0).isel(y=slice(3, 8))
    ds = ds.assign_coords(y=ds.y - float(ds.y.mean()))
    env = Environment(ds)
    assert (env.half_extent_km, env.half_extent_y_km) == (30.0, 12.5)
    assert env.extent == [-30.0, 30.0, -12.5, 12.5]
    assert env.cell_of(-29.0, -12.0) == (0, 0, True)
    assert env.cell_of(29.0, 12.0) == (4, 11, True)
    assert env.cell_of(0.0, 20.0)[2] is False                # inside the x extent, off the map in y
    by, bx = _water_cell(env)
    x0, y0 = float(env.x_km[bx]), float(env.y_km[by])
    for heading in (0.0, 90.0, 200.0):
        sim = Simulation(env, Saildrone(heading_deg=heading), start_xy=(x0, y0), dt_s=60, seed=0)
        sim.run(40)
        b = BatchSim(env, Saildrone, ~env.land, None, 60).run(
            np.array([0.0]), np.array([x0]), np.array([y0]), np.array([heading]), np.array([0.0]),
            40 * 60, np.random.default_rng(0), speed0=0.0)
        assert (b.status[0] == ALIVE) == sim.running
        if sim.running:
            assert b.x_km[0] == pytest.approx(sim.x_km, abs=1e-6)
            assert b.y_km[0] == pytest.approx(sim.y_km, abs=1e-6)
