"""Tests of the receding-horizon planner (planners.rhplan). No network: maps
are synthetic, models hand-built or estimated on ~8 x 8 cells."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import scipy.sparse as sp

from simulator.engine import VESSELS
from simulator.engine.environment import Environment
from simulator.mapgen.synthetic import synthetic_season
from simulator.engine.batch import BatchSim
from planners.utils.forecast import (ForecastSpec, PerfectForecast, SyntheticForecast,
                                         forecast_truth, make_forecaster)
from planners.baselines.waypoint import ThresholdPolicy, WaypointPolicy
from planners.rhplan.base.abstraction import WindowModel, build_window, checkpoint_bits
from planners.rhplan.base.config import RHScenario
from planners.rhplan.base.planner import ModelStore
from planners.rhplan.base.policy import RHPolicy
from planners.rhplan.base.session import RHSession
from planners.rhplan.base.synth import (INF, SUBGOAL_SHAPING, SUBGOAL_VALUE, Progress, almost_sure_safe,
                                        forward_eval, pr_progress, solve_lagrange, solve_safety, synthesize)
from planners.rhplan.extensions.lp import solve_lp


# --- batch simulator: hazard integration and visited cells -----------------------------------
def test_batch_integrates_the_hazard_and_records_cells():
    ds = synthetic_season(size=8, cell_km=5.0, days=2, seed=0)
    ds["wind_gusts"][:] = 25.0                      # 3 m/s above the limit everywhere
    ds["wave_height"] = ds["wave_height"].where(~np.isfinite(ds["wave_height"]), 1.0)
    env = Environment(ds)
    v = VESSELS["saildrone"]
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    sim = BatchSim(env, v, water, None, dt_s=300)
    iy, ix = np.argwhere(water)[len(np.argwhere(water)) // 2]
    bits = np.zeros(water.shape, dtype=np.int64)
    bits[iy, ix] = 1
    r = sim.run(np.zeros(3), np.full(3, env.x_km[ix]), np.full(3, env.y_km[iy]),
                np.array([np.nan, 90.0, 270.0]), np.zeros(3), 3 * 3600, None,
                roll_damage=False, cell_bits=bits)
    rate = v.damage_base_per_h + v.damage_gust_coeff * 3.0 ** 2
    np.testing.assert_allclose(r.hazard_int, rate * 3, rtol=1e-9)
    np.testing.assert_allclose(r.weather_hazard_int, (rate - v.damage_base_per_h) * 3, rtol=1e-9)
    assert (r.damage == 0).all() and (r.events == 0).all()
    assert (r.bits == 1).all()                      # all start in the marked cell


# --- forecasts --------------------------------------------------------------------------------
@pytest.fixture(scope="module")
def season():
    return synthetic_season(size=8, cell_km=6.0, days=24, seed=4)


def test_perfect_forecast_is_the_truth(season):
    f = PerfectForecast(season).issue(season.time.values[30], 48)
    assert f.sizes["time"] == 49
    np.testing.assert_array_equal(f.wind_gusts.values, season.wind_gusts.values[30:79])


def test_synthetic_forecast_errors_grow_and_are_reproducible(season):
    spec = ForecastSpec(kind="synthetic", seed=3, timing_sd_h_per_day=0.0)
    fc = SyntheticForecast(season, spec)
    errs = []
    for d in range(2, 16):
        when = season.time.values[24 * d]
        f = fc.issue(when, 72)
        truth = season.wind_speed.values[24 * d:24 * d + 73]
        errs.append(np.abs(np.log(f.wind_speed.values / truth)).mean(axis=(1, 2)))
    errs = np.array(errs).mean(0)
    assert errs[-1] > 1.5 * errs[0]                     # lead 3 days vs lead 0
    a = fc.issue(season.time.values[48], 24)
    b = SyntheticForecast(season, spec).issue(season.time.values[48], 24)
    np.testing.assert_array_equal(a.wind_u.values, b.wind_u.values)
    # directions follow the vectors, NaNs stay where the truth has them
    frm = np.degrees(np.arctan2(-a.wind_u.values, -a.wind_v.values)) % 360
    np.testing.assert_allclose(a.wind_direction.values, frm, atol=1e-3)
    np.testing.assert_array_equal(np.isnan(a.wave_height.values),
                                  np.isnan(season.wave_height.values[48:73]))


def test_forecast_truth_stitches_each_days_forecast(season):
    fc = SyntheticForecast(season, ForecastSpec(seed=1))
    issues = [season.time.values[24 * d] for d in (2, 3, 4)]
    st = forecast_truth(fc, issues, 24)
    assert st.sizes["time"] == 2 * 24 + 25
    day2 = fc.issue(issues[1], 24)
    np.testing.assert_allclose(st.wind_gusts.values[24:48], day2.wind_gusts.values[:24])
    assert "land_mask" in st


def test_level_b_weather_is_the_forecast_the_planner_saw(season):
    """A shorter forecast is the first part of a longer one issued at the same
    time, for every variable: level (b) cuts each day from a 24 h forecast while
    the planner plans on the whole window, so they must agree. (Before one random
    stream per field, wind direction, waves and currents differed.)"""
    fc = SyntheticForecast(season, ForecastSpec(seed=1))     # storm timing error on
    when = season.time.values[48]
    short, full = fc.issue(when, 24), fc.issue(when, 75)
    for v in short.data_vars:
        if short[v].dims == ("time", "y", "x"):
            np.testing.assert_array_equal(short[v].values, full[v].values[:short.sizes["time"]],
                                          err_msg=v)
    issues = [season.time.values[24 * d] for d in (2, 3, 4)]
    st = forecast_truth(fc, issues, 24)
    planner_day2 = fc.issue(issues[1], 75)
    for v in ("wind_direction", "wave_height", "current_u", "current_v"):
        np.testing.assert_array_equal(st[v].values[24:48], planner_day2[v].values[:24], err_msg=v)


# --- the window model --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def small(season):
    env = Environment(season)
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0), (15.0, 0.0)),
                    window_days=1, replan_hours=12, max_days=3, n_headings=8,
                    forecast=ForecastSpec(kind="synthetic"))
    session = RHSession(env, sc, with_zero=True)
    return dict(env=env, sc=sc, rs=session.rs, store=session.store, session=session)


def test_window_rows_are_distributions_and_checkpoints_are_marked(small):
    m = small["store"].get(small["env"].times[48], small["rs"].base)
    assert m.horizon == small["sc"].window_steps
    for T in m.T + m.T0:
        np.testing.assert_allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0, atol=1e-9)
    # some transitions record a checkpoint visit (mask > 0)
    cols = np.concatenate([T.indices for T in m.T])
    masks = cols[cols != m.lost_col] // (m.n_damage * m.n_cells)
    assert (masks > 0).any()
    # the lambda_0 = 0 model never loses a drone more than the full one
    for T, Z in zip(m.T, m.T0):
        assert (np.asarray(Z[:, m.lost_col].todense()) <= np.asarray(T[:, m.lost_col].todense()) + 1e-12).all()


def test_window_model_save_load(small, tmp_path):
    m = small["store"].get(small["env"].times[48], small["rs"].base)
    m.save(tmp_path / "w.npz")
    m2 = WindowModel.load(tmp_path / "w.npz")
    assert m2.horizon == m.horizon and m2.n_cp == m.n_cp and m2.issue == m.issue
    assert (m2.T[3] != m.T[3]).nnz == 0 and (m2.T0[1] != m.T0[1]).nnz == 0


def test_checkpoint_bits(small):
    rs = small["rs"]
    b = checkpoint_bits(rs)
    for i, cp in enumerate(rs.checkpoint_cells):
        iy, ix = rs.cells[cp].T
        assert ((b[iy, ix] >> i) & 1).all()


# --- synthesis on a hand-built line ------------------------------------------------------------
def line_window(H=6, C=5, p_hit=0.3, p_slip=0.2, danger=(2,), D=2, wait_risk=False) -> tuple[WindowModel, Progress]:
    """Cells 0..C-1 on a line; actions: 0 east, 1 west, 2 wait. One checkpoint
    at cell C-1. In a danger cell a move (not a wait) takes a damage hit with
    p_hit; the last damage level is lost. Moves slip (stay) with p_slip."""
    A = 3
    n_cols = 2 * D * C + 1
    lost = n_cols - 1
    rows, cols, vals = [], [], []
    for a in range(A):
        for d in range(D):
            for c in range(C):
                r = (a * D + d) * C + c
                if a == 2:
                    outs = [(c, 1.0)]
                else:
                    tgt = min(C - 1, c + 1) if a == 0 else max(0, c - 1)
                    outs = [(tgt, 1 - p_slip), (c, p_slip)]
                for cn, p in outs:
                    hit = p_hit if ((a != 2 or wait_risk) and cn in danger) else 0.0
                    mask = 1 if cn == C - 1 else 0
                    for dd, q in ((d, 1 - hit), (d + 1, hit)):
                        if q == 0:
                            continue
                        col = lost if dd >= D else (mask * D + dd) * C + cn
                        rows.append(r)
                        cols.append(col)
                        vals.append(p * q)
    T = sp.coo_matrix((vals, (rows, cols)), shape=(A * D * C, n_cols)).tocsr()
    T.sum_duplicates()
    m = WindowModel("line", 3, C, D, 1, -1, np.array([90.0, 270.0]), [T] * H,
                    [T.multiply(0) + T] * H)
    kp = np.array([[0, 1], [1, 1]])
    term = np.zeros((2, C))
    term[0] = 0.5 * np.arange(C) / (C - 1)
    term[1] = 1.0
    return m, Progress(1, kp, term, 0)


def _dense(m: WindowModel, prog: Progress, mu: float, gamma: float):
    """Independent recursion over explicit states (k, d, c)."""
    H, C, D, A = m.horizon, m.n_cells, m.n_damage, m.n_actions
    T = [t.toarray() for t in m.T]
    J = {(k, d, c): (1.0 if k == 1 else prog.terminal[0, c]) for k in (0, 1)
         for d in range(D) for c in range(C)}
    L = {s: 0.0 for s in J}
    for t in range(H - 1, -1, -1):
        nJ, nL = dict(J), dict(L)
        for d in range(D):
            for c in range(C):
                best = None
                for a in [2, 0, 1]:
                    row = T[t][(a * D + d) * C + c]
                    q_j = q_l = 0.0
                    for col in np.flatnonzero(row):
                        p = row[col]
                        if col == m.lost_col:
                            q_l += p
                            continue
                        mask, dd, cc = col // (D * C), (col // C) % D, col % C
                        k2 = prog.kp[0, mask]
                        q_j += gamma * p * J[(k2, dd, cc)]
                        q_l += p * L[(k2, dd, cc)]
                    score = -q_l + 1e-6 * q_j if mu == INF else q_j - mu * q_l - 1e-9 * q_l
                    if best is None or score > best[0] + 1e-15:
                        best = (score, q_j, q_l)
                nJ[(0, d, c)], nL[(0, d, c)] = best[1], best[2]
        J, L = nJ, nL
    return J, L


@pytest.mark.parametrize("mu", [0.0, 0.5, 5.0, INF])
def test_lagrange_matches_dense_reference(mu):
    m, prog = line_window()
    sol = solve_lagrange(m, prog, mu, gamma=0.97)
    J, L = _dense(m, prog, mu, 0.97)
    for d in range(m.n_damage):
        for c in range(m.n_cells):
            assert sol.J[0, d, c] == pytest.approx(J[(0, d, c)], abs=1e-9)
            assert sol.L[0, d, c] == pytest.approx(L[(0, d, c)], abs=1e-9)


def test_safety_values_on_the_line():
    m, prog = line_window()
    V, pi = solve_safety(m)
    assert (V[:, :, :] <= 1 + 1e-12).all()
    assert V[0, 0, 0] == pytest.approx(1.0)                 # waiting is safe
    assert (pi[:, :, 0] == 2).all()                          # ... and preferred
    # entering the danger cell from cell 1 with damage 1 loses with p_hit
    assert V[0, 1, 2] == pytest.approx(1.0)                  # waiting in it is safe


def test_synthesis_meets_the_bound_and_lp_is_exact():
    m, prog = line_window(H=8)
    s0 = (0, 1, 0)                                           # already damaged: one hit loses it
    free = synthesize(m, prog, s0, delta=0.99, gamma=1.0)
    assert free.pr_lost > 0.25 and free.pr_mis > 0.5
    for delta in (0.2, 0.1, 0.0):
        p = synthesize(m, prog, s0, delta=delta, gamma=1.0)
        assert not p.aborted
        assert p.pr_lost <= delta + 1e-12
        fe = forward_eval(m, prog, p)
        assert fe["lost"] == pytest.approx(p.pr_lost, abs=1e-12)
        assert fe["mission"] == pytest.approx(p.pr_mis, abs=1e-12)
        lp = solve_lp(m, prog, s0, delta=delta, gamma=1.0, shield=False, p_min=0.0)
        assert lp.pr_lost <= delta + 1e-7
        assert lp.value >= p.value - 1e-7                    # LP: the randomised optimum
        assert lp.value <= free.value + 1e-7
        fl = forward_eval(m, prog, lp)
        assert fl["lost"] == pytest.approx(lp.pr_lost, abs=1e-6)
    # with delta = 0.2 the LP mixes and uses the whole budget (deterministic cannot)
    lp = solve_lp(m, prog, s0, delta=0.2, gamma=1.0, p_min=0.0)
    assert lp.pr_lost == pytest.approx(0.2, abs=1e-6)


def test_abort_when_the_bound_cannot_be_met():
    m, prog = line_window(H=4, danger=(0, 1, 2, 3, 4))
    m.T = [t.copy() for t in m.T]
    # make waiting dangerous too: every action risks a hit
    p = synthesize(m, prog, (0, 1, 2), delta=0.01)
    assert not p.aborted                                     # waiting is still safe here
    T = m.T[0].tolil()
    for c in range(m.n_cells):
        r = (2 * m.n_damage + 1) * m.n_cells + c
        T[r, :] = 0
        T[r, m.lost_col] = 0.5
        T[r, (0 * m.n_damage + 1) * m.n_cells + c] = 0.5
    m.T = [T.tocsr()] + m.T[1:]
    p = synthesize(m, prog, (0, 1, 2), delta=0.01)
    assert p.aborted and p.lowest_loss > 0.01
    assert p.action(0, 0, 1, 2) == p.pi_safe[0, 1, 2]


def test_abort_fallbacks_keep_moving_within_the_lowest_loss():
    """Every move and every wait risks a hit everywhere, so the bound cannot be met and
    pi_safe waits (tie-break). The lexicographic fallback heads east for the checkpoint
    (done: no more risk) within the lowest loss; the harbour fallback heads west for the
    base (cell 0) when the checkpoint is out of reach. Both report the loss of the policy that sails (forward_eval)."""
    m, prog = line_window(H=4, danger=(0, 1, 2, 3, 4), wait_risk=True)
    s0 = (0, 0, 2)
    safe = synthesize(m, prog, s0, delta=0.01)
    assert safe.aborted and safe.follows_safe and safe.lowest_loss > 0.01
    assert safe.action(0, 0, 0, 2) == m.wait and safe.pr_mis == 0.0
    lex = synthesize(m, prog, s0, delta=0.01, fallback="lexicographic", slack=0.0)
    assert lex.aborted and lex.fallback == "lexicographic" and not lex.follows_safe
    assert lex.action(0, 0, 0, 2) == 0 and lex.pr_mis > 0.5
    assert lex.pr_lost <= safe.lowest_loss + 1e-9
    fw = forward_eval(m, prog, lex)
    assert fw["lost"] == pytest.approx(lex.pr_lost) and fw["mission"] == pytest.approx(lex.pr_mis)
    loose = synthesize(m, prog, s0, delta=0.01, fallback="lexicographic", slack=0.2)
    assert loose.info["fallback_bound"] == pytest.approx(safe.lowest_loss + 0.2)
    assert loose.pr_lost <= loose.info["fallback_bound"] + 1e-9
    # 2 steps from cell 1: the checkpoint is out of reach, the base (cell 0) is not
    m2, prog2 = line_window(H=2, danger=(0, 1, 2, 3, 4), wait_risk=True)
    harbour = prog2.for_harbour(0, np.arange(5, dtype=float), 1)
    assert harbour.terminal[0].argmax() == 0 and (harbour.terminal[1] == 1.0).all()
    hb = synthesize(m2, prog2, (0, 0, 1), delta=0.01, fallback="harbour", slack=0.0, harbour=harbour)
    assert hb.aborted and hb.fallback == "harbour" and hb.action(0, 0, 0, 1) == 1
    assert hb.pr_lost <= hb.lowest_loss + 1e-9
    with pytest.raises(ValueError):
        synthesize(m, prog, s0, delta=0.01, fallback="harbour")          # no harbour progress
    with pytest.raises(ValueError):
        RHScenario(base_xy_km=(0.0, 0.0), checkpoints=(), abort_fallback="home").check()
    with pytest.raises(ValueError):
        RHScenario(base_xy_km=(0.0, 0.0), checkpoints=(), abort_fallback="harbour", method="lp").check()


def test_session_harbour_progress_aims_at_the_base(small):
    session = small["session"]
    rs = session.rs
    assert session.harbour_dist[rs.base] == 0.0
    s0 = (0, 0, int(np.argmax(np.where(np.isfinite(session.harbour_dist), session.harbour_dist, -1))))
    term = session.harbour(s0).terminal
    assert term[0].argmax() == rs.base and term[0, s0[2]] == 0.0
    plan = session.with_settings(abort_fallback="harbour").plan(small["env"].times[48], session.s0, 0.05)
    assert not plan.aborted                               # no abort: the fallback is not used


def test_shield_follows_the_safest_policy_outside_r_delta():
    m, prog = line_window(H=6, danger=(1, 2, 3), wait_risk=True)
    V, pi = solve_safety(m)
    sol = solve_lagrange(m, prog, 0.0, shield=(V, pi, 0.9))
    out = V[:-1] < 0.9
    assert out.any()
    np.testing.assert_array_equal(sol.policy[:, 0][out], pi[out])


def test_almost_sure_region_on_the_line():
    m, prog = line_window(H=5, p_hit=0.3, D=2)
    AS = almost_sure_safe(m)
    assert AS[0, 1, 0]                                       # wait forever: safe
    V, _ = solve_safety(m)
    assert (V[AS] >= 1 - 1e-12).all()                        # almost-sure => V_safe = 1


def test_progress_counter_and_terminal_value(small):
    prog = small["session"].prog
    assert prog.kp.shape == (3, 4)
    assert prog.kp[0, 0b01] == 1 and prog.kp[0, 0b10] == 0 and prog.kp[0, 0b11] == 2
    assert prog.kp[1, 0b10] == 2 and prog.kp[2, 0] == 2
    rs = small["rs"]
    t0 = prog.terminal[0]
    assert t0[rs.checkpoint_cells[0]].max() == pytest.approx(prog.terminal[1].min() + 0, abs=0.3)
    assert (prog.terminal[2] == 1.0).all() and (prog.terminal[:2] < 1.0).all()


# --- missions -------------------------------------------------------------------------------------
def test_controllers_and_levels_run(small):
    env, sc, session = small["env"], small["sc"], small["session"]
    when = env.times[24 * 3]
    for ctl in (RHPolicy(), WaypointPolicy(), ThresholdPolicy()):
        r = session.run_mission(ctl, when, seed=2)
        assert r.outcome in ("success", "lost", "aborted", "timeout")
        assert 0 <= r.k_final <= 2
        if ctl.name == "rh-policy":
            assert r.windows and r.windows[0].pr_lost <= sc.plan_delta + 1e-12
            # a replan at every replan_hours, but not at the very end (the mission stops first)
            assert len(r.windows) == int(np.floor(r.hours / sc.replan_hours - 1e-9)) + 1 or r.success
    a = session.run_mission_mdp(when, seed=2)
    assert a.outcome in ("success", "lost", "aborted", "timeout")



def test_windows_record_whether_they_made_progress(small):
    """Level a draws every step from the window MDP the plan was made on, so
    pr_progress_exec is the exact probability of the observed ``progressed``."""
    env, session = small["env"], small["session"]
    when = env.times[24 * 3]
    ws = [w for seed in range(60) for w in session.run_mission_mdp(when, seed=seed).windows]
    assert all(isinstance(w.progressed, bool) for w in ws)
    p = np.array([w.pr_progress_exec for w in ws])
    hit = np.array([w.progressed for w in ws], float)
    assert np.all((0.0 <= p) & (p <= 1.0))
    assert abs((hit - p).sum()) <= 4.0 * np.sqrt((p * (1 - p)).sum() + 1.0)
    r = session.run_mission(RHPolicy(), when, seed=2)
    assert r.windows and all(isinstance(w.progressed, bool) for w in r.windows)
    if r.outcome == "lost":
        assert r.windows[-1].progressed is False


def test_close_window_leaves_legs_it_cannot_judge_open(small):
    from types import SimpleNamespace
    from planners.rhplan.base.policy import close_window
    from simulator.viewer.planrecords import WindowRecord
    sc, session = small["sc"], small["session"]
    goal = np.zeros(small["rs"].n_cells, bool)
    goal[3] = True
    plan = SimpleNamespace(goal=goal)

    def ctx(c=5):
        return SimpleNamespace(session=session, sc=sc, windows=[WindowRecord(step=0, k=0, d=0, c=c)])
    x = ctx(); close_window(x, plan, 0, 3, alive=True, step=sc.replan_steps)
    assert x.windows[-1].progressed is True                          # in the progress state at the replan
    x = ctx(); close_window(x, plan, 0, 4, alive=True, step=sc.replan_steps)
    assert x.windows[-1].progressed is False
    x = ctx(); close_window(x, plan, 0, 3, alive=True, step=sc.replan_steps - 1)
    assert x.windows[-1].progressed is None                          # cut short by a timeout: not judged
    x = ctx(); close_window(x, plan, 1, 4, alive=True, step=1)
    assert x.windows[-1].progressed is True                          # passed the checkpoint early
    x = ctx(); close_window(x, plan, 0, 3, alive=False, step=1)
    assert x.windows[-1].progressed is False                         # lost
    x = ctx(c=-1); close_window(x, plan, 0, 3, alive=True, step=sc.replan_steps)
    assert x.windows[-1].progressed is None                          # planned off the MDP cells

def test_runner_records_where_the_plans_expect_the_drone(small):
    from planners.rhplan.base.runner import RHMissionRunner
    env, rs, sc, store, session = (small[k] for k in ("env", "rs", "sc", "store", "session"))
    when = env.times[24 * 3]
    off = RHMissionRunner(session, RHPolicy(), when, seed=2)
    while off.step():
        pass
    rec = off.plan_records()
    assert rec.windows and rec.states is None and rec.values is None   # states and values only when asked for
    run = RHMissionRunner(session, RHPolicy(record_plans=True), when, seed=2)
    while run.step():
        pass
    rec = run.plan_records()
    st = rec.states
    assert set(st.hours) == {w.step * sc.step_hours for w in run.ctx.windows}
    assert np.all((st.p >= 1e-3) & (st.p <= 1 + 1e-9)) and np.all(rs.index[st.iy, st.ix] >= 0)
    base = rs.cells[rs.base]
    at = (st.hours == 0) & (st.iy == base[0]) & (st.ix == base[1])
    assert at.any() and st.p[at].max() > 0.99                                        # departs there
    # the value maps: J of the plan in force at every MDP step of the executed parts; at
    # departure, in the drone's cell, it is the first plan's value
    vm = rec.values
    assert vm.values.shape == (vm.hours.size, rs.n_cells) and vm.cells.shape == (rs.n_cells, 2)
    assert vm.hours[0] == 0 and np.all(np.diff(vm.hours) > 0)
    assert abs(vm.values[0, rs.base] - run.ctx.windows[0].value) < 1e-5
    assert (vm.values[0] > 0).sum() < (vm.values[-1] > 0).sum() or vm.hours.size == 1
    # what each plan cost: the window MDP's stats and the synthesis time
    w0 = rec.windows[0]
    assert w0.synth_s >= 0 and w0.states > 0 and w0.window_steps == sc.window_steps
    assert w0.step_hours == sc.step_hours and w0.n_headings == sc.n_headings
    assert rec.summary()["replans"] == len(rec.windows)
    # the cell marginals of the forward pass: alive or done mass, which is 1 - Pr(lost so far)
    plan = run.controller.plan
    ev = forward_eval(store.get(plan.issue, plan.s0[2]), session.prog, plan, cells=True)
    assert ev["cells"].shape[1] == rs.n_cells
    assert abs(ev["cells"][-1].sum() - (1 - ev["lost"])) < 1e-6


def test_mission_tasks_split_level_a_by_run_and_b_c_by_controller():
    from planners.rhplan.pipeline import mission_tasks
    t = mission_tasks("ac", [0, 24], ["waypoint", "rh-policy"], mdp_runs=3)
    assert t[:3] == [("a", 0, 0, 0), ("a", 0, 0, 1), ("a", 0, 0, 2)]
    assert len(t) == 2 * 3 + 2 * 2
    assert t[-1] == ("c", 1, 24, "rh-policy")


def test_spawned_workers_give_the_serial_missions(small, monkeypatch):
    """Windows has no fork: the pool falls back to spawn and passes the shared
    state to each worker; the missions must equal the serial ones."""
    from planners.rhplan import pipeline as P
    from simulator.utils import parallel
    env = small["env"]
    saved = dict(parallel.shared)
    parallel.shared.clear()
    parallel.shared.update(session=small["session"], env_b=None, controllers=["waypoint", "rh-policy"],
                           mdp_runs=2, track_run=-1)
    tasks = P.mission_tasks("ac", [24 * 3], ["waypoint", "rh-policy"], mdp_runs=2)

    def rows(workers):
        out = [r for x in parallel.pmap(P._missions, tasks, workers) for r in x]
        for r in out:
            r.pop("_windows")
        return sorted(out, key=lambda r: (r["level"], r["rep"], r["controller"]))

    try:
        serial = rows(1)
        monkeypatch.setattr(parallel.mp, "get_all_start_methods", lambda: ["spawn"])
        assert rows(2) == serial
    finally:
        parallel.shared.clear()
        parallel.shared.update(saved)


def test_carry_budget_shrinks_the_window_bound(small):
    sc = small["sc"].replace(budget="carry", delta=0.05)
    ctl = RHPolicy()
    ctl.spent = 0.04
    assert ctl.window_delta(sc) == pytest.approx(0.01)


def test_scenario_round_trip(tmp_path):
    import json
    sc = RHScenario(base_xy_km=(1.0, 2.0), checkpoints=((3.0, 4.0),), delta=0.1,
                    forecast=ForecastSpec(kind="perfect"))
    p = tmp_path / "s.json"
    p.write_text(json.dumps(sc.to_dict()))
    assert RHScenario.load(p) == sc
    with pytest.raises(ValueError):
        RHScenario.from_dict(dict(sc.to_dict(), bogus=1))


def test_cli_plan(season, tmp_path, capsys):
    import json
    from planners.rhplan.cli import main
    season.to_netcdf(tmp_path / "m.nc", engine="h5netcdf")
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0),), window_days=1,
                    replan_hours=12)
    (tmp_path / "s.json").write_text(json.dumps(sc.to_dict()))
    assert main(["plan", str(tmp_path / "m.nc"), "--scenario", str(tmp_path / "s.json"),
                 "--issue", str(season.time.values[48])[:16]]) == 0
    out = capsys.readouterr().out
    assert "V_safe(s0)" in out and "forward check" in out


# --- GPU rollouts and the edge geofence ---------------------------------------------------
def _batch_inputs(env, water, n=400, seed=0):
    rng = np.random.default_rng(seed)
    cells = np.argwhere(water)[rng.integers(0, int(water.sum()), n)]
    x = env.x_km[cells[:, 1]] + rng.uniform(-0.5, 0.5, n) * env.cell_km
    y = env.y_km[cells[:, 0]] + rng.uniform(-0.5, 0.5, n) * env.cell_km
    hd = np.where(rng.random(n) < 0.2, np.nan, rng.uniform(0, 360, n))
    return rng.uniform(0, 3600 * 20, n), x, y, hd, rng.choice([0.0, 0.25, 0.5], n)


def _torch_or_skip():
    """PyTorch, or skip: also when it is installed but cannot load (e.g. Windows
    blocks one of its DLLs), which ``importorskip`` does not catch."""
    from simulator.utils.device import available
    if not available():
        pytest.skip("PyTorch is not installed or cannot be loaded")
    import torch
    return torch


def _skip_without(torch, device: str) -> None:
    """Skip unless the PyTorch backend for ``device`` is present on this machine."""
    from simulator.utils.device import _mps_available, _xpu_available
    present = {"cpu": lambda: True, "cuda": torch.cuda.is_available,
               "xpu": lambda: _xpu_available(torch), "mps": lambda: _mps_available(torch)}[device]()
    if not present:
        pytest.skip(f"no {device} device")


@pytest.mark.parametrize("device", ["cpu", "cuda", "xpu", "mps"])
def test_torch_batch_matches_numpy(season, device):
    torch = _torch_or_skip()
    _skip_without(torch, device)
    from simulator.engine.batch_torch import TorchBatchSim
    env = Environment(season)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    v = VESSELS["saildrone"]
    iy, ix = np.argwhere(water)[5]
    bits = np.arange(water.size, dtype=np.int64).reshape(water.shape) % 4
    t, x, y, hd, d = _batch_inputs(env, water)
    exempt = np.zeros(water.shape, bool)
    exempt[iy, ix] = True
    kw = dict(roll_damage=False, cell_bits=bits, edge_margin_km=1.0, land_margin_km=1.0, margin_exempt=exempt)
    a = BatchSim(env, v, water, (iy, ix), 300).run(t, x, y, hd, d, 3 * 3600, None, **kw)
    b = TorchBatchSim(env, v, water, (iy, ix), 300, device=device).run(t, x, y, hd, d, 3 * 3600, **kw)
    same = (a.status == b.status) & (a.iy == b.iy) & (a.ix == b.ix)
    if device == "cpu":                                     # float64: the same numbers
        assert same.all()
        np.testing.assert_allclose(b.x_km, a.x_km, atol=1e-9)
        np.testing.assert_allclose(b.hazard_int, a.hazard_int, rtol=1e-9, atol=1e-15)
        np.testing.assert_array_equal(b.bits, a.bits)
    else:                                                   # GPU (float32 on MPS and Arc iGPUs)
        assert same.mean() > 0.97
        np.testing.assert_allclose(b.x_km[same], a.x_km[same], atol=0.05)
        np.testing.assert_allclose(b.hazard_int[same], a.hazard_int[same], rtol=1e-3, atol=1e-8)


def test_device_selection_and_precision():
    torch = _torch_or_skip()
    from simulator.utils.device import resolve_device, supports_float64
    assert resolve_device("cpu") == "cpu"                   # explicit values pass through
    assert resolve_device("auto") in {"cuda", "xpu", "mps", "cpu"}
    assert supports_float64("cpu")
    assert not supports_float64("mps")                      # Metal has no float64; no GPU needed
    from simulator.engine.batch_torch import TorchBatchSim
    env = Environment(synthetic_season(size=6, cell_km=5.0, days=1, seed=0))
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    sim = TorchBatchSim(env, VESSELS["saildrone"], water, device="cpu")
    assert sim.dtype == torch.float64
    dev = resolve_device("auto")
    if dev != "cpu":                                        # this machine's GPU, if any
        gpu = TorchBatchSim(env, VESSELS["saildrone"], water, device=dev)
        assert gpu.dtype == (torch.float64 if supports_float64(dev) else torch.float32)


def test_edge_margin_counts_paths_near_the_edge_as_lost(season):
    env = Environment(season)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    sim = BatchSim(env, VESSELS["saildrone"], water, None, 300)
    h = env.half_extent_km
    x, y = np.array([h - 0.5]), np.array([0.0])             # 0.5 km inside the eastern edge
    for margin, lost in ((0.0, False), (1.0, True)):
        r = sim.run(np.zeros(1), x, y, np.array([0.0]), np.zeros(1), 600, None,
                    roll_damage=False, edge_margin_km=margin)
        assert bool(r.lost[0]) is lost


def test_land_margin_counts_paths_near_the_coast_as_grounded(season):
    from simulator.engine.batch import GROUNDED
    env = Environment(season)
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    # a water cell with land to its west and water to its north
    iy, ix = next((int(a), int(b)) for a, b in np.argwhere(water)
                  if b > 0 and not water[a, b - 1] and a + 1 < water.shape[0] and water[a + 1, b])
    c, h = env.cell_km, env.half_extent_km
    x = np.array([-h + ix * c + 0.5])                       # 0.5 km off the coast to the west
    y = np.array([-h + (iy + 0.5) * c])
    sim = BatchSim(env, VESSELS["saildrone"], water, None, 300)
    exempt = np.zeros(water.shape, bool)
    exempt[iy, ix] = True
    for margin, ex, lost in ((0.0, None, False), (1.0, None, True), (1.0, exempt, False)):
        r = sim.run(np.zeros(1), x, y, np.array([90.0]), np.zeros(1), 300, None,
                    roll_damage=False, land_margin_km=margin, margin_exempt=ex)
        assert bool(r.status[0] == GROUNDED) is lost, (margin, ex is not None)


def test_land_margin_keeps_the_planner_off_the_coast(small):
    env, rs, sc = small["env"], small["rs"], small["sc"]
    off = RHScenario(**{**sc.__dict__, "land_margin_km": 0.0})
    m_on = small["store"].get(env.times[48], rs.base)
    m_off = ModelStore(small["store"].fc, rs, off).get(env.times[48], rs.base)
    assert m_on.meta["land_margin_km"] == pytest.approx(env.cell_km / (2 * sc.samples_side))
    lost_on = sum(T[:, m_on.lost_col].sum() for T in m_on.T)
    lost_off = sum(T[:, m_off.lost_col].sum() for T in m_off.T)
    assert lost_on > lost_off                               # coastal moves now carry a risk


def test_viewer_sails_a_receding_horizon_mission(small):
    import matplotlib
    matplotlib.use("Agg")
    from planners.rhplan.base.runner import RHMissionRunner
    from simulator.viewer.app import RETURN_RISK, Viewer
    env, session = small["env"], small["session"]
    r = RHMissionRunner(session, RHPolicy(), env.times[72], seed=1)
    for _ in range(400):
        r.step()
    v = Viewer(r.sim, runner=r, restart=lambda: RHMissionRunner(session, RHPolicy(), env.times[72], seed=1))
    assert RETURN_RISK in v.fields
    v.field = RETURN_RISK
    v.update(0, advance=False)
    m = r.risk_map()
    assert m.shape == env.land.shape and np.nanmax(m) <= 1.0
    assert any("window plan" in line for line in r.info_lines())


def test_multi_viewer_sails_the_planner_and_baselines_side_by_side(small):
    import matplotlib
    matplotlib.use("Agg")
    from planners.rhplan.base.runner import RHMissionRunner
    from simulator.viewer.multi import MultiViewer
    env, session = small["env"], small["session"]

    def factory(make):
        return lambda: RHMissionRunner(session, make(), env.times[72], seed=1)
    v = MultiViewer([("rh-policy", factory(RHPolicy)),
                     ("waypoint", factory(WaypointPolicy)),
                     ("threshold", factory(ThresholdPolicy))])
    for _ in range(3):
        v.update(None)
    blocks = v._blocks()
    assert len(blocks) == 3 and all("forecast" in b for b in blocks)


# --- reachable states only ----------------------------------------------------------------
def test_reachable_model_gives_the_plan_of_the_model_over_all_cells(small, season, monkeypatch):
    from planners.rhplan.base import abstraction
    from planners.rhplan.base.abstraction import reachable_cells
    env, rs = small["env"], small["rs"]
    sc = small["sc"].replace(step_hours=1, window_days=0.5, replan_hours=6)
    fc = make_forecaster(season, sc.forecast).issue(env.times[48], (sc.window_steps + 1))
    part = build_window(fc, rs, sc, with_zero=False, origin=rs.base)
    # the model over all cells: every cell counted as reachable
    monkeypatch.setattr(abstraction, "reachable_cells",
                        lambda *a: (np.ones_like(reachable_cells(*a)[0]), reachable_cells(*a)[1]))
    full = build_window(fc, rs, sc, with_zero=False, origin=rs.base)
    monkeypatch.undo()
    assert part.meta["rollouts"] < full.meta["rollouts"]
    for T in part.T:
        np.testing.assert_allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0, atol=1e-9)
    prog = Progress.build(rs, sc, env.cell_km)
    s0 = (prog.start_k, 0, rs.base)
    a = synthesize(full, prog, s0, 0.03, sc.time_discount)
    b = synthesize(part, prog, s0, 0.03, sc.time_discount)
    assert (a.mu, a.pr_mis, a.pr_lost) == pytest.approx((b.mu, b.pr_mis, b.pr_lost), abs=1e-12)
    cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
    reach, _ = reachable_cells(fc, sc, VESSELS[sc.vessel], rs.base, part.horizon, cx, cy, env.cell_km)
    for t in range(part.horizon):
        r = reach[t]
        np.testing.assert_allclose(b.V_safe[t][:, r], a.V_safe[t][:, r], atol=1e-12)
        np.testing.assert_array_equal(b.policy[t][..., r], a.policy[t][..., r])
    # every transition from a reachable state stays among the reachable states
    for t in range(part.horizon - 1):
        rows = [(ai * part.n_damage + d) * part.n_cells + c for ai in range(part.n_actions)
                for d in range(part.n_damage) for c in np.flatnonzero(reach[t])]
        cols = part.T[t][rows].indices
        cells = cols[cols != part.lost_col] % part.n_cells
        assert reach[t + 1][cells].all()


# --- longer steps after the executed part -------------------------------------------------------
def test_step_schedule_and_its_checks():
    sc = RHScenario(base_xy_km=(0.0, 0.0), checkpoints=((5.0, 5.0),), step_hours=3, window_days=3,
                    replan_hours=24)
    assert sc.step_schedule == (3,) * 24 and sc.window_steps == 24
    s2 = sc.replace(late_step_hours=(6, 12))
    s2.check()
    assert s2.step_schedule == (3,) * 8 + (6,) * 4 + (12,) * 2 and s2.window_steps == 14
    np.testing.assert_array_equal(s2.step_starts_hours[[0, 8, 12, 14]], [0, 24, 48, 72])
    assert s2.replan_steps == 8 and s2.coarse_after_steps == 8
    assert sc.replace(late_step_hours=(24,)).step_schedule == (3,) * 8 + (24, 24)
    for bad in ((5,), (9,), (18,), (0,)):
        with pytest.raises(ValueError, match="late_step_hours"):
            sc.replace(late_step_hours=bad).check()
    with pytest.raises(ValueError, match="whole late steps"):
        sc.replace(window_days=1.5, late_step_hours=(24,)).check()
    assert RHScenario.from_dict(dict(base_xy_km=[0, 0], checkpoints=[[5, 5]],
                                     late_step_hours=[6, 12])).late_step_hours == (6, 12)


def _stay(m, T) -> float:
    """Mean probability that sailing north (action 0, undamaged) ends in the start cell."""
    cols = np.arange(T.shape[1] - 1)
    p = []
    for c in range(m.n_cells):
        r = T[m.row(0, 0, c)].toarray()[0, :-1]
        p.append(r[cols % m.n_cells == c].sum())
    return float(np.mean(p))


def test_late_steps_keep_the_executed_part_and_cover_the_window(small, season):
    env, rs = small["env"], small["rs"]                           # 1 day, replan after 12 h
    sc = small["sc"].replace(step_hours=3)                        # 3 h steps, late steps 3 or 6 h
    fc = make_forecaster(season, sc.forecast).issue(env.times[48], sc.window_hours + sc.step_hours)
    base = build_window(fc, rs, sc, with_zero=True, origin=rs.base)
    same = build_window(fc, rs, sc.replace(late_step_hours=(3,)), with_zero=True, origin=rs.base)
    for A, B in zip(base.T + base.T0, same.T + same.T0):          # 3 h late steps: the same model
        assert abs(A - B).max() == 0
    for dt in (None, 600.0):
        late = build_window(fc, rs, sc.replace(late_step_hours=(6,), late_est_dt_s=dt), with_zero=True,
                            origin=rs.base)
        assert late.horizon == 6 and late.meta["step_hours_list"] == [3, 3, 3, 3, 6, 6]
        assert late.meta["late_est_dt_s"] == dt
        for t in range(sc.replan_steps):                           # the executed part is unchanged
            assert abs(late.T[t] - base.T[t]).max() == 0
        for T in late.T + late.T0:
            np.testing.assert_allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0, atol=1e-9)
        # a 6 h step under way sails further than a 3 h one: fewer runs end in their own cell
        assert _stay(late, late.T[4]) <= _stay(base, base.T[4]) + 1e-9
    prog = Progress.build(rs, sc, env.cell_km)
    plan = synthesize(late, prog, (prog.start_k, 0, rs.base), 0.05, sc.time_discount,
                      exec_steps=sc.replan_steps)
    assert plan.policy.shape[0] == 6 and plan.pr_lost <= 0.05 + 1e-9


def test_step_discounts_scale_with_the_step_length():
    from planners.rhplan.base.synth import step_discounts
    m, prog = line_window(H=6)
    np.testing.assert_allclose(step_discounts(m, 0.9), 0.9)
    m.meta["step_hours_list"] = [m.step_hours] * 3 + [2 * m.step_hours] * 3
    np.testing.assert_allclose(step_discounts(m, 0.9), [0.9] * 3 + [0.81] * 3)
    # the deterministic optimum without a bound equals the LP's, with the scaled discount
    s0 = (0, 0, 0)
    free = synthesize(m, prog, s0, delta=0.99, gamma=0.9)
    lp = solve_lp(m, prog, s0, delta=0.99, gamma=0.9, shield=False, p_min=0.0)
    assert lp.value == pytest.approx(free.value, abs=1e-7)
    m.meta.pop("step_hours_list")
    assert synthesize(m, prog, s0, delta=0.99, gamma=0.9).value > free.value


# --- coarse states after the executed part --------------------------------------------------------
@pytest.fixture(scope="module")
def wide():
    """16 x 16 cells of 5 km: large enough for coarse groups around the base."""
    ds = synthetic_season(size=16, cell_km=5.0, days=6, seed=4)
    env = Environment(ds)
    sc = RHScenario(base_xy_km=(-20.0, -5.0), checkpoints=((5.0, 10.0), (20.0, -15.0)),
                    window_days=1, replan_hours=6, n_headings=4, samples_side=2,
                    forecast=ForecastSpec(kind="synthetic"))
    rs = sc.resolve(env)
    fc = make_forecaster(ds, sc.forecast).issue(env.times[60], (sc.window_steps + 1) * sc.step_hours)
    return dict(env=env, sc=sc, rs=rs, fc=fc)


def test_coarse_groups_are_connected_ring_sectors_that_grow(wide):
    from scipy import ndimage
    from planners.rhplan.extensions.coarse import coarse_groups
    env, rs, sc = wide["env"], wide["rs"], wide["sc"].replace(coarsen=True)
    C = rs.n_cells
    cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
    lab = coarse_groups(rs, sc, rs.base, cx, cy, env.cell_km)
    fine = lab < C
    np.testing.assert_array_equal(lab[fine], np.flatnonzero(fine))      # fine cells: their own index
    assert fine[rs.base] and all(fine[m].all() for m in rs.checkpoint_cells)
    # every cell next to land, a non-MDP cell or the map edge stays fine
    pad = np.pad(rs.water, 1)
    near = ndimage.binary_dilation(~pad, structure=np.ones((3, 3), bool))[1:-1, 1:-1]
    assert fine[near[rs.cells[:, 0], rs.cells[:, 1]]].all()
    groups = np.unique(lab[~fine])
    assert groups.size > 5
    r = np.hypot(cx - cx[rs.base], cy - cy[rs.base])
    size, dist = [], []
    for g in groups:
        cells = np.flatnonzero(lab == g)
        img = np.zeros(rs.water.shape, bool)
        img[rs.cells[cells, 0], rs.cells[cells, 1]] = True
        assert ndimage.label(img, structure=np.ones((3, 3), bool))[1] == 1   # one connected piece
        size.append(cells.size)
        dist.append(r[cells].mean())
    size, dist = np.array(size), np.array(dist)
    assert size[dist > np.median(dist)].mean() > size[dist <= np.median(dist)].mean()


def test_coarse_window_shares_rows_after_the_switch_and_is_fine_before(wide):
    from planners.rhplan.extensions.coarse import coarse_groups
    env, rs, fc = wide["env"], wide["rs"], wide["fc"]
    sc = wide["sc"]
    fine = build_window(fc, rs, sc, with_zero=True, origin=rs.base)
    # switched on but after the window: the reachable-only model, entry for entry
    late = build_window(fc, rs, sc.replace(coarsen=True, coarse_after_hours=24), with_zero=True,
                        origin=rs.base)
    assert late.meta["coarse_after_steps"] is None
    for A, B in zip(fine.T + fine.T0, late.T + late.T0):
        assert abs(A - B).max() == 0
    sc_c = sc.replace(coarsen=True)
    m = build_window(fc, rs, sc_c, with_zero=True, origin=rs.base)
    t_c = sc_c.coarse_after_steps
    assert m.meta["coarse_after_steps"] == t_c == sc.replan_steps
    assert m.meta["rollouts"] < fine.meta["rollouts"]
    assert m.meta["groups"][t_c] < m.meta["groups"][t_c - 1] or t_c == 0
    for t in range(t_c):                              # the executed part is the fine model
        assert abs(m.T[t] - fine.T[t]).max() == 0
    cx, cy = env.x_km[rs.cells[:, 1]], env.y_km[rs.cells[:, 0]]
    lab = coarse_groups(rs, sc_c, rs.base, cx, cy, env.cell_km)
    big = [g for g in np.unique(lab) if (lab == g).sum() > 1]
    for t in range(t_c, m.horizon):
        for T in (m.T[t], m.T0[t]):
            np.testing.assert_allclose(np.asarray(T.sum(axis=1)).ravel(), 1.0, atol=1e-9)
            for g in big:                             # one row for the whole group
                cells = np.flatnonzero(lab == g)
                rows = T[[m.row(1, 0, c) for c in cells]].toarray()
                if rows[0, m.lost_col] < 1:          # reached at this step
                    np.testing.assert_array_equal(rows, np.broadcast_to(rows[0], rows.shape))
    # so the values are constant within a group, and the plan is a valid plan
    prog = Progress.build(rs, sc_c, env.cell_km)
    plan = synthesize(m, prog, (prog.start_k, 0, rs.base), 0.03, sc_c.time_discount,
                      exec_steps=sc_c.replan_steps)
    assert plan.pr_lost <= 0.03 + 1e-9
    for g in big:
        cells = np.flatnonzero(lab == g)
        V = plan.V_safe[t_c][:, cells]
        np.testing.assert_allclose(V, np.broadcast_to(V[:, :1], V.shape), atol=1e-12)


def test_coarse_settings_are_checked_and_key_the_store(wide, season):
    with pytest.raises(ValueError, match="coarse_after_hours"):
        wide["sc"].replace(step_hours=3, coarsen=True, coarse_after_hours=4).check()   # not a multiple of Δ
    with pytest.raises(ValueError, match="coarse_growth"):
        wide["sc"].replace(coarsen=True, coarse_growth=0.0).check()
    env = Environment(season)
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0),), window_days=1,
                    replan_hours=12, forecast=ForecastSpec(kind="synthetic"))
    rs = sc.resolve(env)
    plain = ModelStore(make_forecaster(season, sc.forecast), rs, sc)
    coarse = ModelStore(make_forecaster(season, sc.forecast), rs, sc.replace(coarsen=True))
    assert coarse.settings() != plain.settings()
    m = coarse.get(env.times[48], rs.base)
    assert m.meta["origin"] == rs.base and coarse.get(env.times[48], rs.base) is m


def test_store_keys_reachable_models_by_cell(small, season):
    env, rs = small["env"], small["rs"]
    sc = small["sc"]
    store = ModelStore(make_forecaster(season, sc.forecast), rs, sc)
    m1 = store.get(env.times[48], rs.base)
    assert m1.meta["origin"] == rs.base and store.get(env.times[48], rs.base) is m1
    m2 = store.get(env.times[48], (rs.base + 5) % rs.n_cells)
    assert m2 is not m1 and m2.meta["origin"] != rs.base



def test_store_adopts_the_cache_folder_of_its_legacy_key(small, season, tmp_path):
    """Models cached under the key from before 2026-12-05 move to the new key's folder."""
    from simulator.utils.jsonio import stable_hash
    rs, sc = small["rs"], small["sc"]
    fc = make_forecaster(season, sc.forecast)
    legacy = ModelStore(fc, rs, sc)._legacy_settings()
    old = tmp_path / f"{fc.kind}_{stable_hash(legacy, 10, 'sha1', default=str)}"
    old.mkdir()
    (old / "20251003T00_c5.npz").write_bytes(b"model")
    store = ModelStore(fc, rs, sc, cache_dir=tmp_path)
    assert store.dir != old and not old.exists()
    assert (store.dir / "20251003T00_c5.npz").read_bytes() == b"model"
    old.mkdir()                                  # the new folder exists: an old one is left alone
    assert ModelStore(fc, rs, sc, cache_dir=tmp_path).dir == store.dir and old.exists()


