"""Viewer and sailor-sim CLI, headless (Agg)."""

from __future__ import annotations

from types import SimpleNamespace

import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pytest  # noqa: E402

from simulator.engine import Environment, Saildrone, SaildroneRudder, Simulation  # noqa: E402
from simulator.mapgen.synthetic import synthetic_map  # noqa: E402
from simulator.viewer.app import FIELDS, OVERLAYS, SPEEDS, Viewer  # noqa: E402
from simulator.viewer.cli import main  # noqa: E402


def key(k):
    return SimpleNamespace(key=k)


def click(button):
    """Fire a matplotlib Button's click callbacks."""
    button._observers.process("clicked", None)


@pytest.fixture
def env():
    return Environment(synthetic_map(size=12, hours=48))


@pytest.fixture
def viewer(env):
    v = Viewer(Simulation(env, Saildrone(heading_deg=90), start_xy=(15, 0)))
    yield v
    plt.close(v.fig)


def test_heading_keys_and_global_keys(viewer):
    sim = viewer.sim
    viewer.on_key(key("right"))
    viewer.on_key(key("right"))
    assert sim.vessel.get_control("heading") == 100
    viewer.on_key(key("+"))
    assert viewer.speed_index == 3
    viewer.on_key(key("m"))
    assert viewer.field == "waves"
    assert viewer.radio.value_selected == "waves"
    viewer.on_key(key(" "))
    t = sim.t_s
    viewer.update(0)
    assert sim.t_s == t                     # paused
    viewer.on_key(key(" "))
    viewer.update(0)
    assert sim.t_s == t + SPEEDS[3] * sim.dt_s


def test_vessel_buttons_and_slider(viewer):
    v = viewer.sim.vessel
    assert set(viewer.vessel_buttons) == {b.label for b in v.buttons}
    click(viewer.vessel_buttons["S"])
    assert v.get_control("heading") == 180
    assert viewer.sliders["heading"].val == 180       # slider follows the button
    viewer.sliders["heading"].set_val(42)             # as if dragged
    assert v.get_control("heading") == 42
    viewer.on_key(key("t"))                           # tack via its key
    assert v.get_control("heading") != 42


def test_sim_buttons(viewer):
    click(viewer.sim_buttons["pause"])
    assert viewer.paused
    assert viewer.sim_buttons["pause"].label.get_text().startswith("resume")
    click(viewer.sim_buttons["faster"])
    click(viewer.sim_buttons["slower"])
    click(viewer.sim_buttons["slower"])
    assert viewer.speed_index == 1
    click(viewer.sim_buttons["zoom"])
    assert viewer.zoomed


def test_overlay_switches(viewer):
    assert viewer.track_line.get_visible()
    i = list(OVERLAYS).index("track")
    viewer.checks.set_active(i)                       # click the check box
    assert viewer.overlays["track"] is False
    assert not viewer.track_line.get_visible()
    viewer.set_overlay("track", True)                 # from code: box stays in sync
    assert viewer.checks.get_status()[i] is True
    assert viewer.track_line.get_visible()
    viewer.set_overlay("cell grid", True)
    assert viewer.grid_lines.get_visible()
    with pytest.raises(KeyError):
        viewer.set_overlay("nope", True)


def test_background_radio_and_none(viewer):
    viewer.radio.set_active(FIELDS.index("current"))
    assert viewer.field == "current"
    viewer.radio.set_active(FIELDS.index("none"))
    assert viewer.field == "none"
    assert not viewer.quiver.get_visible()


def test_damage_risk_overlay(env):
    sim = Simulation(env, Saildrone(), start_xy=(15, 0))
    v = Viewer(sim, overlays={"damage risk": True})
    risk = v.damage_risk(env.t_s.size - 1)
    assert np.isnan(risk[env.land]).all()
    assert np.nanmax(risk) > np.nanmin(risk)          # the storm stands out
    assert v.risk_mesh.get_visible()
    with pytest.raises(KeyError):
        Viewer(sim, overlays={"nope": True})
    plt.close("all")


def test_current_and_risk_keys(viewer):
    """c: current and back; h: damage-risk background and back (no return risk
    without a policy); the radio buttons follow the keys."""
    env = viewer.env
    viewer.on_key(key("m"))
    assert viewer.field == "waves"
    viewer.on_key(key("c"))
    assert viewer.field == "current" and viewer.radio.value_selected == "current"
    viewer.on_key(key("c"))
    assert viewer.field == "waves"               # back to the field before
    viewer.on_key(key("h"))
    assert viewer.field == "risk" and not viewer.quiver.get_visible()
    r = viewer.damage_risk(0)
    assert np.isnan(r[env.land]).all() and ((r[~env.land] > 0) & (r[~env.land] < 1)).all()
    viewer.on_key(key("h"))
    assert viewer.field == "waves"
    assert viewer.quiver.get_visible()


def test_restart_key_and_button(env):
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
    assert "r restart" in v.info.get_text()
    click(v.sim_buttons["restart"])
    assert v.restarts == 2
    plt.close(v.fig)


def test_rudder_keys_and_reset(env):
    sim = Simulation(env, SaildroneRudder(), start_xy=(15, 0))
    v = Viewer(sim, field="current")
    v.on_key(key("left"))
    assert sim.vessel.get_control("rudder") == -5
    v.on_key(key("down"))
    assert sim.vessel.get_control("rudder") == 0
    click(v.vessel_buttons["hard stbd"])
    assert sim.vessel.get_control("rudder") == sim.vessel.max_rudder_deg
    v.on_key(key("z"))
    v.update(0)
    assert v.ax.get_xlim()[1] - v.ax.get_xlim()[0] < 2 * env.half_extent_km
    plt.close(v.fig)


def test_cli_snapshot_and_run(tmp_path, capsys):
    out = tmp_path / "snap.png"
    assert main(["view", "--synthetic", "--steps", "30", "--snapshot", str(out),
                 "--show", "damage risk", "--hide", "track", "--field", "none"]) == 0
    assert out.stat().st_size > 10_000
    assert main(["view", "--synthetic", "--snapshot", str(out), "--show", "nope"]) == 2
    assert main(["run", "--synthetic", "--heading", "135", "--hours", "2", "--x", "20"]) == 0
    assert "status running" in capsys.readouterr().out
    assert main(["run", "--synthetic", "--x", "1000"]) == 2
    plt.close("all")
