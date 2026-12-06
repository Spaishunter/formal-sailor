"""The eval-maps test maps (simulator.mapgen.testmaps): each map really sets
up the situation it claims to test."""

from __future__ import annotations

import math
from collections import deque
from pathlib import Path
from dataclasses import replace

import numpy as np
import pytest
import yaml

from planners.rhplan.base.config import RHScenario
from simulator.mapgen.testmaps import maze
from simulator.engine.environment import Environment
from simulator.engine.saildrone import Saildrone
from simulator.evaluation.config import EvalConfig
from simulator.mapgen.paths.playback import sail
from simulator.mapgen.paths.search import best_path, p_lost, risk_paths
from simulator.mapgen.testmaps import behaviour_map_name, behaviour_maps
from simulator.mapgen.testmaps.build import build_all
from simulator.mapgen.testmaps.storm_window import STORM_ON
from simulator.utils.angles import angle_diff, bearing_deg

MAPS = {m.name: m for m in behaviour_maps()}


@pytest.fixture(scope="module")
def envs():
    return {k: Environment(m.dataset()) for k, m in MAPS.items()}


def _cell(m, ch):
    return tuple(int(v) for v in np.argwhere(m.grid == ch)[0])


def shortest(m, avoid: str = "", diagonal: bool = False):
    """Shortest water path B -> 1 (cells), avoiding the characters ``avoid``."""
    ok = ~m.cells("#" + avoid)
    src, dst = _cell(m, "B"), _cell(m, "1")
    steps = [(1, 0), (-1, 0), (0, 1), (0, -1)] + ([(1, 1), (1, -1), (-1, 1), (-1, -1)] if diagonal else [])
    prev, q = {src: None}, deque([src])
    while q:
        c = q.popleft()
        if c == dst:
            path = []
            while c is not None:
                path.append(c)
                c = prev[c]
            return path[::-1]
        for dy, dx in steps:
            n = (c[0] + dy, c[1] + dx)
            if 0 <= n[0] < m.size and 0 <= n[1] < m.size and ok[n] and n not in prev:
                prev[n] = c
                q.append(n)
    return None


def turns(path):
    d = [(b[0] - a[0], b[1] - a[1]) for a, b in zip(path, path[1:])]
    return sum(x != y for x, y in zip(d, d[1:]))


def hazard(env, t_h, x, y, heading=0.0):
    return Saildrone().hazard_rate(env.sample(t_h * 3600.0, x, y), heading)


@pytest.mark.parametrize("name", list(MAPS))
def test_map_is_well_formed(name, envs):
    m, env = MAPS[name], envs[name]
    ds = m.dataset()
    assert m.grid.shape == (m.size, m.size)
    assert (m.grid == "B").sum() == 1 and m.cells("123456789").sum() >= 1
    water = ~env.land
    for v in ("wind_speed", "wind_gusts", "wave_height", "current_u", "current_v"):
        assert np.isfinite(ds[v].values[:, water]).all(), v
    assert np.isnan(ds["wave_height"].values[:, env.land]).all()
    if not name.startswith("bench_"):                                  # the benchmarks' storms have 8 m waves
        assert (ds["wave_height"].values[:, water] < 5.0).all()      # no wave hazard anywhere
    sc = RHScenario.from_dict(m.scenario())
    sc.check()
    rs = sc.resolve(env)
    assert not rs.notes, rs.notes                                     # base and checkpoints on water
    last = np.datetime64(m.starts[-1], "h")
    end = last + np.timedelta64((sc.max_days + sc.window_days) * 24, "h")
    assert env.times[-1] >= end                                       # missions and windows fit
    assert ds.attrs["title"].startswith(f"formal-sailor test map {name} [") and behaviour_map_name(ds) == name


def test_titles_differ_so_model_caches_do_not_mix():
    titles = [m.dataset().attrs["title"] for m in MAPS.values()]
    assert len(set(titles)) == len(titles)