def test_store_keeps_its_model_when_another_process_saved_it(small, season, tmp_path, monkeypatch):
    # Windows: os.replace onto a model file another worker has open raises PermissionError
    env, rs, sc = small["env"], small["rs"], small["sc"]
    store = ModelStore(make_forecaster(season, sc.forecast), rs, sc, cache_dir=tmp_path)

    def busy(self, target):
        Path(target).write_bytes(b"saved by another worker")
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(Path, "replace", busy)
    m = store.get(env.times[48], rs.base)
    assert m.T and not list(store.dir.glob("*.tmp.npz"))
    assert store.get(env.times[48], rs.base) is m

# --- the naive tacking sailor -------------------------------------------------------------
def _naive_runner(ds, base, cps, **kw):
    from planners.baselines.course import NaivePolicy
    from planners.rhplan.base.runner import RHMissionRunner
    env = Environment(ds)
    sc = RHScenario(base_xy_km=base, checkpoints=cps, window_days=1, max_days=2, n_headings=8,
                    forecast=ForecastSpec(kind="perfect"))
    ctl = NaivePolicy(**kw)
    r = RHMissionRunner(RHSession(env, sc), ctl, env.times[0], seed=0, keep_track=True)
    return r, ctl


def test_naive_tacks_upwind_on_a_timer():
    from simulator.mapgen.synthetic import synthetic_map
    ds = synthetic_map(size=30, hours=48, wind_from_deg=0.0)
    r, ctl = _naive_runner(ds, (2.5, -42.5), ((2.5, 42.5),), tack_hours=2.0)
    sides, switches = [], []
    for _ in range(10 * 60):                   # 10 h at 60 s
        r.step()
        if ctl.side and (not sides or sides[-1] != ctl.side):
            switches.append(r.hours)
        sides.append(ctl.side)
    assert set(sides) >= {1, -1}               # both tacks
    gaps = np.diff(switches)
    assert len(gaps) >= 3 and gaps.min() >= 2.0 - 0.2 and gaps.max() <= 2.0 + 0.2
    assert r.sim.y_km > -42.5 + 5.0            # progress made upwind


