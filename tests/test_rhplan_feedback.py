"""Consolidated tests for instructor-feedback features:
single-goal benchmarks, progress-state modes, weighted Pareto sweep, and BRUE."""

from __future__ import annotations

import numpy as np
import pytest
import scipy.sparse as sp

from simulator.engine.environment import Environment
from planners.utils.forecast import make_forecaster
from planners.rhplan import figures
from planners.rhplan.base.abstraction import WindowModel
from planners.rhplan.base.planner import ModelStore, RHPlanner
from planners.rhplan.base.runner import run_mission
from planners.rhplan.base.synth import Progress, forward_eval, solve_lagrange, synthesize
from planners.rhplan.extensions.benchmark import (
    evaluate_benchmark,
    make_channel_benchmark,
    make_storm_barrier_benchmark,
)
from planners.rhplan.extensions.brue import BRUEPolicy, brue_plan
from planners.rhplan.extensions.lp import solve_lp
from planners.rhplan.extensions.pareto import pareto_sweep


def _fork_window(H: int = 4, p_risk: float = 0.2) -> tuple[WindowModel, Progress]:
    """4 cells: 0 start, 1 fast-risky (1 step to goal with p_risk loss),
    2 slow-safe (2 steps to goal with 0 loss), 3 goal. Actions: 0 fast, 1 slow, 2 wait."""
    C, D, A = 4, 2, 3
    n_cols = 2 * D * C + 1
    lost = n_cols - 1
    rows, cols, vals = [], [], []
    for a in range(A):
        for d in range(D):
            for c in range(C):
                r = (a * D + d) * C + c
                if c == 3:
                    outs = [(3, 1, 1.0)]
                elif a == 2:
                    outs = [(c, 0, 1.0)]
                elif c == 0:
                    outs = [(3, 1, 1.0 - p_risk), (None, 0, p_risk)] if a == 0 else [(2, 0, 1.0)]
                elif c == 2:
                    outs = [(1, 0, 1.0)]
                else:
                    outs = [(3, 1, 1.0)]
                for cn, mask, p in outs:
                    rows.append(r)
                    cols.append(lost if cn is None else (mask * D + d) * C + cn)
                    vals.append(p)
    T = sp.coo_matrix((vals, (rows, cols)), shape=(A * D * C, n_cols)).tocsr()
    T.sum_duplicates()
    m = WindowModel("fork", H, C, D, 1, -1, np.array([90.0, 180.0]), [T] * H)
    term = np.array([[0.0, 0.3, 0.15, 0.5], [1.0, 1.0, 1.0, 1.0]])
    return m, Progress(1, np.array([[0, 1], [1, 1]]), term, 0)


@pytest.mark.slow                  # four benchmark runs: run with pytest -m slow
def test_benchmarks_follow_known_optimal_routes():
    ch = evaluate_benchmark("channel")
    assert ch["level_c"]["rh-policy"]["success"]
    assert ch["level_c"]["rh-policy"]["max_y_km"] > 7.5
    assert ch["level_c"]["rh-policy"]["hours"] < ch["level_c"]["waypoint"]["hours"]

    sb = evaluate_benchmark("storm_barrier")
    fw = sb["first_window"]
    assert not fw["aborted"] and fw["pr_lost"] <= 0.05 + 1e-9
    assert fw["forward_lost"] == pytest.approx(fw["pr_lost"], abs=1e-9)
    assert fw["forward_mis"] == pytest.approx(fw["pr_mis"], abs=1e-9)
    assert fw["forward_expected_steps"] == pytest.approx(fw["expected_steps"], abs=1e-9)
    assert sb["level_c"]["rh-policy"]["success"]
    assert sb["level_c"]["rh-policy"]["max_abs_y_km"] > 10.0

    mf = evaluate_benchmark("moving_front")
    assert mf["first_window"]["first_action_is_wait"]
    assert mf["level_c"]["rh-policy"]["success"]

    uw = evaluate_benchmark("upwind")
    assert not uw["first_window"]["first_action_is_wait"]
    assert uw["first_window"]["first_heading_deg"] != pytest.approx(90.0)
    assert uw["level_c"]["rh-policy"]["success"]

    # Infeasible storm everywhere aborts and follows pi_safe
    ds, sc = make_storm_barrier_benchmark(delta=0.01)
    ds["wind_gusts"][:] = 36.0
    ds["wave_height"][:] = 9.0
    sc = sc.replace(base_repair=False)
    env = Environment(ds)
    rs = sc.resolve(env)
    store = ModelStore(make_forecaster(ds, sc.forecast), rs, sc)
    plan = RHPlanner(store, rs, sc, env.cell_km).plan(env.times[0], (0, 0, rs.base), sc.plan_delta)
    assert plan.aborted and plan.action(0, 0, 0, rs.base) == int(plan.pi_safe[0, 0, rs.base])