@pytest.mark.slow                  # expected-best-path search: run with pytest -m slow
def test_two_gaps_needs_the_forecast(envs):
    m, env = MAPS["two_gaps"], envs["two_gaps"]

    def gap(p):
        return "N" if p.xy[np.abs(p.xy[:, 0]).argmin(), 1] > 0 else "S"

    paths = m.best_paths(env)
    assert [gap(p) for p in paths] == ["N", "S", "S"]                 # no fixed route is right
    for p, start in zip(paths, m.starts):
        assert p.total_h < 18
        sim = sail(env, p, start)                                     # the engine confirms the search
        assert sim.running and abs((sim.track[-1].t_s - sim.track[0].t_s) / 3600 - p.total_h) < 0.5
    t = [env.seconds_since_start(s) for s in m.starts]
    (n, s) = (45.0, -30.0)
    assert env.sample(t[2], 2.5, s).wind_speed < 1 < 8 < env.sample(t[2], 2.5, n).wind_speed   # at departure 3
    later = t[2] + 8 * 3600                                           # when the drone gets to the barrier
    assert env.sample(later, 2.5, n).wind_speed < 1 < 8 < env.sample(later, 2.5, s).wind_speed


@pytest.mark.slow                  # expected-best-path search: run with pytest -m slow
def test_two_gaps_wrong_gap_misses_the_time_limit():
    m = MAPS["two_gaps"]
    wall = m.layout[0]
    for rows, k in ((range(3, 9), 0), (range(18, 24), 1)):            # close the right gap of departures 1, 2
        shut = replace(m, layout=[wall if i in rows else r for i, r in enumerate(m.layout)], starts=[m.starts[k]])
        env = Environment(replace(shut, starts=m.starts).dataset())
        assert shut.best_paths(env) == [None]


def test_maze_short_route_is_risky_and_the_safe_route_longer(envs):
    m, env = MAPS["maze"], envs["maze"]
    risky = shortest(m)
    k = maze.SCALE
    assert k >= 2 and sum(m.grid[c] == "S" for c in risky) == 4 * k and turns(risky) == 2
    for row in range(1, len(maze.SHAPE) - 1):                       # every passage is k states wide
        cells = m.grid[::-1][row * k:(row + 1) * k]
        assert all((cells[:, j * k:(j + 1) * k] != "#").all() == (ch != "#")
                   for j, ch in enumerate(maze.SHAPE[row]) if ch != "#")
    safe = shortest(m, avoid="S")
    assert safe is not None and 1.3 < len(safe) / len(risky) < 2.5 and turns(safe) > 2
    iy, ix = _cell(m, "S")
    h = hazard(env, 5, env.x_km[ix], env.y_km[iy], heading=180.0)
    assert 0.4 < h < 0.6                                              # ~0.5 events per hour
    # 4 * SCALE squall cells (40 km) at about 2.5 m/s: P(4 or more events) is several times the 5 % bound
    lam = h * 4 * k * 5.0 / (2.5 * 3.6)
    p_lost = 1 - np.exp(-lam) * sum(lam ** k / math.factorial(k) for k in range(4))
    assert 0.12 < p_lost < 0.3
    bx, by = m.where("B")
    assert hazard(env, 5, bx, by) < 1e-3


def test_storm_band_blocks_every_route_only_while_on(envs):
    m, env = MAPS["storm_window"], envs["storm_window"]
    band = m.cells("*")
    rows = np.flatnonzero(band.any(axis=1))
    assert band[rows].all()                                           # the whole width
    x, y = 0.0, float(env.y_km[rows].mean())
    (a1, b1), (a2, b2) = STORM_ON
    t1, t2 = [(np.datetime64(s, "h") - env.times[0].astype("datetime64[h]")).astype(int)
              for s in m.starts[:2]]
    assert hazard(env, t1 + 3, x, y) > 0.9                            # start 1 meets the storm
    assert hazard(env, b1 + 1, x, y) < 1e-3                           # and it ends after a day
    assert all(hazard(env, t2 + h, x, y) < 1e-3 for h in range(0, 8))  # start 2: 8 h to cross first
    assert hazard(env, a2 + 4, x, y) > 0.9
    assert all(hazard(env, h, x, y) < 1e-3 for h in range(96, 200, 6))   # start 3: no storm