def test_naive_sails_around_an_island():
    from simulator.mapgen.synthetic import synthetic_map
    ds = synthetic_map(size=30, hours=72, wind_from_deg=0.0)
    env = Environment(ds)
    # island: x in (-47.5, -27.5), |y| < 10; the straight line from the base to the
    # checkpoint runs through it
    r, ctl = _naive_runner(ds, (-12.5, 2.5), ((-62.5, 2.5),))
    while r.step():
        pass
    assert r.result.outcome == "success", r.result.lost_reason
    xs = np.array([p[1] for p in r.track]), np.array([p[2] for p in r.track])
    assert not ((np.abs(xs[0] + 37.5) < 10) & (np.abs(xs[1]) < 10)).any()


# --- published comparison policies: isochrone routing, Jaulin-Le Bars line following ----
def _ctl_runner(ds, base, cps, ctl):
    from planners.rhplan.base.runner import RHMissionRunner
    env = Environment(ds)
    sc = RHScenario(base_xy_km=base, checkpoints=cps, window_days=1, max_days=2, n_headings=8,
                    forecast=ForecastSpec(kind="perfect"))
    return RHMissionRunner(RHSession(env, sc), ctl, env.times[0], seed=0, keep_track=True)


def test_line_following_law_matches_the_paper():
    from planners.baselines.routing import line_following_heading as lf
    a, b = (0.0, 0.0), (0.0, 100.0)                  # line to the north
    # wind from the north: close-hauled, q decides the tack
    h, q = lf((0.0, 10.0), a, b, 0.0, r=5.0, zeta_deg=50.0, q=1)
    assert q == 1 and abs(h - 50.0) < 1e-6           # q=+1: starboard of the wind, back to the line
    h, q = lf((6.0, 10.0), a, b, 0.0, r=5.0, zeta_deg=50.0, q=1)
    assert q == -1 and abs(h - 310.0) < 1e-6         # right of the corridor: tack
    h, q = lf((3.0, 10.0), a, b, 0.0, r=5.0, zeta_deg=50.0, q=-1)
    assert q == -1 and abs(h - 310.0) < 1e-6         # inside the corridor: keep the tack (hysteresis)
    # wind from the east: follow the line, turning towards it when off it
    h, _ = lf((0.0, 10.0), a, b, 90.0, r=5.0, zeta_deg=50.0, q=1)
    assert abs(h) < 1e-6
    h, _ = lf((-5.0, 10.0), a, b, 90.0, r=5.0, zeta_deg=50.0, q=1)
    assert 0.0 < h < 45.0 + 1e-6


