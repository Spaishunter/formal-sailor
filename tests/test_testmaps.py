"""The eval-maps test maps (simulator.evaluation.testmaps): each map really sets
up the situation it claims to test."""

from __future__ import annotations

import math
from collections import deque

import numpy as np
import pytest
import yaml

from planners.rhplan.config import RHScenario
from simulator.engine.environment import Environment
from simulator.engine.saildrone import Saildrone
from simulator.evaluation.config import load_config
from simulator.evaluation.testmaps import STORM_ON, behaviour_maps, build_all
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
    assert (ds["wave_height"].values[:, water] < 5.0).all()          # no wave hazard anywhere
    sc = RHScenario.from_dict(m.scenario())
    sc.check()
    rs = sc.resolve(env)
    assert not rs.notes, rs.notes                                     # base and checkpoints on water
    last = np.datetime64(m.starts[-1], "h")
    end = last + np.timedelta64((sc.max_days + sc.window_days) * 24, "h")
    assert env.times[-1] >= end                                       # missions and windows fit
    assert ds.attrs["title"].startswith(f"formal-sailor test map {name} [")


def test_titles_differ_so_model_caches_do_not_mix():
    titles = [m.dataset().attrs["title"] for m in MAPS.values()]
    assert len(set(titles)) == len(titles)


def test_two_gaps_direct_line_is_calm_and_the_north_gap_is_open(envs):
    m, env = MAPS["two_gaps"], envs["two_gaps"]
    direct = shortest(m, diagonal=True)
    assert any(m.grid[c] == "~" for c in direct)
    around = shortest(m, avoid="~", diagonal=True)
    assert around is not None and len(around) < 2 * len(direct)
    bx, by = m.where("B")
    assert env.sample(0, bx, by).wind_speed == pytest.approx(9.0)
    cx, cy = env.x_km[_cell(m, "~")[1]], env.y_km[_cell(m, "~")[0]]
    assert env.sample(0, cx, cy).wind_speed == pytest.approx(1.0)


def test_maze_short_route_is_risky_and_the_safe_route_longer(envs):
    m, env = MAPS["maze"], envs["maze"]
    risky = shortest(m)
    assert sum(m.grid[c] == "S" for c in risky) == 4 and turns(risky) == 2
    safe = shortest(m, avoid="S")
    assert safe is not None and 1.3 < len(safe) / len(risky) < 2.5 and turns(safe) > 2
    iy, ix = _cell(m, "S")
    h = hazard(env, 5, env.x_km[ix], env.y_km[iy], heading=180.0)
    assert 0.9 < h < 1.1                                              # ~1 event per hour
    # 20 km of squall at about 2.5 m/s: P(4 or more events) is several times the 5 % bound
    lam = h * 20.0 / (2.5 * 3.6)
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


def test_build_all_writes_a_valid_config(tmp_path):
    cfg_path = tmp_path / "eval.yaml"
    build_all(tmp_path / "maps", tmp_path / "sc", cfg_path, only=["maze", "reef_current"],
              log=lambda m: None)
    cfg = load_config(cfg_path)
    assert [m.id for m in cfg.maps] == ["maze", "reef_current"]
    assert all(m.description and m.scenario.exists() for m in cfg.maps)
    data = yaml.safe_load(cfg_path.read_text())
    assert {b["name"] for b in data["baselines"]} >= {"waypoint", "isochrone", "naive"}