def test_upwind_channel_checkpoint_is_dead_upwind(envs):
    m, env = MAPS["upwind_channel"], envs["upwind_channel"]
    (bx, by), (cx, cy) = m.where("B"), m.where("1")
    course = float(bearing_deg(cx - bx, cy - by))
    froms = [env.sample(h * 3600.0, bx, by).wind_from_deg for h in range(0, 24)]
    assert all(abs(angle_diff(f, course)) <= 16 for f in froms)       # inside the no-go cone
    assert max(abs(angle_diff(f, 0.0)) for f in froms) > 12           # the wind shifts


def test_reef_current_sets_a_drone_held_north_onto_the_reef(envs):
    m, env = MAPS["reef_current"], envs["reef_current"]
    from simulator.mapgen.testmaps import reef_current
    assert m.size == len(reef_current.SHAPE) * reef_current.SCALE and reef_current.SCALE >= 2
    (x, y), (_, cy) = m.where("B"), m.where("1")
    v = Saildrone()
    t = 0.0
    while y < cy:
        s = env.sample(t, x, y)
        if s.is_land:
            break
        spd = v.polar_speed(v.true_wind_angle(s, 0.0), s.wind_speed)
        x += s.current_u * 600 / 1000
        y += (spd + s.current_v) * 600 / 1000
        t += 600
    assert env.sample(t, x, y).is_land                                # grounded before the checkpoint
    u = env.current_u[0, 10]
    assert (np.diff(u[np.isfinite(u)]) > 0).all()                     # stronger towards the reef


@pytest.fixture(scope="module")
def paths(envs):
    return {k: MAPS[k].best_paths(envs[k]) for k in ("storm_maze", "turn_back")}


def _sailed(env, m, paths):
    out = []
    for p, start in zip(paths, m.starts):
        sim = sail(env, p, start)
        assert sim.running and abs((sim.track[-1].t_s - sim.track[0].t_s) / 3600 - p.total_h) < 1.0
        out.append(sim)
    return out


@pytest.mark.slow                  # expected-best-path search: run with pytest -m slow
def test_wind_channel_trades_time_for_risk(envs):
    """Departure 3 (the evaluated one): the safe strip is the slow way, the straight line the
    fast one that loses the drone; in between, each looser loss bound buys time."""
    m, env = MAPS["wind_channel"], envs["wind_channel"]
    assert m.delta == 0.05
    start, B, cps = m.starts[2], m.where("B"), m.checkpoints
    t0 = env.seconds_since_start(start)
    safe = best_path(env, B, cps, start, 48.0, m.radius_km)
    tight, bound, fastest = risk_paths(env, B, cps, start, 48.0, m.radius_km, (0.01, m.delta, 1.0), static=True)
    assert safe.total_h > 21
    assert p_lost(tight.events) <= 0.01 and p_lost(bound.events) <= m.delta
    assert safe.total_h > tight.total_h > bound.total_h > fastest.total_h
    assert safe.total_h - bound.total_h > 2.5                          # the bound is worth hours
    assert bound.events > 0.5                                          # bought with real risk
    assert p_lost(fastest.events) > 0.5                                # the straight way loses the drone
    # the risk is graded: from the strip's centre (y = -42.5 at the western bend) north to the
    # straight line, the hazard is nil in the strip, then grows step by step to near 1 event per hour
    rates = [hazard(env, t0 / 3600, -27.5, y) for y in np.arange(-42.5, 5.0, 5.0)]
    assert rates[0] < 1e-3 and rates[-1] > 0.8
    assert all(a <= b + 1e-9 for a, b in zip(rates, rates[1:]))
    assert len({round(r, 3) for r in rates if r > 1e-3}) >= 4