def test_isochrone_route_stays_on_water_and_is_fastest_on_the_forecast():
    from simulator.engine import VESSELS
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.routing import Grid, isochrone_route, speed_table
    ds = synthetic_map(size=30, hours=48, wind_from_deg=0.0)
    env = Environment(ds)
    sc = RHScenario(base_xy_km=(-37.5, -42.5), checkpoints=((-37.5, 42.5),), forecast=ForecastSpec(kind="perfect"))
    rs = sc.resolve(env)
    g = Grid(rs, env.cell_km)
    table = speed_table(env, VESSELS["saildrone"], g)
    assert (table[0, [0, 4]] > 0).all() and (table[0, 2] == 0).all()   # E/W sailable, dead upwind (N) not
    cells, times = isochrone_route(g, table, 3600.0, rs.base, 0.0, rs.checkpoint_cells[0])
    assert cells and cells[0] == rs.base and rs.checkpoint_cells[0][cells[-1]]
    assert np.all(np.diff(times) > 0)
    iy, ix = rs.cells[cells].T
    assert rs.water[iy, ix].all()
    xs = env.x_km[ix]
    assert xs.min() < -37.5 - 5 or xs.max() > -37.5 + 5   # it has to leave the straight line (island, upwind)


def test_isochrone_and_line_following_sail_around_an_island_upwind():
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.routing import IsochronePolicy, LineFollowingPolicy
    ds = synthetic_map(size=30, hours=72, wind_from_deg=0.0)
    for ctl in (IsochronePolicy(), LineFollowingPolicy()):
        # island at x in (-47.5, -27.5), |y| < 10, straight across it and against the wind
        r = _ctl_runner(ds, (-37.5, -42.5), ((-37.5, 42.5),), ctl)
        while r.step():
            pass
        assert r.result.outcome == "success", (ctl.name, r.result.lost_reason, r.hours)
        env = r.sim.env
        assert not any(env.land[env.cell_of(p[1], p[2])[:2]] for p in r.track), ctl.name


