"""Viewer and sailor-sim CLI, headless (Agg)."""

from __future__ import annotations

from types import SimpleNamespace

import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import pytest  # noqa: E402

from simulator.engine import (Environment, Saildrone, SaildroneRudder,  # noqa: E402
                              Simulation, synthetic_map)
from simulator.viewer.app import SPEEDS, Viewer  # noqa: E402
from simulator.viewer.cli import main  # noqa: E402


def key(k):
    return SimpleNamespace(key=k)


@pytest.fixture
def env():
    return Environment(synthetic_map(size=12, hours=12))


def test_heading_keys_and_global_keys(env):
    sim = Simulation(env, Saildrone(heading_deg=90), start_xy=(15, 0))
    v = Viewer(sim)
    v.on_key(key("right"))
    v.on_key(key("right"))
    assert sim.vessel.get_control("heading") == 100
    v.on_key(key("+"))
    assert v.speed_index == 3
    v.on_key(key("m"))
    assert v.field == "waves"
    v.on_key(key("c"))
    assert v.field == "current"
    v.on_key(key("c"))
    assert v.field == "waves"               # back to the field before
    v.on_key(key("h"))
    assert v.field == "risk"
    r = v.damage_risk(0)
    assert np.isnan(r[env.land]).all() and ((r[~env.land] > 0) & (r[~env.land] < 1)).all()
    v.on_key(key("h"))
    assert v.field == "waves"               # no return-risk layer without a policy
    v.on_key(key(" "))
    t = sim.t_s
    v.update(0)
    assert sim.t_s == t                     # paused
    v.on_key(key(" "))
    v.update(0)
    assert sim.t_s == t + SPEEDS[3] * sim.dt_s
    plt.close(v.fig)


def test_restart_key(env):
    def new():
        return Simulation(env, Saildrone(heading_deg=90), start_xy=(15, 0))
    v = Viewer(new(), restart=new)
    first = v.sim
    v.update(0)
    v.update(0)
    assert first.t_s > first.track[0].t_s
    v.on_key(key("r"))
    assert v.sim is not first and v.restarts == 1
    assert v.sim.t_s == v.sim.track[0].t_s and (v.sim.x_km, v.sim.y_km) == (15, 0)
    assert "r: restart" in v.info.get_text()
    plt.close(v.fig)


def test_rudder_keys_and_reset(env):
    sim = Simulation(env, SaildroneRudder(), start_xy=(15, 0))
    v = Viewer(sim, field="current")
    v.on_key(key("left"))
    assert sim.vessel.get_control("rudder") == -5
    v.on_key(key("down"))
    assert sim.vessel.get_control("rudder") == 0
    v.on_key(key("z"))
    v.update(0)
    assert v.ax.get_xlim()[1] - v.ax.get_xlim()[0] < 2 * env.half_extent_km
    assert any("rudder" in line for line in v.help_lines())
    plt.close(v.fig)


def test_cli_snapshot_and_run(tmp_path, capsys):
    out = tmp_path / "snap.png"
    assert main(["view", "--synthetic", "--steps", "30", "--snapshot", str(out)]) == 0
    assert out.stat().st_size > 10_000
    assert main(["run", "--synthetic", "--heading", "135", "--hours", "2", "--x", "20"]) == 0
    assert "status running" in capsys.readouterr().out
    assert main(["run", "--synthetic", "--x", "1000"]) == 2
    plt.close("all")
