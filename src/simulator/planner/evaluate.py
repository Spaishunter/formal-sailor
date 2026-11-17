"""Evaluation in the continuous simulator and the summary metrics.

Level (a), the policy inside the MDP, is ``solve.simulate_mdp``. This module
runs level (b), weather sampled from the fitted chain, and level (c), replay of
held-out real weather, for every controller on the same weather and seed.
Missions can run in parallel worker processes (fork).
"""

from __future__ import annotations

import multiprocessing as mp
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import xarray as xr

from ..engine.environment import Environment
from .execute import Controller, run_mission
from .scenario import ResolvedScenario
from .solve import Mission
from .weather import WeatherChain, chain_weather, weather_states

_G: dict = {}     # shared with forked workers


@dataclass
class EvalSetup:
    ds: xr.Dataset
    env: Environment
    rs: ResolvedScenario
    mission: Mission
    levels: np.ndarray
    train: np.ndarray
    chain: WeatherChain
    controllers: list[Controller]
    decision_s: float = 600.0


def _run_b(i: int) -> list[dict]:
    st: EvalSetup = _G["setup"]
    rng = np.random.default_rng(10_000 + i)
    occ = st.chain.occupancy
    w0 = int(rng.choice(occ.size, p=occ / occ.sum()))
    ds_b, _ = chain_weather(st.ds, st.levels, st.train, st.chain, w0, st.mission.horizon, rng)
    env_b = Environment(ds_b)
    lv = weather_states(env_b, st.rs.water, st.rs.scenario.weather, st.chain.space)
    rows = []
    for ctl in st.controllers:
        r = run_mission(env_b, st.rs, st.mission, ctl, lv, env_b.times[0], seed=i,
                        decision_s=st.decision_s)
        rows.append(dict(r.as_row(), level="b", run=i))
    return rows


def _run_c(args: tuple[int, int]) -> list[dict]:
    st: EvalSetup = _G["setup"]
    i, h = args
    rows = []
    for ctl in st.controllers:
        r = run_mission(st.env, st.rs, st.mission, ctl, st.levels, st.env.times[h], seed=i,
                        decision_s=st.decision_s)
        rows.append(dict(r.as_row(), level="c", run=i))
    return rows


def _map(fn: Callable, items: list, workers: int, log: Callable[[str], None]) -> list[dict]:
    out: list[dict] = []
    if workers > 1:
        with mp.get_context("fork").Pool(workers) as pool:
            for j, rows in enumerate(pool.imap_unordered(fn, items)):
                out.extend(rows)
                if (j + 1) % 10 == 0:
                    log(f"    {j + 1}/{len(items)} missions")
    else:
        for j, it in enumerate(items):
            out.extend(fn(it))
            if (j + 1) % 10 == 0:
                log(f"    {j + 1}/{len(items)} missions")
    return out


def evaluate_b(setup: EvalSetup, n: int, workers: int = 1, log=print) -> list[dict]:
    _G["setup"] = setup
    return _map(_run_b, list(range(n)), workers, log)


def test_starts(env: Environment, test: np.ndarray, horizon_h: int, every_h: int) -> list[int]:
    """Start hours in the test period with the whole mission inside it."""
    idx = np.flatnonzero(test)
    if idx.size == 0:
        return []
    ok = []
    for h in range(int(idx[0]), int(idx[-1]) + 1, every_h):
        end = h + horizon_h
        if end <= idx[-1] and test[h:end + 1].all():
            ok.append(h)
    return ok


def evaluate_c(setup: EvalSetup, test: np.ndarray, every_h: int, workers: int = 1,
               log=print) -> list[dict]:
    _G["setup"] = setup
    sc = setup.rs.scenario
    starts = test_starts(setup.env, test, setup.mission.horizon * sc.step_hours, every_h)
    return _map(_run_c, list(enumerate(starts)), workers, log)


# --- metrics ----------------------------------------------------------------------
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    mid = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, mid - half), min(1.0, mid + half))


def week_bootstrap(values: np.ndarray, weeks: np.ndarray, n_boot: int = 2000,
                   seed: int = 0) -> tuple[float, float]:
    """95% interval of the mean, resampling whole start weeks."""
    if values.size == 0:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    uw = np.unique(weeks)
    groups = [values[weeks == w] for w in uw]
    means = []
    for _ in range(n_boot):
        pick = rng.integers(0, len(groups), len(groups))
        v = np.concatenate([groups[j] for j in pick])
        means.append(v.mean())
    return (float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5)))


def summarise(rows: list[dict]) -> list[dict]:
    """Per level and controller: rates with 95% intervals and the MDP's prediction."""
    out = []
    for level in sorted({r["level"] for r in rows}):
        for ctl in dict.fromkeys(r["controller"] for r in rows if r["level"] == level):
            rr = [r for r in rows if r["level"] == level and r["controller"] == ctl]
            n = len(rr)
            mis = np.array([r["mission"] for r in rr], dtype=float)
            ret = np.array([r["outcome"] in ("home", "refused") for r in rr], dtype=float)
            lost = np.array([r["outcome"] == "lost" for r in rr], dtype=float)
            timeout = np.array([r["outcome"] == "timeout" for r in rr], dtype=float)
            refused = np.array([r["outcome"] == "refused" for r in rr], dtype=float)
            row = dict(level=level, controller=ctl, n=n, mission=mis.mean(), returned=ret.mean(),
                       lost=lost.mean(), timeout=timeout.mean(), refused=refused.mean())
            if level == "c":
                weeks = np.array([np.datetime64(r["start"][:10], "W").astype(int) for r in rr])
                row["mission_ci"] = week_bootstrap(mis, weeks)
                row["returned_ci"] = week_bootstrap(ret, weeks)
            else:
                row["mission_ci"] = wilson(int(mis.sum()), n)
                row["returned_ci"] = wilson(int(ret.sum()), n)
            pm = [r["pred_mis"] if r["pred_mis"] is not None else 0.0 for r in rr]
            pr = [r["pred_ret"] if r["pred_ret"] is not None else 1.0 for r in rr]
            if any(r["pred_mis"] is not None for r in rr) or ctl == "mdp-policy":
                row["pred_mission"] = float(np.mean(pm))
                row["pred_returned"] = float(np.mean(pr))
            reasons: dict[str, int] = {}
            for r in rr:
                if r["outcome"] == "lost":
                    reasons[r["lost_reason"]] = reasons.get(r["lost_reason"], 0) + 1
            row["lost_reasons"] = reasons
            out.append(row)
    return out