# --- third-party router: GWeatherRouting's weatherrouting library (optional extra) ------
def test_polar_file_is_the_vessel_polar_in_knots():
    import io
    import math
    wr = pytest.importorskip("weatherrouting")
    from planners.baselines.external import MPS_TO_KN, polar_text
    v = VESSELS["saildrone"](heading_deg=0.0)
    polar = wr.Polar("", f=io.StringIO(polar_text(VESSELS["saildrone"])))
    for tws in (3.0, 7.0, 12.0):                     # m/s
        for twa in (30.0, 44.0, 50.0, 90.0, 135.0, 180.0):
            want = v.polar_speed(twa, tws) * MPS_TO_KN
            assert polar.get_speed(tws * MPS_TO_KN, math.radians(twa)) == pytest.approx(want, abs=0.01)


def test_forecast_wind_is_where_it_comes_from_in_mps():
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.external import ForecastWind, MapGeo
    env = Environment(synthetic_map(size=30, hours=24, wind_from_deg=0.0))
    geo = MapGeo(env)
    lat, lon = geo.latlon(12.5, -7.5)
    assert geo.xy(lat, lon) == pytest.approx((12.5, -7.5), abs=1e-6)
    w = ForecastWind(env, geo)
    t = env.times[5].astype("datetime64[us]").item()
    s = env.sample(5 * 3600.0, 12.5, -7.5)
    assert w.get_wind_at(t, lat, lon) == pytest.approx((s.wind_from_deg, s.wind_speed))
    assert w.get_wind_at(t, *geo.latlon(0.0, 80.0)) is None          # off the map