@pytest.mark.slow                  # expected-best-path search: run with pytest -m slow
def test_storm_maze_needs_the_gaps(envs, paths):
    m, env = MAPS["storm_maze"], envs["storm_maze"]
    for start, sim in zip(m.starts, _sailed(env, m, paths["storm_maze"])):
        t0 = env.seconds_since_start(start)
        assert sim.vessel.damage == 0
        assert max(hazard(env, pt.t_s / 3600, pt.x_km, pt.y_km) for pt in sim.track[::10]) < 0.02
    (bx, by), (cx, cy) = m.where("B"), m.where("1")
    t0 = env.seconds_since_start(m.starts[0])
    storm_km = sum(hazard(env, t0 / 3600, x, by) > 1 for x in np.linspace(bx, cx, 116))
    assert storm_km >= 30                                             # straight across: about 4 h of storm
    for start in m.starts:                         # no departure has both gaps on the straight line
        t = env.seconds_since_start(start) / 3600
        for h in (0, 6, 12, 24):
            assert any(hazard(env, t + h, x, by) > 1 for x in np.linspace(bx, cx, 116)), (start, h)


@pytest.mark.slow                  # expected-best-path search: run with pytest -m slow
def test_turn_back_only_when_the_storm_blocks_the_way(envs, paths):
    m, env = MAPS["turn_back"], envs["turn_back"]
    first, late, none = paths["turn_back"]
    assert first.hold is not None and late.hold is None and none.hold is None
    i = first.hold[0]
    assert first.xy[:i, 0].max() > -10 and first.hours[i] < 20       # out to mid-route, then back home
    for sim in _sailed(env, m, paths["turn_back"]):
        assert sim.vessel.damage == 0
    arc = m.forecast_archive()                                       # the departure-day forecast: no front
    day1 = arc.sel(lead_day=1, time=np.datetime64(m.starts[0][:10]) + np.timedelta64(30, "h"))
    assert float(day1.wind_gusts.max()) < 22 < float(env.wind_gusts[env.time_index(env.seconds_since_start(
        m.starts[0]) + 20 * 3600)].max())
    sc = RHScenario.from_dict(m.scenario())
    assert sc.forecast.kind == "archive" and sc.replan_hours == 9


def test_bench_maps_set_up_their_known_optimum(envs):
    """The four benchmark maps (rhplan.extensions.benchmark): base 20 km west, checkpoint
    20 km east, and each the situation it claims."""
    for name in ("bench_channel", "bench_storm_barrier", "bench_moving_front", "bench_upwind"):
        m = MAPS[name]
        assert (m.where("B"), m.checkpoints) == ((-20.0, 0.0), [(20.0, 0.0)])
        assert RHScenario.from_dict(m.scenario()).forecast.kind == "perfect"
    env = envs["bench_channel"]
    assert env.sample(0.0, 0.0, 0.0).current_u == pytest.approx(-1.0)     # against the direct line
    assert env.sample(0.0, 0.0, 15.0).current_u == pytest.approx(1.5)     # the channel
    env = envs["bench_storm_barrier"]
    assert hazard(env, 5, 0.0, 0.0) > 1.0 and hazard(env, 5, 0.0, 25.0) < 1e-3   # on the line, not around it
    env = envs["bench_moving_front"]
    assert hazard(env, 10, 0.0, 0.0) > 1.0                                 # the wall until hour 18
    assert all(hazard(env, h, 0.0, 0.0) < 1e-3 for h in range(18, 72, 6))
    env = envs["bench_upwind"]
    assert abs(angle_diff(env.sample(0.0, -20.0, 0.0).wind_from_deg, bearing_deg(40.0, 0.0))) < 1.0


def test_build_all_writes_a_valid_config(tmp_path):
    cfg_path = tmp_path / "eval.yaml"
    build_all(tmp_path / "maps", tmp_path / "sc", cfg_path, only=["maze", "turn_back"],
              log=lambda m: None)
    cfg = EvalConfig.load(cfg_path)
    assert [m.id for m in cfg.maps] == ["maze", "turn_back"]
    sc = RHScenario.load(cfg.maps[1].scenario)
    assert Path(sc.forecast.archive).exists()                       # the forecast archive is written beside the map
    assert all(m.description and m.scenario.exists() for m in cfg.maps)
    data = yaml.safe_load(cfg_path.read_text())
    assert "baselines" not in data                                  # the agents come from the flags