def test_progress_modes_and_plateau_fix():
    ds, sc = make_channel_benchmark()
    sc = sc.replace(base_xy_km=(0.0, 0.0), checkpoints=((5.0, 0.0),), checkpoint_pass_km=0.0)
    env = Environment(ds)
    rs = sc.resolve(env)
    c_far, c_mid = int(rs.index[6, 2]), int(rs.index[6, 3])

    p_none = Progress.build(rs, sc.replace(progress_mode="none"), env.cell_km)
    assert (p_none.terminal[0] == 0.0).all() and (p_none.terminal[1] == 1.0).all()

    p_clip = Progress.build(rs, sc.replace(progress_mode="clip"), env.cell_km)
    assert p_clip.terminal[0, c_far] == 0.0 and p_clip.terminal[0, c_mid] == 0.0

    p_pot = Progress.build(rs, sc.replace(progress_mode="potential"), env.cell_km)
    assert p_pot.terminal[0, c_mid] > p_pot.terminal[0, c_far] > 0.0

    p_mil = Progress.build(rs, sc.replace(progress_mode="milestones"), env.cell_km)
    ratios = p_mil.terminal[0] / (sc.terminal_weight / 4.0)
    np.testing.assert_allclose(ratios, np.round(ratios), atol=1e-12)


def test_weighted_objective_and_pareto_front(tmp_path):
    m, prog = _fork_window(H=4, p_risk=0.2)
    s0 = (0, 0, 0)
    plan = synthesize(m, prog, s0, delta=0.5, gamma=0.95, time_weight=0.0)
    assert plan.expected_steps == pytest.approx(forward_eval(m, prog, plan)["expected_steps"], abs=1e-9)

    slow = solve_lagrange(m, prog, mu=0.2, gamma=0.95, time_weight=0.0)
    fast = solve_lagrange(m, prog, mu=0.2, gamma=0.95, time_weight=2.0)
    assert slow.policy[0, 0, 0, 0] == 1 and fast.policy[0, 0, 0, 0] == 0
    assert fast.T_exp[s0] < slow.T_exp[s0]

    lp = solve_lp(m, prog, s0, delta=0.1, gamma=0.95, shield=False, p_min=0.0, time_weight=0.5)
    assert lp.pr_lost <= 0.1 + 1e-7
    assert lp.expected_steps == pytest.approx(forward_eval(m, prog, lp)["expected_steps"], abs=1e-6)

    pts = pareto_sweep(m, prog, s0, mus=(0.0, 0.2, 1.0, 10.0), time_weights=(0.0, 0.5, 2.0, 5.0))
    front = [p for p in pts if not p["dominated"]]
    assert len(front) >= 2 and [p["pr_lost"] for p in pts] == sorted(p["pr_lost"] for p in pts)
    assert all(p["pr_lost"] < 0.99 for p in front)
    # A losing trajectory counts as the full horizon H, never faster than finishing
    sol_fast = solve_lagrange(m, prog, mu=0.0, gamma=0.95, time_weight=5.0)
    assert sol_fast.T_exp[s0] == pytest.approx(forward_eval(m, prog, synthesize(m, prog, s0, 0.5, 0.95, time_weight=5.0))["expected_steps"], abs=1e-9)
    out_png = tmp_path / "pareto.png"
    figures.pareto(out_png, pts, delta=0.1)
    assert out_png.exists() and out_png.stat().st_size > 0


def test_brue_picks_optimal_action_and_runs_its_policy():
    m, prog = _fork_window(H=4, p_risk=0.2)
    s0 = (0, 0, 0)
    opt_a = int(solve_lagrange(m, prog, mu=2.0, gamma=0.95).policy[0, 0, 0, 0])
    for alpha in (0.0, 0.3):
        best_a, _ = brue_plan(m, prog, s0, n_samples=1200, mu=2.0, gamma=0.95,
                              alpha=alpha, rng=np.random.default_rng(7))
        assert best_a == opt_a

    ds, sc = make_channel_benchmark()
    env = Environment(ds)
    rs = sc.resolve(env)
    store = ModelStore(make_forecaster(ds, sc.forecast), rs, sc)
    planner = RHPlanner(store, rs, sc, env.cell_km)
    res = run_mission(env, rs, sc, BRUEPolicy(n_samples=250, mu=10.0, seed=0),
                      store, planner, env.times[0], seed=0)
    assert res.controller == "brue" and res.outcome in ("success", "timeout", "aborted", "lost")


def test_cli_bench(tmp_path):
    from planners.rhplan.cli import main
    assert main(["bench", "--out", str(tmp_path), "--kind", "channel"]) == 0
    assert (tmp_path / "channel" / "tracks.png").exists()


def test_window_model_stats_count_states_and_edges():
    m, _ = _fork_window(H=4)
    st = m.stats()
    assert st["edges"] == sum(T.nnz for T in m.T) and st["window_steps"] == 4 and st["cells"] == 4
    assert st["states"] == 4 * (m.n_cp + 1) * m.n_damage * m.n_cells + 2      # no coarse groups: every cell
    assert st["matrix_mb"] > 0 and m.stats() == st                            # computed once, kept on the model
    m.meta["groups"] = [4, 4, 2, 1]                                           # coarse steps: fewer states
    m.__dict__.pop("_stats")
    assert m.stats()["states"] == (m.n_cp + 1) * m.n_damage * 11 + 2