def test_missing_weatherrouting_gives_the_install_hint(monkeypatch):
    import sys
    from planners.baselines import external
    from planners.rhplan.pipeline import DEFAULT_CONTROLLERS, check_controllers
    monkeypatch.setitem(sys.modules, "weatherrouting", None)          # import fails
    assert not external.available()
    with pytest.raises(ImportError, match=r"\[routing\]"):
        check_controllers(["rh-policy", "gweatherrouting"])
    check_controllers(DEFAULT_CONTROLLERS)                             # the default needs no extra
    with pytest.raises(ValueError, match="unknown"):
        check_controllers(["rh-policy", "bogus"])


def test_gweatherrouting_sails_around_an_island_upwind():
    pytest.importorskip("weatherrouting")
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.external import GWeatherRoutingPolicy
    ds = synthetic_map(size=30, hours=72, wind_from_deg=0.0)
    ctl = GWeatherRoutingPolicy()
    # island at x in (-47.5, -27.5), |y| < 10, straight across it and against the wind
    r = _ctl_runner(ds, (-37.5, -42.5), ((-37.5, 42.5),), ctl)
    r.step()
    route, env = ctl.route, r.sim.env
    assert ctl.reached and np.allclose(route[-1], (-37.5, 42.5))
    for x, y in route:                                # the route is on water
        assert not env.land[env.cell_of(x, y)[:2]]
    assert route[:, 0].min() < -47.5 or route[:, 0].max() > -27.5   # around the island
    while r.step():
        pass
    assert r.result.outcome == "success", (r.result.lost_reason, r.hours)
    assert not any(env.land[env.cell_of(p[1], p[2])[:2]] for p in r.track)


def test_gweatherrouting_replans_on_each_forecast_and_checkpoint():
    pytest.importorskip("weatherrouting")
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.external import GWeatherRoutingPolicy
    from planners.rhplan.base.runner import RHMissionRunner
    ds = synthetic_map(size=30, hours=48, wind_from_deg=90.0)
    env = Environment(ds)
    sc = RHScenario(base_xy_km=(22.5, -22.5), checkpoints=((22.5, 2.5), (2.5, 2.5)), step_hours=3,
                    window_days=1, replan_hours=3, max_days=1, n_headings=8,
                    forecast=ForecastSpec(kind="perfect"))
    ctl = GWeatherRoutingPolicy()
    calls = []
    route = ctl.plan_route
    ctl.plan_route = lambda ctx, sim, s: (calls.append((s.k, str(ctx.issue))), route(ctx, sim, s))[1]
    r = RHMissionRunner(RHSession(env, sc), ctl, env.times[0], seed=0)
    while r.step():
        pass
    assert r.result.outcome == "success", (r.result.lost_reason, r.hours)
    assert {k for k, _ in calls} == {0, 1}                     # a new route per checkpoint
    assert len({i for _, i in calls}) >= int(r.hours // 3)     # and per forecast issue (every 3 h)


# --- third-party router: OpenCPN's Weather Routing plugin (headless; OpenCPN not needed) ----
def _no_opencpn(monkeypatch):
    for k in ("OPENCPN_HOME", "OPENCPN_PROFILE"):
        monkeypatch.delenv(k, raising=False)


def test_grib1_round_trip_is_the_forecast_wind(tmp_path):
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.external import MapGeo
    from planners.baselines.opencpn import _ibm, read_grib1, write_grib1
    for v in (3.7, -3.7, 1234.5, -0.01):                  # reference value: decodes to <= v
        assert v - 1e-4 * abs(v) <= _ibm(v)[1] <= v
    ds = synthetic_map(size=20, hours=6, wind_from_deg=90.0)
    ds["wind_u"] = ds["wind_u"] + ds["y"] / 10.0          # u grows to the north
    env = Environment(ds)
    geo = MapGeo(env)
    g = write_grib1(tmp_path / "f.grb", env, geo)
    msgs = read_grib1(tmp_path / "f.grb")
    assert [m["param"] for m in msgs] == [33, 34] * 6
    assert [m["lead_h"] for m in msgs] == sorted([0, 1, 2, 3, 4, 5] * 2)
    assert msgs[0]["issue"] == (2025, 3, 1, 0)
    lat_c = g["lat_n"] - np.arange(msgs[0]["values"].shape[0]) * g["d_deg"]
    lon_c = g["lon_w"] + np.arange(msgs[0]["values"].shape[1]) * g["d_deg"]
    for k in (0, 5):
        u, v = msgs[2 * k]["values"], msgs[2 * k + 1]["values"]
        assert u[0].mean() > u[-1].mean()                 # row 0 is the north
        for i, j in ((3, 4), (u.shape[0] // 2, u.shape[1] // 2)):
            x, y = geo.xy(lat_c[i], lon_c[j])
            iy, ix, _ = env.cell_of(x, y)
            assert u[i, j] == pytest.approx(-env.wind_from_e[k, iy, ix], abs=0.006)
            assert v[i, j] == pytest.approx(-env.wind_from_n[k, iy, ix], abs=0.006)


def test_opencpn_is_optional_and_refused_with_the_setup_hint(monkeypatch, tmp_path):
    from planners.baselines import opencpn
    from planners.rhplan.cli import main
    from planners.rhplan.pipeline import DEFAULT_CONTROLLERS, check_controllers
    _no_opencpn(monkeypatch)
    assert opencpn.find_opencpn() is None and not opencpn.available()
    assert opencpn.find_opencpn(tmp_path) is None          # a folder without the program
    with pytest.raises(RuntimeError, match="OPENCPN_HOME"):
        check_controllers(["rh-policy", "opencpn"])
    with pytest.raises(RuntimeError, match="OPENCPN_HOME"):
        opencpn.OpenCPNPolicy()
    check_controllers(DEFAULT_CONTROLLERS)
    with pytest.raises(SystemExit) as e:                   # stops before it reads the map
        main(["run", str(tmp_path / "no-map.nc"), "--scenario", "none.json", "--out",
              str(tmp_path / "out"), "--controllers", "rh-policy,opencpn"])
    assert e.value.code == 2
    # a program but no profile yet: still refused, with how to make the profile
    (tmp_path / "opencpn.exe").write_bytes(b"")
    monkeypatch.setenv("OPENCPN_HOME", str(tmp_path))
    assert opencpn.find_opencpn() == tmp_path / "opencpn.exe" and not opencpn.available()
    with pytest.raises(RuntimeError, match="--configdir"):
        check_controllers(["opencpn"])
    (tmp_path / "sailor-profile").mkdir()
    (tmp_path / "sailor-profile" / "opencpn.ini").write_text("")
    assert opencpn.available()
    check_controllers(["opencpn"])


def test_opencpn_headless_scenario_and_command(monkeypatch, tmp_path):
    import json
    from planners.baselines.opencpn import headless_command, leg_scenario, write_boat
    boat = write_boat(VESSELS["saildrone"], tmp_path)
    assert (tmp_path / "vessel.pol").read_text().startswith("TWA\\TWS\t0\t2")
    assert 'FileName="' + str(tmp_path / "vessel.pol") + '"' in boat.read_text()
    sc = json.loads(json.dumps(leg_scenario((0.1, -0.2), (0.3, 0.4), np.datetime64("2025-10-03T06:00"),
                                            boat, 0.5)))
    assert sc["schemaVersion"] == 1 and sc["startTime"] == "2025-10-03T06:00:00Z"
    assert (sc["start"]["lat"], sc["start"]["lon"], sc["end"]["lat"], sc["end"]["lon"]) == (0.1, -0.2, 0.3, 0.4)
    assert sc["environment"] == {"useGrib": True, "useCurrents": False, "allowClimatologyFallback": False}
    assert sc["route"]["boatFile"] == str(boat) and sc["route"]["useMotor"] is False
    assert sc["safety"]["mode"] == "gshhs" and sc["safety"]["landMarginNm"] == 0.5
    monkeypatch.setenv("WR_HEADLESS_PLANNED_ARRIVAL_TIME", "2025-10-04T00:00:00Z")   # not inherited
    args, env = headless_command(tmp_path / "opencpn.exe", tmp_path / "prof", tmp_path / "s.json",
                                 tmp_path / "r.json", tmp_path / "f.grb", 60)
    assert args[1:] == [f"--configdir={tmp_path / 'prof'}", "--no_opengl"]
    assert env["WR_HEADLESS_SCENARIO"] == str(tmp_path / "s.json")
    assert env["WR_HEADLESS_OUTPUT"] == str(tmp_path / "r.json")
    assert env["WR_HEADLESS_GRIB_FILE"] == str(tmp_path / "f.grb")
    assert env["WR_HEADLESS_TIMEOUT_MS"] == "60000" and env["WR_HEADLESS_ROUTE_TEST"] == "single"
    assert "WR_HEADLESS_PLANNED_ARRIVAL_TIME" not in env


class _FakeOpenCPN:
    """Stands in for ``opencpn.OpenCPN``: a straight route from the scenario's start to
    its end at 1.5 m/s, in the plugin's result format."""

    def __init__(self, status="complete", times=True):
        self.status, self.with_times, self.calls = status, times, []

    def route(self, scenario, grib, workdir):
        self.calls.append((scenario, grib))
        a, b = scenario["start"], scenario["end"]
        t0 = np.datetime64(scenario["startTime"].rstrip("Z"), "s")
        f = np.linspace(0.0, 1.0, 6)
        lat, lon = a["lat"] + f * (b["lat"] - a["lat"]), a["lon"] + f * (b["lon"] - a["lon"])
        d_km = np.hypot(b["lat"] - a["lat"], b["lon"] - a["lon"]) * 111.2
        ts = [str(t0 + np.timedelta64(int(x * d_km * 1000 / 1.5), "s")) + "Z" for x in f]
        pts = [dict(latitudeDegrees=float(p), longitudeDegrees=float(q),
                    **({"timeUtc": t} if self.with_times else {})) for p, q, t in zip(lat, lon, ts)]
        return {"status": self.status, "candidates": [{"state": "failed", "route": []},
                                                      {"state": "complete", "eta": ts[-1], "route": pts}]}


def test_opencpn_route_reads_the_plugin_result():
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines.external import MapGeo
    from planners.baselines.opencpn import opencpn_route
    env = Environment(synthetic_map(size=30, hours=24))
    geo = MapGeo(env)
    t0 = env.times[0]
    for with_times in (True, False):
        xy, times, ok = opencpn_route(_FakeOpenCPN(times=with_times), None, None, None, geo,
                                      (20.0, -40.0), t0, (20.0, 40.0))
        assert ok and len(xy) == 6 and np.allclose(xy[-1], (20.0, 40.0))
        assert np.allclose(xy[:, 0], 20.0, atol=0.2)
        assert (times[-1] - times[0]) / np.timedelta64(1, "s") == pytest.approx(80e3 / 1.5, rel=0.01)
    xy, times, ok = opencpn_route(_FakeOpenCPN(status="failed"), None, None, None, geo,
                                  (20.0, -40.0), t0, (20.0, 40.0))
    assert not ok and np.allclose(xy, [(20.0, -40.0), (20.0, 40.0)])


def test_opencpn_policy_sails_the_plugin_route(monkeypatch, tmp_path):
    from pathlib import Path
    from simulator.mapgen.synthetic import synthetic_map
    from planners.baselines import opencpn
    (tmp_path / "opencpn.exe").write_bytes(b"")
    (tmp_path / "sailor-profile").mkdir()
    (tmp_path / "sailor-profile" / "opencpn.ini").write_text("")
    _no_opencpn(monkeypatch)
    ctl = opencpn.OpenCPNPolicy(home=tmp_path)
    fake = ctl.ocpn = _FakeOpenCPN()
    ds = synthetic_map(size=30, hours=72, wind_from_deg=90.0)
    r = _ctl_runner(ds, (20.0, -40.0), ((20.0, 40.0),), ctl)
    while r.step():
        pass
    assert r.result.outcome == "success", (r.result.lost_reason, r.hours)
    assert fake.calls and opencpn.read_grib1(fake.calls[0][1])       # the forecast went in as GRIB
    assert Path(fake.calls[0][0]["route"]["boatFile"]).is_file()


def test_vessel_class_overrides_only_damage_parameters():
    from simulator.engine import DAMAGE_PARAMS, Saildrone, vessel_class
    assert vessel_class("saildrone") is Saildrone and vessel_class("saildrone", {}) is Saildrone
    V = vessel_class("saildrone", {"damage_gust_coeff": 0.04, "damage_base_per_h": 0})
    assert issubclass(V, Saildrone) and V is not Saildrone
    assert V.damage_gust_coeff == 0.04 and V.damage_base_per_h == 0.0
    assert V.damage_wave_coeff == Saildrone.damage_wave_coeff          # the rest is inherited
    assert vessel_class("saildrone", {"damage_base_per_h": 0.0, "damage_gust_coeff": 0.04}) is V
    assert Saildrone.damage_gust_coeff == 0.01                          # the base class is untouched
    assert "damage_per_event" not in DAMAGE_PARAMS                      # damage levels stay fixed
    with pytest.raises(ValueError, match="unknown damage"):
        vessel_class("saildrone", {"max_speed_mps": 9.0})
    with pytest.raises(ValueError, match=">= 0"):
        vessel_class("saildrone", {"damage_gust_coeff": -1.0})


def test_scenario_damage_overrides_round_trip_and_split_model_from_truth(tmp_path):
    import json
    sc = RHScenario(base_xy_km=(1.0, 2.0), checkpoints=((3.0, 4.0),),
                    damage={"damage_gust_coeff": 0.02},
                    true_damage={"damage_gust_coeff": 0.08, "damage_wave_limit_m": 4.0})
    p = tmp_path / "s.json"
    p.write_text(json.dumps(sc.to_dict()))
    assert RHScenario.load(p) == sc
    assert sc.model_vessel().damage_gust_coeff == 0.02
    assert sc.true_vessel().damage_gust_coeff == 0.08 and sc.true_vessel().damage_wave_limit_m == 4.0
    assert sc.replace(true_damage={}).true_vessel() is sc.model_vessel()
    with pytest.raises(ValueError, match="unknown damage"):
        RHScenario.from_dict(dict(sc.to_dict(), damage={"gust": 1.0}))


def test_damage_overrides_change_the_model_and_its_cache_key(small, season):
    env, rs, sc = small["env"], small["rs"], small["sc"]
    harsh = sc.replace(damage={"damage_gust_coeff": 1.0, "damage_gust_limit_mps": 5.0,
                               "damage_base_per_h": 1e-3})
    fc = make_forecaster(season, sc.forecast).issue(env.times[48], sc.window_hours + sc.step_hours)
    m0 = build_window(fc, rs, sc, with_zero=False, horizon=4, origin=rs.base)
    m1 = build_window(fc, rs, harsh, with_zero=False, horizon=4, origin=rs.base)
    assert m1.meta["lambda0"] == 1e-3
    assert sum(m1.meta["mean_events"]) > 10 * sum(m0.meta["mean_events"])
    lost = lambda m: float(np.mean([m.T[t][:, m.lost_col].sum() for t in range(m.horizon)]))
    assert lost(m1) > lost(m0)
    key = lambda s: ModelStore(make_forecaster(season, s.forecast), rs, s).settings()
    assert key(sc)["scenario"]["damage"] == {} and key(harsh)["scenario"]["damage"] == harsh.damage
    assert key(sc.replace(true_damage={"damage_gust_coeff": 1.0})) == key(sc)   # simulator only


def test_only_model_fields_reach_the_window_mdp(small, season):
    """No field of ``RHScenario.NOT_MODEL`` is read while a window MDP is built (with every
    optional part of the model on): those fields are not in the model cache key."""
    from dataclasses import fields
    reads: set[str] = set()

    class Spy(RHScenario):
        def __getattribute__(self, name):
            reads.add(name)
            return super().__getattribute__(name)

    env, rs = small["env"], small["rs"]
    names = {f.name for f in fields(RHScenario)}
    for sc in (small["sc"], small["sc"].replace(coarsen=True, late_step_hours=(6,), late_est_dt_s=600.0,
                                                 naive_navigation="tacking", damage={"damage_base_per_h": 1e-4})):
        sc.check()
        spy = Spy(**{n: getattr(sc, n) for n in names})
        store = ModelStore(make_forecaster(season, sc.forecast), rs, spy)
        reads.clear()
        store.get(env.times[48], rs.base)
        assert reads & names, "the spy saw no field"
        assert not reads & RHScenario.NOT_MODEL, sorted(reads & RHScenario.NOT_MODEL)
    assert {"coarse_growth", "late_est_dt_s", "naive_navigation", "damage"} <= reads


def test_model_cache_key_covers_every_field_but_the_declared_ones(small, season):
    from dataclasses import fields
    from planners.rhplan.base.config import SETTING_NOTES
    names = {f.name for f in fields(RHScenario)}
    sc, rs = small["sc"], small["rs"]
    assert RHScenario.NOT_MODEL <= names
    assert set(sc.model_key()) == names - RHScenario.NOT_MODEL
    key = lambda s: ModelStore(make_forecaster(season, s.forecast), rs, s).settings()
    others = dict(name="other", delta=0.01, synth_delta=0.02, budget="carry", abort_final=True, abort_fallback="harbour",
                  abort_slack=0.05, time_discount=0.9,
                  terminal_weight=0.1, time_weight=1.0, progress_mode="none", method="lp",
                  test=("2025-01-01", "2025-01-02"), start_every_h=48, max_days=5.0, dt_s=30.0,
                  true_damage={"damage_gust_coeff": 1.0})
    assert set(others) == RHScenario.NOT_MODEL            # a new NOT_MODEL field needs a value here
    for k, v in others.items():
        assert key(sc.replace(**{k: v})) == key(sc), k
    for k, v in dict(n_headings=16, samples_side=2, est_dt_s=600.0, edge_margin_km=1.0, replan_hours=6,
                     coarse_growth=1.0, base_repair=False, checkpoint_pass_km=3.0, vessel="saildrone-rudder",
                     forecast=ForecastSpec(kind="synthetic", seed=7)).items():
        assert key(sc.replace(**{k: v})) != key(sc), k
    assert set(SETTING_NOTES) - names == {"reachable_only"}     # notes are on fields (or the obsolete key)


def test_mission_runner_sails_the_true_damage_model(small):
    from planners.rhplan.base.runner import RHMissionRunner
    env, session = small["env"], small["session"]
    wrong = session.with_settings(true_damage={"damage_gust_coeff": 0.5})
    r = RHMissionRunner(wrong, WaypointPolicy(), env.times[48], seed=0)
    assert type(r.sim.vessel).damage_gust_coeff == 0.5
    assert wrong.sc.model_vessel().damage_gust_coeff == 0.01


def test_session_variants_share_the_store_only_outside_the_model(small):
    session = small["session"]
    tight = session.with_settings(delta=0.01, synth_delta=None, true_damage={"damage_gust_coeff": 0.5})
    assert tight.store is session.store and tight.sc.delta == 0.01 and session.sc.delta != 0.01
    assert tight.rs.base == session.rs.base
    wider = session.with_settings(n_headings=16)
    assert wider.store is not session.store and wider.store.sc.n_headings == 16
    assert wider.store.with_zero == session.store.with_zero            # the store's options carry over
    m = tight.model(small["env"].times[48], session.rs.base)
    assert m is session.model(small["env"].times[48], session.rs.base)   # one model, both sessions


def test_view_describes_the_scenario_settings():
    from planners.rhplan.view import SOURCE
    from simulator.evaluation.reportlib import describe_settings, setting_note
    assert describe_settings({"window_days": 5, "n_headings": 16, "coarsen": True, "coarse_growth": 0.5,
                              "naive_navigation": "direct"}, SOURCE) ==         "5-day window, 16 headings, coarse states (growth 0.5), direct navigation"
    assert describe_settings({"late_step_hours": [6, 12], "late_est_dt_s": 600.0}, SOURCE) ==         "day 2 in 6 h, then 12 h steps (rollouts at 600 s)"
    assert describe_settings({"delta": 0.02}, SOURCE) == "delta = 0.02"
    assert setting_note("delta", SOURCE) == "bound on the loss probability per window"


# --- progress states (per-window sub-goals) ------------------------------------------------------
def _line_progress(C: int = 5, theta: float = 0.5) -> Progress:
    """``line_window``'s progress with the distances a sub-goal needs (1 km cells)."""
    _, prog = line_window(C=C)
    dist = (C - 1 - np.arange(C, dtype=float))[None]
    return replace(prog, dist=dist, leg=np.array([float(C - 1)]), theta=theta)


def test_progress_state_is_a_water_distance_level_set(small):
    rs, prog = small["rs"], small["session"].prog
    c0 = rs.base
    goal = prog.subgoal(0, c0, 10.0)
    d = prog.dist[0]
    assert goal[rs.checkpoint_cells[0]].all() and not goal[c0]
    assert np.all(d[goal] <= d[c0] - 10.0) and np.all(d[~goal & np.isfinite(d)] > d[c0] - 10.0)
    assert prog.subgoal(0, c0, 1e6).sum() == rs.checkpoint_cells[0].sum()   # at least the checkpoint
    assert not prog.subgoal(prog.n_cp, c0, 10.0).any()


def test_subgoal_value_ranks_checkpoint_over_progress_state_over_the_rest(small):
    rs, prog = small["rs"], small["session"].prog
    c0, m = rs.base, small["session"].prog.n_cp
    w = prog.for_window(0, c0, 10.0)
    goal = prog.subgoal(0, c0, 10.0)
    inside, outside = w.terminal[0][goal], w.terminal[0][~goal]
    assert np.allclose(inside, prog.theta * SUBGOAL_VALUE / m)
    assert outside.max() <= prog.theta * SUBGOAL_SHAPING / m < inside.min()
    assert w.terminal[1].min() > inside.max()                      # passing checkpoint 0 beats it
    np.testing.assert_array_equal(w.terminal[1:], prog.terminal[1:])
    assert prog.for_window(m, c0, 10.0) is prog



def test_weighted_water_distances():
    from planners.utils.geometry import water_distances
    env = Environment(synthetic_season())
    sc = RHScenario(base_xy_km=(-9.0, -3.0), checkpoints=((0.0, 15.0),), forecast=ForecastSpec(kind="synthetic"))
    rs = sc.resolve(env)
    d = water_distances(rs, env.cell_km)
    np.testing.assert_allclose(water_distances(rs, env.cell_km, np.ones(rs.n_cells)), d)
    np.testing.assert_allclose(water_distances(rs, env.cell_km, np.full(rs.n_cells, 3.0)), 3.0 * d)
    cost = np.ones(rs.n_cells)
    cost[rs.base] = 101.0                       # leaving the base costs 50 extra cells of length
    dw = water_distances(rs, env.cell_km, cost)
    assert dw[0][rs.base] >= d[0][rs.base] + 50 * env.cell_km - 1e-9
    assert np.all(dw >= d - 1e-9)


class _StormForecast:
    """A store stand-in: calm everywhere, gusts of ``gust`` m/s in ``cells``."""

    def __init__(self, rs, cells, gust=32.0, hours=24):
        import xarray as xr
        g = np.zeros((hours, *rs.index.shape), np.float32)
        iy, ix = rs.cells[cells].T
        g[:, iy, ix] = gust
        self.ds = xr.Dataset({"wind_gusts": (("time", "y", "x"), g),
                              "wave_height": (("time", "y", "x"), np.zeros_like(g))})
        self.calls = 0

    def forecast(self, when):
        self.calls += 1
        return self.ds


def test_weather_aware_progress_state_counts_storms_as_detours(small):
    env, rs, sc = small["env"], small["rs"], small["sc"]
    session = small["session"]
    base = session.with_settings(progress_mode="subgoal", subgoal_km=10.0)
    when = env.times[48]
    assert base.window_dist(when) is base.prog.dist                     # subgoal_risk_km = 0: water only
    pl = session.with_settings(progress_mode="subgoal", subgoal_km=10.0, subgoal_risk_km=100.0)
    d = pl.prog.dist[0]
    # a storm over the cells that are 5-15 km closer to checkpoint 0 than the base
    band = np.flatnonzero(np.isfinite(d) & (d < d[rs.base] - 5.0) & (d > d[rs.base] - 15.0))
    assert band.size
    pl.store = _StormForecast(rs, band)
    dw = pl.window_dist(when)
    assert pl.window_dist(when) is dw and pl.store.calls == 1             # one per issue time
    assert np.all(dw >= pl.prog.dist - 1e-9)
    assert dw[0][rs.base] > d[rs.base] + 20.0                              # crossing the storm is a detour
    calm = session.with_settings(progress_mode="subgoal", subgoal_km=10.0, subgoal_risk_km=100.0)
    calm.store = _StormForecast(rs, band, gust=0.0)
    np.testing.assert_allclose(calm.window_dist(when), calm.prog.dist, rtol=5e-3)  # only the base rate
    goal = pl.goal((0, 0, rs.base), when)
    np.testing.assert_array_equal(goal, pl.prog.subgoal(0, rs.base, 10.0, dw))
    w = pl.progress((0, 0, rs.base), when)
    assert np.allclose(w.terminal[0][goal], pl.prog.theta * SUBGOAL_VALUE / pl.prog.n_cp)
    with pytest.raises(ValueError, match="subgoal_risk_km"):
        sc.replace(subgoal_risk_km=-1.0).check()

def test_pr_progress_is_exact_on_the_line():
    model, _ = line_window(H=3, p_slip=0.2, danger=())
    prog = _line_progress()
    goal = prog.subgoal(0, 0, 2.0)                                   # cells 2..4
    assert list(np.flatnonzero(goal)) == [2, 3, 4]
    for p in (prog, prog.for_window(0, 0, 2.0)):
        plan = synthesize(model, p, (0, 0, 0), delta=0.05)
        assert (plan.policy[:, 0, 0, :2] == 0).all()                 # east until in the progress state
        # at least two of three moves succeed (p = 0.8); the checkpoint (cell 4) is 4 moves away
        assert pr_progress(model, p, plan, goal) == pytest.approx(3 * 0.8 ** 2 * 0.2 + 0.8 ** 3, abs=1e-12)


def test_subgoal_mode_plans_and_reports_progress(small):
    env, rs, sc = small["env"], small["rs"], small["sc"]
    assert sc.subgoal_leg_km == pytest.approx(1.0 * 3.6 * sc.replan_hours)
    sub = sc.replace(progress_mode="subgoal", subgoal_km=10.0)
    planner = small["session"].with_settings(progress_mode="subgoal", subgoal_km=10.0)
    s0 = (planner.prog.start_k, 0, rs.base)
    plan = planner.plan(env.times[48], s0, sub.plan_delta)
    assert 0.0 <= plan.pr_progress <= 1.0 and plan.pr_lost <= sub.plan_delta + 1e-12
    assert planner.progress(s0).terminal[0].max() == pytest.approx(planner.prog.theta * SUBGOAL_VALUE / 2)
    safe = planner.safe_plan(env.times[48], s0, sub.plan_delta, "test")
    assert safe.aborted and 0.0 <= safe.pr_progress <= 1.0
    clip = small["session"].plan(env.times[48], s0, sc.plan_delta)  # every mode reports it
    assert clip.pr_progress is not None
    with pytest.raises(ValueError, match="subgoal_km"):
        sc.replace(subgoal_km=-1.0).check()
    assert RHScenario.from_dict({**sub.to_dict()}).subgoal_km == 10.0


def test_torch_batch_matches_numpy_on_a_rectangular_map(season):
    """The GPU copy of the physics uses the north-south extent for y too (map 2:1)."""
    torch = _torch_or_skip()
    from simulator.engine.batch_torch import TorchBatchSim
    ny = season.sizes["y"] // 2
    ds = season.isel(y=slice(0, ny))
    ds = ds.assign_coords(y=ds.y - float(ds.y.mean()))
    env = Environment(ds)
    assert env.half_extent_y_km < env.half_extent_km
    water = ~env.land & np.isfinite(env.wave_height).all(0)
    v = VESSELS["saildrone"]
    iy, ix = np.argwhere(water)[5]
    t, x, y, hd, d = _batch_inputs(env, water)
    kw = dict(roll_damage=False, edge_margin_km=1.0, land_margin_km=1.0)
    a = BatchSim(env, v, water, (iy, ix), 300).run(t, x, y, hd, d, 3 * 3600, None, **kw)
    b = TorchBatchSim(env, v, water, (iy, ix), 300, device="cpu").run(t, x, y, hd, d, 3 * 3600, **kw)
    assert ((a.status == b.status) & (a.iy == b.iy) & (a.ix == b.ix)).all()
    np.testing.assert_allclose(b.y_km, a.y_km, atol=1e-9)


@pytest.mark.parametrize("final", [False, True])
def test_an_abort_lasts_one_window_unless_abort_final(final):
    """Scripted windows: the bound fails on the 2nd replan only. With abort_final the
    policy sails pi_safe ever after; without, it plans the mission again on the 3rd."""
    from types import SimpleNamespace

    class Plan(SimpleNamespace):
        pass

    def plan(aborted, reason=""):
        return Plan(aborted=aborted, reason=reason, delta=0.03, mu=0.0, pr_mis=0.5, pr_lost=0.0,
                    pr_lost_exec=0.0, pr_progress=0.0, pr_progress_exec=0.0, lowest_loss=0.0,
                    value=0.0, cost={}, J_steps=None)

    class Session:
        def __init__(self):
            self.script, self.calls = [False, True, False, False], []

        def plan(self, when, s0, delta, values=False):
            self.calls.append("plan")
            return plan(self.script[len(self.calls) - 1], "bound cannot be met")

        def safe_plan(self, when, s0, delta, reason):
            self.calls.append("safe")
            return plan(True, reason)

    session = Session()
    ctx = SimpleNamespace(session=session, issue=None, log=[], windows=[],
                          sc=RHScenario(base_xy_km=(0.0, 0.0), checkpoints=(), abort_final=final, delta=0.03))
    pol = RHPolicy()
    for i in range(4):
        pol.replan(ctx, SimpleNamespace(k=0, d=0, c=-1, step=24 * i))
    aborted = [w.aborted for w in ctx.windows]
    if final:
        assert session.calls == ["plan", "plan", "safe", "safe"]
        assert aborted == [False, True, True, True] and pol.aborted
        assert [m for _, m in ctx.log] == ["abort: bound cannot be met"]
    else:
        assert session.calls == ["plan"] * 4
        assert aborted == [False, True, False, False] and not pol.aborted
        assert [m for _, m in ctx.log] == ["abort: bound cannot be met",
                                           "resume: the window meets the bound again"]
